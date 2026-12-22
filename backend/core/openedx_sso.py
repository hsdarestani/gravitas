"""Login with the platform identity, separate from the course administration client."""

import re
import secrets
from urllib.parse import urlencode, urlsplit

from django.conf import settings
from django.contrib.auth.signals import user_logged_out
from django.dispatch import receiver
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .email_verification import is_email_verified
from .oidc_models import OIDCAccessToken, OIDCAuthorizationCode


def registration():
    if getattr(settings, "GRAVIQUEST_STAGING", False):
        return None
    site = "https://graviquest.com"
    lms = "https://learn.graviquest.com"
    secret = getattr(settings, "OPENEDX_OIDC_CLIENT_SECRET", "")
    if (
        not settings.OPENEDX_ENABLED
        or settings.PUBLIC_BASE_URL.rstrip("/") != site
        or settings.GRAVITAS_OIDC_ISSUER.rstrip("/") != site + "/api/oidc"
        or settings.OPENEDX_LMS_URL.rstrip("/") != lms
        or len(secret) < 32
        or secret
        in {
            settings.SECRET_KEY,
            settings.GRAVITAS_OIDC_CLIENT_SECRET,
            settings.OPENEDX_CLIENT_SECRET,
            getattr(settings, "READLY_OIDC_CLIENT_SECRET", ""),
        }
    ):
        return None
    return (
        "graviquest-openedx",
        lms + "/auth/complete/oidc/",
        secret,
    )


def eligible(user):
    return bool(user.is_active and user.email and is_email_verified(user))


def claims(user):
    # No LMS roles, enrollment grants, staff flags or email-based account linkage.
    return {
        "sub": f"gravitas:{user.pk}",
        "preferred_username": f"gq_{user.pk}",
        "email": user.email,
        "name": user.get_full_name().strip() or f"GraviQuest {user.pk}",
    }


def launch_url(course, *, approved_url=None):
    if course.provider != "openedx" or not course.openedx_course_key:
        return course.openedx_course_url or ""
    key = course.openedx_course_key
    base = settings.OPENEDX_LMS_URL.rstrip("/")
    url = (
        approved_url
        if approved_url is not None
        else (course.openedx_course_url or f"{base}/courses/{key}/course/")
    )
    if getattr(settings, "GRAVIQUEST_STAGING", False):
        from .openedx_bridge import staging_course_allowed

        if base != "https://learn.graviquest.com" or not staging_course_allowed(key):
            return ""
        # Only the production issuer can sign identities for this LMS. Enable
        # the handoff once the native backend is installed and verified.
        if not getattr(settings, "SHARED_LMS_OIDC_READY", False):
            return f"{base}/courses/{key}/course/"
        url = f"{base}/courses/{key}/course/"
    elif not registration():
        return url
    # Use a relative target generated from the course key. Custom URLs never
    # become a redirect parameter, even when entered by an authorized editor.
    if not re.fullmatch(
        r"course-v1:[a-zA-Z0-9_.-]+[+][a-zA-Z0-9_.-]+[+][a-zA-Z0-9_.-]+", key
    ):
        return url
    target = urlsplit(url)
    if (
        target.scheme + "://" + target.netloc != base
        or target.query
        or target.fragment
        or target.path != f"/courses/{key}/course/"
    ):
        return url
    return (
        base
        + "/auth/login/oidc/?"
        + urlencode({"auth_entry": "login", "next": target.path})
    )


@receiver(user_logged_out, dispatch_uid="openedx.revoke")
def revoke(sender, user, **kwargs):
    if user is not None and (client := registration()):
        OIDCAccessToken.objects.filter(client_id=client[0], user=user).update(
            expires_at=timezone.now()
        )
        OIDCAuthorizationCode.objects.filter(
            client_id=client[0], user=user, used_at=None
        ).update(used_at=timezone.now())


@csrf_exempt
@never_cache
@require_POST
def session_status(request):
    from .oidc_provider import _hash_token

    client = registration()
    if not client or not secrets.compare_digest(
        request.headers.get("Authorization", "").encode(),
        ("Bearer " + client[2]).encode(),
    ):
        return JsonResponse({"error": "unauthorized_client"}, status=401)
    token = (
        OIDCAccessToken.objects.select_related("user")
        .filter(
            token_hash=_hash_token(request.POST.get("session", "")),
            client_id=client[0],
            scope="openedx_session",
            expires_at__gt=timezone.now(),
        )
        .first()
    )
    if not token or not eligible(token.user):
        return JsonResponse({"active": False})
    if request.POST.get("scope") == "logout":
        token.expires_at = timezone.now()
        token.save(update_fields=["expires_at"])
        return JsonResponse({"active": False})
    return JsonResponse({"active": True, "sub": f"gravitas:{token.user_id}"})
