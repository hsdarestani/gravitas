"""DiscourseConnect and bounded, anonymous public reads.

The public website never forwards a visitor-supplied path, API key or username
to Discourse. Only anonymous Discourse responses can enter this feed. All
participation runs in native Discourse so its CSRF, ACL, moderation and rate
limits remain authoritative. Research summaries must not consume this feed as
an authorization substitute for private discussions.
"""
import base64
import binascii
import hashlib
import hmac
import re
from urllib.parse import parse_qs, urlencode, urlsplit

import requests
from django.conf import settings
from django.contrib.auth import get_user_model, logout
from django.contrib.auth.models import Group
from django.contrib.auth.signals import user_logged_out
from django.dispatch import receiver
from django.core import signing
from django.core.cache import cache
from django.db import transaction
from django.db.models.signals import m2m_changed, post_delete, post_save, pre_save, pre_delete
from django.http import HttpResponse, HttpResponseRedirect, JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.utils.html import strip_tags
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from .email_verification import is_email_verified
from .forum_models import ForumDiscussion, ForumLogout
from .layer_models import CommunityProfile, ModuleGrant
from .models import ContentItem, WorkspaceMembership
from .platform_models import WorkspaceProfile


class ForumUnavailable(Exception):
    pass


MANAGED_GROUPS = ('graviquest-forum-researchers', 'graviquest-forum-reviewers', 'graviquest-forum-moderators')


def _forum_admin(user):
    """Mirror effective Core Workspace admin rights, not personal/project ownership."""
    if user.is_superuser:
        return True
    # Use the same effective Core authority gate as the Workspace admin API:
    # a real Core membership plus a non-disabled Core module entitlement.
    from .platform_runtime_v3 import core_role
    return core_role(user) in {'owner', 'admin'}


def _is_core_admin_membership(membership):
    return (
        membership.role in {WorkspaceMembership.Role.OWNER, WorkspaceMembership.Role.ADMIN}
        and WorkspaceProfile.objects.filter(
            workspace_id=membership.workspace_id,
            purpose=WorkspaceProfile.Purpose.CORE,
        ).exists()
    )


def forum_url():
    value = settings.GRAVITAS_FORUM_URL
    parsed = urlsplit(value)
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.username or
            parsed.password or parsed.path not in ('', '/') or parsed.query or parsed.fragment):
        raise ForumUnavailable()
    return value.rstrip('/')


def external_id(user):
    return f'graviquest:{user.pk}'


def may_annotate(user):
    """The same account checks apply at submission and delayed delivery."""
    if not user or not user.is_authenticated or not user.is_active:
        return False
    profile = getattr(user, 'gravitas_community_profile', None)
    if profile and profile.status != 'active':
        return False
    # Preserve the login requirement for accounts that must confirm at signup.
    return not (profile and profile.email_verification_required) or is_email_verified(user)


def member_alias(user):
    # DiscourseConnect matches by email when an external ID has no binding.
    # An unconfirmed, user-editable mailbox must never select an existing user.
    from django.utils.crypto import salted_hmac
    opaque = salted_hmac('graviquest.discourse.member.v1', external_id(user), algorithm='sha256').hexdigest()
    return 'gq-' + opaque[:40] + '@members.invalid'


def _bound_member(user):
    """Resume an existing ordinary Connect identity without asserting an email."""
    from .annotation_forum import enabled
    from .annotation_forum_worker import Forum, SyncError
    from urllib.parse import quote

    if (getattr(settings, 'GRAVIQUEST_STAGING', False) or not enabled()
            or not may_annotate(user) or user.is_staff or user.is_superuser):
        return False
    forum = Forum()
    try:
        path = '/u/by-external/' + quote(external_id(user), safe='') + '.json'
        row = (forum.request('GET', path, missing=True) or {}).get('user') or {}
        return forum.confirm_member(row, user)
    except SyncError:
        return False
    finally:
        forum.close()


def _response(data, status=200):
    response = JsonResponse(data, status=status)
    response['Cache-Control'] = 'no-store'
    return response


def _unavailable():
    return _response({'ok': False, 'error': 'forum_unavailable',
                      'message': 'The Forum is temporarily unavailable. Please try again.'}, 503)


def _get(path, params=None):
    # Deliberately no admin credentials, including for authenticated visitors.
    try:
        response = requests.get(forum_url() + path, params=params, timeout=(3, 8),
                                allow_redirects=False, headers={'Accept': 'application/json'})
        if response.status_code != 200 or len(response.content) > 2_000_000:
            raise ForumUnavailable()
        data = response.json()
        if not isinstance(data, dict):
            raise ForumUnavailable()
        return data
    except (requests.RequestException, ValueError) as exc:
        raise ForumUnavailable() from exc


def _public_categories():
    # Anonymous native reads are authoritative. Do not cache permissions
    # across requests: an administrator can make a category private at any time.
    data = _get('/categories.json', {'include_subcategories': 'true'})
    categories, seen = [], set()
    pending = [(c, None) for c in reversed(data.get('category_list', {}).get('categories', []))]
    while pending:
        category, parent = pending.pop()
        if category.get('read_restricted') or category['id'] in seen:
            continue
        seen.add(category['id'])
        if len(seen) > 1000:
            raise ForumUnavailable()
        category = {**category}
        if parent is not None:
            category.setdefault('parent_category_id', parent)
        categories.append(category)
        pending.extend((c, category['id']) for c in reversed(category.get('subcategory_list', [])))
    by_id = {c['id']: c for c in categories}

    def public_ancestry(category):
        visited = set()
        while category:
            if category.get('read_restricted') or category['id'] in visited:
                return False
            visited.add(category['id'])
            parent_id = category.get('parent_category_id')
            if not parent_id:
                return True
            category = by_id.get(parent_id)
        return False

    return [c for c in categories if public_ancestry(c)]


def _listed_categories():
    """List all public rooms managed in Discourse, excluding Uncategorized."""
    return sorted(
        (c for c in _public_categories() if c.get('slug') != 'uncategorized'),
        key=lambda c: c.get('position') or 0,
    )


def _count(value, offset=0):
    return max(0, value + offset) if isinstance(value, int) and not isinstance(value, bool) else None


def _topic_summary(topic, categories, users=None):
    category = categories.get(topic.get('category_id'))
    if not category or topic.get('visible') is False:
        return None
    topic_id = int(topic['id'])
    # Numeric canonical route avoids trusting an upstream URL or HTML slug.
    return {'id': topic_id, 'title': str(topic.get('title', '')),
            'url': f'{forum_url()}/t/{topic_id}',
            'excerpt': strip_tags(str(topic.get('excerpt', '')))[:500],
            'category_id': category['id'], 'category': category['name'],
            'reply_count': _count(topic.get('posts_count'), -1),
            'like_count': _count(topic.get('like_count')),
            'view_count': _count(topic.get('views')),
            'participant_count': _count(topic.get('participant_count')),
            'participants': [{'username': str(user.get('username', '')),
                              'name': str(user.get('name') or user.get('username', '')),
                              'avatar_url': _avatar_url(user.get('avatar_template', ''))}
                             for poster in topic.get('posters', [])[:5]
                             if (user := (users or {}).get(poster.get('user_id')))],
            'last_posted_at': topic.get('last_posted_at'),
            'tags': [str(t.get('name', '') if isinstance(t, dict) else t)
                     for t in topic.get('tags', [])][:12],
            'pinned': bool(topic.get('pinned'))}


def _avatar_url(template):
    # Native local avatar routes only. External image URLs are not an open
    # tracking/redirect surface on the public GraviQuest list.
    path = str(template).replace('{size}', '48')
    parsed = urlsplit(path)
    if not path.startswith(('/user_avatar/', '/letter_avatar_proxy/', '/uploads/')) or '\\' in path or parsed.netloc or parsed.query or parsed.fragment:
        return None
    return forum_url() + path


@require_GET
@never_cache
def forum_config(request):
    try:
        base = forum_url()
    except ForumUnavailable:
        return _unavailable()
    return _response({'ok': True, 'url': base, 'login_url': base + '/session/sso',
                      'search_url': base + '/search', 'new_topic_url': base + '/new-topic'})


@require_GET
@never_cache
def forum_start(request):
    try:
        return HttpResponseRedirect(forum_url() + '/new-topic')
    except ForumUnavailable:
        return _unavailable()


@require_GET
@never_cache
def forum_open(request, content_key):
    link = _public_link(content_key)
    if not link:
        return _response({'ok': False, 'error': 'discussion_not_found'}, 404)
    try:
        return HttpResponseRedirect(forum_url() + f'/t/{link.discourse_topic_id}')
    except ForumUnavailable:
        return _unavailable()


@require_GET
@never_cache
def forum_feed(request):
    sort = request.GET.get('sort', 'latest')
    if sort not in ('latest', 'top', 'unanswered'):
        return _response({'ok': False, 'error': 'invalid_sort'}, 400)
    try:
        page = int(request.GET.get('page', '0'))
        category_id = int(request.GET.get('category', '0'))
        if not 0 <= page <= 100 or category_id < 0:
            raise ValueError()
    except (ValueError, TypeError):
        return _response({'ok': False, 'error': 'invalid_filter'}, 400)
    try:
        categories = {c['id']: c for c in _listed_categories()}
        if category_id and category_id not in categories:
            return _response({'ok': False, 'error': 'category_not_found'}, 404)
        # Search belongs to the native forum. Its permissions and relevance
        # are the same on the public landing and inside a signed-in forum.
        params = {'page': page, 'include_subcategories': 'true'}
        if category_id:
            params['category'] = category_id
        if sort == 'unanswered':
            params['max_posts'] = 1
        data = _get('/top.json' if sort == 'top' else '/latest.json', params)
        topics = data.get('topic_list', {}).get('topics', [])
        users = {u['id']: u for u in data.get('users', [])}
        summaries = [s for t in topics if (s := _topic_summary(t, categories, users))]
        return _response({'ok': True, 'url': forum_url(), 'topics': summaries,
            'categories': [{'id': c['id'], 'name': c['name'], 'slug': c['slug'],
                            'parent_category_id': c.get('parent_category_id'),
                            'topic_count': c.get('topic_count', 0)} for c in categories.values()],
            'page': page, 'has_more': bool(data.get('topic_list', {}).get('more_topics_url'))})
    except (ForumUnavailable, KeyError, TypeError, ValueError):
        return _unavailable()


def _public_link(key):
    link = ForumDiscussion.objects.filter(content_key=key, is_public=True).select_related('content').first()
    if not link:
        return None
    if link.content_id and link.content.status != ContentItem.Status.PUBLISHED:
        return None
    return link


@require_GET
@never_cache
def forum_discussion(request, content_key):
    link = _public_link(content_key)
    if not link:
        return _response({'ok': False, 'error': 'discussion_not_found'}, 404)
    try:
        # Anonymous GET is an additional live ACL check. A mapping cannot
        # publish a topic moved into a private category after it was linked.
        data = _get(f'/t/{link.discourse_topic_id}.json')
        categories = {c['id']: c for c in _public_categories()}
        summary = _topic_summary(data, categories)
        if not summary:
            return _response({'ok': False, 'error': 'discussion_not_found'}, 404)
        posts = data.get('post_stream', {}).get('posts', [])
        visible_posts = [p for p in posts if not p.get('hidden') and not p.get('deleted_at')]
        public_posts = [{'id': p['id'], 'number': p['post_number'],
                        'username': p.get('username', ''),
                        'text': strip_tags(str(p.get('cooked', '')))[:2000],
                        'created_at': p.get('created_at'),
                        'reply_to_post_number': p.get('reply_to_post_number')}
                       for p in visible_posts[:10]]
        opening_post = next((p for p in visible_posts if p['post_number'] == 1), {})
        polls = [
            {**poll, 'voters': _count(poll.get('voters')),
             'options': [{**option, 'votes': _count(option.get('votes'))}
                         for option in poll.get('options', [])]}
            for poll in opening_post.get('polls', [])
        ]
        return _response({'ok': True, 'discussion': summary, 'posts': public_posts,
                          'content_version': link.content_version, 'polls': polls})
    except (ForumUnavailable, KeyError, TypeError, ValueError):
        return _unavailable()


@require_GET
@never_cache
def forum_sso(request):
    try:
        base = forum_url()
    except ForumUnavailable:
        return _unavailable()
    secret = settings.GRAVITAS_DISCOURSE_CONNECT_SECRET
    if len(secret) < 32:
        return _unavailable()
    encoded, signature = request.GET.get('sso', ''), request.GET.get('sig', '')
    if len(encoded) > 8192 or not re.fullmatch(r'[a-fA-F0-9]{64}', signature):
        return _response({'ok': False, 'error': 'invalid_sso'}, 400)
    expected = hmac.new(secret.encode(), encoded.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature.lower()):
        return _response({'ok': False, 'error': 'invalid_sso'}, 400)
    try:
        payload = parse_qs(base64.b64decode(encoded, validate=True).decode('utf-8'),
                           strict_parsing=True, max_num_fields=12)
        nonce, return_url = payload['nonce'], payload['return_sso_url']
        if len(nonce) != 1 or len(return_url) != 1 or not 1 <= len(nonce[0]) <= 200:
            raise ValueError()
        if return_url[0] != base + '/session/sso_login':
            raise ValueError()
    except (KeyError, ValueError, UnicodeDecodeError, binascii.Error):
        return _response({'ok': False, 'error': 'invalid_sso'}, 400)
    if not request.user.is_authenticated:
        # No SSO payload or user data in the login URL. The account frontend
        # resumes this same-origin endpoint only after Django confirms login.
        request.session.pop('pending_oidc', None)
        request.session['forum_pending_sso'] = {'sso': encoded, 'sig': signature}
        response = HttpResponseRedirect('/login?continue=forum')
        response.set_cookie('gq_forum_continue', '1', max_age=1800, secure=True, samesite='Lax')
        return response
    profile = getattr(request.user, 'gravitas_community_profile', None)
    if (not request.user.is_active or
            (profile and getattr(profile, 'status', 'active') != 'active')):
        return _response({'ok': False, 'error': 'account_unavailable'}, 403)
    verified = is_email_verified(request.user)
    if not verified and not _bound_member(request.user):
        # Browsers need a safe route to confirm an existing legacy account.
        # Drop the signed challenge: the user may confirm hours later, when
        # Discourse's original nonce has expired. Resume starts a fresh SSO.
        # Never leak the challenge or weaken the email-ownership check.
        if 'text/html' in request.headers.get('Accept', '').lower():
            request.session.pop('forum_pending_sso', None)
            response = HttpResponseRedirect('/login?forum_email_verification=required#in')
            response['Cache-Control'] = 'no-store'
            response['Referrer-Policy'] = 'no-referrer'
            return response
        return _response({'ok': False, 'error': 'email_not_verified',
                          'message': 'Confirm your GraviQuest email before opening the Forum.'}, 403)
    if not verified:
        # The signed subject can resume only a previously linked account.
        # Omit mailbox, roles and groups to prevent matching or overwriting them.
        return _connect_response(request, base, secret, {
            'nonce': nonce[0], 'external_id': external_id(request.user),
        })
    groups = set(request.user.groups.values_list('name', flat=True))
    roles = {'researchers': 'graviquest-forum-researchers',
             'reviewers': 'graviquest-forum-reviewers'}
    fields = {'nonce': nonce[0], 'external_id': external_id(request.user),
              'email': request.user.email, 'username': f'gq_{request.user.pk}',
              'name': request.user.get_full_name() or f'Member {request.user.pk}',
              'require_activation': 'false',
              'admin': str(_forum_admin(request.user)).lower(),
              'moderator': str('graviquest-forum-moderators' in groups).lower(),
              'add_groups': ','.join(k for k, v in roles.items() if v in groups),
              'remove_groups': ','.join(k for k, v in roles.items() if v not in groups)}
    researcher = getattr(request.user, 'gravitas_researcher_profile', None)
    if researcher and researcher.avatar:
        fields['avatar_url'] = (settings.PUBLIC_BASE_URL.rstrip('/') +
                               '/api/forum/avatar/' + signing.dumps({'uid': request.user.pk}, salt='forum-avatar') + '/')
        fields['avatar_force_update'] = 'true'
    return _connect_response(request, base, secret, fields)


def _connect_response(request, base, secret, fields):
    outbound = base64.b64encode(urlencode(fields).encode()).decode()
    sig = hmac.new(secret.encode(), outbound.encode(), hashlib.sha256).hexdigest()
    request.session.pop('forum_pending_sso', None)
    response = HttpResponseRedirect(base + '/session/sso_login?' + urlencode({'sso': outbound, 'sig': sig}))
    response.delete_cookie('gq_forum_continue')
    response['Referrer-Policy'] = 'no-referrer'
    return response


@require_GET
@never_cache
def forum_resume(request):
    if request.user.is_authenticated:
        pending_oidc = request.session.pop('pending_oidc', None)
        if pending_oidc:
            target, started = pending_oidc
            route = target.split('?', 1)[0]
            if (route in {'/api/oidc/authorize/', '/api/platform/nextcloud/sso/'}
                    and 0 <= timezone.now().timestamp() - started < 300):
                return HttpResponseRedirect(target)
    pending = request.session.get('forum_pending_sso')
    if not pending:
        try:
            return HttpResponseRedirect(forum_url() + '/session/sso')
        except ForumUnavailable:
            return _unavailable()
    return HttpResponseRedirect('/api/forum/sso/?' + urlencode(pending))


@require_GET
@never_cache
def forum_avatar(request, token):
    from .platform_models import ResearcherProfile
    try:
        data = signing.loads(token, salt='forum-avatar', max_age=3600)
        profile = ResearcherProfile.objects.get(user_id=data['uid'], user__is_active=True)
        match = re.fullmatch(r'data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/=]+)', profile.avatar)
        if not match:
            raise ValueError()
        body = base64.b64decode(match[2], validate=True)
        if len(body) > 256_000:
            raise ValueError()
    except (signing.BadSignature, ResearcherProfile.DoesNotExist, KeyError, ValueError):
        return HttpResponse(status=404)
    response = HttpResponse(body, content_type='image/' + match[1])
    response['X-Content-Type-Options'] = 'nosniff'
    response['Cache-Control'] = 'private, no-store'
    return response


def queue_logout(user):
    if getattr(settings, "GRAVIQUEST_STAGING", False):
        return
    if user and user.pk and user.is_authenticated and settings.GRAVITAS_FORUM_URL:
        pending, _ = ForumLogout.objects.update_or_create(external_id=external_id(user), defaults={'user': user, 'attempts': 0})
        return pending


def revoke_forum_sessions(user):
    """Revoke by stable external ID, never by a supplied email or username."""
    from urllib.parse import quote
    key = settings.GRAVITAS_DISCOURSE_API_KEY
    if not key:
        raise ForumUnavailable()
    headers = {'Api-Key': key, 'Api-Username': settings.GRAVITAS_DISCOURSE_API_USERNAME,
               'Accept': 'application/json'}
    identity = user if isinstance(user, str) else external_id(user)
    if not re.fullmatch(r'graviquest:[0-9]{1,20}', identity):
        raise ForumUnavailable()
    try:
        response = requests.get(forum_url() + '/u/by-external/' + quote(identity, safe='') + '.json',
                                headers=headers, timeout=(2, 3), allow_redirects=False)
        if response.status_code == 404:
            return
        response.raise_for_status()
        uid = int(response.json()['user']['id'])
        response = requests.post(forum_url() + f'/admin/users/{uid}/log_out',
                                 headers=headers, timeout=(2, 3), allow_redirects=False)
        if response.status_code not in (200, 204):
            raise ForumUnavailable()
    except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
        raise ForumUnavailable() from exc


@receiver(user_logged_out, dispatch_uid='graviquest_forum_logout')
def _on_logout(sender, request, user, **kwargs):
    if not user or not user.pk or not settings.GRAVITAS_FORUM_URL:
        return
    pending = queue_logout(user)
    if pending is None:
        return
    try:
        revoke_forum_sessions(user)
    except ForumUnavailable:
        return  # The outbox worker retries without blocking the workspace.
    ForumLogout.objects.filter(pk=pending.pk, requested_at=pending.requested_at).delete()


@receiver(pre_delete, sender=get_user_model(), dispatch_uid='graviquest_forum_deleted_identity')
def _deleted_identity(sender, instance, **kwargs):
    if getattr(settings, 'GRAVIQUEST_STAGING', False) or not settings.GRAVITAS_FORUM_URL:
        return
    identity = external_id(instance)
    # Keep the external ID after the Django account disappears, including when
    # Discourse is offline during an already authorized account deletion.
    pending, _ = ForumLogout.objects.update_or_create(external_id=identity,
                                                     defaults={'user': None, 'attempts': 0})
    def revoke_after_commit():
        try:
            revoke_forum_sessions(identity)
        except ForumUnavailable:
            return
        ForumLogout.objects.filter(pk=pending.pk, requested_at=pending.requested_at).delete()
    transaction.on_commit(revoke_after_commit)


def _schedule_revocation(user):
    # Resolve the user again *after* the access change commits. A queued
    # callback may run after the same transaction deleted this account (e.g.
    # production acceptance cleanup). Reusing its stale User instance would
    # recreate ForumLogout.user_id with a foreign key to a deleted account.
    # Account deletion has its own durable external-ID outbox in _deleted_identity.
    if settings.GRAVITAS_FORUM_URL and user and user.pk:
        user_id = user.pk

        def revoke_after_commit():
            current_user = get_user_model().objects.filter(pk=user_id).first()
            if current_user is not None:
                _on_logout(None, None, current_user)

        transaction.on_commit(revoke_after_commit)


@receiver(pre_save, sender=get_user_model(), dispatch_uid='graviquest_forum_previous_admin')
def _previous_admin(sender, instance, update_fields=None, **kwargs):
    if settings.GRAVITAS_FORUM_URL and instance.pk and (update_fields is None or 'is_superuser' in update_fields):
        instance._forum_was_admin = sender.objects.filter(pk=instance.pk).values_list('is_superuser', flat=True).first()


@receiver(post_save, sender=get_user_model(), dispatch_uid='graviquest_forum_inactive_user')
def _inactive_user(sender, instance, **kwargs):
    was_admin = getattr(instance, '_forum_was_admin', False)
    if hasattr(instance, '_forum_was_admin'):
        del instance._forum_was_admin
    if not instance.is_active or (was_admin and not instance.is_superuser):
        _schedule_revocation(instance)


@receiver(pre_save, sender=WorkspaceMembership, dispatch_uid='graviquest_forum_previous_core_admin_membership')
def _previous_core_admin_membership(sender, instance, **kwargs):
    if settings.GRAVITAS_FORUM_URL and instance.pk:
        instance._forum_previous_core_admin_uid = sender.objects.filter(
            pk=instance.pk,
            role__in=(WorkspaceMembership.Role.OWNER, WorkspaceMembership.Role.ADMIN),
            workspace__platform_profile__purpose=WorkspaceProfile.Purpose.CORE,
        ).values_list('user_id', flat=True).first()


@receiver(post_save, sender=WorkspaceMembership, dispatch_uid='graviquest_forum_core_admin_membership_changed')
def _core_admin_membership_changed(sender, instance, **kwargs):
    previous_uid = getattr(instance, '_forum_previous_core_admin_uid', None)
    if hasattr(instance, '_forum_previous_core_admin_uid'):
        del instance._forum_previous_core_admin_uid
    if previous_uid and not (instance.user_id == previous_uid and _is_core_admin_membership(instance)):
        previous_user = get_user_model().objects.filter(pk=previous_uid).first()
        if previous_user and not previous_user.is_superuser:
            _schedule_revocation(previous_user)


@receiver(post_delete, sender=WorkspaceMembership, dispatch_uid='graviquest_forum_core_admin_membership_deleted')
def _core_admin_membership_deleted(sender, instance, **kwargs):
    if settings.GRAVITAS_FORUM_URL and _is_core_admin_membership(instance):
        user = get_user_model().objects.filter(pk=instance.user_id).first()
        if user and not user.is_superuser:
            _schedule_revocation(user)


@receiver(post_save, sender=ModuleGrant, dispatch_uid='graviquest_forum_core_grant_disabled')
def _core_grant_disabled(sender, instance, **kwargs):
    if (settings.GRAVITAS_FORUM_URL and instance.module == ModuleGrant.Module.CORE
            and not instance.is_effective() and not instance.user.is_superuser):
        _schedule_revocation(instance.user)


@receiver(post_save, sender=CommunityProfile, dispatch_uid='graviquest_forum_suspended_profile')
def _suspended_profile(sender, instance, **kwargs):
    if instance.status != CommunityProfile.Status.ACTIVE:
        _schedule_revocation(instance.user)


@receiver(m2m_changed, sender=get_user_model().groups.through, dispatch_uid='graviquest_forum_group_revocation')
def _forum_group_change(sender, instance, action, reverse, pk_set, **kwargs):
    names = MANAGED_GROUPS
    if reverse:
        if instance.name in names and action in ('pre_clear', 'post_remove'):
            users = instance.user_set.all() if action == 'pre_clear' else get_user_model().objects.filter(pk__in=pk_set or [])
            for user in users:
                _schedule_revocation(user)
        return
    if action == 'pre_clear' or action == 'post_remove':
        if action == 'pre_clear' or Group.objects.filter(pk__in=pk_set or [], name__in=names).exists():
            _schedule_revocation(instance)


@receiver(pre_delete, sender=Group, dispatch_uid='graviquest_forum_deleted_group')
def _deleted_managed_group(sender, instance, **kwargs):
    # Django's group cascade does not emit m2m_changed for removed memberships.
    if settings.GRAVITAS_FORUM_URL and instance.name in MANAGED_GROUPS:
        for user in instance.user_set.iterator():
            _schedule_revocation(user)


@receiver(pre_save, sender=Group, dispatch_uid='graviquest_forum_previous_group_name')
def _previous_group_name(sender, instance, update_fields=None, **kwargs):
    if settings.GRAVITAS_FORUM_URL and instance.pk and (update_fields is None or 'name' in update_fields):
        instance._forum_previous_name = sender.objects.filter(pk=instance.pk).values_list('name', flat=True).first()


@receiver(post_save, sender=Group, dispatch_uid='graviquest_forum_renamed_group')
def _renamed_managed_group(sender, instance, **kwargs):
    previous = getattr(instance, '_forum_previous_name', None)
    if hasattr(instance, '_forum_previous_name'):
        del instance._forum_previous_name
    if previous in MANAGED_GROUPS and previous != instance.name:
        for user in instance.user_set.iterator():
            _schedule_revocation(user)


def _from_forum(request):
    """True when the browser arrived here from a page on the Forum.

    Discourse's logout navigates to logout_redirect from a Forum page, so the
    Referer carries the Forum's origin (its policy is strict-origin-when-
    cross-origin). A browser does not let any other site send that Referer, so
    a third-party link or redirect to this page cannot match it.
    """
    try:
        forum = forum_url()
    except ForumUnavailable:
        return False
    referer = request.META.get('HTTP_REFERER', '')
    return referer == forum or referer.startswith(forum + '/')


@require_GET
@never_cache
def forum_logout_landing(request):
    # Native Discourse already revoked its own session before sending the
    # browser here. Coming from the Forum's own Log Out, the GraviQuest session
    # ends too and the member lands back on the Forum, signed out of both in
    # one click (owner, 2026-11-28: sign-out is one system). From anywhere
    # else this stays a page with a CSRF-protected POST: a third-party GET
    # never signs a member out.
    if request.user.is_authenticated and _from_forum(request):
        logout(request)
        return HttpResponseRedirect(forum_url() + '/')
    return render(request, 'core/forum_signed_out.html')

@require_POST
@never_cache
def forum_logout(request):
    logout(request)
    return HttpResponseRedirect('/community')
