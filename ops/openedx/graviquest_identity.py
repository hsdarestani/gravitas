"""Install as graviquest_identity in the isolated Tutor LMS Python path."""

import re

import requests
from django.conf import settings
from django.contrib.auth import logout
from django.core.exceptions import ImproperlyConfigured, PermissionDenied
from django.http import HttpResponse
from social_core.backends.open_id_connect import OpenIdConnectAuth

SITES = {
    "learn.graviquest.com": ("https://graviquest.com/api/oidc", "graviquest-openedx"),
}
SESSION = "graviquest_oidc_session"


def configure(namespace, *, lms_host, issuer, client_id, secret):
    """Apply at the end of LMS production settings, after Tutor's overrides."""
    if (
        SITES.get(lms_host) != (issuer, client_id)
        or namespace["LMS_ROOT_URL"] != "https://" + lms_host
        or not re.fullmatch(r"[A-Za-z0-9_-]{48,128}", secret)
    ):
        raise ImproperlyConfigured("Unrecognized GraviQuest LMS identity configuration")
    if not namespace.get("ENABLE_THIRD_PARTY_AUTH"):
        raise ImproperlyConfigured(
            "Enable Tutor third-party auth before setting the backend"
        )
    backend = "social_core.backends.open_id_connect.OpenIdConnectAuth"
    others = list(namespace["AUTHENTICATION_BACKENDS"])
    secrets = dict(namespace.get("SOCIAL_AUTH_OAUTH_SECRETS", {}))
    if backend in others or "oidc" in secrets or namespace.get("SOCIAL_AUTH_OIDC_KEY"):
        raise ImproperlyConfigured("Refusing to replace an existing OpenID provider")
    steps = list(namespace["SOCIAL_AUTH_PIPELINE"])
    start = steps.index("social_core.pipeline.social_auth.social_user") + 1
    end = steps.index("social_core.pipeline.social_auth.associate_user") + 1
    if end <= start or any("associate_by_email" in step for step in steps[:start]):
        raise ImproperlyConfigured("Unexpected account linking pipeline")
    steps.insert(end, __name__ + ".bind_session")
    steps.insert(start, __name__ + ".protect_link")
    middleware = list(namespace["MIDDLEWARE"])
    auth = {
        "django.contrib.auth.middleware.AuthenticationMiddleware",
        "openedx.core.djangoapps.cache_toolbox.middleware.CacheBackedAuthenticationMiddleware",
    }
    positions = [i for i, item in enumerate(middleware) if item in auth]
    if len(positions) != 1:
        raise ImproperlyConfigured("Expected one supported LMS authentication middleware")
    pos = positions[0]
    middleware.insert(pos + 1, __name__ + ".SessionCheck")
    namespace.update(
        AUTHENTICATION_BACKENDS=[*others, backend],
        SOCIAL_AUTH_OAUTH_SECRETS={**secrets, "oidc": secret},
        SOCIAL_AUTH_OIDC_OIDC_ENDPOINT=issuer,
        SOCIAL_AUTH_OIDC_KEY=client_id,
        SOCIAL_AUTH_OIDC_USE_PKCE=True,
        SOCIAL_AUTH_OIDC_JWT_ALGORITHMS=["RS256"],
        SOCIAL_AUTH_PIPELINE=steps,
        MIDDLEWARE=middleware,
    )


def provision():
    """Called from LMS manage.py. Leave unrelated and previous provider rows intact."""
    from common.djangoapps.third_party_auth.models import OAuth2ProviderConfig
    from django.contrib.sites.models import Site
    from django.db import transaction
    from django.urls import reverse
    from django.http import HttpRequest

    host = settings.LMS_ROOT_URL.removeprefix("https://")
    if SITES.get(host) != (
        settings.SOCIAL_AUTH_OIDC_OIDC_ENDPOINT,
        settings.SOCIAL_AUTH_OIDC_KEY,
    ):
        raise ImproperlyConfigured("LMS host mismatch")
    for route, expected in [
        ("begin", "/auth/login/oidc/"),
        ("complete", "/auth/complete/oidc/"),
    ]:
        if reverse("social:" + route, kwargs={"backend": "oidc"}) != expected:
            raise ImproperlyConfigured("Unexpected social auth endpoint")
    with transaction.atomic():
        # Verawood resolves third-party providers by request host. Leave the
        # shared default and every other tenant unchanged.
        matches = list(Site.objects.select_for_update().filter(domain__iexact=host))
        if not matches:
            if OAuth2ProviderConfig.objects.filter(backend_name="oidc").exists():
                raise ImproperlyConfigured("Existing OpenID provider requires review")
            site = Site.objects.create(domain=host, name=host)
        elif len(matches) == 1 and matches[0].domain == host:
            site = matches[0]
        else:
            raise ImproperlyConfigured("Ambiguous LMS site")
        request = HttpRequest()
        request.META["HTTP_HOST"] = host
        Site.objects.clear_cache()
        if Site.objects.get_current(request).pk != site.pk:
            raise ImproperlyConfigured("Request did not resolve to the LMS site")
        values = dict(
            enabled=True,
            site=site,
            backend_name="oidc",
            name="GraviQuest",
            slug="graviquest",
            key=settings.SOCIAL_AUTH_OIDC_KEY,
            secret="",
            visible=True,
            skip_registration_form=True,
            skip_email_verification=False,
            skip_hinted_login_dialog=True,
            max_session_length=43200,
            other_settings="{}",
        )
        rows = OAuth2ProviderConfig.objects.filter(site=site, backend_name="oidc")
        existing = rows.order_by("-pk").first()
        if existing:
            if not all(
                getattr(existing, field) == value for field, value in values.items()
            ):
                raise ImproperlyConfigured(
                    "Existing OAuth configuration requires reconciliation"
                )
            return
        if OAuth2ProviderConfig.objects.filter(site=site, slug="graviquest").exists():
            raise ImproperlyConfigured("Conflicting GraviQuest provider")
        provider = OAuth2ProviderConfig(**values)
        provider.full_clean()
        provider.save()


def protect_link(backend, uid, details, user=None, social=None, **kwargs):
    if backend.name != "oidc":
        return
    if not isinstance(backend, OpenIdConnectAuth) or not re.fullmatch(
        r"gravitas:[1-9][0-9]*", uid
    ):
        raise PermissionDenied
    claims = backend.id_token or {}
    email = claims.get("email")
    if (
        not email
        or details.get("email") != email
        or claims.get("sub") != uid
        or claims.get("iss") != settings.SOCIAL_AUTH_OIDC_OIDC_ENDPOINT
        or claims.get("aud") != settings.SOCIAL_AUTH_OIDC_KEY
        or not re.fullmatch(r"[0-9a-f]{64}", claims.get("sid", ""))
    ):
        raise PermissionDenied
    if social is not None:
        if (
            not user
            or not user.is_active
            or social.user_id != user.pk
            or social.provider != "oidc"
            or social.uid != uid
        ):
            raise PermissionDenied
    elif user is not None:
        # Only an explicit link initiated inside an existing learner account.
        current = backend.strategy.request.user
        if (
            not current.is_authenticated
            or current.pk != user.pk
            or not user.is_active
            or user.is_staff
            or user.is_superuser
            or kwargs.get("auth_entry") != "account_settings"
        ):
            raise PermissionDenied
    else:
        raise PermissionDenied(
            "Sign in to your existing LMS account and link GraviQuest in Account Settings."
        )
    return {"gq_verified_session": (uid, claims["sid"])}


def bind_session(backend, user, social, gq_verified_session=None, **kwargs):
    if backend.name != "oidc":
        return
    if (
        not gq_verified_session
        or not social
        or not user
        or social.user_id != user.pk
        or social.uid != gq_verified_session[0]
        or social.provider != "oidc"
    ):
        raise PermissionDenied
    backend.strategy.session_set(SESSION, [user.pk, *gq_verified_session])


class SessionCheck:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        binding = request.session.get(SESSION)
        if not binding or not request.user.is_authenticated:
            return self.get_response(request)
        pk, subject, sid = binding
        if (
            request.user.pk != pk
            or request.get_host() not in SITES
            or (
                SITES[request.get_host()]
                != (
                    settings.SOCIAL_AUTH_OIDC_OIDC_ENDPOINT,
                    settings.SOCIAL_AUTH_OIDC_KEY,
                )
            )
        ):
            raise PermissionDenied
        ending = request.path.rstrip("/") == "/logout"
        if ending:
            # Let the native logout view enforce CSRF and end its own session
            # first. Never turn an arbitrary GET or a rejected POST into SLO.
            native = self.get_response(request)
            if (request.method != "POST" or not getattr(request, "csrf_processing_done", False)
                    or request.user.is_authenticated or native.status_code >= 400):
                return native
        try:
            response = requests.post(
                settings.SOCIAL_AUTH_OIDC_OIDC_ENDPOINT + "/openedx/",
                headers={
                    "Authorization": "Bearer "
                    + settings.SOCIAL_AUTH_OAUTH_SECRETS["oidc"]
                },
                data={"session": sid, "scope": "global_logout" if ending else "session"},
                allow_redirects=False,
                timeout=(2, 4),
            )
            if response.status_code != 200:
                raise ValueError("Provider unavailable")
            result = response.json()
            if not isinstance(result, dict):
                raise ValueError("Unexpected identity response")
        except (requests.RequestException, ValueError):
            return HttpResponse(
                "Cannot verify your GraviQuest session. Please retry.", status=503
            )
        if ending:
            if result.get("active") is not False:
                return HttpResponse("Central sign-out unconfirmed.", status=503)
            return native
        if (
            result.get("active") is not True or result.get("sub") != subject
        ):
            logout(request)
            return HttpResponse("Your GraviQuest session has ended.", status=401)
        return self.get_response(request)
