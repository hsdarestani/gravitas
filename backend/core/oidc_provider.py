import base64
import binascii
import hashlib
import json
import re
import secrets
from datetime import timedelta
from urllib.parse import unquote, urlencode, urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.exceptions import ImproperlyConfigured
from django.db import DatabaseError, transaction
from django.http import HttpResponseRedirect, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from . import cloud, nextcloud_bridge, nextcloud_oidc_logout, openedx_sso, staging_client
from .layer_guards import require_research_or_core
from .oidc_sessions import bind, parent_session
from .oidc_models import OIDCAccessToken, OIDCAuthorizationCode
from .readly_access import registration, eligible as readly_eligible


def _b64url(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode('ascii')


def _hash_token(value):
    return hashlib.sha256(str(value).encode('utf-8')).hexdigest()


def _issuer():
    return str(getattr(settings, 'GRAVITAS_OIDC_ISSUER', '') or f'{settings.PUBLIC_BASE_URL}/api/oidc').rstrip('/')


def _client_id():
    return str(getattr(settings, 'GRAVITAS_OIDC_CLIENT_ID', '') or 'gravitas-nextcloud')


def _client_secret():
    return str(getattr(settings, 'GRAVITAS_OIDC_CLIENT_SECRET', '') or '')


def _private_key():
    encoded = str(getattr(settings, 'GRAVITAS_OIDC_PRIVATE_KEY_B64', '') or '').strip()
    if not encoded:
        raise RuntimeError('OIDC signing key is not configured')
    try:
        pem = base64.b64decode(encoded, validate=True)
        key = serialization.load_pem_private_key(pem, password=None)
    except Exception as exc:
        raise RuntimeError('OIDC signing key is invalid') from exc
    if not isinstance(key, rsa.RSAPrivateKey) or key.key_size < 2048:
        raise RuntimeError('OIDC signing key must be RSA 2048 bits or stronger')
    return key


def _jwk():
    public = _private_key().public_key()
    numbers = public.public_numbers()
    n = numbers.n.to_bytes((numbers.n.bit_length() + 7) // 8, 'big')
    e = numbers.e.to_bytes((numbers.e.bit_length() + 7) // 8, 'big')
    der = public.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    kid = hashlib.sha256(der).hexdigest()[:24]
    return {'kty': 'RSA', 'use': 'sig', 'alg': 'RS256', 'kid': kid, 'n': _b64url(n), 'e': _b64url(e)}


def _jwt(payload):
    jwk = _jwk()
    header = {'alg': 'RS256', 'typ': 'JWT', 'kid': jwk['kid']}
    encoded_header = _b64url(json.dumps(header, separators=(',', ':'), sort_keys=True).encode('utf-8'))
    encoded_payload = _b64url(json.dumps(payload, separators=(',', ':'), sort_keys=True).encode('utf-8'))
    signing_input = f'{encoded_header}.{encoded_payload}'.encode('ascii')
    signature = _private_key().sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    return f'{encoded_header}.{encoded_payload}.{_b64url(signature)}'


def _no_store(response):
    response['Cache-Control'] = 'no-store'
    response['Pragma'] = 'no-cache'
    return response


def _cloud_enabled():
    stage = getattr(settings, 'GRAVIQUEST_STAGING', False)
    origin = 'https://staging.graviquest.com' if stage else 'https://graviquest.com'
    cloud_host = 'https://cloud-staging.graviquest.com' if stage else 'https://cloud.graviquest.com'
    secret = _client_secret()
    return (settings.PUBLIC_BASE_URL.rstrip('/') == origin and _issuer() == origin + '/api/oidc'
            and settings.NEXTCLOUD_PUBLIC_URL.rstrip('/') in {cloud_host, origin + '/nextcloud'}
            and _client_id() == ('gravitas-nextcloud-staging' if stage else 'gravitas-nextcloud')
            and bool(secret) and secret not in {
                settings.SECRET_KEY, settings.READLY_OIDC_CLIENT_SECRET, settings.OPENEDX_CLIENT_SECRET,
                settings.OPENEDX_OIDC_CLIENT_SECRET, getattr(settings, 'STAGING_RP_SECRET', ''),
            })


def _cloud_allowed(user):
    from .layer_access import module_access
    from .layer_models import ModuleGrant
    return (module_access(user, ModuleGrant.Module.RESEARCH)
            or module_access(user, ModuleGrant.Module.CORE))


def _callback_urls():
    base = str(settings.NEXTCLOUD_PUBLIC_URL).rstrip('/')
    return {
        f'{base}/apps/user_oidc/code',
        f'{base}/index.php/apps/user_oidc/code',
    }


def _valid_redirect_uri(value):
    return str(value or '') in _callback_urls()


def _claims(user):
    identity = nextcloud_bridge.ensure_user(user)
    name = user.get_full_name().strip() or user.first_name or user.email or user.username
    return {
        'sub': f'gravitas:{user.pk}',
        'nextcloud_uid': identity.username,
        'preferred_username': identity.username,
        'name': name,
        'email': user.email,
    }


def _oauth_error(error, description, status=400):
    return _no_store(JsonResponse({'error': error, 'error_description': description}, status=status))


@require_GET
def oidc_discovery(request):
    issuer = _issuer()
    discovery = {
        'issuer': issuer,
        'authorization_endpoint': f'{issuer}/authorize/',
        'token_endpoint': f'{issuer}/token/',
        'userinfo_endpoint': f'{issuer}/userinfo/',
        'jwks_uri': f'{issuer}/jwks/',
        'response_types_supported': ['code'],
        'response_modes_supported': ['query'],
        'grant_types_supported': ['authorization_code'],
        'subject_types_supported': ['public'],
        'id_token_signing_alg_values_supported': ['RS256'],
        'scopes_supported': ['openid', 'profile', 'email'],
        'claims_supported': ['sub', 'name', 'email', 'preferred_username', 'nextcloud_uid'],
        'token_endpoint_auth_methods_supported': ['client_secret_basic', 'client_secret_post'],
        'code_challenge_methods_supported': ['S256'],
    }
    if nextcloud_oidc_logout.enabled():
        discovery.update(
            end_session_endpoint=f'{issuer}/end-session/',
            backchannel_logout_supported=True,
            backchannel_logout_session_supported=True,
        )
        discovery['claims_supported'].append('sid')
    return JsonResponse(discovery)


@require_GET
def oidc_jwks(request):
    try:
        key = _jwk()
    except RuntimeError:
        return _oauth_error('temporarily_unavailable', 'OIDC signing is not configured', 503)
    return _no_store(JsonResponse({'keys': [key]}))


@require_GET
def workspace_signin(request):
    targets = request.GET.getlist('target')
    target = targets[0] if len(targets) == 1 else ''
    path = target.split('?', 1)[0].split('#', 1)[0]
    if (not re.fullmatch(r'/(?:workspace(?:/[-a-zA-Z0-9_./]*)?|workspace-v2/?|api/workspace-v2/studio/)', path)
            or '..' in path.split('/') or len(target) > 1800 or '\\' in target
            or any(ord(c) < 32 for c in target)):
        return _oauth_error('invalid_request', 'Invalid workspace path')
    if request.user.is_authenticated:
        return _no_store(HttpResponseRedirect(target))
    return _continue_after_login(request)


def _continue_after_login(request):
    # Both password and Google sign-in finish at the existing resume endpoint.
    # Remember only a local route validated here, never a browser-provided next URL.
    target = request.get_full_path()
    if len(target) > 4096:
        return _oauth_error('invalid_request', 'Request too large')
    request.session.pop('forum_pending_sso', None)
    request.session['pending_oidc'] = [target, int(timezone.now().timestamp())]
    return _no_store(HttpResponseRedirect('/login?oidc_next=resume'))


@require_GET
def oidc_authorize(request):
    if any(len(values) != 1 for _, values in request.GET.lists()):
        return _oauth_error('invalid_request', 'Duplicate authorization parameters')
    client_id = str(request.GET.get('client_id') or '')
    redirect_uri = str(request.GET.get('redirect_uri') or '')
    response_type = str(request.GET.get('response_type') or '')
    scope = str(request.GET.get('scope') or 'openid')
    state = str(request.GET.get('state') or '')
    nonce = str(request.GET.get('nonce') or '')
    if not state or not nonce or len(nonce) > 300 or len(scope) > 300:
        return _oauth_error('invalid_request', 'Invalid state, nonce or scope')
    code_challenge = str(request.GET.get('code_challenge') or '')[:160]
    code_challenge_method = str(request.GET.get('code_challenge_method') or '')

    client = registration()
    readly = bool(client and client_id == client[0])
    lms = openedx_sso.registration()
    edx = bool(lms and client_id == lms[0])
    rp = staging_client.registration()
    staging = bool(rp and client_id == rp[0])
    if staging:
        client = rp
    if edx:
        client = lms
    if readly or edx or staging:
        scopes = ['openid'] if readly or staging else ['email', 'openid', 'profile']
        if (sorted(scope.split()) != scopes or not nonce or not state or code_challenge_method != 'S256'
                or not re.fullmatch(r'[A-Za-z0-9_-]{43}', code_challenge)):
            return _oauth_error('invalid_request', 'Expected registered scopes, state, nonce and S256 PKCE')
    elif client_id != _client_id() or not _cloud_enabled():
        return _oauth_error('unauthorized_client', 'Unknown OIDC client')
    if not (redirect_uri == client[1] if readly or edx or staging else _valid_redirect_uri(redirect_uri)):
        return _oauth_error('invalid_request', 'Invalid redirect URI')
    if response_type != 'code':
        return _oauth_error('unsupported_response_type', 'Only authorization code flow is supported')
    if 'openid' not in scope.split() or set(scope.split()) - {'openid', 'email', 'profile'}:
        return _oauth_error('invalid_scope', 'The openid scope is required')
    if (code_challenge or code_challenge_method) and (
            code_challenge_method != 'S256' or not re.fullmatch(r'[A-Za-z0-9_-]{43}', code_challenge)):
        return _oauth_error('invalid_request', 'Only PKCE S256 is supported')

    if not request.user.is_authenticated:
        return _continue_after_login(request)
    if edx and not openedx_sso.allowed_learner(request.user):
        return _oauth_error('access_denied', 'LMS membership required', 403)
    if readly and not readly_eligible(request.user):
        return _oauth_error('access_denied', 'Verified pilot membership required', 403)
    if not openedx_sso.eligible(request.user):
        return _oauth_error('access_denied', 'A verified, active account is required', 403)
    try:
        if not (readly or edx or staging):
            if not _cloud_allowed(request.user):
                return _oauth_error('access_denied', 'Research or Core access required', 403)
            nextcloud_bridge.ensure_user(request.user)
    except (cloud.CloudError, nextcloud_bridge.NextcloudBridgeError, ImproperlyConfigured, DatabaseError, ValueError, OSError):
        return _oauth_error('temporarily_unavailable', 'Could not provision the linked Nextcloud identity', 503)

    raw_code = secrets.token_urlsafe(48)
    grant = OIDCAuthorizationCode.objects.create(
        code_hash=_hash_token(raw_code),
        user=request.user,
        client_id=client_id,
        redirect_uri=redirect_uri,
        scope=scope[:300],
        nonce=nonce,
        code_challenge=code_challenge,
        expires_at=timezone.now() + timedelta(minutes=5),
    )
    bind(grant.code_hash, request.session.session_key, grant.expires_at)
    params = {'code': raw_code}
    if state:
        params['state'] = state
    separator = '&' if '?' in redirect_uri else '?'
    return _no_store(HttpResponseRedirect(redirect_uri + separator + urlencode(params)))


def _client_credentials(request):
    client_id = str(request.POST.get('client_id') or '')
    client_secret = str(request.POST.get('client_secret') or '')
    authorization = str(request.META.get('HTTP_AUTHORIZATION') or '')
    if authorization and (not authorization.lower().startswith('basic ') or client_secret):
        return '', ''
    if authorization:
        try:
            decoded = base64.b64decode(authorization[6:].strip(), validate=True).decode('utf-8')
            basic_id, basic_secret = decoded.split(':', 1)
            if client_id and client_id != basic_id:
                return '', ''
            client_id = basic_id
            client_secret = basic_secret
        except (ValueError, binascii.Error):
            return '', ''
    return client_id, client_secret


@csrf_exempt
@require_POST
@transaction.atomic
def oidc_token(request):
    if any(len(values) != 1 for _, values in request.POST.lists()):
        return _oauth_error('invalid_request', 'Duplicate token parameters')
    supplied_id, supplied_secret = _client_credentials(request)
    client = registration()
    readly = bool(client and supplied_id == client[0])
    lms = openedx_sso.registration()
    edx = bool(lms and supplied_id == lms[0])
    rp = staging_client.registration()
    staging = bool(rp and supplied_id == rp[0])
    if staging:
        client = rp
    if edx:
        client = lms
    configured_secret = client[2] if readly or edx or staging else _client_secret()
    if not configured_secret or (not (readly or edx or staging) and not _cloud_enabled()):
        return _oauth_error('temporarily_unavailable', 'OIDC client secret is not configured', 503)
    if (not (readly or edx or staging) and supplied_id != _client_id()) or not secrets.compare_digest(supplied_secret.encode(), configured_secret.encode()):
        response = _oauth_error('invalid_client', 'Client authentication failed', 401)
        response['WWW-Authenticate'] = 'Basic realm="GraviQuest OIDC"'
        return response
    if str(request.POST.get('grant_type') or '') != 'authorization_code':
        return _oauth_error('unsupported_grant_type', 'Only authorization_code is supported')

    raw_code = str(request.POST.get('code') or '')
    redirect_uri = str(request.POST.get('redirect_uri') or '')
    verifier = str(request.POST.get('code_verifier') or '')
    now = timezone.now()

    code = OIDCAuthorizationCode.objects.select_for_update().select_related('user').filter(code_hash=_hash_token(raw_code)).first()
    if not code or not code.user.is_active or code.used_at is not None or code.expires_at <= now:
        return _oauth_error('invalid_grant', 'Authorization code is invalid or expired')
    if code.client_id != supplied_id or code.redirect_uri != redirect_uri:
        return _oauth_error('invalid_grant', 'Authorization code does not match this request')
    if edx and not openedx_sso.allowed_learner(code.user):
        return _oauth_error('invalid_grant', 'Account no longer eligible')
    if readly and not readly_eligible(code.user):
        return _oauth_error('invalid_grant', 'Account no longer eligible')
    parent = parent_session(code.code_hash, code.user)
    if not parent or not openedx_sso.eligible(code.user):
        return _oauth_error('invalid_grant', 'Login no longer active')
    nextcloud_logout = not (readly or edx or staging) and nextcloud_oidc_logout.enabled()
    if nextcloud_logout:
        locked_parent = Session.objects.select_for_update().filter(
            session_key=parent.session_key, expire_date__gt=now,
        ).first()
        if locked_parent is None:
            return _oauth_error('invalid_grant', 'Login no longer active')
    if not (readly or edx or staging) and (not _valid_redirect_uri(redirect_uri) or not _cloud_allowed(code.user)):
        return _oauth_error('invalid_grant', 'Account no longer eligible')
    if (readly or edx or staging) and (redirect_uri != client[1] or not code.code_challenge or
                   not re.fullmatch(r'[A-Za-z0-9._~-]{43,128}', verifier)):
        return _oauth_error('invalid_grant', 'Invalid client exchange')
    if code.code_challenge:
        if not re.fullmatch(r'[A-Za-z0-9._~-]{43,128}', verifier):
            return _oauth_error('invalid_grant', 'PKCE verifier is required')
        challenge = _b64url(hashlib.sha256(verifier.encode('ascii')).digest())
        if not secrets.compare_digest(challenge, code.code_challenge):
            return _oauth_error('invalid_grant', 'PKCE verification failed')
    code.used_at = now
    code.save(update_fields=['used_at'])

    def issue(**kwargs):
        token = OIDCAccessToken.objects.create(**kwargs)
        bind(token.token_hash, parent.session_key, token.expires_at)

    access_token = secrets.token_urlsafe(48)
    expires_in = 600
    issue(
        token_hash=_hash_token(access_token),
        user=code.user,
        client_id=supplied_id,
        scope=code.scope,
        expires_at=now + timedelta(seconds=expires_in),
    )
    if staging:
        claims = {'sub': f'gravitas:{code.user_id}'}
    elif readly:
        session_id = secrets.token_hex(32)
        issue(token_hash=_hash_token(session_id), user=code.user,
            client_id=supplied_id, scope='readly_session', expires_at=now + timedelta(hours=12))
        claims = {'sub': f'gravitas:{code.user_id}', 'sid': session_id}
    elif edx:
        session_id = secrets.token_hex(32)
        issue(
            token_hash=_hash_token(session_id), user=code.user, client_id=supplied_id,
            scope='openedx_session', expires_at=now + timedelta(hours=12))
        claims = {**openedx_sso.claims(code.user), 'sid': session_id}
    else:
        claims = _claims(code.user)
        if nextcloud_logout:
            claims['sid'] = secrets.token_hex(32)
    claims.update({
        'iss': _issuer(),
        'aud': supplied_id,
        'iat': int(now.timestamp()),
        'exp': int((now + timedelta(seconds=expires_in)).timestamp()),
        'auth_time': int(code.created_at.timestamp()),
    })
    if code.nonce:
        claims['nonce'] = code.nonce
    try:
        id_token = _jwt(claims)
    except RuntimeError:
        transaction.set_rollback(True)
        return _oauth_error('temporarily_unavailable', 'OIDC signing is not configured', 503)

    if nextcloud_logout:
        nextcloud_oidc_logout.remember_hint(id_token, claims['sid'], code.user, supplied_id, locked_parent)

    return _no_store(JsonResponse({
        'access_token': access_token,
        'token_type': 'Bearer',
        'expires_in': expires_in,
        'scope': code.scope,
        'id_token': id_token,
    }))


@require_GET
def oidc_userinfo(request):
    authorization = str(request.META.get('HTTP_AUTHORIZATION') or '')
    if not authorization.lower().startswith('bearer '):
        response = _oauth_error('invalid_token', 'Bearer token required', 401)
        response['WWW-Authenticate'] = 'Bearer'
        return response
    raw = authorization[7:].strip()
    token = OIDCAccessToken.objects.select_related('user').filter(token_hash=_hash_token(raw)).first()
    if not token or token.scope in {
        'readly_session', 'openedx_session', nextcloud_oidc_logout.SESSION, nextcloud_oidc_logout.PENDING,
    } or token.expires_at <= timezone.now():
        return _oauth_error('invalid_token', 'Bearer token is invalid or expired', 401)
    if not parent_session(token.token_hash, token.user) or not openedx_sso.eligible(token.user):
        response = _oauth_error('invalid_token', 'Bearer token is invalid or expired', 401)
        response['WWW-Authenticate'] = 'Bearer error="invalid_token"'
        return response
    if token.client_id == staging_client.CLIENT:
        if not staging_client.registration() or not openedx_sso.eligible(token.user):
            return _oauth_error('invalid_token', 'Inactive account or client', 401)
        return _no_store(JsonResponse({'sub': f'gravitas:{token.user_id}'}))
    lms = openedx_sso.registration()
    if lms and token.client_id == lms[0] and openedx_sso.allowed_learner(token.user):
        return _no_store(JsonResponse(openedx_sso.claims(token.user)))
    readly = registration()
    if token.client_id != _client_id() and not (readly and token.client_id == readly[0] and readly_eligible(token.user)):
        return _oauth_error('invalid_token', 'Unknown or disabled client', 401)
    if token.client_id != _client_id():
        return _no_store(JsonResponse({'sub': f'gravitas:{token.user_id}'}))
    if not _cloud_enabled() or not _cloud_allowed(token.user):
        return _oauth_error('invalid_token', 'Cloud access unavailable', 401)
    return _no_store(JsonResponse(_claims(token.user)))


def _safe_nextcloud_target(value):
    base = urlsplit(settings.NEXTCLOUD_PUBLIC_URL)
    prefix = base.path.rstrip('/')
    default = prefix + '/index.php/apps/files/files'
    value = str(value or '').strip()
    try:
        parsed = urlsplit(value)
    except ValueError:
        return default
    if value.startswith('//'):
        return default
    if (parsed.scheme or parsed.netloc) and (parsed.scheme, parsed.netloc) != (base.scheme, base.netloc):
        return default
    path = parsed.path
    decoded = unquote(path)
    if (not path.startswith('/') or decoded.startswith('//') or '\\' in decoded
            or any(ord(c) < 32 for c in decoded) or '..' in decoded.split('/')):
        return default
    if prefix and path != prefix and not path.startswith(prefix + '/'):
        if parsed.netloc:
            return default
        path = prefix + path
    return parsed._replace(scheme='', netloc='', path=path).geturl()


@require_GET
def nextcloud_sso(request):
    if not request.user.is_authenticated:
        return _continue_after_login(request)
    return _launch_nextcloud(request)


@require_research_or_core
def _launch_nextcloud(request):
    if not openedx_sso.eligible(request.user):
        return _oauth_error('access_denied', 'A verified, active account is required', 403)
    provider_id = str(getattr(settings, 'NEXTCLOUD_OIDC_PROVIDER_ID', '') or '').strip()
    if not _cloud_enabled() or not provider_id.isdigit():
        return JsonResponse({'ok': False, 'error': 'nextcloud_sso_not_configured'}, status=503)
    try:
        nextcloud_bridge.ensure_user(request.user)
    except (cloud.CloudError, nextcloud_bridge.NextcloudBridgeError, ImproperlyConfigured, DatabaseError, ValueError, OSError):
        return JsonResponse({'ok': False, 'error': 'nextcloud_identity_unavailable'}, status=503)
    target = _safe_nextcloud_target(request.GET.get('next'))
    base = str(settings.NEXTCLOUD_PUBLIC_URL).rstrip('/')
    login_url = f'{base}/index.php/apps/user_oidc/login/{provider_id}?{urlencode({"redirectUrl": target})}'
    return _no_store(HttpResponseRedirect(login_url))
