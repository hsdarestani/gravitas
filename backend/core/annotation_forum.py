"""Record site changes and native Discourse webhook deliveries in PostgreSQL."""

import hashlib
import hmac
import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from urllib.parse import urlsplit

from django.conf import settings
from django.db import connection, transaction
from django.db.models import F
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .annotation_forum_models import AnnotationForumEvent, AnnotationForumPost, AnnotationForumVote
from .models import Comment, CommentLike, ContentItem


inbound = ContextVar('annotation_forum_inbound', default=False)
SECTIONS = {
    'discussion': 'Discussion', 'video': 'Videos', 'essay': 'Essays', 'timeline': 'Timeline',
    'poll': 'Viewpoints', 'viewpoints': 'Viewpoints', 'lab': 'Lab', 'quiz': 'Quizzes',
    'references': 'References', 'contributions': 'Contributions',
}
SECTION_KEYS = '|'.join(SECTIONS)
POST_EVENTS = {'post_created', 'post_edited', 'post_destroyed', 'post_recovered',
               'post_approved', 'post_hidden', 'post_unhidden'}
TOPIC_EVENTS = {'topic_created', 'topic_edited', 'topic_destroyed', 'topic_recovered',
                'topic_revised', 'topic_status_updated', 'topic_visible_status_updated'}
ACTION_EVENTS = {'post_liked', 'like_created', 'like_destroyed'}
VOTE_EVENTS = {'topic_upvote', 'topic_unvote'}



def enabled():
    website = urlsplit(settings.PUBLIC_BASE_URL)
    forum = urlsplit(settings.GRAVITAS_FORUM_URL)
    stage = getattr(settings, 'GRAVIQUEST_STAGING', False)
    expected = 'https://staging.graviquest.com' if stage else 'https://graviquest.com'
    return (
        settings.GRAVITAS_ANNOTATION_FORUM_ENABLED and website.scheme == forum.scheme == 'https'
        and settings.PUBLIC_BASE_URL.rstrip('/') == expected and forum.netloc == 'forum.graviquest.com'
        and (not stage or (settings.GRAVITAS_DISCOURSE_API_USERNAME == 'gq_staging_bridge'
                           and not settings.GRAVITAS_DISCOURSE_CONNECT_SECRET
                           and not settings.GRAVITAS_DISCOURSE_API_KEY
                           and bool(getattr(settings, 'GRAVITAS_TEST_CATEGORIES', {}))))
        and forum.path in ('', '/') and not (forum.query or forum.fragment)
        and bool(settings.GRAVITAS_ANNOTATION_FORUM_API_KEY)
        and len(settings.GRAVITAS_ANNOTATION_FORUM_WEBHOOK_SECRET) >= 32
    )


@contextmanager
def from_forum():
    guard = inbound.set(True)
    try:
        yield
    finally:
        inbound.reset(guard)


def content_target(key, *, published=True):
    candidates = ContentItem.objects.filter(kind=ContentItem.Kind.TOPIC)
    if published:
        candidates = candidates.filter(status=ContentItem.Status.PUBLISHED)
    source_sections = {key: 'discussion'}
    for suffix in re.finditer(rf'-({SECTION_KEYS})(?=-|$)', key):
        source_sections[key[:suffix.start()]] = 'viewpoints' if suffix[1] == 'poll' else suffix[1]
    matches = list(candidates.filter(slug__in=source_sections).order_by())
    if not matches:
        return None, None
    topic = max(matches, key=lambda match: len(match.slug))
    return topic, source_sections[topic.slug]


def public_reply_chain(comment):
    """A reply cannot outlive the visibility of one of its parent comments."""
    visited = {comment.pk}
    key = comment.content_key
    while comment.parent_id:
        if comment.parent_id in visited:
            return False
        visited.add(comment.parent_id)
        comment = Comment.objects.filter(
            pk=comment.parent_id, content_key=key, status=Comment.Status.PUBLISHED,
        ).only('parent_id').first()
        if comment is None:
            return False
    return True


def visible_thread_rows(comments, content_key):
    """Resolve missing parents in batches, including rows outside this page."""
    by_id = {comment.pk: (comment.parent_id, comment.status) for comment in comments}
    missing = {parent for parent, _ in by_id.values() if parent and parent not in by_id}
    sought = set()
    while missing:
        sought.update(missing)
        rows = list(Comment.objects.filter(pk__in=missing, content_key=content_key)
                    .values_list('pk', 'parent_id', 'status'))
        by_id.update({pk: (parent, status) for pk, parent, status in rows})
        missing = {parent for _, parent, _ in rows if parent and parent not in by_id and parent not in sought}

    allowed = {}
    for comment in comments:
        trail, seen = [], set()
        parent = comment.parent_id
        valid = True
        while parent:
            if parent in allowed:
                valid = allowed[parent]
                break
            if parent in seen:
                valid = False
                break
            upstream = by_id.get(parent)
            if not upstream or upstream[1] != Comment.Status.PUBLISHED:
                valid = False
                break
            seen.add(parent)
            trail.append(parent)
            parent = upstream[0]
        for pk in trail:
            allowed[pk] = valid
        if valid:
            yield comment


def wake_worker():
    if connection.vendor == 'postgresql':
        with connection.cursor() as cursor:
            cursor.execute('NOTIFY graviquest_annotation_forum')


def schedule(kind, key, payload):
    now = timezone.now()
    # Coalesce repeated local mutations. An in-flight worker keeps its lease
    # until it finishes. Its version check guarantees a follow-up for new work.
    with transaction.atomic():
        event, created = AnnotationForumEvent.objects.get_or_create(
            key=key, defaults={'kind': kind, 'payload': payload},
        )
        if not created:
            AnnotationForumEvent.objects.filter(pk=event.pk).update(
                version=F('version') + 1, payload=payload, available_at=now,
                updated_at=now, finished_at=None, attempts=0, error='',
            )
        wake_worker()


def schedule_topic(topic_id):
    schedule('topic', f'topic:{topic_id}', {'id': topic_id})


def schedule_post(comment_id):
    schedule('post', f'post:{comment_id}', {'id': comment_id})


def schedule_reaction(comment_id, user_id):
    schedule('reaction', f'reaction:{comment_id}:{user_id}', {'id': comment_id, 'user': user_id})


@require_POST
@transaction.atomic
def vote(request, comment_id):
    if not enabled():
        return JsonResponse({'ok': False}, status=404)
    if not request.user.is_authenticated:
        return JsonResponse({'ok': False, 'error': 'authentication_required'}, status=401)
    try:
        selected = json.loads(request.body)['selected']
        if type(selected) is not bool:
            raise ValueError()
    except (ValueError, KeyError, TypeError):
        return JsonResponse({'ok': False, 'error': 'invalid_vote'}, status=400)
    if getattr(settings, 'GRAVIQUEST_STAGING', False):
        return JsonResponse({'ok': False, 'error': 'native_identity_required'}, status=409)
    post = AnnotationForumPost.objects.filter(comment_id=comment_id, root=True, votable=True, withdrawn=False).first()
    comment = Comment.objects.select_for_update().filter(pk=comment_id, status=Comment.Status.PUBLISHED).first()
    if not post or not comment or not content_target(comment.content_key)[0]:
        return JsonResponse({'ok': False, 'error': 'discussion_unavailable'}, status=404)
    if selected:
        _, changed = AnnotationForumVote.objects.get_or_create(post=post, user=request.user)
    else:
        changed, _ = AnnotationForumVote.objects.filter(post=post, user=request.user).delete()
    if changed:
        schedule('vote', f'vote:{post.pk}:{request.user.pk}', {'post': post.pk, 'user': request.user.pk})
    return JsonResponse({'ok': True, 'selected': selected, 'vote_count': post.votes.count()})


def queue_comment(comment, deleted=False):
    if not enabled() or inbound.get():
        return
    if deleted or comment.status != Comment.Status.PUBLISHED:
        if not AnnotationForumPost.objects.filter(comment_id=comment.pk).exists() and not (
            AnnotationForumEvent.objects.filter(key=f'post:{comment.pk}', finished_at__isnull=True).exists()
        ):
            return
    if content_target(comment.content_key, published=False)[0] or AnnotationForumPost.objects.filter(comment_id=comment.pk).exists():
        schedule_post(comment.pk)


@receiver(post_save, sender=ContentItem, dispatch_uid='annotation-forum-topic-save')
def topic_saved(sender, instance, raw=False, **kwargs):
    if not raw and enabled() and instance.kind == ContentItem.Kind.TOPIC:
        schedule_topic(instance.pk)


@receiver(post_delete, sender=ContentItem, dispatch_uid='annotation-forum-topic-delete')
def topic_deleted(sender, instance, **kwargs):
    if enabled() and instance.kind == ContentItem.Kind.TOPIC:
        schedule_topic(instance.pk)


@receiver(post_save, sender=Comment, dispatch_uid='annotation-forum-comment-save')
def comment_saved(sender, instance, raw=False, **kwargs):
    if not raw:
        queue_comment(instance)


@receiver(post_delete, sender=Comment, dispatch_uid='annotation-forum-comment-delete')
def comment_deleted(sender, instance, **kwargs):
    queue_comment(instance, deleted=True)


@receiver(post_save, sender=CommentLike, dispatch_uid='annotation-forum-like-save')
@receiver(post_delete, sender=CommentLike, dispatch_uid='annotation-forum-like-delete')
def reaction_changed(sender, instance, raw=False, **kwargs):
    if raw or not enabled() or inbound.get():
        return
    key = Comment.objects.filter(pk=instance.comment_id).values_list('content_key', flat=True).first()
    if key and content_target(key)[0]:
        schedule_reaction(instance.comment_id, instance.user_id)


def _positive(value):
    return value if type(value) is int and 0 < value < 2**63 else None


@csrf_exempt
@never_cache
@require_POST
def webhook(request):
    if not enabled():
        return JsonResponse({'ok': False}, status=404)
    if len(request.body) > 1024 * 1024:
        return JsonResponse({'ok': False}, status=413)
    signature = hmac.new(settings.GRAVITAS_ANNOTATION_FORUM_WEBHOOK_SECRET.encode(), request.body, hashlib.sha256)
    if not hmac.compare_digest('sha256=' + signature.hexdigest(), request.headers.get('X-Discourse-Event-Signature', '')):
        return JsonResponse({'ok': False}, status=403)
    event = request.headers.get('X-Discourse-Event', '')
    identifier = request.headers.get('X-Discourse-Event-Id', '')
    if not re.fullmatch(r'[0-9]{1,20}', identifier):
        return JsonResponse({'ok': False}, status=400)
    host = request.headers.get('X-Discourse-Instance')
    if not host or host.rstrip('/') != settings.GRAVITAS_FORUM_URL:
        return JsonResponse({'ok': False}, status=403)
    try:
        data = json.loads(request.body)
        if event in POST_EVENTS:
            post = data['post']
            payload = {'event': event, 'topic': _positive(post.get('topic_id')), 'post': _positive(post.get('id'))}
        elif event in TOPIC_EVENTS:
            payload = {'event': event, 'topic': _positive(data['topic'].get('id'))}
        elif event in ACTION_EVENTS:
            action = data['like']
            post, user = action['post'], action['user']
            payload = {'event': event, 'topic': _positive(post.get('topic_id')),
                       'post': _positive(post.get('id')), 'user': _positive(user.get('id'))}
        elif event in VOTE_EVENTS:
            native_vote = data['topic_voting']
            payload = {'event': event, 'topic': _positive(native_vote.get('topic_id')),
                       'user': _positive(native_vote.get('voter_id'))}
        elif event in {'reviewable_transitioned_to', 'reviewable_updated'}:
            reviewable = data['reviewable']
            payload = {'event': event, 'topic': _positive(reviewable.get('topic_id'))}
        elif event in {'category_updated', 'category_destroyed'}:
            payload = {'event': event, 'category': _positive(data['category'].get('id'))}
        else:
            return JsonResponse({'ok': True}, status=202)
        if not all(payload.values()):
            raise ValueError()
    except (AttributeError, KeyError, TypeError, ValueError):
        return JsonResponse({'ok': False}, status=400)
    with transaction.atomic():
        _, created = AnnotationForumEvent.objects.get_or_create(
            key=f'webhook:{identifier}', defaults={'kind': 'webhook', 'payload': payload},
        )
        if created:
            wake_worker()
    return JsonResponse({'ok': True}, status=202)
