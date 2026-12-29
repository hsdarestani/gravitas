"""Session-scoped OIDC logout for explicitly configured Nextcloud providers."""

import logging
import re
import secrets
from datetime import timedelta

import requests
from django.conf import settings
from django.contrib.auth import logout
from django.contrib.auth.signals import user_logged_out
from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sessions.models import Session
from django.db import transaction
from django.dispatch import receiver
from django.http import HttpResponseRedirect
from django.utils import timezone
from django.views.decorators.http import require_GET

from .oidc_models import OIDCAccessToken
from .oidc_sessions import _key, bind, login_binding, parent_session

logger = logging.getLogger(__name__)
SESSION = 'nextcloud_session'
PENDING = 'nextcloud_logout'
EVENT = 'http://schemas.openid.net/event/backchannel-logout'


def _target():
    if getattr(settings, 'GRAVIQUEST_STAGING', False):
        return ('https://staging.graviquest.com/nextcloud', 'gravitas-staging',
                'https://staging.graviquest.com/api/oidc', 'gravitas-nextcloud-staging')
    return ('https://cloud.graviquest.com', 'gravitas',
            'https://graviquest.com/api/oidc', 'gravitas-nextcloud')


def enabled():
    from .oidc_provider import _client_id, _cloud_enabled, _issuer

    origin, _, issuer, client = _target()
    return (
        getattr(settings, 'NEXTCLOUD_OIDC_LOGOUT_ENABLED', False)
        and settings.NEXTCLOUD_PUBLIC_URL.rstrip('/') == origin
        and _issuer() == issuer and _client_id() == client and _cloud_enabled()
        and re.fullmatch(r'[1-9][0-9]*', str(settings.NEXTCLOUD_OIDC_PROVIDER_ID)) is not None
    )


def remember_hint(id_token, sid, user, client_id, parent):
    from .oidc_provider import _hash_token

    digest = _hash_token(id_token)
    # Keep pending deliveries available briefly after the issuing login expires.
    expires_at = parent.expire_date + timedelta(days=1)
    OIDCAccessToken.objects.create(
        token_hash=digest, user=user, client_id=client_id, scope=SESSION,
        expires_at=expires_at,
    )
    bind(digest, parent.session_key, expires_at, nextcloud_sid=sid)


@require_GET
def end_session(request):
    from .oidc_provider import _client_id, _hash_token, _no_store, _oauth_error

    if not enabled():
        return _oauth_error('invalid_request', 'Nextcloud logout is unavailable', 404)
    if any(len(values) != 1 for _, values in request.GET.lists()):
        return _oauth_error('invalid_request', 'Duplicate logout parameters')
    origin = _target()[0]
    target = request.GET.get('post_logout_redirect_uri', '')
    hint = request.GET.get('id_token_hint', '')
    if (request.GET.get('client_id') != _client_id()
            or target not in {origin, origin + '/', origin + '/login'}
            or len(hint) > 8192):
        return _oauth_error('invalid_request', 'Invalid Nextcloud logout request')
    if hint and request.user.is_authenticated and request.session.session_key:
        digest = _hash_token(hint)
        if OIDCAccessToken.objects.filter(
            token_hash=digest, user=request.user, client_id=_client_id(),
            scope=SESSION, expires_at__gt=timezone.now(),
        ).exists():
            parent = parent_session(digest, request.user)
            if parent and secrets.compare_digest(parent.session_key, request.session.session_key):
                logout(request)

    # Nextcloud has already closed its own login, including for legacy hints.
    response = _no_store(HttpResponseRedirect(target, status=303))
    response['Referrer-Policy'] = 'no-referrer'
    return response


def _deliver(row):
    from .oidc_provider import _issuer, _jwt

    origin, provider, _, client = _target()
    if row.client_id != client or not enabled():
        return False
    data = login_binding(row.token_hash)
    sid = data.get('nextcloud_sid', '')
    if not re.fullmatch(r'[a-f0-9]{64}', sid):
        return False
    now = int(timezone.now().timestamp())
    claims = {
        'iss': _issuer(), 'aud': row.client_id, 'sub': f'gravitas:{row.user_id}',
        'sid': sid, 'iat': now, 'exp': now + 60, 'jti': secrets.token_hex(24),
        'events': {EVENT: {}},
    }
    try:
        response = requests.post(
            origin + '/index.php/apps/user_oidc/backchannel-logout/' + provider,
            data={'logout_token': _jwt(claims)}, timeout=(2, 3), allow_redirects=False,
        )
        if response.status_code == 200:
            OIDCAccessToken.objects.filter(pk=row.pk, scope=PENDING).delete()
            return True
    except (requests.RequestException, RuntimeError):
        pass
    logger.warning('Nextcloud backchannel logout remains pending')
    return False


def _revocable(rows, *, ending=None):
    """Keep live sibling logins and never infer a binding from user identity."""
    # Batch server-only bindings without decoding or logging any browser data.
    keys = {row.pk: _key(row.token_hash) for row in rows}
    bindings = Session.objects.filter(expire_date__gt=timezone.now()).in_bulk(keys.values())
    parents = {}
    for pk, key in keys.items():
        binding = bindings[key].get_decoded() if key in bindings else {}
        if binding.get('issuer') != settings.GRAVITAS_OIDC_ISSUER:
            continue
        parent = binding.get('oidc_parent')
        if parent and re.fullmatch(r'[a-f0-9]{64}', binding.get('nextcloud_sid', '')):
            parents[pk] = parent
    live = set(Session.objects.filter(
        session_key__in=set(parents.values()), expire_date__gt=timezone.now(),
    ).values_list('session_key', flat=True))
    direct = [pk for pk, key in parents.items() if key == ending]
    return direct + [pk for pk, key in parents.items() if key != ending and key not in live]


def _next_batch(rows, scope, limit):
    """Keep renewed parents and repeatedly failing deliveries from blocking later rows."""
    # The timer starts a new process each time. Use the existing server-only
    # OIDC namespace for a short-lived cursor, never a browser login or grant.
    key = _key('nextcloud-logout-cursor:' + scope)
    cursor = Session.objects.filter(session_key=key).first()
    now = timezone.now()
    last = cursor.get_decoded().get('after') if cursor and cursor.expire_date > now else None
    ordered = rows.order_by('pk')
    batch = list((ordered.filter(pk__gt=last) if last else ordered)[:limit + 1])
    if not batch and last:
        batch = list(ordered[:limit + 1])
    if len(batch) > limit:
        Session.objects.update_or_create(session_key=key, defaults={
            'session_data': SessionStore().encode({'after': batch[limit - 1].pk}),
            'expire_date': now + timedelta(hours=1),
        })
    elif cursor:
        cursor.delete()
    return batch[:limit]


def retry_pending(limit=20, *, row_ids=None):
    if limit <= 0 or not enabled():
        return
    from .oidc_provider import _client_id

    if row_ids is None:
        # A naturally expired Core session emits no user_logged_out signal.
        # remember_hint grants one extra day for session-specific delivery.
        now = timezone.now()
        due = OIDCAccessToken.objects.filter(
            client_id=_client_id(), scope=SESSION, expires_at__gt=now,
            expires_at__lte=now + timedelta(days=1),
        )
        # Parents can disappear before their recorded expiry (e.g. rotation).
        # Walk a second bounded batch so live sessions cannot starve expiry work.
        future = OIDCAccessToken.objects.filter(
            client_id=_client_id(), scope=SESSION, expires_at__gt=now + timedelta(days=1),
        )
        batch = _next_batch(due, SESSION, limit) + _next_batch(future, 'early', limit)
        ids = _revocable(batch)
        if ids:
            OIDCAccessToken.objects.filter(pk__in=ids, client_id=_client_id(), scope=SESSION).update(scope=PENDING)
    pending = OIDCAccessToken.objects.filter(
        client_id=_client_id(), scope=PENDING, expires_at__gt=timezone.now(),
    )
    if row_ids is not None:
        # Attempt the initiating login before previously expired siblings.
        by_id = pending.filter(pk__in=row_ids[:limit]).in_bulk()
        pending = [by_id[pk] for pk in row_ids[:limit] if pk in by_id]
    else:
        pending = _next_batch(pending, PENDING, limit)
    for row in pending:
        _deliver(row)


@receiver(user_logged_out, dispatch_uid='gravitas_nextcloud_oidc_logout')
def queue_logout(sender, request, user, **kwargs):
    if not enabled() or user is None or not user.is_authenticated or request is None:
        return
    from .oidc_provider import _client_id

    current = getattr(request, 'session', None)
    if current is None or not current.session_key:
        return
    with transaction.atomic():
        parent = Session.objects.select_for_update().filter(session_key=current.session_key).first()
        if parent is None:
            return
        rows = OIDCAccessToken.objects.filter(
            user=user, client_id=_client_id(), scope=SESSION, expires_at__gt=timezone.now(),
        )
        ids = _revocable(rows, ending=current.session_key)
        rows.filter(pk__in=ids).update(scope=PENDING)
        # Match the token exchange's lock order. Invalidate the issuing session
        # before releasing the lock and sending logout events to Nextcloud.
        parent.delete()
        if ids:
            transaction.on_commit(lambda: retry_pending(limit=2, row_ids=ids), robust=True)
