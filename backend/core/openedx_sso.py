"""Login with the platform identity, separate from the course administration client."""

import re
import secrets
from urllib.parse import urlencode, urlsplit

from django.conf import settings
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .email_verification import is_email_verified
from .oidc_models import OIDCAccessToken
from .oidc_sessions import end_login, parent_session


def registration():
    stage = getattr(settings, "GRAVIQUEST_STAGING", False)
    site = "https://staging.graviquest.com" if stage else "https://graviquest.com"
    lms = "https://learn-staging.graviquest.com" if stage else "https://learn.graviquest.com"
    if stage and (
        not getattr(settings, "OPENEDX_STAGING_FEDERATION", False)
        or not getattr(settings, "OPENEDX_STAGING_QA_IDS", ())
        or not getattr(settings, "OPENEDX_STAGING_COURSE_KEYS", ())
        or settings.OPENEDX_CMS_URL != "https://studio-staging.graviquest.com"
        or settings.OPENEDX_INTERNAL_URL != lms or settings.OPENEDX_ENABLED
        or settings.OPENEDX_CLIENT_ID or settings.OPENEDX_CLIENT_SECRET
    ):
        return None
    secret = getattr(settings, "OPENEDX_OIDC_CLIENT_SECRET", "")
    if (
        (not stage and not settings.OPENEDX_ENABLED)
        or (stage and (not re.fullmatch(r"[A-Za-z0-9_-]{48,128}", secret)
                       or secret in {getattr(settings, "STAGING_RP_SECRET", ""),
                                     getattr(settings, "GRAVITAS_DISCOURSE_CONNECT_SECRET", "")}))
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
        "graviquest-openedx-staging" if stage else "graviquest-openedx",
        lms + "/auth/complete/oidc/",
        secret,
    )


def eligible(user):
    profile = getattr(user, "gravitas_community_profile", None)
    return bool(user.is_active and user.email and is_email_verified(user)
                and getattr(profile, "status", "active") == "active")


def allowed_learner(user):
    """Enforce the QA grant only for this RP. Core, Forum and cloud have separate policies."""
    if not getattr(settings, "GRAVIQUEST_STAGING", False):
        return True
    return bool(str(user.pk) in getattr(settings, "OPENEDX_STAGING_QA_IDS", ())
                and not user.is_staff and not user.is_superuser
                and re.fullmatch(r"workspace-staging-qa-[^@]+@example[.]test", user.email.lower()))


def staging_course(course, user):
    return (user is not None and user.is_authenticated and course.provider == "openedx"
            and course.openedx_course_key in getattr(settings, "OPENEDX_STAGING_COURSE_KEYS", ())
            and registration() and allowed_learner(user) and eligible(user))


def studio_url(course, user):
    if not getattr(settings, "GRAVIQUEST_STAGING", False):
        return course.openedx_studio_url
    if not staging_course(course, user):
        return ""
    return f"{settings.OPENEDX_CMS_URL}/course/{course.openedx_course_key}"


def claims(user):
    # No LMS roles, enrollment grants, staff flags or email-based account linkage.
    return {
        "sub": f"gravitas:{user.pk}",
        "preferred_username": f"gq_{user.pk}",
        "email": user.email,
        "name": user.get_full_name().strip() or f"GraviQuest {user.pk}",
    }


def launch_url(course, *, approved_url=None, user=None):
    if getattr(settings, "GRAVIQUEST_STAGING", False):
        if not staging_course(course, user):
            return ""
        # Never follow a legacy URL copied from a shared course or an editor-supplied host.
        approved_url = f"{settings.OPENEDX_LMS_URL}/courses/{course.openedx_course_key}/course/"
    if course.provider != "openedx" or not course.openedx_course_key:
        return course.openedx_course_url or ""
    key = course.openedx_course_key
    base = settings.OPENEDX_LMS_URL.rstrip("/")
    url = (
        approved_url
        if approved_url is not None
        else (course.openedx_course_url or f"{base}/courses/{key}/course/")
    )
    if not registration():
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
    if not token or not eligible(token.user) or not allowed_learner(token.user):
        return JsonResponse({"active": False})
    parent = parent_session(token.token_hash, token.user)
    if not parent:
        return JsonResponse({"active": False})
    if request.POST.get("scope") == "global_logout":
        end_login(token, parent)
        return JsonResponse({"active": False})
    if request.POST.get("scope") == "logout":
        token.expires_at = timezone.now()
        token.save(update_fields=["expires_at"])
        return JsonResponse({"active": False})
    return JsonResponse({"active": True, "sub": f"gravitas:{token.user_id}"})
