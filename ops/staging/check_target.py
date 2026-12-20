"""Check the effective target before running any Django release operation."""
from pathlib import Path
import django

django.setup()

from django.conf import settings

database = settings.DATABASES['default']
target = (database['NAME'], database['USER'], database['HOST'], str(database['PORT']))
forum_url = getattr(settings, 'GRAVITAS_FORUM_URL', '')
openedx_keys = getattr(settings, 'OPENEDX_STAGING_COURSE_KEYS', frozenset())
forum_isolated = (
    forum_url == 'https://forum.graviquest.com'
    and not settings.GRAVITAS_DISCOURSE_CONNECT_SECRET
    and not settings.GRAVITAS_DISCOURSE_API_KEY
    and not settings.GRAVITAS_FORUM_MODERATION_TOKEN
    and not settings.READLY_OIDC_CLIENT_SECRET and not settings.OPENEDX_OIDC_CLIENT_SECRET
)
from core.annotation_forum import enabled
annotation_isolated = not settings.GRAVITAS_ANNOTATION_FORUM_ENABLED or enabled()
# Permit only the exact prior revision as a rollback target. Its isolated
# credentials must never be accepted by the shared Forum client.
if Path(settings.BASE_DIR).resolve() == Path('/opt/gravitas-workspace-staging/releases/5db27cf80ee95c6776cac9fdf5e75749cc6f6b4e/source/backend'):
    forum_isolated = forum_url in ('', 'https://forum-staging.graviquest.com')
    annotation_isolated = not settings.GRAVITAS_ANNOTATION_FORUM_ENABLED or forum_url == 'https://forum-staging.graviquest.com'
openedx_isolated = not settings.OPENEDX_ENABLED or (
    settings.OPENEDX_LMS_URL == 'https://learn.graviquest.com'
    and settings.OPENEDX_CMS_URL == 'https://studio.graviquest.com'
    and getattr(settings, 'OPENEDX_INTERNAL_URL', '') == 'https://learn.graviquest.com'
    and getattr(settings, 'OPENEDX_SERVICE_USERNAME', '') == 'gravitas_staging_bridge'
    and bool(openedx_keys)
    and all(key.startswith('course-v1:GraviQuestStaging+') for key in openedx_keys)
)
if (
    settings.PUBLIC_BASE_URL != 'https://staging.graviquest.com'
    or target != ('gravitas_workspace_staging', 'gravitas_workspace_staging', '127.0.0.1', '15432')
    or settings.NEXTCLOUD_INTERNAL_URL != 'http://127.0.0.1:18081'
    or settings.NEXTCLOUD_PUBLIC_URL != 'https://staging.graviquest.com/nextcloud'
    or settings.SESSION_COOKIE_NAME != 'gravitas_staging_sessionid'
    or settings.EMAIL_BACKEND != 'django.core.mail.backends.locmem.EmailBackend'
    or not forum_isolated
    or not annotation_isolated
    or not openedx_isolated
    or settings.GRAVITAS_TELEGRAM_BOT_TOKEN
    or any(getattr(settings, key, '') for key in (
        'CLOUDFLARE_AI_API_TOKEN', 'PULSAR_OPENAI_API_KEY', 'PULSAR_ANTHROPIC_API_KEY',
        'PULSAR_GEMINI_API_KEY', 'PULSAR_EMBEDDING_API_KEY',
    ))
):
    raise SystemExit('staging target or integration guard failed')
