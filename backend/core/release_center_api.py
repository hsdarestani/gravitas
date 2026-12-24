"""Revisioned proposals, isolated rehearsal and independently approved site copy."""
import json
import re

from types import SimpleNamespace

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from . import copy_remote
from .operating_models import OperatingTask
from .platform_access import can_view
from .platform_runtime_v3 import _canonical_workspace, core_access, core_role
from .platform_models import WorkspaceProfile
from .release_evidence import health, staging_metadata, verified_ci
from .release_models import ReleaseChange, ReleaseEvent, ReleaseRevision, VisualRehearsalPage
from .visual_registry import registered, staging_topics, LINKS, PAGES, fields_for, preview, spec_for, validate_edits, values_for


State = ReleaseChange.State
Kind = ReleaseChange.Kind
CAPABILITIES = ('author', 'review', 'rehearse')
REGISTERED_SOURCES = ('development', 'github', 'cms', 'essay', 'lab', 'configuration', 'feature_flag')
TRANSITIONS = {
    'submit': ({State.DRAFT}, State.SUBMITTED),
    'validate': ({State.SUBMITTED}, State.VALIDATING),
    'ready': ({State.VALIDATING}, State.READY),
    'review': ({State.READY}, State.REVIEW),
    'corrections': ({State.REVIEW}, State.CORRECTIONS),
    'approve': ({State.REVIEW}, State.APPROVED),
    'reject': ({State.REVIEW}, State.REJECTED),
}


def reply(error='', status=200, **data):
    return JsonResponse(dict(ok=not error, **({'error': error} if error else {}), **data), status=status)


def production_copy():
    return (getattr(settings, 'RELEASE_CENTER_ENABLED', False)
            and getattr(settings, 'GQ_PUBLISH_REVIEWED_COPY', False)
            and not getattr(settings, 'GRAVIQUEST_STAGING', False)
            and settings.PUBLIC_BASE_URL.rstrip('/') == 'https://graviquest.com')


def local_target():
    if getattr(settings, 'GRAVIQUEST_STAGING', False):
        return 'staging'
    return 'production' if production_copy() else None


def core_admin(user):
    if not user or not getattr(user, 'is_active', False):
        return False
    if getattr(user, 'is_superuser', False):
        return True
    core = _canonical_workspace(WorkspaceProfile.Purpose.CORE)
    return bool(core is not None and core_role(user, core) in ('owner', 'admin'))


def publisher(user, target):
    if target == 'staging':
        enabled = getattr(settings, 'GRAVIQUEST_STAGING', False)
    else:
        enabled = target == 'production' and production_copy()
    return bool(enabled and core_admin(user))


def can_publish_here(user):
    return publisher(user, 'staging') or publisher(user, 'production')


def release_center_enabled():
    return bool(getattr(settings, 'RELEASE_CENTER_ENABLED', False) and local_target())


def copy_studio_enabled():
    return release_center_enabled() and local_target() == 'staging'


def remote_production(user):
    return bool(local_target() == 'staging' and release_center_enabled()
                and core_admin(user) and publisher(user, 'staging'))


def resolve_remote_actor(verified):
    username = verified.get('actor_username')
    email = verified.get('actor_email')
    if not isinstance(username, str) or not isinstance(email, str):
        return None
    users = get_user_model().objects.filter(is_active=True)
    actor = users.filter(username=username).first()
    if actor is None and email:
        matches = list(users.filter(email__iexact=email)[:2])
        if len(matches) == 1:
            actor = matches[0]
    return actor


def verify_remote_request(request, purpose):
    try:
        verified = copy_remote.verify_on_staging(request.headers.get(copy_remote.HEADER, ''))
    except copy_remote.TransferError as exc:
        return None, reply(exc.error, exc.status)
    if verified.get('purpose') != purpose:
        return None, reply('invalid_transfer', 403)
    actor = resolve_remote_actor(verified)
    if actor is None:
        return None, reply('production_account_not_found', 403)
    if not publisher(actor, 'production'):
        return None, reply('production_admin_required', 403)
    return (verified, actor), None


def transfer_fields(value, allowed=None):
    if not isinstance(value, list) or not value or len(value) > 500:
        raise ValueError('invalid_fields')
    if any(not isinstance(key, str) or not re.fullmatch('[a-z_][a-z0-9_]{0,99}', key) for key in value):
        raise ValueError('invalid_fields')
    if len(set(value)) != len(value):
        raise ValueError('invalid_fields')
    if allowed is not None and not set(value) <= set(allowed):
        raise ValueError('invalid_fields')
    return value


def transfer_page(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-z0-9-]{1,32}', value):
        raise ValueError('invalid_page')
    return value


def transfer_int(value, limit=2147483647):
    if type(value) is not int or not 0 < value <= limit:
        raise ValueError('invalid_reference')
    return value


def staging_publication_event(page, change_id, revision):
    return ReleaseEvent.objects.filter(
        action='published_production', change__page=page,
        evidence__staging_change=change_id, evidence__staging_revision=revision,
    ).select_related('change').order_by('-pk').first()


def staging_publication_mode(change, actor):
    rev = change.revisions.get(number=change.revision).payload
    if (change.state == State.RELEASED
            and change.events.filter(action='published_staging', revision=change.revision).exists()):
        return 'staged'
    if (change.state in (State.APPROVED, State.RELEASED)
            and change.approved_revision == change.revision and change.reviewer_id
            and change.reviewer_id != change.author_id):
        return 'reviewed'
    if (actor and actor.pk == change.author_id and change.state in (State.DRAFT, State.SUBMITTED)
            and (rev.get('restore_of') or all(
                spec_for(change.page, key)[1] == 'text' for key in rev['after']))):
        return 'direct'
    return None


@never_cache
@require_http_methods(['GET'])
def production_transfer(request):
    """Resolve a signed reference from staging without trusting the browser."""
    if local_target() != 'staging' or not release_center_enabled():
        return reply('unavailable', 404)
    try:
        claims = copy_remote.load_transfer(request.headers.get(copy_remote.HEADER, ''))
    except copy_remote.TransferError as exc:
        return reply(exc.error, exc.status)
    actor = get_user_model().objects.filter(pk=claims.get('actor'), is_active=True).first()
    if actor is None or not core_admin(actor) or not publisher(actor, 'staging'):
        return reply('staging_admin_required', 403)
    identity = {'actor_username': actor.get_username(), 'actor_email': actor.email or ''}
    try:
        purpose = claims.get('purpose')
        if purpose == 'publish':
            if claims.get('confirm') != 'production' or claims.get('live') is not True:
                return reply('confirmation_required', 400)
            change = ReleaseChange.objects.filter(
                pk=transfer_int(claims.get('change')), revision=transfer_int(claims.get('revision')),
                kind=Kind.VISUAL).first()
            if change is None or not registered(change.page):
                return reply('published_revision_required', 409)
            mode = staging_publication_mode(change, actor)
            if mode is None:
                return reply('review_required', 409)
            rev = change.revisions.get(number=change.revision).payload
            fields = transfer_fields(claims.get('fields'), rev['after'])
            if set(fields) != set(rev['after']):
                return reply('invalid_fields', 400)
            before = {k: rev.get('production_before', {}).get(k, rev['before'][k]) for k in fields}
            after = {k: rev['after'][k] for k in fields}
            if mode == 'staged':
                live = copy_values(change.page, live=True)
                if any(live.get(k) != v for k, v in after.items()):
                    return reply('superseded_publication', 409)
            return reply(**identity, purpose='publish', change=change.pk, revision=change.revision,
                         page=change.page, title=rev.get('title', ''), fields=fields,
                         before=before, after=after, confirm='production', live=True, mode=mode)
        if purpose == 'restore':
            if claims.get('confirm') != 'production' or claims.get('live') is not True:
                return reply('confirmation_required', 400)
            return reply(**identity, purpose='restore',
                         page=transfer_page(claims.get('page')),
                         change=transfer_int(claims.get('change')),
                         revision=transfer_int(claims.get('revision')),
                         fields=transfer_fields(claims.get('fields')),
                         confirm='production', live=True)
        if purpose == 'compatibility':
            return reply(**identity, purpose=purpose, page=transfer_page(claims.get('page')))
        if purpose == 'history':
            cursor = claims.get('before', '')
            if not isinstance(cursor, str) or (cursor and not re.fullmatch('[0-9]{1,18}', cursor)):
                return reply('invalid_cursor', 400)
            return reply(**identity, purpose='history', page=transfer_page(claims.get('page')), before=cursor)
        if purpose == 'detail':
            return reply(**identity, purpose='detail',
                         page=transfer_page(claims.get('page')),
                         change=transfer_int(claims.get('change')),
                         revision=transfer_int(claims.get('revision')))
    except ValueError as exc:
        return reply(str(exc), 400)
    return reply('invalid_transfer', 400)


@never_cache
@require_http_methods(['GET'])
def production_compatibility(request, page):
    if not production_copy():
        return reply('production_copy_disabled', 403)
    verified_actor, denied = verify_remote_request(request, 'compatibility')
    if denied:
        return denied
    verified, _ = verified_actor
    if verified.get('page') != page:
        return reply('invalid_transfer', 403)
    if not registered(page):
        return reply('unsupported_destination', 409)
    try:
        # values_for verifies the actual shipped bindings, not a staging guess.
        defaults = values_for(page, available_only=True)
        published = copy_values(page, live=True)
        current = {k: published.get(k, v) for k, v in defaults.items()}
        return reply(page=page, values=current, fields=sorted(current))
    except FileNotFoundError:
        return reply('unsupported_destination', 409)
    except (ValueError, KeyError, OSError):
        return reply('destination_registry_unavailable', 503)


@never_cache
@require_http_methods(['GET'])
def destination_compatibility(request, page):
    allowed, denied = grants(request, editorial=True)
    if denied:
        return denied
    if not remote_production(request.user):
        return reply('staging_admin_required', 403)
    claims = {'purpose': 'compatibility', 'actor': request.user.pk, 'page': page}
    try:
        transfer_page(page)
        payload, status = copy_remote.call_production(
            f'/api/release-center/remote/compatibility/{page}/',
            copy_remote.sign_transfer(claims), method='GET')
    except ValueError as exc:
        return reply(str(exc), 400)
    except copy_remote.TransferError as exc:
        return reply(exc.error, exc.status)
    return JsonResponse(payload, status=status)


def publish_to_production(change, user, data):
    if not remote_production(user):
        return reply('staging_admin_required', 403)
    if change.kind != Kind.VISUAL or not registered(change.page):
        return reply('visual_revision_required', 409)
    mode = staging_publication_mode(change, user)
    if mode is None:
        return reply('review_required', 409)
    if change.events.filter(action='published_production', revision=change.revision).exists():
        return reply('already_published', 409)
    rev = change.revisions.get(number=change.revision).payload
    after = rev['after']
    before = {k: rev.get('production_before', {}).get(k, rev['before'][k]) for k in after}
    if (data.get('confirm') != 'production' or type(data.get('revision')) is not int
            or data.get('revision') != change.revision or data.get('after') != after
            or data.get('before') != before or data.get('live') is not True):
        return reply('confirmation_required', 400)
    if set(before) != set(after) or validate_edits(change.page, after) != after:
        return reply('invalid_copy_revision', 409)
    claims = {'purpose': 'publish', 'actor': user.pk, 'change': change.pk,
              'revision': change.revision, 'page': change.page, 'title': rev.get('title', ''),
              'fields': sorted(after), 'confirm': 'production', 'live': True, 'mode': mode}
    token = copy_remote.sign_transfer(claims)
    try:
        payload, status = copy_remote.call_production('/api/release-center/staging-publication/', token)
    except copy_remote.TransferError as exc:
        return reply(exc.error, exc.status)
    if status not in (200, 201) or payload.get('ok') is not True:
        return JsonResponse(payload, status=status)
    remote = payload.get('change') or {}
    audited(change, user, 'published_production', {
        'method': 'staging_publication', 'mode': mode, 'target': 'production', 'fields': sorted(after),
        'confirmed': True, 'live_confirmation': True, 'verified': True,
        'staging_change': change.pk, 'staging_revision': change.revision,
        'production_change': remote.get('id'), 'production_revision': remote.get('revision'),
    })
    return None


@never_cache
@csrf_exempt
@require_http_methods(['POST'])
def staging_publication(request):
    if not production_copy():
        return reply('production_copy_disabled', 403)
    verified_actor, denied = verify_remote_request(request, 'publish')
    if denied:
        return denied
    verified, actor = verified_actor
    if verified.get('confirm') != 'production' or verified.get('live') is not True:
        return reply('confirmation_required', 400)
    mode = verified.get('mode', 'staged')
    if mode not in ('staged', 'direct', 'reviewed'):
        return reply('invalid_transfer', 400)
    page = verified.get('page')
    if not isinstance(page, str) or not registered(page):
        return reply('unsupported_destination', 409)
    fields, before, after = verified.get('fields'), verified.get('before'), verified.get('after')
    if (not isinstance(fields, list) or not isinstance(before, dict) or not isinstance(after, dict)
            or not fields or set(fields) != set(before) or set(fields) != set(after)):
        return reply('invalid_transfer', 400)
    try:
        fields = transfer_fields(fields, after)
    except ValueError:
        return reply('invalid_transfer', 400)
    try:
        defaults = values_for(page, available_only=True)
    except FileNotFoundError:
        return reply('unsupported_destination', 409)
    except (ValueError, KeyError, OSError):
        return reply('destination_registry_unavailable', 503)
    unsupported = sorted(set(after) - set(defaults))
    if unsupported:
        return reply('unsupported_copy_fields', 409, fields=unsupported)
    try:
        validated = validate_edits(page, after)
    except (ValueError, TypeError):
        return reply('invalid_copy_revision', 409)
    if validated != after:
        return reply('invalid_copy_revision', 409)
    source_change, source_revision = verified.get('change'), verified.get('revision')
    if type(source_change) is not int or type(source_revision) is not int:
        return reply('invalid_transfer', 400)
    existing = staging_publication_event(page, source_change, source_revision)
    if existing is not None:
        return reply(already_published=True, change=serialize(existing.change, history=True))
    current = {**defaults, **copy_values(page, live=True)}
    conflicts = {key: current[key] for key in after if current[key] != before[key]}
    if conflicts:
        return reply('production_conflict', 409, conflicts=conflicts, proposed=after, page=page)
    title = verified.get('title') if isinstance(verified.get('title'), str) else ''
    with transaction.atomic():
        copy_values(page, lock=True)
        existing = staging_publication_event(page, source_change, source_revision)
        if existing is not None:
            return reply(already_published=True, change=serialize(existing.change, history=True))
        current = {**defaults, **copy_values(page, live=True, lock=True)}
        conflicts = {key: current[key] for key in after if current[key] != before[key]}
        if conflicts:
            return reply('production_conflict', 409, conflicts=conflicts, proposed=after, page=page)
        change = ReleaseChange.objects.create(
            author=actor, kind=Kind.VISUAL, page=page, state=State.RELEASED)
        payload = {
            'title': (f"Staging #{source_change} · {title}".strip()
                      if mode == 'staged' else title.strip())[:220] or 'Production publication',
            'description': '', 'acceptance': '', 'affected': '', 'risk': 'low',
            'before': before, 'after': after,
        }
        if mode == 'staged':
            payload['promotion'] = {
                'change': source_change, 'revision': source_revision, 'source': 'staging'}
        ReleaseRevision.objects.create(change=change, author=actor, number=1, payload=payload)
        audited(change, actor, 'staging_import', {
            'change': source_change, 'revision': source_revision, 'mode': mode})
        write_copy(page, after)
        write_copy(page, after, live=True)
        saved = copy_values(page, live=True)
        if any(saved.get(key) != value for key, value in after.items()):
            raise ValueError('publication_readback_failed')
        audited(change, actor, 'published_production', {
            'method': 'staging_publication', 'mode': mode, 'target': 'production', 'fields': sorted(after),
            'confirmed': True, 'live_confirmation': True, 'verified': True,
            'staging_change': source_change, 'staging_revision': source_revision,
            'author': change.author_id, 'publisher': actor.pk, 'reviewer': None,
            'before': before, 'after': after,
        })
    return reply(status=201, change=serialize(change, history=True))


@never_cache
@csrf_exempt
@require_http_methods(['GET'])
def remote_publication_history(request, page):
    if not production_copy():
        return reply('production_copy_disabled', 403)
    verified_actor, denied = verify_remote_request(request, 'history')
    if denied:
        return denied
    verified, _ = verified_actor
    if verified.get('page') != page:
        return reply('invalid_transfer', 403)
    if not registered(page):
        return reply('unknown_page', 404)
    rows = ReleaseEvent.objects.filter(
        action='published_production', change__page=page).select_related(
        'change__author', 'change__task', 'actor').order_by('-pk')
    if cursor := verified.get('before'):
        rows = rows.filter(pk__lt=int(cursor))
    result = []
    for row in rows.iterator(chunk_size=50):
        result.append(dict(
            id=row.pk, change=row.change_id, revision=row.revision,
            author=row.change.author.get_username(), publisher=row.actor.get_username(),
            timestamp=row.created_at,
            title=row.change.revisions.get(number=row.revision).payload.get('title', ''),
            fields=row.evidence.get('fields', []), method=row.evidence.get('method', 'reviewed')))
        if len(result) == 25:
            break
    return reply(publications=result)


@never_cache
@csrf_exempt
@require_http_methods(['GET'])
def remote_publication_detail(request, page, change_id, revision):
    if not production_copy():
        return reply('production_copy_disabled', 403)
    verified_actor, denied = verify_remote_request(request, 'detail')
    if denied:
        return denied
    verified, _ = verified_actor
    if (verified.get('page') != page or verified.get('change') != change_id
            or verified.get('revision') != revision):
        return reply('invalid_transfer', 403)
    if not registered(page):
        return reply('unknown_page', 404)
    event = ReleaseEvent.objects.filter(
        change_id=change_id, revision=revision, action='published_production',
        change__page=page).select_related('change__author', 'actor').order_by('-pk').first()
    if event is None:
        return reply('publication_not_found', 404)
    payload = event.change.revisions.get(number=revision).payload
    after = payload.get('after', {})
    before = {key: payload['before'][key] for key in after}
    return reply(change=event.change_id, revision=revision, page=page,
                 title=payload.get('title', ''), state=event.change.state,
                 before=before, after=after, author=event.change.author.get_username(),
                 publisher=event.actor.get_username(), timestamp=event.created_at,
                 fields=sorted(after))


@never_cache
@csrf_exempt
@require_http_methods(['POST'])
def remote_restoration(request):
    if not production_copy():
        return reply('production_copy_disabled', 403)
    verified_actor, denied = verify_remote_request(request, 'restore')
    if denied:
        return denied
    verified, actor = verified_actor
    if verified.get('confirm') != 'production' or verified.get('live') is not True:
        return reply('confirmation_required', 400)
    page = verified.get('page')
    if not isinstance(page, str) or not registered(page):
        return reply('unknown_page', 404)
    try:
        fields = transfer_fields(verified.get('fields'))
    except ValueError:
        return reply('invalid_restoration_fields', 400)
    with transaction.atomic():
        source = ReleaseChange.objects.select_for_update().filter(
            pk=verified.get('change'), revision=verified.get('revision'),
            page=page, kind=Kind.VISUAL).first()
        if source is None:
            return reply('published_revision_required', 409)
        rev = source.revisions.get(number=source.revision).payload
        if not set(fields) <= set(rev.get('after', {})):
            return reply('invalid_restoration_fields', 400)
        data = {
            'confirm': 'production', 'live': True, 'revision': source.revision, 'fields': fields,
            'before': {key: rev['after'][key] for key in fields},
            'after': {key: rev['before'][key] for key in fields},
        }
        return restore_publication(source, actor, data)


def remote_history_request(request, page, *, change=None, revision=None, before=''):
    allowed, denied = grants(request, editorial=True)
    if denied:
        return denied
    if not remote_production(request.user):
        return reply('staging_admin_required', 403)
    try:
        page = transfer_page(page)
        if change is not None:
            change = transfer_int(change)
        if revision is not None:
            revision = transfer_int(revision)
        if not isinstance(before, str) or (before and not re.fullmatch('[0-9]{1,18}', before)):
            return reply('invalid_cursor', 400)
    except ValueError as exc:
        return reply(str(exc), 400)
    if change is None:
        claims = {'purpose': 'history', 'actor': request.user.pk, 'page': page, 'before': before}
        path = f'/api/release-center/remote/history/{page}/'
    else:
        claims = {'purpose': 'detail', 'actor': request.user.pk, 'page': page,
                  'change': change, 'revision': revision}
        path = f'/api/release-center/remote/history/{page}/{change}/{revision}/'
    try:
        payload, status = copy_remote.call_production(
            path, copy_remote.sign_transfer(claims), method='GET')
    except copy_remote.TransferError as exc:
        return reply(exc.error, exc.status)
    return JsonResponse(payload, status=status)


@never_cache
@require_http_methods(['GET'])
def remote_history(request, page):
    return remote_history_request(request, page, before=request.GET.get('before', ''))


@never_cache
@require_http_methods(['GET'])
def remote_history_detail(request, page, change_id, revision):
    return remote_history_request(request, page, change=change_id, revision=revision)


@never_cache
@require_http_methods(['POST'])
def remote_restore(request):
    allowed, denied = grants(request, editorial=True)
    if denied:
        return denied
    if not remote_production(request.user):
        return reply('staging_admin_required', 403)
    try:
        data = data_from(request)
        page = transfer_page(data.get('page'))
        change = transfer_int(data.get('change'))
        revision = transfer_int(data.get('revision'))
        fields = transfer_fields(data.get('fields'))
    except (ValueError, TypeError) as exc:
        return reply(str(exc) if re.fullmatch('[a-z_]+', str(exc)) else 'invalid_request', 400)
    if data.get('confirm') != 'production' or data.get('live') is not True:
        return reply('confirmation_required', 400)
    claims = {'purpose': 'restore', 'actor': request.user.pk, 'page': page,
              'change': change, 'revision': revision, 'fields': fields,
              'confirm': 'production', 'live': True}
    try:
        payload, status = copy_remote.call_production(
            '/api/release-center/remote/restore/', copy_remote.sign_transfer(claims))
    except copy_remote.TransferError as exc:
        return reply(exc.error, exc.status)
    return JsonResponse(payload, status=status)


def subsequent_edits(change, event, fields):
    keys = set(fields)
    later = ReleaseEvent.objects.filter(action=event.action, pk__gt=event.pk).select_related('change')
    for row in later.iterator():
        touched = row.evidence.get('fields', [])
        if any(k in keys and (row.change.page == change.page or k.startswith('shared_')) for k in touched):
            return True
    return False


def restore_publication(source, actor, data):
    target = local_target()
    if not target or not publisher(actor, target) or data.get('confirm') != target:
        return reply('publisher_permission_required', 403)
    if target == 'production' and data.get('live') is not True:
        return reply('live_confirmation_required', 400)
    if source.kind != Kind.VISUAL or source.state != State.RELEASED or data.get('revision') != source.revision:
        return reply('published_revision_required', 409)
    event = source.events.filter(action='published_'+target, revision=source.revision).first()
    if not event:
        return reply('publication_not_found', 409)
    rev = source.revisions.get(number=source.revision).payload
    fields = data.get('fields')
    if not isinstance(fields, list) or not fields or not set(fields) <= rev['after'].keys():
        return reply('invalid_restoration_fields', 400)
    if not registered(source.page):
        return reply('unsupported_destination', 409)
    try:
        available = values_for(source.page, available_only=True)
    except FileNotFoundError:
        return reply('unsupported_destination', 409)
    except (ValueError, KeyError, OSError):
        return reply('destination_registry_unavailable', 503)
    unsupported = sorted(set(fields) - set(available))
    if unsupported:
        return reply('unsupported_copy_fields', 409, fields=unsupported)
    before = {k:rev['after'][k] for k in fields}
    after = {k:rev['before'][k] for k in fields}
    if data.get('before') != before or data.get('after') != after:
        return reply('confirmation_required', 400)
    copy_values(source.page, lock=True)
    copy_values(source.page, live=True, lock=True)
    if subsequent_edits(source, event, fields):
        return reply('newer_publication_exists', 409)
    change = ReleaseChange.objects.create(author=actor, task=source.task, kind=Kind.VISUAL, page=source.page)
    payload = {**rev, 'title':'Restore '+rev['title'][:200], 'before':before, 'after':after,
               'restore_of':source.pk, 'source_revision':source.revision}
    payload.pop('promotion', None)
    ReleaseRevision.objects.create(change=change, author=actor, number=1, payload=payload)
    audited(change, actor, 'restoration_created', {'restores_change':source.pk,'fields':fields})
    result = publish_copy(change, actor, target, {**data,'revision':1})
    if result is not None:
        transaction.set_rollback(True)
        return result
    change.sequence += 1
    change.save()
    return reply(status=201, change=serialize(change, history=True))


@never_cache
@require_http_methods(['GET'])
def publication_history(request, page):
    allowed, denied = grants(request, editorial=True)
    if denied:
        return denied
    if not registered(page) or not local_target():
        return reply('unknown_page', 404)
    rows = ReleaseEvent.objects.filter(action='published_'+local_target(), change__page=page).select_related(
        'change__author', 'change__task', 'actor').order_by('-pk')
    if cursor := request.GET.get('before'):
        if not re.fullmatch('[0-9]{1,18}', cursor):
            return reply('invalid_cursor', 400)
        rows = rows.filter(pk__lt=int(cursor))
    result = []
    for row in rows.iterator(chunk_size=50):
        if visible(request.user, row.change, allowed):
            result.append(dict(id=row.pk, change=row.change_id, revision=row.revision,
                               author=row.change.author.get_username(), publisher=row.actor.get_username(),
                               timestamp=row.created_at, title=row.change.revisions.get(number=row.revision).payload['title']))
            if len(result) == 25:
                break
    return reply(publications=result)


@never_cache
@require_http_methods(['GET'])
def promotion_source(request):
    from django.core import signing
    if local_target() != 'staging' or not getattr(settings, 'RELEASE_CENTER_ENABLED', False):
        return reply('unavailable', 404)
    try:
        pk, number = signing.loads(request.headers.get('X-Copy-Transfer', ''), salt='copy-transfer-v1', max_age=300)
    except (signing.BadSignature, ValueError, TypeError):
        return reply('invalid_transfer', 403)
    change = ReleaseChange.objects.filter(pk=pk, revision=number, kind=Kind.VISUAL,
                                          state=State.RELEASED, page__in=PAGES).first()
    if not change or not change.events.filter(action='published_staging', revision=number).exists():
        return reply('not_published', 409)
    revision = change.revisions.get(number=number).payload
    live = copy_values(change.page, live=True)
    if any(live.get(k) != v or spec_for(change.page, k)[1] != 'text' for k,v in revision['after'].items()):
        return reply('superseded_publication', 409)
    return reply(page=change.page, change=pk, revision=number, before=revision['before'], after=revision['after'])


@never_cache
@require_http_methods(['POST'])
def import_staging_publication(request):
    return reply('copy_studio_staging_only', 404)



def publish_copy(change, user, target, data):
    if not publisher(user, target):
        return reply('publisher_permission_required', 403)
    if change.kind != Kind.VISUAL or not registered(change.page):
        return reply('visual_revision_required', 409)
    event = 'published_' + target
    if change.events.filter(action=event, revision=change.revision).exists():
        return reply('already_published', 409)
    rev = change.revisions.get(number=change.revision).payload
    before, after = rev['before'], rev['after']
    reviewed = (change.state in (State.APPROVED, State.RELEASED)
                and change.approved_revision == change.revision and change.reviewer_id
                and change.reviewer_id != change.author_id)
    direct = (user.pk == change.author_id and change.state in (State.DRAFT, State.SUBMITTED)
              and (rev.get('restore_of') or all(
                  spec_for(change.page, key)[1] == 'text' for key in after)))
    if not (reviewed or direct):
        return reply('review_required', 409)
    if (data.get('confirm') != target or type(data.get('revision')) is not int
            or data['revision'] != change.revision or data.get('after') != after
            or data.get('before') != before
            or (target == 'production' and data.get('live') is not True)):
        return reply('confirmation_required', 400)
    if set(before) != set(after) or validate_edits(change.page, after) != after:
        return reply('invalid_copy_revision', 409)
    defaults = values_for(change.page)
    preview_values = {**defaults, **copy_values(change.page, lock=True)}
    current = {**defaults, **copy_values(change.page, live=True, lock=True)}
    conflicts = {k: current[k] for k in after if current[k] != before[k]}
    if conflicts:
        return reply('visual_base_conflict', 409, conflicts=conflicts)
    if change.state != State.RELEASED:
        if any(preview_values[k] != before[k] for k in after):
            return reply('rehearsal_conflict', 409)
        write_copy(change.page, after)
        change.state = State.RELEASED
        audited(change, user, 'rehearsal_published', {'before': before, 'after': after, 'target': 'isolated-preview'})
    elif any(preview_values[k] != after[k] for k in after):
        return reply('rehearsal_conflict', 409)
    write_copy(change.page, after, live=True)
    saved = copy_values(change.page, live=True)
    if any(saved.get(k) != v for k, v in after.items()):
        raise ValueError('publication_readback_failed')
    if rev.get('restore_of'):
        original = ReleaseChange.objects.select_for_update().get(pk=rev['restore_of'])
        restored = set(after)
        for previous in original.events.filter(action='copy_restored', evidence__target=target):
            restored.update(previous.evidence.get('fields', []))
        source_fields = original.revisions.get(number=original.revision).payload['after']
        if original.state != State.ROLLED_BACK and restored >= set(source_fields):
            original.state = State.ROLLED_BACK
            original.sequence += 1
            original.save(update_fields=['state','sequence','updated_at'])
        audited(original, user, 'copy_restored', {'target':target, 'restoration_change':change.pk, 'fields':sorted(after)})
    audited(change, user, event, {
        'method': 'restoration' if rev.get('restore_of') else 'promotion' if rev.get('promotion') else 'reviewed' if reviewed else 'direct', 'author': change.author_id,
        'publisher': user.pk, 'reviewer': change.reviewer_id, 'confirmed': True,
        'live_confirmation': target == 'production', 'target': target,
        'before': before, 'after': after, 'verified': True, 'fields': sorted(after),
    })
    return None


def grants(request, *, editorial=False):
    if editorial and not copy_studio_enabled():
        return {}, reply('copy_studio_staging_only', 404)
    if not release_center_enabled():
        return {}, reply('release_center_disabled', 404)
    user = request.user
    if not user.is_authenticated or not user.is_active:
        return {}, reply('authentication_required', 401)
    if not core_access(user):
        return {}, reply('release_center_forbidden', 403)
    admin = core_admin(user)
    allowed = {name: admin or user.has_perm(f'core.{name}_release_change') for name in CAPABILITIES}
    return (allowed, None) if any(allowed.values()) or can_publish_here(user) else (allowed, reply('release_center_forbidden', 403))


def data_from(request):
    if len(request.body) > 128_000:
        raise ValueError('request_too_large')
    data = json.loads(request.body or '{}')
    if not isinstance(data, dict):
        raise ValueError('invalid_request')
    return data


def text_value(data, key, limit, required=False):
    value = data.get(key, '')
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise ValueError('invalid_' + key)
    return value.strip()


def visible(user, change, allowed):
    return (change.author_id == user.pk or allowed['review'] or allowed['rehearse'] or (change.kind == Kind.VISUAL and can_publish_here(user) and change.state in (State.APPROVED, State.RELEASED, State.ROLLED_BACK))) and (
        not change.task_id or can_view(user, change.task)
    )


def audited(change, actor, action, evidence=None):
    ReleaseEvent.objects.create(change=change, actor=actor, action=action,
                                revision=change.revision, evidence=evidence or {})


def serialize(change, *, history=False):
    rev = change.revisions.get(number=change.revision)
    data = {
        'id': change.pk, 'author': change.author.get_username(), 'author_id': change.author_id,
        'reviewer': change.reviewer.get_username() if change.reviewer_id else None,
        'task': change.task_id, 'kind': change.kind, 'page': change.page,
        'state': change.state, 'revision': change.revision, 'sequence': change.sequence,
        'approved_revision': change.approved_revision, 'created_at': change.created_at.isoformat(),
        'updated_at': change.updated_at.isoformat(), **rev.payload,
    }
    if change.kind == Kind.VISUAL:
        data['publications'] = list(change.events.filter(
            revision=change.revision, action__in=('published_staging', 'published_production')
        ).values('action', 'created_at', 'actor__username', 'revision'))
    if history:
        data['history'] = list(change.events.order_by('id').values('action', 'revision', 'actor__username', 'evidence', 'created_at'))
        data['versions'] = list(change.revisions.order_by('-number').values(
            'number', 'author__username', 'payload', 'created_at'))
    return data


def copy_values(page, *, live=False, lock=False):
    prefix = 'site:' if live else ''
    keys = [prefix + page, prefix + 'shared']
    pages = VisualRehearsalPage.objects
    if lock:
        for key in sorted(keys):
            pages.get_or_create(page=key)
        pages = pages.select_for_update()
    rows = dict(pages.filter(page__in=keys).order_by('page').values_list('page', 'values'))
    allowed = set(fields_for(page))
    return {k: v for key in keys for k, v in rows.get(key, {}).items() if k in allowed}


def write_copy(page, edits, *, live=False):
    prefix = 'site:' if live else ''
    for shared, name in [(True, 'shared'), (False, page)]:
        patch = {k: v for k, v in edits.items() if k.startswith('shared_') == shared}
        if patch:
            row = VisualRehearsalPage.objects.select_for_update().get(page=prefix + name)
            row.values = {**row.values, **patch}
            row.save(update_fields=['values', 'updated_at'])


def copy_comment(request, change, data):
    if change.kind != Kind.VISUAL:
        raise ValueError('visual_change_required')
    field = text_value(data, 'field', 100, True)
    if field not in fields_for(change.page):
        raise ValueError('unknown_field')
    note = text_value(data, 'note', 2000, True)
    names = set(re.findall(r'(?<!\S)@([\w.+@-]+)', note))
    names = {name.rstrip('.') for name in names}
    if len(names) > 8:
        raise ValueError('too_many_mentions')
    ids = []
    for user in get_user_model().objects.filter(is_active=True, username__in=names):
        rights, denied = grants(SimpleNamespace(user=user))
        if denied is None and visible(user, change, rights):
            ids.append(user.pk)
    if len(ids) != len(names):
        raise ValueError('mention_unavailable')
    audited(change, request.user, 'comment', {'field': field, 'note': note, 'mentions': sorted(ids)})


def proposed_payload(data, kind, page, base=None):
    result = {
        'title': text_value(data, 'title', 220, required=True),
        'description': text_value(data, 'description', 4000),
        'acceptance': text_value(data, 'acceptance', 2000),
        'affected': text_value(data, 'affected', 1000),
        'risk': data.get('risk', 'low'),
    }
    if result['risk'] not in ('low', 'medium', 'high'):
        raise ValueError('invalid_risk')
    if kind == Kind.VISUAL:
        edits = validate_edits(page, data.get('edits'))
        current = values_for(page)
        current.update(copy_values(page, live=True))
        current.update(base or {})
        before = {field: current[field] for field in edits}
        observed_staging = data.get('staging_before')
        if observed_staging is not None and observed_staging != before:
            raise ValueError('stale_copy_baseline')
        result.update(before=before, after=edits)
        observed = data.get('production_before', {})
        if not isinstance(observed, dict) or set(observed) - set(edits) or any(
                not isinstance(v, str) or len(v) > 4000 for v in observed.values()):
            raise ValueError('invalid_production_baseline')
        if observed:
            result['production_before'] = observed
    else:
        origin = data.get('source', 'development')
        if origin not in REGISTERED_SOURCES:
            raise ValueError('invalid_change_source')
        reference = text_value(data, 'source_reference', 500)
        pr = data.get('pr')
        sha = text_value(data, 'sha', 40)
        previous = text_value(data, 'previous_sha', 40)
        if pr is not None and (type(pr) is not int or not 0 < pr <= 2147483647):
            raise ValueError('invalid_pr')
        if any(value and re.fullmatch(r'[a-f0-9]{40}', value) is None for value in (sha, previous)):
            raise ValueError('invalid_sha')
        result.update(pr=pr, sha=sha, previous_sha=previous, source=origin, source_reference=reference)
    return result


@never_cache
@require_http_methods(['GET', 'POST'])
def release_changes(request):
    allowed, denied = grants(request)
    if denied:
        return denied
    if request.method == 'GET':
        changes = ReleaseChange.objects.select_related('author', 'task', 'reviewer').order_by('-updated_at', '-id')
        if not copy_studio_enabled():
            changes = changes.exclude(kind=Kind.VISUAL)
        if not (allowed['review'] or allowed['rehearse']):
            from django.db.models import Q
            scope = Q(author=request.user)
            if can_publish_here(request.user):
                scope |= Q(kind=Kind.VISUAL, state__in=(State.APPROVED, State.RELEASED))
            changes = changes.filter(scope)
        mentions = []
        events = ReleaseEvent.objects.filter(action='comment', change__in=changes).select_related('change__task')
        for event in events.order_by('-id').iterator(chunk_size=100):
            if request.user.pk in event.evidence.get('mentions', []) and visible(request.user, event.change, allowed):
                mentions.append(dict(change_id=event.change_id, field=event.evidence['field'], note=event.evidence['note']))
                if len(mentions) == 50:
                    break
        return reply(changes=[serialize(change) for change in changes[:100] if visible(request.user, change, allowed)],
                     mentions=mentions, capabilities=allowed, user_id=request.user.pk, production_enabled=production_copy())
    if not allowed['author']:
        return reply('release_author_required', 403)
    try:
        data = data_from(request)
        kind, page = data.get('kind'), data.get('page', '')
        if kind not in Kind.values or (kind == Kind.VISUAL and not registered(page)):
            raise ValueError('unsupported_release_kind')
        if kind == Kind.VISUAL and not copy_studio_enabled():
            return reply('copy_studio_staging_only', 404)
        task_id = data.get('task')
        if task_id is not None and (type(task_id) is not int or not 0 < task_id <= 2147483647):
            raise ValueError('invalid_task')
        task = OperatingTask.objects.filter(pk=task_id).first() if task_id else None
        if (task_id and not task) or (task and not can_view(request.user, task)):
            return reply('release_task_unavailable', 404)
        payload = proposed_payload(data, kind, page)
        draft_request = data.get('draft_request')
        if draft_request is not None:
            if kind != Kind.VISUAL or not isinstance(draft_request, str) or not re.fullmatch(
                    r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}', draft_request):
                raise ValueError('invalid_draft_request')
            payload['draft_request'] = draft_request
    except (ValueError, TypeError) as exc:
        return reply(str(exc) if re.fullmatch('[a-z_]+', str(exc)) else 'invalid_request', 400)
    with transaction.atomic():
        if draft_request:
            get_user_model().objects.select_for_update().get(pk=request.user.pk)
            existing = ReleaseRevision.objects.filter(
                author=request.user, number=1, payload__draft_request=draft_request,
                change__kind=Kind.VISUAL, change__page=page,
            ).select_related('change').first()
            if existing:
                if existing.payload != payload or existing.change.revision != 1:
                    return reply('draft_request_already_used', 409, change_id=existing.change_id)
                return reply(change=serialize(existing.change, history=True))
        change = ReleaseChange.objects.create(author=request.user, task=task, kind=kind,
                                              page=page if kind == Kind.VISUAL else '')
        ReleaseRevision.objects.create(change=change, author=request.user, number=1, payload=payload)
        audited(change, request.user, 'created')
    return reply(status=201, change=serialize(change, history=True))


def rehearse(change, actor):
    if change.kind != Kind.VISUAL or change.state != State.APPROVED or change.approved_revision != change.revision:
        return reply('approved_visual_revision_required', 409)
    revision = change.revisions.get(number=change.revision)
    before, after = revision.payload['before'], revision.payload['after']
    live = {**values_for(change.page), **copy_values(change.page, lock=True)}
    if any(live.get(field) != value for field, value in before.items()):
        return reply('visual_base_conflict', 409)
    write_copy(change.page, after)
    saved = copy_values(change.page)
    if any(saved[field] != value for field, value in after.items()):
        raise ValueError('rehearsal_readback_failed')
    change.state = State.RELEASED
    audited(change, actor, 'rehearsal_published', {'before': before, 'after': after, 'target': 'isolated-preview'})
    if original_id := revision.payload.get('restore_of'):
        original = ReleaseChange.objects.select_for_update().get(pk=original_id)
        original.state = State.ROLLED_BACK
        original.sequence += 1
        original.save(update_fields=['state', 'sequence', 'updated_at'])
        audited(original, actor, 'rehearsal_restored', {'restoration_change': change.pk})
    return None


@never_cache
@require_http_methods(['GET', 'PATCH', 'POST'])
def release_change(request, change_id):
    allowed, denied = grants(request)
    if denied:
        return denied
    with transaction.atomic():
        change = ReleaseChange.objects.select_for_update().filter(pk=change_id).first()
        if change is None or not visible(request.user, change, allowed):
            return reply('release_change_not_found', 404)
        if change.kind == Kind.VISUAL and not copy_studio_enabled():
            return reply('copy_studio_staging_only', 404)
        if request.method == 'GET':
            return reply(change=serialize(change, history=True))
        try:
            data = data_from(request)
            action = data.get('action')
            sequence = data.get('sequence')
            if type(sequence) is not int or sequence != change.sequence:
                return reply('stale_change_sequence', 409)
            own = request.user.pk == change.author_id
            if request.method == 'PATCH':
                if not (allowed['author'] and own):
                    return reply('release_author_required', 403)
                if change.state in (State.RELEASED, State.RELEASING, State.SCHEDULED, State.ROLLED_BACK):
                    return reply('release_revision_immutable', 409)
                if change.events.filter(revision=change.revision,
                        action__in=('published_staging', 'published_production')).exists():
                    return reply('release_revision_immutable', 409)
                existing = change.revisions.get(number=change.revision).payload
                payload = proposed_payload(data, change.kind, change.page, existing.get('before'))
                if change.kind == Kind.VISUAL:
                    production_before = {
                        **payload.get('production_before', {}),
                        **{k: v for k, v in existing.get('production_before', {}).items()
                           if k in payload['after']},
                    }
                    if production_before:
                        payload['production_before'] = production_before
                if existing.get('restore_of') or existing.get('promotion'):
                    return reply('restoration_revision_immutable', 409)
                change.revision += 1
                change.approved_revision = None
                change.reviewer = None
                change.state = State.DRAFT
                ReleaseRevision.objects.create(change=change, number=change.revision, author=request.user, payload=payload)
                audited(change, request.user, 'revised')
            elif action == 'comment':
                copy_comment(request, change, data)
            elif action in ('publish_staging', 'publish_production'):
                target = action.removeprefix('publish_')
                if target == 'production' and local_target() == 'staging':
                    result = publish_to_production(change, request.user, data)
                else:
                    result = publish_copy(change, request.user, target, data)
                if result is not None:
                    return result
            elif action == 'rehearse':
                if not allowed['rehearse']:
                    return reply('release_manager_required', 403)
                if result := rehearse(change, request.user):
                    return result
            elif action == 'restore_publication':
                return restore_publication(change, request.user, data)
            elif action == 'prepare_promotion':
                from django.core import signing
                if local_target() != 'staging' or not (own or publisher(request.user, 'staging')):
                    return reply('promotion_forbidden', 403)
                if (change.kind != Kind.VISUAL or change.state != State.RELEASED or change.page not in PAGES
                        or not change.events.filter(action='published_staging', revision=change.revision).exists()):
                    return reply('published_revision_required', 409)
                return reply(transfer=signing.dumps([change.pk, change.revision], salt='copy-transfer-v1'))
            elif action == 'restore':
                if not allowed['author']:
                    return reply('release_author_required', 403)
                if change.state != State.RELEASED or change.kind != Kind.VISUAL:
                    return reply('released_visual_revision_required', 409)
                version = change.revisions.get(number=change.revision).payload
                restoration = ReleaseChange.objects.create(author=request.user, task=change.task,
                                                           kind=Kind.VISUAL, page=change.page)
                ReleaseRevision.objects.create(change=restoration, number=1, author=request.user, payload={
                    **version, 'title': 'Restore ' + version['title'][:200],
                    'before': version['after'], 'after': version['before'], 'restore_of': change.pk,
                })
                audited(restoration, request.user, 'restoration_created', {'restores_change': change.pk})
                change.sequence += 1
                change.save(update_fields=['sequence', 'updated_at'])
                audited(change, request.user, 'restoration_requested', {'restoration_change': restoration.pk})
                return reply(status=201, change=serialize(restoration, history=True))
            else:
                if not isinstance(action, str) or action not in TRANSITIONS:
                    return reply('invalid_release_action', 400)
                if action == 'submit':
                    if not (own and allowed['author']):
                        return reply('release_author_required', 403)
                elif own or not allowed['review'] or (change.reviewer_id and change.reviewer_id != request.user.pk):
                    return reply('independent_reviewer_required', 403)
                current, target = TRANSITIONS[action]
                if change.state not in current:
                    return reply('invalid_release_transition', 409)
                note = text_value(data, 'note', 2000, required=action in ('ready', 'approve', 'corrections', 'reject'))
                if action == 'review':
                    change.reviewer = request.user
                if action == 'approve':
                    change.approved_revision = change.revision
                evidence = {'note': note}
                if action == 'ready' and change.kind == Kind.DEVELOPMENT:
                    revision = change.revisions.get(number=change.revision).payload
                    if revision['sha'] or revision.get('source') in ('development', 'github'):
                        evidence.update(verified_ci(data.get('ci_run'), revision['sha']))
                change.state = target
                audited(change, request.user, action, evidence)
            change.sequence += 1
            change.save()
        except (ValueError, TypeError) as exc:
            transaction.set_rollback(True)
            return reply(str(exc) if re.fullmatch('[a-z_]+', str(exc)) else 'invalid_request', 400)
    return reply(change=serialize(change, history=True))


@never_cache
@require_http_methods(['GET'])
def visual_catalog(request):
    allowed, denied = grants(request, editorial=True)
    if denied:
        return denied
    pages = []
    for key, page in PAGES.items():
        values = {**values_for(key), **copy_values(key, live=True)}
        fields = []
        for field in fields_for(key):
            label, kind, limit = spec_for(key, field)
            content_id = field if field.startswith('shared_') else f'{key}.{field}'
            fields.append(dict(id=field, content_id=content_id, label=label, type=kind, limit=limit, value=values[field]))
        pages.append(dict(id=key, label=page[0], fields=fields))
    if getattr(settings, 'GRAVIQUEST_STAGING', False):
        for topic in staging_topics():
            key = f'topic-{topic.pk}'
            value = copy_values(key, live=True).get('heading', topic.title)
            pages.append(dict(id=key, slug=topic.slug, label='Topic · '+topic.title, fields=[
                dict(id='heading', content_id=key+'.heading', label='Topic heading',
                     type='text', limit=220, value=value)]))
    return reply(pages=pages, links=LINKS, capabilities=allowed, user_id=request.user.pk,
                 environment=local_target(),
                 production_admin=publisher(request.user, 'production') or remote_production(request.user),
                 staging_admin=publisher(request.user, 'staging'))


@never_cache
@require_http_methods(['GET'])
def published_copy(request, page):
    if not release_center_enabled() or not registered(page):
        return reply('unknown_page', 404)
    return reply(values=copy_values(page, live=True))



@never_cache
@require_http_methods(['GET'])
def visual_preview(request, page):
    allowed, denied = grants(request, editorial=True)
    if denied:
        return denied
    if not registered(page):
        return reply('unknown_page', 404)
    overrides = {}
    if request.GET.get('target') == 'published':
        overrides = copy_values(page, live=True)
    if request.GET.get('target') == 'rehearsal':
        overrides = copy_values(page)
    if identifier := request.GET.get('change'):
        if not identifier.isdecimal() or len(identifier) > 10:
            return reply('release_change_not_found', 404)
        change = ReleaseChange.objects.filter(pk=int(identifier), page=page, kind=Kind.VISUAL).first()
        if not change or not visible(request.user, change, allowed):
            return reply('release_change_not_found', 404)
        overrides = {**overrides, **change.revisions.get(number=change.revision).payload['after']}
    result = HttpResponse(preview(page, overrides))
    result['Content-Security-Policy'] = (
        "sandbox allow-same-origin; default-src 'none'; style-src 'self' 'unsafe-inline'; "
        "font-src 'self'; img-src 'self' data:; form-action 'none'; base-uri 'none'; frame-ancestors 'self'"
    )
    result['X-Frame-Options'] = 'SAMEORIGIN'
    result['X-Robots-Tag'] = 'noindex, nofollow'
    return result


@never_cache
@require_http_methods(['GET'])
def copy_access(request):
    allowed, denied = grants(request, editorial=True)
    if denied:
        return denied
    return reply(author=allowed['author'])


@never_cache
@require_http_methods(['GET'])
def release_status(request):
    _, denied = grants(request)
    if denied:
        return denied
    return reply(staging=staging_metadata(), staging_health=health('staging'),
                 production_health=health('production'), production=None)
