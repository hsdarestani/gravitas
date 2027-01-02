"""Native Nextcloud Notes adapter for Gravitas workspace notes.

Workspace notes remain first-class Gravitas KnowledgeResource rows so they can
participate in search, ACLs, links and AI context. The same note is mirrored
into the official Nextcloud Notes app and can be edited from either surface.

The Notes API's ETag is the concurrency boundary. We never silently overwrite
when Gravitas and Nextcloud changed since the last common snapshot; the mirror
is marked as a conflict and both versions remain intact until a user explicitly
chooses a winner. Notes created directly in Nextcloud are adopted only from a
Gravitas category the user is actually entitled to use.
"""

import hashlib
import json
import logging
import re
from datetime import date

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from . import cloud
from .layer_access import module_access
from .layer_models import ActivityEvent
from .models import KnowledgeActivity, KnowledgeResource
from .nextcloud_bridge import ensure_user
from .platform_access import can_edit, can_view
from .workspace_api import provision_personal_workspace


CATEGORY_ROOT = 'Gravitas'
SPACE_CATEGORY = {
    'core': f'{CATEGORY_ROOT}/Core',
    'research': f'{CATEGORY_ROOT}/Research',
    'kms': f'{CATEGORY_ROOT}/Learning',
}
CATEGORY_SPACE = {value: key for key, value in SPACE_CATEGORY.items()}
MIRROR_KEY = 'nextcloud_notes'
DELETE_PENDING_ACTION = 'note.nextcloud_delete_pending'
DELETE_DONE_ACTION = 'note.nextcloud_deleted'
DELETE_OBJECT_TYPE = 'nextcloud_note_tombstone'
# Folders are Nextcloud Notes categories below the space's own category, so a
# folder made in Gravitas is a folder in the Notes app and in Files, and one
# made in Nextcloud comes back as a folder here.
JOURNAL_FOLDER = 'Journal'
FOLDER_DEPTH = 6
FOLDER_SEGMENT = 80
DAY = re.compile(r'^\d{4}-\d{2}-\d{2}$')
logger = logging.getLogger(__name__)


class NotesError(Exception):
    pass


class NotesConflict(NotesError):
    pass


def _allowed_space(user, space):
    if not user or not getattr(user, 'is_authenticated', False) or not user.is_active:
        return False
    if user.is_superuser:
        return True
    if space == 'core':
        return module_access(user, 'core')
    if space == 'research':
        return module_access(user, 'research') or module_access(user, 'core')
    if space == 'kms':
        return module_access(user, 'dashboard')
    return False


def _base():
    return f'{settings.NEXTCLOUD_INTERNAL_URL}/index.php/apps/notes/api/v1'


def _headers(extra=None):
    value = {'Accept': 'application/json', 'Content-Type': 'application/json'}
    value.update(extra or {})
    return value


def _request(method, path, *, identity, expected=(200,), body=None, headers=None):
    try:
        response = cloud._request(
            method,
            _base() + path,
            auth=cloud._auth(identity),
            expected=set(expected),
            headers=_headers(headers),
            json=body,
        )
    except Exception as exc:
        raise NotesError(str(exc)) from exc
    payload = None
    if response.content:
        try:
            payload = response.json()
        except ValueError as exc:
            raise NotesError('notes_invalid_response') from exc
    return response.status_code, payload, response.headers


def native_file_id(value):
    raw = str(value)
    if not re.fullmatch('[1-9][0-9]{0,18}', raw) or int(raw) > 2**63 - 1:
        raise ValueError('invalid_file_id')
    return int(raw)


def _list_remote(identity):
    status, payload, _headers_out = _request('GET', '/notes', identity=identity, expected=(200,))
    if status != 200 or not isinstance(payload, list):
        raise NotesError('notes_invalid_list')
    return [item for item in payload if isinstance(item, dict) and item.get('id') is not None]


def _get_remote(identity, note_id):
    status, payload, _headers_out = _request(
        'GET', f'/notes/{int(note_id)}', identity=identity, expected=(200, 404),
    )
    if status == 404:
        return None
    if not isinstance(payload, dict):
        raise NotesError('notes_invalid_note')
    return payload


def _delete_remote(identity, note_id):
    status, _payload, _headers_out = _request(
        'DELETE', f'/notes/{int(note_id)}', identity=identity, expected=(200, 404),
    )
    return status in {200, 404}


def _remote_fingerprint(note):
    if not note:
        return ''
    etag = str(note.get('etag') or '').strip()
    if etag:
        return f'etag:{etag}'
    raw = json.dumps({
        'title': str(note.get('title') or ''),
        'content': str(note.get('content') or ''),
        'category': str(note.get('category') or ''),
        'favorite': bool(note.get('favorite')),
        'modified': int(note.get('modified') or 0),
    }, sort_keys=True, ensure_ascii=False).encode('utf-8')
    return 'sha256:' + hashlib.sha256(raw).hexdigest()


def _space(resource):
    value = str((resource.metadata or {}).get('ws_space') or 'research').strip().lower()
    return value if value in SPACE_CATEGORY else 'research'


def clean_folder(value):
    """Normalise a folder path, or return '' for none.

    Segments are trimmed, empty and dot segments dropped, and the depth and
    length bounded. A backslash or a control character is never a folder name
    on the Nextcloud side, so they are removed rather than escaped.
    """
    parts = []
    for raw in str(value or '').replace('\\', '/').split('/'):
        part = re.sub(r'[\x00-\x1f]', '', raw).strip()[:FOLDER_SEGMENT].strip()
        if part and part not in {'.', '..'}:
            parts.append(part)
    return '/'.join(parts[:FOLDER_DEPTH])


def _folder(resource):
    return clean_folder((resource.metadata or {}).get('ws_folder'))


def _category(resource):
    base = SPACE_CATEGORY[_space(resource)]
    folder = _folder(resource)
    return f'{base}/{folder}' if folder else base


def _split_category(category):
    """Return (space, folder) for a native category, or (None, '') outside Gravitas."""
    value = str(category or '').strip().strip('/')
    for base, space in CATEGORY_SPACE.items():
        if value == base:
            return space, ''
        if value.startswith(base + '/'):
            return space, clean_folder(value[len(base) + 1:])
    return None, ''


def _remote_space(remote):
    return _split_category((remote or {}).get('category'))[0]


def _journal_date(value):
    value = str(value or '').strip()[:10]
    if not DAY.match(value):
        return None
    try:
        date.fromisoformat(value)
    except ValueError:
        return None
    return value


def _favorite(resource):
    return bool((resource.metadata or {}).get('ws_bookmarked'))


def _local_payload(resource):
    return {
        'title': resource.title,
        'content': resource.body or '',
        'category': _category(resource),
        'favorite': _favorite(resource),
    }


def _local_fingerprint(resource):
    raw = json.dumps(_local_payload(resource), sort_keys=True, ensure_ascii=False).encode('utf-8')
    return 'sha256:' + hashlib.sha256(raw).hexdigest()


def _remote_content_fingerprint(note):
    """Compare editable fields, independently of native lock/ETag churn."""
    raw = json.dumps({
        'title': str(note.get('title') or ''),
        'content': str(note.get('content') or ''),
        'category': str(note.get('category') or ''),
        'favorite': bool(note.get('favorite')),
    }, sort_keys=True, ensure_ascii=False).encode('utf-8')
    return 'sha256:' + hashlib.sha256(raw).hexdigest()


def _mirror(resource):
    value = (resource.metadata or {}).get(MIRROR_KEY)
    return dict(value) if isinstance(value, dict) else {}


def _remote_url(note_id=None):
    base = f'{settings.NEXTCLOUD_PUBLIC_URL}/index.php/apps/notes'
    return f'{base}/note/{int(note_id)}' if note_id else base + '/'


def _snapshot(note, local_hash, *, state='synced', error=''):
    return {
        'id': int(note['id']) if note and note.get('id') is not None else None,
        'etag': str((note or {}).get('etag') or ''),
        'remote_fingerprint': _remote_fingerprint(note),
        'local_fingerprint': local_hash,
        'modified': int((note or {}).get('modified') or 0),
        'readonly': bool((note or {}).get('readonly')),
        'state': state,
        'error': str(error or '')[:240],
    }


def _write_mirror(resource, value):
    metadata = dict(resource.metadata or {})
    metadata[MIRROR_KEY] = value
    # A mirror bookkeeping update is not a user edit. QuerySet.update avoids
    # auto_now and post_save, which prevents a successful sync from scheduling
    # itself again forever.
    KnowledgeResource.objects.filter(pk=resource.pk).update(metadata=metadata)
    resource.metadata = metadata


def _mark(resource, state, error='', *, remote=None):
    current = _mirror(resource)
    current.update({
        'state': state,
        'error': str(error or '')[:240],
    })
    if remote:
        current.update({
            'id': int(remote['id']),
            'etag': str(remote.get('etag') or ''),
            'remote_fingerprint': _remote_fingerprint(remote),
            'modified': int(remote.get('modified') or 0),
            'readonly': bool(remote.get('readonly')),
        })
    _write_mirror(resource, current)
    return current


def record_note_delete_tombstone(resource):
    """Persist a remote-delete intent after a local note row disappears.

    Without a tombstone, a temporarily unreachable Nextcloud could leave the
    remote note behind and the next reconciliation would adopt it as a new
    local note, effectively resurrecting a deletion. ActivityEvent is used as a
    durable queue because it has no workspace/resource FK and survives cleanup.
    """
    mirror = _mirror(resource)
    note_id = mirror.get('id')
    if note_id is None:
        return None
    return ActivityEvent.objects.create(
        layer=ActivityEvent.Layer.CORE if _space(resource) == 'core' else ActivityEvent.Layer.RESEARCH,
        action=DELETE_PENDING_ACTION,
        object_type=DELETE_OBJECT_TYPE,
        object_id=str(int(note_id)),
        detail={
            'user_id': resource.owner_id,
            'resource_id': resource.pk,
            'title': resource.title,
            'space': _space(resource),
        },
    )


def process_note_delete_tombstones(user, *, identity=None):
    identity = identity or ensure_user(user)
    pending_ids = set()
    deleted = 0
    events = ActivityEvent.objects.filter(
        action=DELETE_PENDING_ACTION,
        object_type=DELETE_OBJECT_TYPE,
    ).order_by('id')
    for event in events.iterator():
        detail = event.detail if isinstance(event.detail, dict) else {}
        try:
            owner_id = int(detail.get('user_id'))
        except (TypeError, ValueError):
            continue
        if owner_id != user.pk:
            continue
        try:
            note_id = int(event.object_id)
        except (TypeError, ValueError):
            event.action = DELETE_DONE_ACTION
            detail['processed_at'] = timezone.now().isoformat()
            detail['result'] = 'invalid_remote_id'
            event.detail = detail
            event.save(update_fields=['action', 'detail'])
            continue
        pending_ids.add(note_id)
        try:
            _delete_remote(identity, note_id)
        except NotesError as exc:
            detail['last_error'] = str(exc)[:240]
            detail['last_attempt_at'] = timezone.now().isoformat()
            event.detail = detail
            event.save(update_fields=['detail'])
            continue
        detail['processed_at'] = timezone.now().isoformat()
        detail['result'] = 'deleted_or_already_missing'
        event.action = DELETE_DONE_ACTION
        event.detail = detail
        event.save(update_fields=['action', 'detail'])
        deleted += 1
    return {'pending_ids': pending_ids, 'deleted': deleted}


def _create_remote(identity, resource):
    status, note, _headers_out = _request(
        'POST', '/notes', identity=identity, expected=(200,), body=_local_payload(resource),
    )
    if status != 200 or not isinstance(note, dict) or note.get('id') is None:
        raise NotesError('notes_create_failed')
    # A successful PUT/POST is not enough to claim that both copies contain
    # the same text. Read the native Notes file back before showing "synced".
    verified = _get_remote(identity, note['id'])
    if not verified or str(verified.get('content') or '') != (resource.body or ''):
        _write_mirror(resource, _snapshot(verified or note, '', state='error',
                                          error='notes_readback_mismatch'))
        raise NotesError('notes_readback_mismatch')
    # Notes may sanitize or suffix a duplicate title during creation. Its
    # confirmed name must be our common base, not the originally requested name.
    if str(verified.get('category') or '') != _category(resource):
        _write_mirror(resource, _snapshot(verified, '', state='error', error='notes_category_mismatch'))
        raise NotesError('notes_category_mismatch')
    _pull_remote(resource, verified)
    return verified


def _update_remote(identity, resource, remote):
    if remote.get('readonly'):
        _mark(resource, 'readonly', 'nextcloud_note_readonly', remote=remote)
        raise NotesError('nextcloud_note_readonly')
    headers = {}
    # _sync_held_note has compared this fresh read with the last common
    # content. Keep the conditional write, using its current native revision.
    known_etag = str(remote.get('etag') or _mirror(resource).get('etag') or '')
    if not known_etag:
        raise NotesError('notes_revision_missing')
    # Notes JSON contains the bare hash; its controller compares quoted HTTP
    # entity tags. An unquoted value always returns 412, even without edits.
    headers['If-Match'] = known_etag if known_etag.startswith('"') and known_etag.endswith('"') else '"' + known_etag + '"'
    status, note, _headers_out = _request(
        'PUT', f'/notes/{int(remote["id"])}', identity=identity,
        expected=(200, 404, 412), body=_local_payload(resource), headers=headers,
    )
    if status == 412:
        if isinstance(note, dict):
            _mark(resource, 'conflict', 'changed_in_nextcloud_and_gravitas', remote=note)
        else:
            _mark(resource, 'conflict', 'changed_in_nextcloud_and_gravitas')
        raise NotesConflict('changed_in_nextcloud_and_gravitas')
    if status == 404:
        _mark(resource, 'conflict', 'deleted_in_nextcloud')
        raise NotesConflict('deleted_in_nextcloud')
    if not isinstance(note, dict):
        raise NotesError('notes_update_failed')
    verified = _get_remote(identity, note['id'])
    if not verified or str(verified.get('content') or '') != (resource.body or ''):
        _mark(resource, 'error', 'notes_readback_mismatch', remote=verified or note)
        raise NotesError('notes_readback_mismatch')
    _write_mirror(resource, _snapshot(verified, _local_fingerprint(resource)))
    return verified


def _force_update_remote(identity, resource, remote):
    """Explicitly choose the Gravitas copy as the conflict winner."""
    if remote is None:
        return _create_remote(identity, resource)
    # Choosing a winner authorizes this revision, not another writer's later
    # edit between the GET and PUT. Keep CAS and confirmed readback here too.
    return _update_remote(identity, resource, remote)


def _pull_remote(resource, remote):
    if not isinstance(remote, dict):
        raise NotesError('notes_invalid_note')
    target_space = _remote_space(remote)
    if target_space is None:
        _mark(resource, 'conflict', 'moved_outside_gravitas', remote=remote)
        raise NotesConflict('moved_outside_gravitas')
    if not _allowed_space(resource.owner, target_space):
        _mark(resource, 'conflict', 'space_access_required', remote=remote)
        raise NotesConflict('space_access_required')

    content = str(remote.get('content') or '')
    title = str(remote.get('title') or '').strip()[:240] or 'Untitled'
    metadata = dict(resource.metadata or {})
    metadata['ws_bookmarked'] = bool(remote.get('favorite'))
    # The native Notes app edits Markdown as one document. Preserve it as one
    # workspace block on an inbound edit rather than trying to reverse-engineer
    # rich blocks and risking destructive formatting changes.
    metadata['ws_blocks'] = [{'id': f'b-{resource.pk}-native', 'type': 'p', 'text': content}]
    metadata['ws_space'] = target_space
    folder = _split_category(remote.get('category'))[1]
    if folder:
        metadata['ws_folder'] = folder
    else:
        metadata.pop('ws_folder', None)

    resource.title = title
    resource.body = content
    resource.metadata = metadata
    local_hash = _local_fingerprint(resource)
    metadata[MIRROR_KEY] = _snapshot(remote, local_hash)
    resource.metadata = metadata
    resource.save(update_fields=['title', 'body', 'metadata', 'updated_at'])
    return resource


def sync_note_to_nextcloud(resource, *, identity=None):
    # Canonical notes are Markdown files in guarded Nextcloud Team Folders.
    # The native Notes background worker must never export them without a
    # canonical write journal and transaction boundary.
    from .canonical_projects import active
    if resource.project_id and active(resource.project):
        return None

    """Reconcile one Gravitas note against its mapped native Notes note.

    Three callers sync the same note at once: the request that saved it, the
    post_save worker, and the reconcile behind every notebook refresh. The
    reconcile loads all notes up front and then spends a Nextcloud round trip
    on each, so its copy of a note can be seconds old; every mirror write
    stores the whole metadata dict, so syncing that copy put a note dragged
    into a folder meanwhile straight back out and marked it a conflict. Each
    sync therefore holds the row and works on what the database has now.
    """
    if resource.kind != KnowledgeResource.Kind.NOTE:
        return None
    failure = None
    with transaction.atomic():
        current = KnowledgeResource.objects.select_for_update().filter(pk=resource.pk).first()
        if current is None:
            return None
        resource.title, resource.body, resource.metadata = current.title, current.body, current.metadata
        try:
            return _sync_held_note(resource, identity)
        except NotesError as exc:
            # Raised outside the block, so the conflict or error just marked
            # on the mirror is committed rather than rolled back with it.
            failure = exc
    raise failure


def _sync_held_note(resource, identity):
    if not _allowed_space(resource.owner, _space(resource)):
        _mark(resource, 'blocked', 'space_access_required')
        raise NotesError('space_access_required')

    mirror = _mirror(resource)
    if mirror.get('state') == 'conflict':
        # Automatic retries must never turn a recorded conflict into a write.
        # The explicit resolve endpoint is the only path out of this state.
        raise NotesConflict(str(mirror.get('error') or 'note_conflict'))
    identity = identity or ensure_user(resource.owner)
    note_id = mirror.get('id')
    if not note_id:
        return _create_remote(identity, resource)

    remote = _get_remote(identity, note_id)
    local_hash = _local_fingerprint(resource)
    stored_local = str(mirror.get('local_fingerprint') or '')
    if remote is None:
        error = 'deleted_in_nextcloud_and_changed_in_gravitas' if stored_local and local_hash != stored_local else 'deleted_in_nextcloud'
        _mark(resource, 'conflict', error)
        raise NotesConflict(error)

    stored_remote = str(mirror.get('remote_fingerprint') or '')
    current_remote = _remote_fingerprint(remote)
    local_changed = bool(stored_local and local_hash != stored_local)
    remote_changed = bool(stored_remote and current_remote != stored_remote)
    if remote_changed and stored_local and _remote_content_fingerprint(remote) == stored_local:
        # Opening the native editor can change its ETag without editing any
        # field. This is not a competing edit. A later write still uses CAS.
        remote_changed = False

    if local_changed and remote_changed:
        _mark(resource, 'conflict', 'changed_in_nextcloud_and_gravitas', remote=remote)
        raise NotesConflict('changed_in_nextcloud_and_gravitas')
    if remote_changed and not local_changed:
        _pull_remote(resource, remote)
        return remote
    if local_changed and not remote_changed:
        return _update_remote(identity, resource, remote)

    # First snapshot after upgrading from the old WebDAV-only mirror: if both
    # representations already match, adopt the remote ETag without rewriting.
    if not stored_local or not stored_remote:
        expected = _local_payload(resource)
        same = (
            str(remote.get('title') or '') == expected['title']
            and str(remote.get('content') or '') == expected['content']
            and str(remote.get('category') or '') == expected['category']
            and bool(remote.get('favorite')) == expected['favorite']
        )
        if not same:
            _mark(resource, 'conflict', 'initial_native_note_mismatch', remote=remote)
            raise NotesConflict('initial_native_note_mismatch')
    _write_mirror(resource, _snapshot(remote, local_hash))
    return remote


def _adopt_remote(user, remote):
    space, folder = _split_category((remote or {}).get('category'))
    if not space or not _allowed_space(user, space):
        return None
    workspace = provision_personal_workspace(user)
    content = str(remote.get('content') or '')
    title = str(remote.get('title') or '').strip()[:240] or 'Untitled'
    with transaction.atomic():
        resource = KnowledgeResource.objects.create(
            workspace=workspace,
            owner=user,
            kind=KnowledgeResource.Kind.NOTE,
            title=title,
            body=content,
            metadata={
                'ws_space': space,
                'ws_kind': 'note',
                'ws_parent': None,
                'ws_bookmarked': bool(remote.get('favorite')),
                'ws_blocks': [{'id': 'b-native-1', 'type': 'p', 'text': content}],
                **({'ws_folder': folder} if folder else {}),
            },
        )
        metadata = dict(resource.metadata or {})
        resource.metadata = metadata
        local_hash = _local_fingerprint(resource)
        metadata[MIRROR_KEY] = _snapshot(remote, local_hash)
        KnowledgeResource.objects.filter(pk=resource.pk).update(metadata=metadata)
        resource.metadata = metadata
        KnowledgeActivity.objects.create(
            workspace=workspace,
            actor=user,
            resource=resource,
            action='note_adopted_from_nextcloud',
            detail={'title': title, 'nextcloud_note_id': int(remote['id'])},
        )
    return resource


def reconcile_notes(user, *, adopt=True):
    """Bidirectionally reconcile all entitled native Notes for one account."""
    identity = ensure_user(user)
    tombstones = process_note_delete_tombstones(user, identity=identity)
    observed_at = timezone.now()
    remote_notes, remote_by_id = [], {}
    invalid_ids = 0
    for item in _list_remote(identity):
        try:
            file_id = native_file_id(item['id'])
        except ValueError:
            invalid_ids += 1
            continue
        remote_notes.append(item)
        remote_by_id[file_id] = item
    all_local_items = list(
        KnowledgeResource.objects.filter(owner=user, kind=KnowledgeResource.Kind.NOTE)
        .select_related('project').order_by('pk')
    )
    from .canonical_models import CanonicalProject
    project_ids = {item.project_id for item in all_local_items if item.project_id}
    canonical_ids = set(CanonicalProject.objects.filter(
        project_id__in=project_ids, enabled=True,
    ).values_list('project_id', flat=True)) if project_ids else set()
    accessible = [item for item in all_local_items if _allowed_space(user, _space(item))]
    local_items = [item for item in accessible if item.project_id not in canonical_ids]
    canonical_skipped = len(accessible) - len(local_items)
    mapped_ids = {
        int(value)
        for resource in all_local_items
        for value in [_mirror(resource).get('id')]
        if value is not None
    }
    mapped_ids.update(tombstones['pending_ids'])
    counts = {
        'created': 0,
        'pushed': 0,
        'pulled': 0,
        'adopted': 0,
        'deleted': tombstones['deleted'],
        'conflicts': 0,
        'errors': invalid_ids,
    }

    for resource in local_items:
        # Loaded before the first round trip; a note may have moved since.
        try:
            resource.refresh_from_db(fields=['title', 'body', 'metadata'])
        except KnowledgeResource.DoesNotExist:
            continue
        before = _mirror(resource)
        before_id = before.get('id')
        before_local = _local_fingerprint(resource)
        before_remote = remote_by_id.get(int(before_id)) if before_id is not None else None
        try:
            result = sync_note_to_nextcloud(resource, identity=identity)
            after = _mirror(resource)
            if before_id is None and after.get('id'):
                counts['created'] += 1
                mapped_ids.add(int(after['id']))
            elif before_remote is not None:
                if before_local != str(before.get('local_fingerprint') or ''):
                    counts['pushed'] += 1
                elif _remote_fingerprint(before_remote) != str(before.get('remote_fingerprint') or ''):
                    counts['pulled'] += 1
            if result and result.get('id') is not None:
                remote_by_id[int(result['id'])] = result
        except NotesConflict:
            counts['conflicts'] += 1
        except (NotesError, cloud.CloudError, ImproperlyConfigured) as exc:
            _mark(resource, 'error', str(exc))
            counts['errors'] += 1

    from .studio_note_sync import sync_ideas
    try:
        ideas = sync_ideas(user, identity, remote_notes, observed_at=observed_at,
                           reserved_ids=mapped_ids, get_note=_get_remote)
    except Exception:
        logger.warning('Studio idea reconciliation unavailable. Existing notes are preserved.')
        ideas = {'errors': 1}
    for action, count in ideas.items():
        counts['ideas_' + action] = count
    counts['errors'] += ideas.get('errors', 0)

    if adopt:
        for remote in remote_notes:
            remote_id = int(remote['id'])
            if remote_id in mapped_ids:
                continue
            if not str(remote.get('category') or '').startswith(CATEGORY_ROOT + '/'):
                continue
            try:
                adopted = _adopt_remote(user, remote)
                if adopted:
                    counts['adopted'] += 1
                    mapped_ids.add(remote_id)
            except Exception:
                counts['errors'] += 1

    return {
        'counts': counts,
        'native_url': _remote_url(),
        'remote_total': len(remote_notes),
        'local_total': len(local_items),
        'canonical_skipped': canonical_skipped,
    }


def _resource_for_user(user, resource_id):
    try:
        resource_id = int(resource_id)
    except (TypeError, ValueError):
        return None
    resource = KnowledgeResource.objects.filter(pk=resource_id, kind=KnowledgeResource.Kind.NOTE).first()
    if not resource or not can_view(user, resource) or not _allowed_space(user, _space(resource)):
        return None
    return resource


def _visible_notes_for_user(user):
    """Return every note the viewer may see, regardless of who owns it.

    Native Nextcloud reconciliation is still owner-scoped, but the Gravitas
    notebook is a view over canonical KnowledgeResource rows. Project members
    therefore see the same project notes here and in the project cockpit.
    """
    candidates = KnowledgeResource.objects.filter(
        kind=KnowledgeResource.Kind.NOTE,
    ).select_related('owner', 'project', 'workspace').order_by('-updated_at')
    # Owning the note or its project always confers edit rights in
    # platform_access. Skip repeated content-type, policy and grant queries
    # for those rows; they make a large personal notebook O(N) SQL round trips.
    return [
        resource for resource in candidates
        if _allowed_space(user, _space(resource)) and (
            resource.owner_id == user.pk or
            (resource.project_id and resource.project.owner_id == user.pk) or
            can_view(user, resource)
        )
    ]


def _canonical_projection(resource, cache=None):
    """Compare against the durable revision recorded after DAV readback.

    Never run remote DAV or ACL operations while rendering the notebook.
    """
    from .canonical_projects import active, encode
    from .canonical_models import CanonicalFile
    if not resource.project_id:
        return None
    if cache is not None:
        if resource.project_id not in cache['project_ids']:
            return None
        file = cache['files'].get(resource.pk)
    else:
        if not active(resource.project):
            return None
        file = CanonicalFile.objects.filter(
            project_id=resource.project_id, object_type='KnowledgeResource',
            object_id=resource.pk, deleted=False,
        ).only('etag', 'file_id', 'base_content').first()
    if file and file.etag and file.file_id and file.base_content == encode(resource):
        return {'sync_state': 'synced', 'sync_error': ''}
    return {'sync_state': 'pending', 'sync_error': 'canonical_projection_unverified'}


def _canonical_file_cache(resources):
    from .canonical_models import CanonicalProject, CanonicalFile
    ids = {row.project_id for row in resources if row.project_id}
    projects = set(CanonicalProject.objects.filter(
        project_id__in=ids, enabled=True,
    ).values_list('project_id', flat=True)) if ids else set()
    files = {file.object_id: file for file in CanonicalFile.objects.filter(
        project_id__in=projects, object_type='KnowledgeResource',
        object_id__in=[r.pk for r in resources if r.project_id in projects],
        deleted=False,
    ).only('object_id', 'etag', 'file_id', 'base_content')} if projects else {}
    return {'project_ids': projects, 'files': files}


def _json(resource, user=None, *, canonical_cache=None):
    mirror = _mirror(resource)
    space = _space(resource)
    viewer = user or resource.owner
    is_owner = getattr(viewer, 'pk', None) == resource.owner_id
    project = resource.project
    # The owner/project-owner permission is deterministic. Recalculating it
    # through generic policy ACL queries for every list row is unnecessary.
    editable = bool(is_owner or (
        project and project.owner_id == getattr(viewer, 'pk', None)
    )) or can_edit(viewer, resource)
    canonical = _canonical_projection(resource, canonical_cache)
    return {
        'id': resource.pk,
        'storage_mode': 'canonical' if canonical else 'native_notes',
        'title': resource.title,
        'content': resource.body or '',
        'space': space,
        'category': _category(resource),
        'folder': _folder(resource),
        'kind': str((resource.metadata or {}).get('ws_kind') or 'note'),
        'journal_date': _journal_date((resource.metadata or {}).get('ws_journal_date')),
        'favorite': _favorite(resource),
        'updated': resource.updated_at.isoformat(),
        'revision': _local_fingerprint(resource),
        'project_id': resource.project_id,
        'project_title': project.title if project else None,
        'scope': 'project' if project else ('personal' if is_owner else 'shared'),
        'owner_id': resource.owner_id,
        'owner_name': (resource.owner.first_name or resource.owner.email) if resource.owner else '',
        'can_edit': editable,
        'sync_state': canonical['sync_state'] if canonical else (mirror.get('state') or ('pending' if not mirror.get('id') else 'synced')),
        'sync_error': canonical['sync_error'] if canonical else (mirror.get('error') or ''),
        'remote_id': None if canonical else mirror.get('id'),
        'remote_modified': 0 if canonical else (mirror.get('modified') or 0),
        'readonly': not editable if canonical else (bool(mirror.get('readonly')) or not editable),
        'can_resolve': bool(not canonical and editable and mirror.get('state') == 'conflict'),
        # A native Notes record belongs to the resource owner's Nextcloud
        # identity. Shared project members work on the canonical note in
        # Gravitas; do not send them to someone else's private Notes surface.
        'native_url': None if canonical else ((_remote_url(mirror.get('id')) if mirror.get('id') else _remote_url()) if is_owner else None),
    }


def _body(request):
    try:
        return json.loads(request.body or '{}')
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {}


@require_http_methods(['GET', 'POST'])
def native_notes(request):
    if not request.user.is_authenticated:
        return JsonResponse({'ok': False, 'error': 'authentication_required'}, status=401)

    if request.method == 'POST':
        data = _body(request)
        title = str(data.get('title') or '').strip()[:240] or 'Untitled'
        content = str(data.get('content') or '')
        space = str(data.get('space') or 'research').strip().lower()
        if space not in SPACE_CATEGORY or not _allowed_space(request.user, space):
            return JsonResponse({'ok': False, 'error': 'space_access_required'}, status=403)
        folder = clean_folder(data.get('folder'))
        # A day opened from the calendar is one note per day, whichever surface
        # opens it and however often. Clicking a day twice used to make a
        # second note, which Nextcloud then renamed "… (2)".
        journal_date = None
        if str(data.get('kind') or '') == 'journal':
            journal_date = _journal_date(data.get('journal_date'))
            if not journal_date:
                return JsonResponse({'ok': False, 'error': 'invalid_journal_date'}, status=400)
            existing = KnowledgeResource.objects.filter(
                owner=request.user, kind=KnowledgeResource.Kind.NOTE,
                metadata__ws_kind='journal', metadata__ws_journal_date=journal_date,
            ).order_by('pk').first()
            if existing:
                return JsonResponse({'ok': True, 'existing': True, 'item': _json(existing, request.user)})
            folder = folder or JOURNAL_FOLDER
        workspace = provision_personal_workspace(request.user)
        metadata = {
            'ws_space': space,
            'ws_kind': 'journal' if journal_date else 'note',
            'ws_parent': None,
            'ws_bookmarked': bool(data.get('favorite')),
            'ws_blocks': [{'id': 'b-native-1', 'type': 'p', 'text': content}],
        }
        if folder:
            metadata['ws_folder'] = folder
        if journal_date:
            metadata['ws_journal_date'] = journal_date
        resource = KnowledgeResource.objects.create(
            workspace=workspace,
            owner=request.user,
            kind=KnowledgeResource.Kind.NOTE,
            title=title,
            body=content,
            metadata=metadata,
        )
        KnowledgeActivity.objects.create(
            workspace=workspace, actor=request.user, resource=resource,
            action='note_created', detail={'title': title, 'surface': 'nextcloud_notes'},
        )
        try:
            sync_note_to_nextcloud(resource)
        except NotesConflict as exc:
            return JsonResponse({'ok': False, 'error': str(exc), 'item': _json(resource, request.user)}, status=409)
        except Exception as exc:
            _mark(resource, 'error', str(exc))
        return JsonResponse({'ok': True, 'item': _json(resource, request.user)}, status=201)

    sync_result = None
    available = True
    try:
        sync_result = reconcile_notes(request.user)
    except Exception as exc:
        available = False
        sync_result = {'counts': {'errors': 1}, 'error': str(exc), 'native_url': _remote_url()}
    resources = _visible_notes_for_user(request.user)
    file_cache = _canonical_file_cache(resources)
    items = [_json(resource, request.user, canonical_cache=file_cache) for resource in resources]
    return JsonResponse({
        'ok': True,
        'available': available,
        'native_url': _remote_url(),
        'sync': sync_result,
        'items': items,
    })


@require_http_methods(['GET', 'PATCH', 'DELETE'])
def native_note_detail(request, resource_id):
    if not request.user.is_authenticated:
        return JsonResponse({'ok': False, 'error': 'authentication_required'}, status=401)
    resource = _resource_for_user(request.user, resource_id)
    if not resource:
        return JsonResponse({'ok': False, 'error': 'not_found'}, status=404)
    if request.method == 'GET':
        return JsonResponse({'ok': True, 'item': _json(resource, request.user)})
    if not can_edit(request.user, resource):
        return JsonResponse({'ok': False, 'error': 'permission_denied'}, status=403)

    if request.method == 'DELETE':
        mirror = _mirror(resource)
        note_id = mirror.get('id')
        if note_id is not None:
            try:
                _delete_remote(ensure_user(resource.owner), note_id)
            except (NotesError, cloud.CloudError, ImproperlyConfigured) as exc:
                return JsonResponse({'ok': False, 'error': 'notes_delete_failed', 'detail': str(exc)}, status=503)
        workspace, project, title = resource.workspace, resource.project, resource.title
        resource.delete()
        KnowledgeActivity.objects.create(
            workspace=workspace, actor=request.user, project=project,
            action='note_deleted', detail={'title': title, 'surface': 'nextcloud_notes'},
        )
        return JsonResponse({'ok': True, 'deleted': True})

    data = _body(request)
    expected_updated = data.get('expected_updated')
    expected_revision = data.get('expected_revision')
    if expected_revision is not None and not isinstance(expected_revision, str):
        return JsonResponse({'ok': False, 'error': 'invalid_note_revision'}, status=400)
    if expected_updated is not None and not isinstance(expected_updated, str):
        return JsonResponse({'ok': False, 'error': 'invalid_note_revision'}, status=400)

    # A shared note has one identity in Core and Research. Serialise a save,
    # its native mirror attempt and the readback so that a background reconcile
    # or a second tab cannot overwrite the user's freshly saved text.
    from .canonical_projects import active
    from .canonical_journal import canonical_operation
    is_canonical = bool(resource.project_id and active(resource.project))
    context = canonical_operation(request.user) if is_canonical else transaction.atomic()
    with context:
        # PostgreSQL cannot apply FOR UPDATE to the nullable side of the
        # OUTER JOIN introduced by select_related('project'). Lock ONLY the
        # KnowledgeResource row; related data can be loaded lazily afterward.
        resource = KnowledgeResource.objects.select_for_update().get(pk=resource.pk)
        stale = (_local_fingerprint(resource) != expected_revision if expected_revision is not None
                 else expected_updated is not None and resource.updated_at.isoformat() != expected_updated)
        if stale:
            return JsonResponse({
                'ok': False,
                'error': 'note_changed_elsewhere',
                'detail': 'This note changed after you opened it. Copy your draft or combine it with the current version before saving.',
                'item': _json(resource, request.user),
            }, status=409)
        metadata = dict(resource.metadata or {})
        if 'title' in data:
            title = str(data.get('title') or '').strip()[:240]
            if not title:
                return JsonResponse({'ok': False, 'error': 'title_required'}, status=400)
            resource.title = title
        if 'content' in data:
            resource.body = str(data.get('content') or '')
            metadata['ws_blocks'] = [{'id': f'b-{resource.pk}-native', 'type': 'p', 'text': resource.body}]
        if 'favorite' in data:
            metadata['ws_bookmarked'] = bool(data.get('favorite'))
        if 'space' in data:
            space = str(data.get('space') or '').strip().lower()
            if space not in SPACE_CATEGORY or not _allowed_space(request.user, space):
                return JsonResponse({'ok': False, 'error': 'space_access_required'}, status=403)
            # Do not silently relocate an existing note just because its
            # editor was opened through the other workspace.
            if space != _space(resource):
                return JsonResponse({'ok': False, 'error': 'note_space_change_requires_explicit_move'}, status=409)
        if 'folder' in data:
            folder = clean_folder(data.get('folder'))
            if folder:
                metadata['ws_folder'] = folder
            else:
                metadata.pop('ws_folder', None)
        resource.metadata = metadata
        resource.save(update_fields=['title', 'body', 'metadata', 'updated_at'])
        KnowledgeActivity.objects.create(
            workspace=resource.workspace, actor=request.user, resource=resource,
            project=resource.project, action='note_edited',
            detail={'title': resource.title, 'surface': 'nextcloud_notes'},
        )
        sync_error = None
        if not is_canonical:
            try:
                sync_note_to_nextcloud(resource)
            except NotesConflict as exc:
                sync_error = str(exc)
            except Exception as exc:
                _mark(resource, 'error', str(exc))
                sync_error = str(exc)
        # Canonical project notes are written by canonical_operation on commit,
        # never via a second unmanaged Notes API save.
    persisted = KnowledgeResource.objects.get(pk=resource.pk)
    if ('content' in data and persisted.body != str(data['content'] or '')) or (
            'title' in data and persisted.title != str(data['title'] or '').strip()[:240]):
        return JsonResponse({'ok': False, 'error': 'note_readback_mismatch'}, status=409)
    item = _json(persisted, request.user)
    if sync_error and item['sync_state'] != 'conflict':
        item['sync_state'] = 'error'
        item['sync_error'] = sync_error[:240]
    if item['sync_state'] == 'conflict':
        return JsonResponse({'ok': False, 'error': item['sync_error'] or 'note_conflict',
                             'item': item}, status=409)
    return JsonResponse({'ok': True, 'item': item})


@require_http_methods(['POST'])
def native_note_resolve(request, resource_id):
    if not request.user.is_authenticated:
        return JsonResponse({'ok': False, 'error': 'authentication_required'}, status=401)
    resource = _resource_for_user(request.user, resource_id)
    if not resource:
        return JsonResponse({'ok': False, 'error': 'not_found'}, status=404)
    if not can_edit(request.user, resource):
        return JsonResponse({'ok': False, 'error': 'permission_denied'}, status=403)
    from .canonical_projects import active
    if resource.project_id and active(resource.project):
        return JsonResponse({'ok': False, 'error': 'canonical_note_uses_project_recovery'}, status=409)
    if _mirror(resource).get('state') != 'conflict':
        return JsonResponse({'ok': False, 'error': 'note_not_in_conflict'}, status=409)

    winner = str(_body(request).get('winner') or '').strip().lower()
    if winner not in {'gravitas', 'nextcloud'}:
        return JsonResponse({'ok': False, 'error': 'invalid_winner'}, status=400)

    try:
        identity = ensure_user(resource.owner)
        remote = _get_remote(identity, _mirror(resource).get('id')) if _mirror(resource).get('id') else None
        if winner == 'gravitas':
            _force_update_remote(identity, resource, remote)
            KnowledgeActivity.objects.create(
                workspace=resource.workspace, actor=request.user, resource=resource, project=resource.project,
                action='note_conflict_resolved', detail={'winner': 'gravitas'},
            )
            return JsonResponse({'ok': True, 'winner': winner, 'item': _json(resource, request.user)})

        if remote is None:
            workspace, project, title = resource.workspace, resource.project, resource.title
            resource.delete()
            KnowledgeActivity.objects.create(
                workspace=workspace, actor=request.user, project=project,
                action='note_conflict_resolved', detail={'winner': 'nextcloud', 'remote_deleted': True, 'title': title},
            )
            return JsonResponse({'ok': True, 'winner': winner, 'deleted': True})
        target_space = _remote_space(remote)
        if not target_space or not _allowed_space(request.user, target_space):
            return JsonResponse({'ok': False, 'error': 'space_access_required'}, status=403)
        _pull_remote(resource, remote)
        KnowledgeActivity.objects.create(
            workspace=resource.workspace, actor=request.user, resource=resource, project=resource.project,
            action='note_conflict_resolved', detail={'winner': 'nextcloud'},
        )
        return JsonResponse({'ok': True, 'winner': winner, 'item': _json(resource, request.user)})
    except NotesConflict as exc:
        return JsonResponse({'ok': False, 'error': str(exc), 'item': _json(resource, request.user)}, status=409)
    except (NotesError, cloud.CloudError, ImproperlyConfigured) as exc:
        return JsonResponse({'ok': False, 'error': 'notes_resolution_failed', 'detail': str(exc)}, status=503)


@require_http_methods(['POST'])
def native_notes_sync(request):
    if not request.user.is_authenticated:
        return JsonResponse({'ok': False, 'error': 'authentication_required'}, status=401)
    note_id = _body(request).get('note_id')
    if note_id is not None:
        # An explicit single-note action is bounded. A full-account native
        # Notes reconciliation must never modify canonical project files.
        resource = _resource_for_user(request.user, note_id)
        if not resource:
            return JsonResponse({'ok': False, 'error': 'not_found'}, status=404)
        if not can_edit(request.user, resource):
            return JsonResponse({'ok': False, 'error': 'permission_denied'}, status=403)
        from .canonical_projects import active, export_object, CanonicalConflict
        if resource.project_id and active(resource.project):
            from .canonical_journal import canonical_operation
            try:
                with canonical_operation(request.user):
                    resource = KnowledgeResource.objects.select_for_update().get(pk=resource.pk)
                    export_object(resource, actor=request.user)
            except CanonicalConflict as exc:
                return JsonResponse({'ok': False, 'error': 'canonical_file_conflict',
                                     'conflict': exc.detail}, status=409)
            except (cloud.CloudError, ImproperlyConfigured) as exc:
                logger.warning('Canonical note %s retry deferred: %s', resource.pk, exc)
                return JsonResponse({'ok': False, 'error': 'canonical_sync_unavailable'}, status=503)
            except (ValueError, ValidationError) as exc:
                logger.warning('Canonical note %s retry invalid: %s', resource.pk, exc)
                return JsonResponse({'ok': False, 'error': 'canonical_sync_invalid'}, status=409)
            resource.refresh_from_db()
            item = _json(resource, request.user)
            if item['sync_state'] != 'synced':
                return JsonResponse({'ok': False, 'error': 'canonical_readback_pending',
                                     'item': item}, status=409)
            return JsonResponse({'ok': True, 'item': item})
        try:
            sync_note_to_nextcloud(resource)
        except NotesConflict as exc:
            return JsonResponse({'ok': False, 'error': str(exc)}, status=409)
        except (NotesError, cloud.CloudError, ImproperlyConfigured):
            return JsonResponse({'ok': False, 'error': 'notes_sync_unavailable'}, status=503)
        resource.refresh_from_db()
        return JsonResponse({'ok': True, 'item': _json(resource, request.user)})
    try:
        result = reconcile_notes(request.user)
    except Exception:
        logger.exception('Native Notes reconciliation failed')
        return JsonResponse({'ok': False, 'error': 'notes_sync_failed'}, status=503)
    return JsonResponse({'ok': True, **result})
