"""Settings for the Workspace V2 team preview on staging.graviquest.com."""

import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured

from .settings import *  # noqa: F403


GRAVIQUEST_STAGING = True
RELEASE_CENTER_ENABLED = os.environ.get('GQ_STAGING_RELEASE_CENTER_ENABLED') == '1'
STAGING_HOST = 'staging.graviquest.com'
STAGING_ORIGIN = f'https://{STAGING_HOST}'
STAGING_STATE = Path('/var/lib/gravitas-workspace-staging')
PULSAR_STAGING_PUBLIC_ROOT = Path(__file__).resolve().parents[2] / '.staging-public'


def _required(name):
    value = os.environ.get(name)
    if not value or not value.strip():
        raise ImproperlyConfigured(f'Missing staging configuration: {name}')
    return value


def _staging_url(name, *, public):
    value = _required(name).rstrip('/')
    try:
        url = urlsplit(value)
        port = url.port
    except ValueError:
        raise ImproperlyConfigured(f'Invalid staging Nextcloud URL: {name}') from None
    if public:
        valid = ((url.netloc == STAGING_HOST and url.path == '/nextcloud')
                 or (url.netloc == 'cloud-staging.graviquest.com' and not url.path))
        valid = valid and url.scheme == 'https'
    else:
        valid = url.scheme in ('http', 'https') and (
            url.hostname == 'nextcloud-staging'
            or (url.hostname == '127.0.0.1' and port is not None and port != 8081)
            or (url.scheme == 'https' and url.netloc == 'cloud-staging.graviquest.com')
        )
    if not valid or url.username or url.password or url.query or url.fragment:
        raise ImproperlyConfigured(f'Invalid staging Nextcloud URL: {name}')
    return value


DATABASES = {'default': {
    'ENGINE': 'django.db.backends.postgresql',
    'NAME': 'gravitas_workspace_staging',
    'USER': 'gravitas_workspace_staging',
    'PASSWORD': _required('GQ_STAGING_DB_PASSWORD'),
    'HOST': _required('GQ_STAGING_DB_HOST'),
    'PORT': os.environ.get('GQ_STAGING_DB_PORT', '5432'),
}}
if DATABASES['default']['HOST'] not in ('127.0.0.1', 'postgres-staging'):
    raise ImproperlyConfigured('Staging PostgreSQL must use the local or isolated staging service.')

SECRET_KEY = _required('GQ_STAGING_SECRET_KEY')
DEBUG = False
ALLOWED_HOSTS = [STAGING_HOST]
CSRF_TRUSTED_ORIGINS = [STAGING_ORIGIN]
PUBLIC_BASE_URL = STAGING_ORIGIN
SESSION_COOKIE_NAME = 'gravitas_staging_sessionid'
CSRF_COOKIE_NAME = 'gravitas_staging_csrftoken'
SESSION_COOKIE_DOMAIN = None
CSRF_COOKIE_DOMAIN = None
WORKSPACE_STUDIO_ENABLED = os.environ.get('WORKSPACE_STUDIO_ENABLED') == '1'
WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS = WORKSPACE_STUDIO_ENABLED
GRAVITAS_CANONICAL_ADOPTION_ENABLED = WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS

CORE_UPLOAD_ROOT = STAGING_STATE / 'core-uploads'
TOPIC_MEDIA_ROOT = STAGING_STATE / 'topic-media'
LMS_MEDIA_ROOT = STAGING_STATE / 'lms-media'
NEXTCLOUD_INTERNAL_URL = _staging_url('GQ_STAGING_NEXTCLOUD_INTERNAL_URL', public=False)
NEXTCLOUD_PUBLIC_URL = _staging_url('GQ_STAGING_NEXTCLOUD_PUBLIC_URL', public=True)
NEXTCLOUD_OIDC_LOGOUT_ENABLED = os.environ.get('GQ_STAGING_NEXTCLOUD_OIDC_LOGOUT_ENABLED') == '1'
NEXTCLOUD_ADMIN_USER = _required('GQ_STAGING_NEXTCLOUD_ADMIN_USER')
NEXTCLOUD_ADMIN_PASSWORD = _required('GQ_STAGING_NEXTCLOUD_ADMIN_PASSWORD')
_shared_essay_username = os.environ.get('GQ_STAGING_SHARED_ESSAY_DAV_USER', '')
_shared_essay_password = os.environ.get('GQ_STAGING_SHARED_ESSAY_DAV_PASSWORD', '')
if bool(_shared_essay_username) != bool(_shared_essay_password):
    raise ImproperlyConfigured('Staging requires both shared essay DAV credentials.')
TOPIC_ESSAY_SHARED_NEXTCLOUD_READER = (
    (_shared_essay_username, _shared_essay_password) if _shared_essay_username else None
)
NEXTCLOUD_OIDC_PROVIDER_ID = _required('GQ_STAGING_NEXTCLOUD_OIDC_PROVIDER_ID')
if not NEXTCLOUD_OIDC_PROVIDER_ID.isdecimal() or int(NEXTCLOUD_OIDC_PROVIDER_ID) < 1:
    raise ImproperlyConfigured('Staging Nextcloud requires a numeric OIDC provider ID.')
GRAVITAS_OIDC_ISSUER = f'{STAGING_ORIGIN}/api/oidc'
GRAVITAS_OIDC_CLIENT_ID = 'gravitas-nextcloud-staging'
GRAVITAS_OIDC_CLIENT_SECRET = _required('GQ_STAGING_OIDC_CLIENT_SECRET')
GRAVITAS_OIDC_PRIVATE_KEY_B64 = _required('GQ_STAGING_OIDC_PRIVATE_KEY_B64')

# Readly has only a production instance. Do not register it on this issuer.
READLY_OIDC_CLIENT_SECRET = ''
# The shared course API is not a staging identity provider.
OPENEDX_OIDC_CLIENT_SECRET = os.getenv('GQ_STAGING_OPENEDX_OIDC_CLIENT_SECRET', '')
if OPENEDX_OIDC_CLIENT_SECRET == os.getenv('OPENEDX_OIDC_CLIENT_SECRET'):
    OPENEDX_OIDC_CLIENT_SECRET = ''

GOOGLE_OAUTH_CLIENT_ID = ''
GOOGLE_OAUTH_CLIENT_SECRET = ''
GOOGLE_CALENDAR_OAUTH_CLIENT_ID = os.environ.get('GQ_STAGING_GOOGLE_CALENDAR_CLIENT_ID', '').strip()
GOOGLE_CALENDAR_OAUTH_CLIENT_SECRET = os.environ.get('GQ_STAGING_GOOGLE_CALENDAR_CLIENT_SECRET', '').strip()
GOOGLE_CALENDAR_OAUTH_REDIRECT_URI = f'{STAGING_ORIGIN}/api/auth/google/callback/'
GOOGLE_MEETINGS_CALENDAR_ID = os.environ.get('GQ_STAGING_GOOGLE_MEETINGS_CALENDAR_ID', '').strip()
EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
GRAVITAS_TELEGRAM_BOT_TOKEN = ''
GRAVITAS_TELEGRAM_WEBHOOK_SECRET = ''
GRAVITAS_PROJECT_GITHUB_TOKENS = {}

# Staging never inherits a production Discourse destination or credential.
GRAVITAS_FORUM_URL = os.environ.get('GQ_STAGING_FORUM_URL', '').strip().rstrip('/')
if GRAVITAS_FORUM_URL and GRAVITAS_FORUM_URL != 'https://forum-staging.graviquest.com':
    raise ImproperlyConfigured('The staged forum must use the isolated forum hostname.')
GRAVITAS_DISCOURSE_CONNECT_SECRET = os.environ.get('GQ_STAGING_DISCOURSE_CONNECT_SECRET', '').strip()
GRAVITAS_DISCOURSE_API_KEY = os.environ.get('GQ_STAGING_DISCOURSE_LOGOUT_API_KEY', '').strip()
GRAVITAS_DISCOURSE_API_USERNAME = 'system'
GRAVITAS_FORUM_MODERATION_TOKEN = os.environ.get('GQ_STAGING_FORUM_MODERATION_TOKEN', '').strip()
GRAVITAS_ANNOTATION_FORUM_ENABLED = os.environ.get('GQ_STAGING_ANNOTATION_FORUM_ENABLED') == '1'
GRAVITAS_ANNOTATION_FORUM_API_KEY = os.environ.get('GQ_STAGING_ANNOTATION_FORUM_API_KEY', '').strip()
GRAVITAS_ANNOTATION_FORUM_WEBHOOK_SECRET = os.environ.get('GQ_STAGING_ANNOTATION_FORUM_WEBHOOK_SECRET', '').strip()
if GRAVITAS_ANNOTATION_FORUM_ENABLED and (
    not GRAVITAS_FORUM_URL or not GRAVITAS_ANNOTATION_FORUM_API_KEY
    or len(GRAVITAS_ANNOTATION_FORUM_WEBHOOK_SECRET) < 32 or len(GRAVITAS_DISCOURSE_CONNECT_SECRET) < 32
    or GRAVITAS_DISCOURSE_CONNECT_SECRET == GRAVITAS_ANNOTATION_FORUM_WEBHOOK_SECRET
):
    raise ImproperlyConfigured('Staging annotation sync requires independent Connect, webhook and API credentials.')
CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
                      'LOCATION': 'gravitas-workspace-staging'}}
MIDDLEWARE = [
    *MIDDLEWARE[:MIDDLEWARE.index('django.contrib.auth.middleware.AuthenticationMiddleware') + 1],
    'gravitas_backend.staging_metadata.staging_release_metadata',
    *MIDDLEWARE[MIDDLEWARE.index('django.contrib.auth.middleware.AuthenticationMiddleware') + 1:],
]
OPENEDX_ENABLED = os.environ.get('GQ_STAGING_OPENEDX_ENABLED') == '1'
OPENEDX_LMS_URL = 'https://learn.graviquest.com'
OPENEDX_CMS_URL = 'https://studio.graviquest.com'
OPENEDX_INTERNAL_URL = OPENEDX_LMS_URL
OPENEDX_CLIENT_ID = _required('GQ_STAGING_OPENEDX_CLIENT_ID') if OPENEDX_ENABLED else ''
OPENEDX_CLIENT_SECRET = _required('GQ_STAGING_OPENEDX_CLIENT_SECRET') if OPENEDX_ENABLED else ''
OPENEDX_SERVICE_USERNAME = 'gravitas_staging_bridge'
OPENEDX_STAGING_COURSE_KEYS = frozenset(
    key.strip() for key in _required('GQ_STAGING_OPENEDX_COURSE_KEYS').split(',') if key.strip()
) if OPENEDX_ENABLED else frozenset()
if OPENEDX_ENABLED and (
    not OPENEDX_STAGING_COURSE_KEYS
    or any(len(key) > 255 or not re.fullmatch(r'course-v1:GraviQuestStaging\+[A-Za-z0-9_.-]+\+[A-Za-z0-9_.-]+', key)
           for key in OPENEDX_STAGING_COURSE_KEYS)
):
    raise ImproperlyConfigured('GQ_STAGING_OPENEDX_COURSE_KEYS must contain approved GraviQuestStaging course keys.')
CLOUDFLARE_AI_ACCOUNT_ID = ''
CLOUDFLARE_AI_API_TOKEN = ''
PULSAR_OPENAI_API_KEY = ''
PULSAR_ANTHROPIC_API_KEY = ''
PULSAR_GEMINI_API_KEY = ''
PULSAR_EMBEDDING_API_KEY = ''
PULSAR_SEMANTIC_ENABLED = False
GRAVITAS_PRIVATE_PULSAR_MERGE_ENABLED = False
GRAVITAS_PROJECT_DATABASE_ALIASES = {}
GRAVITAS_PROJECT_DATABASE_DATASETS = {}

# External inference remains opt-in and is available only to the scoped public
# and Lab Controller lanes. Standard provider credentials above stay empty.
GQ_STAGING_PULSAR_ENABLED = os.environ.get('GQ_STAGING_PULSAR_ENABLED') == '1'
GQ_STAGING_PULSAR_GEMINI_KEY = os.environ.get('GQ_STAGING_PULSAR_GEMINI_KEY', '').strip()
GQ_STAGING_PULSAR_GEMINI_MODEL = os.environ.get('GQ_STAGING_PULSAR_GEMINI_MODEL', '').strip()
GQ_STAGING_PULSAR_DAILY_CALLS = max(1, min(160, int(os.environ.get('GQ_STAGING_PULSAR_DAILY_CALLS', '40'))))
PULSAR_GEMINI_MODEL_FALLBACK = ''

# Unified Cloudflare inference lane; deliberately separate from production
# credentials and from private Workspace surfaces.
GQ_STAGING_PULSAR_CF_WORKER_URL = 'https://graviquest-pulsar-staging.hsdf7rb.workers.dev/v1/run'
GQ_STAGING_PULSAR_CF_SIGNING_KEY = STAGING_STATE / 'pulsar-worker-signing.pem'
GQ_STAGING_PULSAR_CF_MODEL_FAST = os.environ.get('GQ_STAGING_PULSAR_CF_MODEL_FAST', '@cf/meta/llama-3.3-70b-instruct-fp8-fast').strip()
GQ_STAGING_PULSAR_CF_MODEL_GENERAL = os.environ.get('GQ_STAGING_PULSAR_CF_MODEL_GENERAL', '@cf/google/gemma-4-26b-a4b-it').strip()
GQ_STAGING_PULSAR_CF_MODEL_DEEP = os.environ.get('GQ_STAGING_PULSAR_CF_MODEL_DEEP', '@cf/google/gemma-4-26b-a4b-it').strip()
GQ_STAGING_PULSAR_CF_ALLOW_THIRD_PARTY = os.environ.get('GQ_STAGING_PULSAR_CF_ALLOW_THIRD_PARTY') == '1'
PULSAR_MODEL_FALLBACK = ''

GQ_PULSAR_OBSERVATIONS = True
# Store content only when the staging operator explicitly enables it.
GQ_PULSAR_CAPTURE_CONTENT = os.environ.get('GQ_PULSAR_CAPTURE_CONTENT') == '1'
GQ_PULSAR_RETENTION_DAYS = os.environ.get('GQ_PULSAR_RETENTION_DAYS', '7')

STUDIO_REMINDERS_ON_WORKER = True

STAGING_RP_SECRET = os.getenv('GQ_STAGING_RP_SECRET', '')
STAGING_RP_LINKS = os.getenv('GQ_STAGING_RP_LINKS', '[]')
MIDDLEWARE.insert(MIDDLEWARE.index('django.contrib.auth.middleware.AuthenticationMiddleware') + 1,
                  'core.staging_signin.check_session')
