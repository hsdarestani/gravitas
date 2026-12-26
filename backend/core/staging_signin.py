"""One-way production login to explicitly linked existing staging accounts."""
import base64
import hashlib
import json
import re
import secrets
import time
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.contrib.auth import get_user_model, login, logout
from django.http import HttpResponseForbidden, HttpResponseRedirect
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

SITE = 'https://staging.graviquest.com'
ISSUER = 'https://graviquest.com/api/oidc'
CLIENT = 'gq-staging'
CALLBACK = SITE + '/api/auth/core/callback/'
START = '/api/auth/core/start/'
DENIED = 'GraviQuest sign-in unavailable. Return to /login?local=1 to use your staging login.'


def links():
    key = getattr(settings, 'STAGING_RP_SECRET', '')
    if (not getattr(settings, 'GRAVIQUEST_STAGING', False) or settings.PUBLIC_BASE_URL != SITE
            or settings.SESSION_COOKIE_DOMAIN or not settings.SESSION_COOKIE_SECURE
            or settings.SESSION_ENGINE != 'django.contrib.sessions.backends.db'
            or len(key) < 48 or key in (settings.SECRET_KEY, settings.GRAVITAS_OIDC_CLIENT_SECRET,
                                        settings.OPENEDX_OIDC_CLIENT_SECRET, settings.OPENEDX_CLIENT_SECRET,
                                        settings.GRAVITAS_DISCOURSE_CONNECT_SECRET)):
        return {}
    try:
        pairs = json.loads(settings.STAGING_RP_LINKS)
    except (ValueError, TypeError):
        return {}
    if not isinstance(pairs, list):
        return {}
    result = {}
    for pair in pairs:
        if not isinstance(pair, list) or len(pair) != 2:
            return {}
        sub, uid = pair
        if (not isinstance(sub, str) or not re.fullmatch(r'gravitas:[1-9][0-9]*', sub)
                or type(uid) is not int or uid <= 0 or uid in result.values() or sub in result):
            return {}
        result[sub] = uid
    return result


@require_GET
@never_cache
def start(request):
    if not links() or request.user.is_authenticated:
        return HttpResponseForbidden(DENIED)
    state, nonce, verifier = [secrets.token_urlsafe(48) for _ in range(3)]
    request.session['core_pending'] = [state, nonce, verifier, int(time.time())]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
    return HttpResponseRedirect(ISSUER + '/authorize/?' + urlencode(dict(
        client_id=CLIENT, redirect_uri=CALLBACK, response_type='code', scope='openid',
        state=state, nonce=nonce, code_challenge_method='S256', code_challenge=challenge)))


def fetch(path, **kw):
    response = requests.request('POST' if 'data' in kw else 'GET', ISSUER + path,
                                allow_redirects=False, timeout=(3, 5), **kw)
    if response.status_code != 200:
        raise ValueError('Provider rejected request')
    return response.json()


def active(token, sub):
    return fetch('/userinfo/', headers={'Authorization': 'Bearer ' + token}) == {'sub': sub}


def allowed(user):
    profile = getattr(user, 'gravitas_community_profile', None)
    from .email_verification import is_email_verified
    return (user.is_active and bool(user.email) and is_email_verified(user)
            and getattr(profile, 'status', 'active') == 'active')


@require_GET
@never_cache
def callback(request):
    pending = request.session.pop('core_pending', None)
    mapping = links()
    if not pending or request.user.is_authenticated or not mapping:
        return HttpResponseForbidden(DENIED)
    state, nonce, verifier, created = pending
    if (not 0 <= time.time() - created < 300 or len(request.GET.getlist('code')) != 1
            or request.GET.getlist('state') != [state] or 'error' in request.GET):
        return HttpResponseForbidden(DENIED)
    import jwt
    try:
        result = fetch('/token/', auth=(CLIENT, settings.STAGING_RP_SECRET), data={
            'grant_type':'authorization_code', 'redirect_uri':CALLBACK,
            'code_verifier':verifier, 'code':request.GET['code']})
        raw = result['id_token']
        key = jwt.PyJWKSet.from_dict(fetch('/jwks/'))[jwt.get_unverified_header(raw)['kid']]
        claims = jwt.decode(raw, key.key, algorithms=['RS256'], issuer=ISSUER, audience=CLIENT,
                            options={'require':['exp','iat','sub','nonce'], 'strict_aud':True})
        sub, token = claims['sub'], result['access_token']
        if claims['nonce'] != nonce or sub not in mapping or not active(token, sub):
            raise ValueError
        user = get_user_model().objects.get(pk=mapping[sub])
        if not allowed(user):
            raise ValueError
    except (requests.RequestException, jwt.PyJWTError, ValueError, TypeError, KeyError,
            get_user_model().DoesNotExist):
        return HttpResponseForbidden(DENIED)
    login(request, user, backend='django.contrib.auth.backends.ModelBackend')
    request.session['core_link'] = [sub, token, claims['exp'], int(time.time())]
    request.session.set_expiry(600)
    # A DiscourseConnect challenge is held by Django before the one-way
    # Core sign-in begins. Resume the signed challenge on the local server;
    # do not accept a browser-supplied return URL or use the public homepage.
    pending = request.session.get('forum_pending_sso') or request.session.get('pending_oidc')
    destination = '/api/forum/resume/' if pending else '/'
    response = HttpResponseRedirect(destination)
    response['Referrer-Policy'] = 'no-referrer'
    return response


def check_session(next_handler):
    def middleware(request):
        binding = request.session.get('core_link')
        if binding:
            sub, token, expiry, last = binding
            now = int(time.time())
            valid = (now < expiry and request.user.is_authenticated and allowed(request.user)
                     and links().get(sub) == request.user.pk)
            if valid and now - last >= 30:
                try:
                    valid = active(token, sub)
                except (requests.RequestException, ValueError):
                    valid = False
                if valid:
                    request.session['core_link'] = [sub, token, expiry, now]
            if not valid:
                logout(request)
        return next_handler(request)
    return middleware
