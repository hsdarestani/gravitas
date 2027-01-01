"""Synchronize website discussions outside request and database lock lifetimes."""

import base64
import hashlib
import hmac
import logging
import re
import secrets
from datetime import timedelta
from urllib.parse import quote, urlencode, urlsplit
from uuid import uuid4

import requests
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .annotation_forum import ACTION_EVENTS, SECTIONS, VOTE_EVENTS, content_target, from_forum, public_reply_chain, schedule_post
from .annotation_forum_models import AnnotationForumCategory, AnnotationForumEvent, AnnotationForumPost, AnnotationForumVote
from .email_verification import is_email_verified
from .forum import external_id
from .forum_models import ForumDiscussion
from .models import Comment, CommentLike, ContentItem
from .topic_public_url import is_dedicated_topic, topic_public_path


logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 15
MAX_REPLY_RECOVERY = 1000


class SyncError(Exception):
    def __init__(self, code, *, delay=0, permanent=False):
        super().__init__(code)
        self.delay = delay
        self.permanent = permanent


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _positive_id(value):
    if type(value) is not int or value <= 0:
        raise SyncError('unexpected_forum_identifier')
    return value


class Forum:
    def __init__(self):
        self.base = settings.GRAVITAS_FORUM_URL
        self.http = requests.Session()
        self.anonymous = requests.Session()
        self.users = {}

    def close(self):
        self.http.close()
        self.anonymous.close()

    def request(self, method, path, *, payload=None, actor=None, public=False, missing=False, redirect=False):
        headers = {'Accept': 'application/json'}
        if not public:
            headers.update({'Api-Key': settings.GRAVITAS_ANNOTATION_FORUM_API_KEY,
                            'Api-Username': actor or settings.GRAVITAS_DISCOURSE_API_USERNAME})
        try:
            client = self.anonymous if public else self.http
            response = client.request(method, self.base + path, json=payload, headers=headers,
                                         allow_redirects=False, timeout=(1.5, 2.5))
        except requests.RequestException as exc:
            raise SyncError('forum_unreachable') from exc
        if redirect and response.status_code in (301, 302, 307, 308):
            destination = urlsplit(response.headers.get('Location', ''))
            if destination.netloc and (destination.scheme, destination.netloc) != ('https', urlsplit(self.base).netloc):
                raise SyncError('forum_redirect')
            match = re.fullmatch(r'/t/(?:(?![0-9]+/)[^/]+/)?(\d+)(?:/\d+)?(?:\.json)?', destination.path)
            if not match:
                raise SyncError('forum_redirect')
            return {'id': int(match[1])}
        if missing and (response.status_code in (404, 410) or public and response.status_code == 403):
            return None
        if response.status_code == 429:
            retry = response.headers.get('Retry-After', '')
            raise SyncError('forum_rate_limited', delay=min(int(retry), 3600) if retry.isdecimal() else 30)
        if response.status_code in (401, 403):
            raise SyncError('forum_permission_denied', delay=300)
        if not response.ok or response.is_redirect:
            raise SyncError(f'forum_http_{response.status_code}')
        if not response.content:
            return {}
        try:
            result = response.json()
        except ValueError as exc:
            raise SyncError('forum_invalid_response') from exc
        if not isinstance(result, dict):
            raise SyncError('forum_invalid_response')
        return result

    def actor(self, user_id):
        user = get_user_model().objects.filter(pk=user_id, is_active=True).first()
        if not user or not is_email_verified(user):
            raise SyncError('website_author_unavailable', delay=300)
        profile = getattr(user, 'gravitas_community_profile', None)
        if profile and profile.status != 'active':
            raise SyncError('website_author_unavailable', delay=300)
        identity = external_id(user)
        if identity not in self.users:
            path = '/u/by-external/' + quote(identity, safe='') + '.json'
            data = self.request('GET', path, missing=True)
            if not data:
                secret = settings.GRAVITAS_DISCOURSE_CONNECT_SECRET
                if len(secret) < 32 or not user.email:
                    raise SyncError('forum_author_needs_sso', delay=300)
                # Reuse the native Connect identity with a website-verified
                # email. Existing SSO continues to own group and staff roles.
                fields = {
                    'external_id': identity, 'email': user.email, 'username': f'gq_{user.pk}',
                    'name': user.get_full_name() or f'Member {user.pk}', 'require_activation': 'false',
                }
                encoded = base64.b64encode(urlencode(fields).encode()).decode()
                signature = hmac.new(secret.encode(), encoded.encode(), hashlib.sha256).hexdigest()
                self.request('POST', '/admin/users/sync_sso.json', payload={'sso': encoded, 'sig': signature})
                data = self.request('GET', path, missing=True) or {}
            record = data.get('user') or {}
            username = record.get('username')
            if not username:
                raise SyncError('forum_author_invalid')
            self.users[identity] = username
            # This cache exists within one bounded worker batch.
        return self.users[identity]

    def website_user(self, forum_id):
        record = self.request('GET', f'/admin/users/{_positive_id(forum_id)}.json', missing=True) or {}
        user = record.get('user') or record
        identity = (user.get('single_sign_on_record') or {}).get('external_id', '')
        match = re.fullmatch(r'graviquest:([1-9][0-9]{0,18})', identity)
        if not match:
            raise SyncError('forum_author_needs_sso', delay=300)
        # Discourse's native Admin serializer comes from the Connect record.
        return int(match[1])


def _category_rows(forum, *, parent=None):
    root = forum.request('GET', '/categories.json?include_subcategories=true')
    categories = root.get('category_list', {}).get('categories', [])
    if parent is None:
        return [row for row in categories if not row.get('parent_category_id')]
    row = next((row for row in categories if row.get('id') == parent), {})
    return [{**child, 'parent_category_id': child.get('parent_category_id', parent)}
            for child in row.get('subcategory_list', [])]


def _linked_public_category(topic, rows):
    # Legacy forum links are production data. An isolated staging database
    # may contain a snapshot with ids from the production forum.
    if settings.GRAVITAS_FORUM_URL != 'https://forum.graviquest.com':
        return None
    existing = ForumDiscussion.objects.filter(content=topic, content_key=topic.slug, is_public=True).first()
    if not existing:
        return None
    identity = existing.discourse_category_id
    if (ForumDiscussion.objects.filter(discourse_category_id=identity, content__isnull=False)
            .exclude(content=topic).exists()):
        return None
    if AnnotationForumCategory.objects.filter(discourse_id=identity).exclude(topic_id=topic.pk).exists():
        return None
    return next((row for row in rows if row.get('id') == identity and row.get('read_restricted') is False), None)


def _category(forum, topic, section, parent=None):
    mapped = AnnotationForumCategory.objects.filter(topic_id=topic.pk, section=section).first()
    if mapped:
        return mapped.discourse_id
    slug = f'gq-topic-{topic.pk}' + (f'-{section}' if section else '')
    label = SECTIONS[section] if section else topic.title
    rows = _category_rows(forum, parent=parent)
    record = next((row for row in rows if row.get('slug') == slug and row.get('parent_category_id') == parent), None)
    if record is None and parent is None:
        record = _linked_public_category(topic, rows)
    if record is None:
        fields = {'name': label[:80], 'slug': slug, 'color': '003049', 'text_color': 'F1EFEC'}
        if parent:
            fields['parent_category_id'] = parent
            fields['custom_fields'] = {'enable_topic_voting': True}
        record = forum.request('POST', '/categories.json', payload=fields).get('category') or {}
    identity = _positive_id(record.get('id'))
    return AnnotationForumCategory.objects.get_or_create(
        topic_id=topic.pk, section=section, defaults={'discourse_id': identity},
    )[0].discourse_id


def _sections(topic):
    keys = {'discussion'}
    for key in ('video', 'essay', 'timeline', 'viewpoints', 'lab', 'quiz', 'references', 'contributions'):
        data = topic.topic_data if isinstance(topic.topic_data, dict) else {}
        if data.get(key) or data.get(key + 's') or data.get(key + '_intro'):
            keys.add(key)
    return keys


def synchronize_topic(forum, topic_id):
    topic = ContentItem.objects.filter(pk=topic_id, status=ContentItem.Status.PUBLISHED, kind=ContentItem.Kind.TOPIC).first()
    if topic:
        parent = _category(forum, topic, '')
        for section in sorted(_sections(topic)):
            _category(forum, topic, section, parent)
        return
    root_ids = AnnotationForumPost.objects.filter(website_topic_id=topic_id, root=True, withdrawn=False).values_list('comment_id', flat=True)
    for comment_id in root_ids.iterator(chunk_size=100):
        schedule_post(comment_id)


def _source_url(topic, comment, section):
    path = topic_public_path(topic) if is_dedicated_topic(topic) else '/topic?slug=' + quote(topic.slug, safe='')
    essay = re.search(r'-essay-(\d+)', comment.content_key)
    anchor = f'essay-{essay[1]}' if essay else {'video': 'video', 'discussion': 'community'}.get(section, section)
    separator = '&' if '?' in path else '?'
    level = (comment.anchor or {}).get('level', '') if isinstance(comment.anchor, dict) else ''
    query = f'annotation={comment.pk}' + ('&level=' + quote(level, safe='') if level else '')
    return f'{settings.PUBLIC_BASE_URL}{path}{separator}{query}#{anchor}'


def _marker(comment_id):
    check = hmac.new(settings.GRAVITAS_ANNOTATION_FORUM_WEBHOOK_SECRET.encode(),
                     f'gq-annotation:{comment_id}'.encode(), hashlib.sha256).hexdigest()[:32]
    return f'\n\n<!-- gq-annotation-{comment_id}-{check} -->'


def _website_marker(raw):
    for match in re.finditer(r'<!-- gq-annotation-([1-9][0-9]{0,18})-[a-f0-9]{32} -->', raw):
        pk = int(match[1])
        if pk < 2**63 and hmac.compare_digest(_marker(pk).strip(), match[0]):
            return pk
    return None


def _raw(topic, comment, section):
    anchor = comment.anchor if isinstance(comment.anchor, dict) else {}
    lines = []
    if not comment.parent_id:
        passage = anchor.get('quote')
        if passage:
            lines.append('\n'.join('> ' + line for line in passage.splitlines()))
        if anchor.get('heading'):
            lines.append('Source section: ' + anchor['heading'])
        if type(anchor.get('t')) is int:
            lines.append(f'Video timestamp {anchor["t"] // 60}:{anchor["t"] % 60:02}')
        lines.append('[Original annotation on GraviQuest](' + _source_url(topic, comment, section) + ')')
    suffix = '\n\n'.join(lines)
    return comment.body + _marker(comment.pk) + ('\n\n' + suffix if suffix else '')


def _topic(forum, topic_id, *, public=False, actor=None):
    if topic_id == 1:
        raise SyncError('reserved_forum_topic', permanent=True)
    return forum.request('GET', f'/t/{topic_id}.json', public=public, actor=actor, missing=True)


def _post(forum, post_id, *, public=False, actor=None):
    return forum.request('GET', f'/posts/{post_id}.json', public=public, actor=actor, missing=True)


def _visible(post):
    return bool(post and not any(post.get(field) for field in ('hidden', 'deleted_at', 'user_deleted'))
                and post.get('post_type') == 1)


def _public_topic(topic):
    return bool(topic and topic.get('visible') is True and topic.get('archetype') == 'regular' and not topic.get('deleted_at'))


def _first_post(topic_data):
    return next((post for post in topic_data.get('post_stream', {}).get('posts', []) if post.get('post_number') == 1), None)


def _validate_remote_post(forum, remote, *, comment, username, category, root, native_topic=None):
    """Verify a Discourse create response before persisting its identity.

    A successful HTTP response is not enough to establish the mapping. The
    remote post must be the post we sent, in the expected topic and category,
    with the signed origin marker. This prevents an unrelated native topic
    from becoming the durable destination after an ambiguous API response.
    """
    post_id = _positive_id(remote.get('id'))
    topic_id = _positive_id(remote.get('topic_id'))
    post_number = _positive_id(remote.get('post_number'))
    if topic_id == 1 or (root and post_number != 1):
        raise SyncError('forum_creation_requires_reconciliation', delay=30)
    if not root and native_topic is not None and topic_id != native_topic:
        raise SyncError('forum_creation_requires_reconciliation', delay=30)
    verified = _post(forum, post_id)
    if not _visible(verified):
        raise SyncError('forum_creation_requires_reconciliation', delay=30)
    if (verified.get('id') != post_id or verified.get('topic_id') != topic_id
            or verified.get('post_number') != post_number
            or verified.get('username') != username
            or _marker(comment.pk).strip() not in (verified.get('raw') or '')):
        raise SyncError('forum_creation_requires_reconciliation', delay=30)
    if root:
        topic_data = _topic(forum, topic_id)
        if (not _public_topic(topic_data) or topic_data.get('category_id') != category
                or _first_post(topic_data) is None):
            raise SyncError('forum_creation_requires_reconciliation', delay=30)
    return {**remote, **verified, 'id': post_id, 'topic_id': topic_id, 'post_number': post_number}


def _withdraw(forum, mapping):
    if mapping.withdrawn:
        return
    if mapping.discourse_topic_id == 1:
        AnnotationForumPost.objects.filter(pk=mapping.pk).update(withdrawn=True)
        return
    # Keep the mapping and the remote reply history for moderation reversals.
    remote = _post(forum, mapping.discourse_post_id)
    if remote is None:
        AnnotationForumPost.objects.filter(pk=mapping.pk).update(withdrawn=True)
        return
    # Never let a malformed or stale mapping delete an unrelated native post.
    # The signed marker is the durable ownership proof that survives local
    # comment deletion. Topic 1 is a system-owned topic and has no marker.
    if (remote.get('topic_id') != mapping.discourse_topic_id
            or _marker(mapping.comment_id).strip() not in (remote.get('raw') or '')):
        AnnotationForumPost.objects.filter(pk=mapping.pk).update(withdrawn=True)
        return
    path = f'/t/{mapping.discourse_topic_id}.json' if mapping.root else f'/posts/{mapping.discourse_post_id}.json'
    forum.request('DELETE', path, missing=True)
    AnnotationForumPost.objects.filter(pk=mapping.pk).update(withdrawn=True)


def _locate_reply(forum, topic_id, comment):
    data = _topic(forum, topic_id) or {}
    stream = data.get('post_stream', {}).get('stream', [])
    if len(stream) > MAX_REPLY_RECOVERY:
        raise SyncError('reply_retry_requires_reconciliation', permanent=True)
    stream = list(reversed(stream))
    for offset in range(0, len(stream), 20):
        query = '&'.join(f'post_ids[]={_positive_id(post_id)}' for post_id in stream[offset:offset + 20])
        page = forum.request('GET', f'/t/{topic_id}/posts.json?include_raw=true&{query}')
        for post in page.get('post_stream', {}).get('posts', []):
            if _marker(comment.pk) in (post.get('raw') or ''):
                if post.get('username') == forum.actor(comment.author_id):
                    return post
                raise SyncError('reply_marker_conflict', permanent=True)
    return None


def _approve_website_review(forum, topic, section, comment, raw, username, category, native_topic):
    """Continue the one exact native review of an already website-approved post.

    Native-origin submissions remain subject to Discourse review. The bridge
    must never approve an arbitrary queued post or infer an author from text.
    """
    queue = forum.request('GET', f'/review.json?status=pending&category_id={category}')
    identities = {u['id'] for u in queue.get('users', [])
                  if u.get('username') == username and type(u.get('id')) is int}
    matches = [item for item in queue.get('reviewables', [])
               if item.get('type') == 'ReviewableQueuedPost'
               and item.get('target_created_by_id') in identities
               and item.get('topic_id') == native_topic
               and (item.get('payload') or {}).get('raw') == raw]
    if not matches:
        return False
    if len(matches) != 1:
        raise SyncError('forum_review_identity_conflict', permanent=True)
    # This is the same website publication and signed marker, not a second
    # moderator decision about an unrelated native post. Recheck the latest
    # eligible row immediately before sending the versioned native approval.
    current = Comment.objects.filter(pk=comment.pk, author_id=comment.author_id,
                                     status=Comment.Status.PUBLISHED).first()
    if not current or not public_reply_chain(current):
        raise SyncError('unpublished_website_origin', permanent=True)
    current_topic, current_section = content_target(current.content_key)
    if not current_topic or current_topic.pk != topic.pk or current_section != section or _raw(topic, current, section) != raw:
        raise SyncError('concurrent_website_edit', permanent=True)
    item = matches[0]
    version = item.get('version')
    if type(version) is not int or version < 0:
        raise SyncError('unexpected_forum_review_version', permanent=True)
    forum.request('PUT', f"/review/{_positive_id(item.get('id'))}/perform/approve_post.json",
                  payload={'version': version})
    return True


def _ensure_post(forum, topic, section, comment, raw, event):
    username = forum.actor(comment.author_id)
    body = {'raw': raw, 'created_at': comment.created_at.isoformat(), 'auto_track': False}
    if comment.parent_id:
        parent = AnnotationForumPost.objects.filter(comment_id=comment.parent_id, withdrawn=False).first()
        if not parent:
            raise SyncError('waiting_for_parent', delay=1)
        if parent.discourse_topic_id == 1:
            raise SyncError('reserved_forum_topic', permanent=True)
        if event.publication_started_at and (existing := _locate_reply(forum, parent.discourse_topic_id, comment)):
            return existing
        category = _category(forum, topic, section, _category(forum, topic, ''))
        native_topic = parent.discourse_topic_id
        body.update(topic_id=native_topic, reply_to_post_number=parent.post_number)
    else:
        identity = f'gq-annotation-{comment.pk}'
        if event.publication_started_at:
            existing = forum.request('GET', f'/t/external_id/{identity}.json', missing=True, redirect=True)
            if existing:
                parent_category = _category(forum, topic, '')
                category = _category(forum, topic, section, parent_category)
                topic_data = _topic(forum, _positive_id(existing.get('id'))) or existing
                first = _first_post(topic_data)
                if first and first.get('username') == username:
                    verified = _post(forum, _positive_id(first.get('id')))
                    if verified:
                        return _validate_remote_post(
                            forum, verified, comment=comment, username=username,
                            category=category, root=True,
                        )
                raise SyncError('topic_identity_conflict', permanent=True)
        parent_category = _category(forum, topic, '')
        category = _category(forum, topic, section, parent_category)
        native_topic = None
        body.update(title=f'{SECTIONS[section]} — GraviQuest annotation {comment.pk}',
                    category=category, external_id=identity)
    if event.publication_started_at:
        if _approve_website_review(forum, topic, section, comment, raw, username, category, native_topic):
            # The signed native webhook binds the resulting post to its
            # original comment. Retry allows recovery if delivery is delayed.
            raise SyncError('forum_approval_pending', delay=5)
        # A known queued submission must never be resubmitted. Other retries
        # retain native external-id/marker reconciliation and the existing
        # bounded retry contract for transient transport errors.
        if event.error in {'forum_creation_requires_reconciliation', 'forum_approval_pending'}:
            raise SyncError('forum_creation_requires_reconciliation', delay=30)
    # Keep this marker across lease failures, admin retries and coalesced
    # updates. Next time, reconcile any authoritative remote identity first.
    AnnotationForumEvent.objects.filter(pk=event.pk, publication_started_at__isnull=True).update(
        publication_started_at=timezone.now(),
    )
    result = forum.request('POST', '/posts.json', payload=body, actor=username)
    if not result.get('id'):
        # Discourse may accept the submission into its review queue instead of
        # publishing it. Preserve that decision and avoid submitting it twice.
        if _approve_website_review(forum, topic, section, comment, raw, username, category, native_topic):
            raise SyncError('forum_approval_pending', delay=5)
        raise SyncError('forum_creation_requires_reconciliation', delay=30)
    return _validate_remote_post(
        forum, result, comment=comment, username=username, category=category,
        root=not comment.parent_id, native_topic=native_topic,
    )


def synchronize_post(forum, event):
    comment_id = event.payload['id']
    comment = Comment.objects.filter(pk=comment_id).first()
    mapping = AnnotationForumPost.objects.filter(comment_id=comment_id).first()
    topic, section = content_target(comment.content_key) if comment else (None, None)
    if not topic or comment.status != Comment.Status.PUBLISHED or not public_reply_chain(comment):
        if mapping:
            _withdraw(forum, mapping)
        return
    raw = _raw(topic, comment, section)
    if not mapping:
        remote = _ensure_post(forum, topic, section, comment, raw, event)
        AnnotationForumPost.objects.create(
            comment_id=comment_id, website_topic_id=topic.pk, discourse_topic_id=_positive_id(remote.get('topic_id')),
            discourse_post_id=_positive_id(remote.get('id')), post_number=_positive_id(remote.get('post_number')),
            root=not comment.parent_id, votable=not comment.parent_id and remote.get('can_vote') is True,
            digest=_digest(raw), remote_revision=remote.get('version') or 0,
        )
        return
    if mapping.discourse_topic_id == 1:
        raise SyncError('reserved_forum_topic', permanent=True)
    if mapping.withdrawn:
        path = (f'/t/{mapping.discourse_topic_id}/recover.json' if mapping.root
                else f'/posts/{mapping.discourse_post_id}/recover.json')
        forum.request('PUT', path)
    if mapping.digest != _digest(raw):
        prior = _post(forum, mapping.discourse_post_id)
        if prior and mapping.digest and _digest(prior.get('raw') or '') not in (mapping.digest, _digest(raw)):
            raise SyncError('concurrent_forum_edit', permanent=True)
        forum.request('PUT', f'/posts/{mapping.discourse_post_id}.json',
                      payload={'post': {'raw': raw}, 'bypass_bump': True}, actor=forum.actor(comment.author_id))
    AnnotationForumPost.objects.filter(pk=mapping.pk).update(digest=_digest(raw), withdrawn=False)


def synchronize_reaction(forum, payload):
    mapping = AnnotationForumPost.objects.filter(comment_id=payload['id'], withdrawn=False).first()
    reaction = CommentLike.objects.filter(comment_id=payload['id'], user_id=payload['user']).values_list('value', flat=True).first()
    if not mapping:
        if reaction:
            raise SyncError('waiting_for_post', delay=1)
        return
    if mapping.discourse_topic_id == 1:
        raise SyncError('reserved_forum_topic', permanent=True)
    actor = forum.actor(payload['user'])
    post = _post(forum, mapping.discourse_post_id, actor=actor)
    if not _visible(post):
        return
    liked = any(row.get('id') == 2 and row.get('acted') for row in post.get('actions_summary', []))
    if reaction == CommentLike.Value.LIKE and not liked:
        forum.request('POST', '/post_actions.json', payload={'id': mapping.discourse_post_id, 'post_action_type_id': 2},
                      actor=actor)
    elif reaction != CommentLike.Value.LIKE and liked:
        forum.request('DELETE', f'/post_actions/{mapping.discourse_post_id}.json?post_action_type_id=2', actor=actor)


def _comment_key(topic, category):
    if category.section == 'discussion':
        return topic.slug
    return f'{topic.slug}-{category.section}'


def _comment_body(raw, mapping):
    if mapping and _marker(mapping.comment_id) in raw:
        return raw.split(_marker(mapping.comment_id), 1)[0].strip()
    return raw.strip()


def _pending_local(kind, key):
    return AnnotationForumEvent.objects.filter(kind=kind, key=key, finished_at__isnull=True).exists()


def _visibility(mapping, visible):
    if not mapping or mapping.withdrawn:
        return
    with from_forum(), transaction.atomic():
        item = Comment.objects.select_for_update().filter(pk=mapping.comment_id).first()
        if item and not visible and item.status == Comment.Status.PUBLISHED:
            item.status = Comment.Status.HIDDEN
            item.save(update_fields=['status', 'updated_at'])


def _import_post(forum, remote_topic, remote_post, category, topic, mapping):
    native_id = _positive_id(remote_post.get('id'))
    native_topic = _positive_id(remote_topic.get('id'))
    remote = _post(forum, native_id)
    if not _visible(remote):
        _visibility(mapping, False)
        return
    raw = remote.get('raw')
    if not isinstance(raw, str):
        raise SyncError('forum_body_unavailable')
    parent = None
    number = _positive_id(remote.get('post_number'))
    if number != 1 and not mapping:
        reply_to = remote.get('reply_to_post_number') or 1
        parent = AnnotationForumPost.objects.filter(discourse_topic_id=native_topic, post_number=reply_to,
                                                    withdrawn=False).first()
        if not parent:
            raise SyncError('waiting_for_parent', delay=1)
    if mapping and mapping.withdrawn:
        # A local withdrawal never becomes published in response to its own
        # stale create/recover notification.
        return
    if mapping:
        author_id = None
    else:
        author_id = forum.website_user(remote.get('user_id'))
        if not get_user_model().objects.filter(pk=author_id, is_active=True).exists():
            raise SyncError('website_author_unavailable', delay=300)
    original = _website_marker(raw) if mapping is None else None
    if original:
        item = Comment.objects.filter(pk=original, author_id=author_id).first()
        if not item or item.status != Comment.Status.PUBLISHED or not public_reply_chain(item):
            raise SyncError('unpublished_website_origin', permanent=True)
        origin_topic, section = content_target(item.content_key)
        if (not origin_topic or origin_topic.pk != topic.pk or section != category.section
                or item.parent_id != (parent.comment_id if parent else None)):
            raise SyncError('forum_origin_conflict', permanent=True)
        # Bind a post approved from Discourse's native queue back to its
        # original website comment, rather than importing a second root.
        with from_forum(), transaction.atomic():
            locked = Comment.objects.select_for_update().filter(pk=original, status=Comment.Status.PUBLISHED).first()
            if not locked:
                raise SyncError('unpublished_website_origin', permanent=True)
            record, _ = AnnotationForumPost.objects.get_or_create(
                comment_id=original, defaults={'website_topic_id': topic.pk, 'discourse_topic_id': native_topic,
                    'discourse_post_id': native_id, 'post_number': number, 'root': number == 1,
                    'votable': number == 1 and remote_topic.get('can_vote') is True,
                    'digest': _digest(raw), 'remote_revision': remote.get('version') or 0},
            )
            if record.discourse_post_id != native_id:
                raise SyncError('forum_origin_already_bound', permanent=True)
            if raw != _raw(topic, locked, section):
                schedule_post(original)
        return
    body = _comment_body(raw, mapping)
    if not body or len(body) > 5000 or '\x00' in body:
        raise SyncError('forum_body_outside_website_limits', permanent=True)
    with from_forum(), transaction.atomic():
        if mapping is None:
            if AnnotationForumPost.objects.filter(discourse_post_id=native_id).exists():
                return
            parent_item = Comment.objects.filter(pk=parent.comment_id, status=Comment.Status.PUBLISHED).first() if parent else None
            if parent and (not parent_item or not public_reply_chain(parent_item)):
                raise SyncError('waiting_for_parent', delay=1)
            item = Comment.objects.create(
                author_id=author_id, content_key=parent_item.content_key if parent_item else _comment_key(topic, category),
                parent=parent_item, body=body, status=Comment.Status.PUBLISHED,
            )
            created = parse_datetime(remote.get('created_at') or '')
            updated = parse_datetime(remote.get('updated_at') or '')
            if created and timezone.is_aware(created):
                Comment.objects.filter(pk=item.pk).update(created_at=created, updated_at=updated or created)
            AnnotationForumPost.objects.create(
                comment_id=item.pk, website_topic_id=topic.pk, discourse_topic_id=native_topic,
                discourse_post_id=native_id, post_number=number, root=number == 1, digest=_digest(raw),
                votable=number == 1 and remote_topic.get('can_vote') is True,
                remote_revision=remote.get('version') or 0,
            )
            return
        item = Comment.objects.select_for_update().filter(pk=mapping.comment_id).first()
        if not item or item.status == Comment.Status.PENDING or _pending_local('post', f'post:{mapping.comment_id}'):
            if item and mapping.digest != _digest(raw):
                raise SyncError('concurrent_website_edit', permanent=True)
            return
        if not public_reply_chain(item):
            return
        if mapping.digest != _digest(raw) or item.status != Comment.Status.PUBLISHED:
            item.body = body
            item.status = Comment.Status.PUBLISHED
            item.save(update_fields=['body', 'status', 'updated_at'])
            AnnotationForumPost.objects.filter(pk=mapping.pk).update(digest=_digest(raw), remote_revision=remote.get('version') or 0)


def _inherit_reaction(forum, mapping, forum_user):
    user_id = forum.website_user(forum_user)
    actor = forum.actor(user_id)
    remote = _post(forum, mapping.discourse_post_id, actor=actor)
    if not _visible(remote):
        return
    liked = any(row.get('id') == 2 and row.get('acted') for row in remote.get('actions_summary', []))
    with from_forum(), transaction.atomic():
        item = Comment.objects.select_for_update().filter(pk=mapping.comment_id, status=Comment.Status.PUBLISHED).first()
        if not item or not public_reply_chain(item) or _pending_local('reaction', f'reaction:{item.pk}:{user_id}'):
            return
        if liked:
            CommentLike.objects.update_or_create(comment=item, user_id=user_id, defaults={'value': CommentLike.Value.LIKE})
        else:
            CommentLike.objects.filter(comment=item, user_id=user_id, value=CommentLike.Value.LIKE).delete()


def synchronize_vote(forum, payload):
    mapping = AnnotationForumPost.objects.filter(pk=payload['post'], root=True, withdrawn=False).first()
    if not mapping or not mapping.votable:
        return
    if not Comment.objects.filter(pk=mapping.comment_id, status=Comment.Status.PUBLISHED).exists():
        return
    user_id = payload['user']
    actor = forum.actor(user_id)
    current = _topic(forum, mapping.discourse_topic_id, actor=actor)
    if not _public_topic(current) or not current.get('can_vote'):
        return
    selected = AnnotationForumVote.objects.filter(post=mapping, user_id=user_id).exists()
    if selected != bool(current.get('user_voted')):
        operation = 'vote' if selected else 'unvote'
        forum.request('POST', f'/voting/{operation}', actor=actor, payload={'topic_id': mapping.discourse_topic_id})


def _inherit_vote(forum, mapping, forum_user):
    user_id = forum.website_user(forum_user)
    current = _topic(forum, mapping.discourse_topic_id, actor=forum.actor(user_id))
    if not _public_topic(current) or not current.get('can_vote'):
        return
    with transaction.atomic():
        published = Comment.objects.select_for_update().filter(pk=mapping.comment_id, status=Comment.Status.PUBLISHED).exists()
        if not published or _pending_local('vote', f'vote:{mapping.pk}:{user_id}'):
            return
        if current.get('user_voted'):
            AnnotationForumVote.objects.get_or_create(post=mapping, user_id=user_id)
        else:
            AnnotationForumVote.objects.filter(post=mapping, user_id=user_id).delete()


def _apply_webhook(forum, payload):
    if 'category' in payload:
        topic_id = AnnotationForumCategory.objects.filter(discourse_id=payload['category']).values_list('topic_id', flat=True).first()
        if topic_id:
            for native_topic in AnnotationForumPost.objects.filter(website_topic_id=topic_id, root=True).values_list(
                'discourse_topic_id', flat=True,
            ).iterator(chunk_size=100):
                from .annotation_forum import schedule
                schedule('webhook', f'visibility:{native_topic}', {'event': 'topic_edited', 'topic': native_topic})
        return
    topic_id = payload['topic']
    if topic_id == 1:
        return
    mapped_root = AnnotationForumPost.objects.filter(discourse_topic_id=topic_id, root=True).first()
    mapping = mapped_root if 'post' not in payload else AnnotationForumPost.objects.filter(
        discourse_topic_id=topic_id, discourse_post_id=payload['post'],
    ).first()
    if not mapped_root and not AnnotationForumCategory.objects.exclude(section='').exists():
        return
    public_topic = _topic(forum, topic_id, public=True)
    if not _public_topic(public_topic):
        _visibility(mapped_root, False)
        return
    category = AnnotationForumCategory.objects.exclude(section='').filter(discourse_id=public_topic.get('category_id')).first()
    if not category or mapped_root and mapped_root.website_topic_id != category.topic_id:
        _visibility(mapped_root, False)
        return
    topic = ContentItem.objects.filter(pk=category.topic_id, status=ContentItem.Status.PUBLISHED, kind=ContentItem.Kind.TOPIC).first()
    if not topic:
        _visibility(mapped_root, False)
        return
    if mapped_root:
        supported = public_topic.get('can_vote') is True
        if mapped_root.votable != supported:
            AnnotationForumPost.objects.filter(pk=mapped_root.pk).update(votable=supported)
    if payload['event'] in ACTION_EVENTS:
        if mapping:
            _inherit_reaction(forum, mapping, payload['user'])
        return
    if payload['event'] in VOTE_EVENTS:
        if mapped_root and public_topic.get('can_vote') is True:
            _inherit_vote(forum, mapped_root, payload['user'])
        return
    if 'post' not in payload:
        remote_post = _first_post(public_topic)
    else:
        remote_post = _post(forum, payload['post'], public=True)
    if not _visible(remote_post):
        _visibility(mapping, False)
        return
    if remote_post.get('topic_id') != topic_id:
        return
    if remote_post.get('post_number') != 1 and not mapped_root:
        raise SyncError('waiting_for_topic', delay=1)
    _import_post(forum, public_topic, remote_post, category, topic, mapping)


def _claim():
    now = timezone.now()
    rows = AnnotationForumEvent.objects.filter(finished_at__isnull=True, available_at__lte=now).filter(
        Q(lease_until__isnull=True) | Q(lease_until__lt=now),
    ).order_by('available_at', 'pk')
    with transaction.atomic():
        if connection.features.has_select_for_update_skip_locked:
            rows = rows.select_for_update(skip_locked=True)
        event = rows.first()
        if event:
            event.lease = uuid4()
            event.lease_until = now + timedelta(minutes=5)
            # Count the attempt before executing remote work. If the process
            # exits after a successful POST, the next claimant reconciles it.
            AnnotationForumEvent.objects.filter(pk=event.pk).update(
                lease=event.lease, lease_until=event.lease_until, attempts=event.attempts + 1,
            )
        return event


def _finish(event, failure=None):
    rows = AnnotationForumEvent.objects.filter(pk=event.pk, lease=event.lease)
    current = rows.filter(version=event.version)
    now = timezone.now()
    if failure:
        attempts = event.attempts + 1
        retry = max(failure.delay, min(2 ** min(attempts, 11), 1800) + secrets.randbelow(4))
        finished = now if failure.permanent or attempts >= MAX_ATTEMPTS else None
        current.update(attempts=attempts, error=str(failure), finished_at=finished,
                       available_at=now + timedelta(seconds=retry))
        logger.warning('Annotation forum event %s failed: %s (%s)', event.pk, failure, attempts)
    else:
        current.update(finished_at=now, error='')
    rows.update(lease=None, lease_until=None)


def drain(limit=20):
    forum = Forum()
    processed = 0
    try:
        for _ in range(limit):
            event = _claim()
            if event is None:
                break
            failure = None
            try:
                if event.kind == 'post':
                    synchronize_post(forum, event)
                elif event.kind == 'topic':
                    synchronize_topic(forum, event.payload['id'])
                elif event.kind == 'reaction':
                    synchronize_reaction(forum, event.payload)
                elif event.kind == 'vote':
                    synchronize_vote(forum, event.payload)
                elif event.kind == 'webhook':
                    _apply_webhook(forum, event.payload)
                else:
                    raise SyncError('unknown_operation', permanent=True)
            except SyncError as error:
                failure = error
            except (TypeError, ValueError, KeyError) as error:
                # The event database has its immutable identifiers. Log no
                # native payload, HTML, author addresses or credentials.
                failure = SyncError(f'unexpected_{type(error).__name__}')
            _finish(event, failure)
            processed += 1
    finally:
        forum.close()
    return processed
