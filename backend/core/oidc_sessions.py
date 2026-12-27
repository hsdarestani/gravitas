"""Bind each grant to the local Django login that issued it.

Use expiring, server-only DB sessions. They contain no Django authentication
fields, are never cookies and are swept by clearsessions. No schema change
or process-local cache is needed. A deleted/rotated login invalidates all its
children, even on a different worker. Never put a Core cookie in an RP token.
"""
from django.conf import settings
from django.contrib.auth import HASH_SESSION_KEY, SESSION_KEY, logout
from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sessions.models import Session
from django.core.exceptions import ImproperlyConfigured
from django.http import HttpRequest
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac


def _key(digest):
    # A separate namespace from Django's alphanumeric browser session keys.
    return 'oidc:' + salted_hmac('gq.oidc.binding.v1', digest, algorithm='sha256').hexdigest()[:35]


def bind(digest, parent, expires, *, nextcloud_sid=None):
    if settings.SESSION_ENGINE != 'django.contrib.sessions.backends.db' or not parent:
        raise ImproperlyConfigured('OIDC requires a database-backed login')
    data = {'oidc_parent': parent, 'issuer': settings.GRAVITAS_OIDC_ISSUER}
    if nextcloud_sid is not None:
        data['nextcloud_sid'] = nextcloud_sid
    Session.objects.create(
        session_key=_key(digest),
        session_data=SessionStore().encode(data),
        expire_date=expires,
    )


def login_binding(digest):
    child = Session.objects.filter(session_key=_key(digest), expire_date__gt=timezone.now()).first()
    data = child.get_decoded() if child else {}
    return data if data.get('issuer') == settings.GRAVITAS_OIDC_ISSUER else {}


def parent_session(digest, user):
    if not user.is_active or settings.SESSION_ENGINE != 'django.contrib.sessions.backends.db':
        return None
    if getattr(getattr(user, 'gravitas_community_profile', None), 'status', 'active') != 'active':
        return None
    data = login_binding(digest)
    if not data.get('oidc_parent'):
        return None
    parent = SessionStore(session_key=data['oidc_parent'])
    if (parent.get(SESSION_KEY) != str(user.pk)
            or not constant_time_compare(parent.get(HASH_SESSION_KEY, ''), user.get_session_auth_hash())):
        return None
    return parent


def end_login(token, parent):
    # The RP has already authenticated its client and presented the bound sid.
    # Do not log out a browser cookie that happened to be sent to this endpoint.
    req = HttpRequest()
    req.session = parent
    req.user = token.user
    logout(req)
