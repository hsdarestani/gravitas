"""Work Studio's Ahmad chat surface backed by Nextcloud Talk (spreed).

The Studio never stores message bodies locally. Talk remains the source of truth
for conversations, messages and read state. A small preference entry is used
only for the existing Studio "saved message" affordance.
"""

import logging
from urllib.parse import quote

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from . import cloud, nextcloud_bridge
from .models import WorkspaceMembership, WorkspaceStudioPreferences
from .workspace_studio_api import _person, _body, error, studio_access

logger = logging.getLogger(__name__)


class TalkIntegrationError(cloud.CloudError):
    """A safe, user-facing classification for a Talk integration failure."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _talk_url(path):
    return f"{settings.NEXTCLOUD_INTERNAL_URL}/ocs/v2.php/apps/spreed/api/{path.lstrip('/')}"


def _talk_error_code(message):
    text = str(message or '').lower()
    if 'http 401' in text:
        return 'talk_identity_rejected'
    if 'http 403' in text:
        return 'talk_permission_denied'
    if 'http 404' in text:
        return 'talk_api_incompatible'
    if 'temporarily unavailable' in text:
        return 'talk_network_unavailable'
    if 'invalid response' in text:
        return 'talk_invalid_response'
    return 'nextcloud_talk_unavailable'


def _talk_request(identity, method, path, *, expected=(200,), data=None, params=None):
    query = dict(params or {})
    query.setdefault('format', 'json')
    try:
        response = cloud._request(
            method,
            _talk_url(path),
            auth=cloud._auth(identity),
            expected=set(expected),
            headers={'OCS-APIRequest': 'true', 'Accept': 'application/json'},
            data=data,
            params=query,
        )
    except cloud.CloudError as exc:
        raise TalkIntegrationError(_talk_error_code(exc)) from exc
    if not response.content:
        return []
    try:
        return cloud._ocs_data(
            response, 'Invalid response from Nextcloud Talk',
            allow_created=method == 'POST' and 201 in expected,
        )
    except cloud.CloudError as exc:
        raise TalkIntegrationError(_talk_error_code(exc)) from exc


def _rooms(identity):
    # v4 is the supported room API in current Nextcloud Talk releases. Keeping
    # the request in one adapter makes the Studio independent of Talk's UI.
    data = _talk_request(identity, 'GET', 'v4/room', params={'limit': 100})
    return data if isinstance(data, list) else []


def _username_to_id(username):
    value = str(username or '')
    if value.startswith('gravitas-u-') and value[11:].isdigit():
        return int(value[11:])
    return None


def _actor_username(value):
    return str(value or '').rsplit('/', 1)[-1]


def _room_people(room, workspace, identity=None):
    raw = room.get('attendees') or room.get('participants') or []
    if not raw and identity and (token := str(room.get('token') or room.get('id') or '')):
        raw = _talk_request(
            identity, 'GET', f"v4/room/{quote(token, safe='')}/participants",
            params={'includeStatus': 'false'},
        )
    if isinstance(raw, dict):
        raw = raw.get('participants') or raw.get('data') or []
    people = []
    for item in raw:
        username = item.get('actorId') or item.get('userId') or item.get('username') if isinstance(item, dict) else item
        member_id = _username_to_id(_actor_username(username))
        if member_id:
            membership = WorkspaceMembership.objects.filter(workspace=workspace, user_id=member_id).select_related('user').first()
            if membership:
                people.append((member_id, _person(membership.user, 'member')))
    return people


def _conversation(room, workspace, actor_id, identity=None):
    token = str(room.get('token') or room.get('id') or '')
    if not token:
        return None
    people = _room_people(room, workspace, identity)
    peers = [person for member_id, person in people if member_id != actor_id]
    kind = str(room.get('type') or room.get('roomType') or '').lower()
    group = kind not in {'one-to-one', 'one_to_one', '1', '1:1'} and len(peers) != 1
    name = room.get('displayName') or room.get('name') or (peers[0]['name'] if len(peers) == 1 else 'Team conversation')
    return {
        'id': token,
        'token': token,
        'name': str(name)[:160],
        'group': bool(group),
        'peer_id': peers[0]['id'] if len(peers) == 1 else None,
        'participants': [person for _id, person in people],
        'last_read': int(room.get('lastReadMessage') or 0),
        'unread': int(room.get('unreadMessages') or room.get('unread') or 0),
        'last_message': room.get('lastMessage') or None,
    }


def _message(row, conversation, workspace, actor_id, saved):
    sender_username = row.get('actorId') or row.get('authorId') or row.get('userId')
    sender_id = _username_to_id(_actor_username(sender_username)) or (actor_id if sender_username in (None, '') else None)
    sender = next((person for person in conversation['participants'] if person['id'] == sender_id), None)
    if sender is None:
        sender = {'id': sender_id, 'name': row.get('actorDisplayName') or 'Talk member', 'handle': '', 'role': 'member'}
    body = row.get('message') if row.get('message') is not None else row.get('text', '')
    parameters = row.get('messageParameters')
    has_file = isinstance(parameters, dict) and any(
        isinstance(value, dict) and value.get('type') == 'file' for value in parameters.values()
    )
    message_id = str(row.get('id') or row.get('messageId') or '')
    return {
        'id': message_id,
        'conversation_id': conversation['id'],
        'sender': sender,
        'recipient': next((person for person in conversation['participants'] if person['id'] != sender['id']), None),
        'body': str(body or ''),
        'file': row.get('messageType') == 'file' or has_file,
        'references': [],
        'reply_to': None,
        'saved': message_id in saved,
        'deleted': False,
        'read_at': None,
        'created_at': row.get('timestamp') or row.get('creationDateTime') or row.get('lastEdit') or '',
    }


def _saved_ids(user):
    row = WorkspaceStudioPreferences.objects.filter(user=user).first()
    value = (row.profile or {}).get('saved_talk_ids', []) if row else []
    return {str(item) for item in value if isinstance(item, (str, int))}


def _save_id(user, message_id, saved):
    row, _ = WorkspaceStudioPreferences.objects.get_or_create(user=user)
    values = {str(item) for item in (row.profile or {}).get('saved_talk_ids', []) if isinstance(item, (str, int))}
    if saved:
        values.add(str(message_id))
    else:
        values.discard(str(message_id))
    row.profile = {**(row.profile or {}), 'saved_talk_ids': sorted(values)[:500]}
    row.save(update_fields=['profile'])
    return str(message_id) in values


def _conversation_for_token(identity, workspace, token, actor_id):
    for room in _rooms(identity):
        if str(room.get('token') or room.get('id') or '') == str(token):
            return _conversation(room, workspace, actor_id, identity)
    return None


@require_http_methods(['GET', 'POST'])
@studio_access
def studio_talk(request, workspace):
    try:
        identity = nextcloud_bridge.ensure_user(request.user)
        if identity.username != f'gravitas-u-{request.user.pk}':
            raise TalkIntegrationError('talk_identity_mismatch')
        actor_id = request.user.pk
        if request.method == 'GET':
            saved = _saved_ids(request.user)
            conversations = [item for room in _rooms(identity)
                             if (item := _conversation(room, workspace, actor_id, identity))]
            messages = []
            for conversation in conversations[:100]:
                rows = _talk_request(identity, 'GET', f"v1/chat/{quote(conversation['token'], safe='')}", expected=(200, 304), params={'limit': 100, 'lookIntoFuture': 0, 'setReadMarker': 0})
                if isinstance(rows, dict):
                    rows = rows.get('messages') or rows.get('data') or []
                if isinstance(rows, list):
                    messages.extend(_message(row, conversation, workspace, actor_id, saved) for row in rows if isinstance(row, dict))
            return JsonResponse({'ok': True, 'backend': 'nextcloud-talk', 'conversations': conversations,
                                 'messages': messages, 'unread': sum(item['unread'] for item in conversations)})
        payload = _body(request) or {}
        action = payload.get('action')
        token = payload.get('conversation') or payload.get('token')
        if action == 'start':
            peer = payload.get('peer')
            if type(peer) is not int or peer <= 0 or peer == actor_id or peer > 2**63 - 1:
                return error('invalid_recipient', 400)
            member = WorkspaceMembership.objects.filter(
                workspace=workspace, user_id=peer, user__is_active=True,
            ).select_related('user').first()
            if not member:
                return error('member_not_found', 404)
            target = nextcloud_bridge.ensure_user(member.user)
            room = _talk_request(identity, 'POST', 'v4/room', expected=(200, 201),
                                 data={'roomType': 1, 'invite': target.username})
            conversation = _conversation(room, workspace, actor_id, identity) if isinstance(room, dict) else None
            if not conversation:
                return error('nextcloud_talk_unavailable', 503)
            return JsonResponse({'ok': True, 'conversation': conversation})
        if not isinstance(token, str) or not token or len(token) > 160:
            return error('conversation_required', 400)
        conversation = _conversation_for_token(identity, workspace, token, actor_id)
        if not conversation:
            return error('conversation_not_found', 404)
        if action == 'save':
            message_id = payload.get('message_id')
            if not isinstance(message_id, (str, int)) or not str(message_id).isdigit():
                return error('invalid_message', 400)
            saved = _save_id(request.user, message_id, bool(payload.get('saved', True)))
            return JsonResponse({'ok': True, 'saved': saved, 'message_id': str(message_id)})
        if action == 'send':
            body = payload.get('body')
            if not isinstance(body, str) or not body.strip() or len(body) > 10000:
                return error('invalid_message', 400)
            row = _talk_request(identity, 'POST', f"v1/chat/{quote(token, safe='')}", expected=(201, 200), data={'message': body.strip()})
            message = _message(row if isinstance(row, dict) else {'message': body.strip()}, conversation, workspace, actor_id, _saved_ids(request.user))
            return JsonResponse({'ok': True, 'message': message}, status=201)
        if action == 'read':
            message_id = payload.get('message_id')
            if not isinstance(message_id, (str, int)) or not str(message_id).isdigit():
                return error('invalid_message', 400)
            _talk_request(identity, 'POST', f"v1/chat/{quote(token, safe='')}/read", expected=(200, 201), data={'lastReadMessage': str(message_id)})
            return JsonResponse({'ok': True})
        return error('invalid_talk_action', 400)
    except TalkIntegrationError as exc:
        logger.exception('Nextcloud Talk integration failed for workspace %s: %s', workspace.pk, exc.code)
        return error(exc.code, 503)
    except (ImproperlyConfigured, cloud.CloudError, nextcloud_bridge.NextcloudBridgeError, OSError):
        logger.exception('Nextcloud Talk request failed for workspace %s', workspace.pk)
        return error('nextcloud_talk_unavailable', 503)
