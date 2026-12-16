"""Publish a short-lived header presentation hint alongside the real session."""

import time

from django.conf import settings
from django.utils.cache import add_never_cache_headers
from django.utils.crypto import salted_hmac


COOKIE = '__Host-gq-session-ui'
MAX_AGE = 120


class PublicSessionMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        # SessionMiddleware runs outside this middleware. A flushed session
        # and a rotated key are already reflected on request.session here.
        if request.path != '/api/auth/me/' and not request.session.modified:
            return response
        authenticated = request.user.is_authenticated
        if not authenticated and request.path != '/api/auth/me/' and COOKIE not in request.COOKIES:
            return response
        if response.status_code >= 400:
            return response

        age = MAX_AGE
        if authenticated:
            age = max(0, min(age, request.session.get_expiry_age()))
        epoch = int(time.time()) + age
        # Only a session-specific UI identifier is exposed. It carries no
        # profile information and is never consumed by a server-side check.
        revision = salted_hmac(
            'graviquest-public-session-ui', request.session.session_key or '', algorithm='sha256'
        ).hexdigest()[:24] if authenticated else 'guest'
        expiry = {} if authenticated and request.session.get_expire_at_browser_close() else {'max_age': age}
        response.set_cookie(COOKIE, f'{revision}.{epoch}', secure=True, samesite=settings.SESSION_COOKIE_SAMESITE,
                            **expiry)
        add_never_cache_headers(response)
        return response
