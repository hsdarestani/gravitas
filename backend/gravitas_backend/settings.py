import os
import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _csv_env(name, default):
    value = os.environ.get(name, '')
    if not value.strip():
        return list(default)
    return [item.strip() for item in value.split(',') if item.strip()]


SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', 'change-me-in-production')
# Optional, isolated Discourse integration. Blank means unavailable, never demo.
GRAVITAS_FORUM_URL = os.environ.get('GRAVITAS_FORUM_URL', '').rstrip('/')
GRAVITAS_FORUM_MODERATION_TOKEN = os.environ.get('GRAVITAS_FORUM_MODERATION_TOKEN', '')
GRAVITAS_DISCOURSE_CONNECT_SECRET = os.environ.get('GRAVITAS_DISCOURSE_CONNECT_SECRET', '')
GRAVITAS_DISCOURSE_API_KEY = os.environ.get('GRAVITAS_DISCOURSE_API_KEY', '')
GRAVITAS_DISCOURSE_API_USERNAME = os.environ.get('GRAVITAS_DISCOURSE_API_USERNAME', 'system')
DEBUG = os.environ.get('DJANGO_DEBUG', '0') == '1'
ALLOWED_HOSTS = _csv_env(
    'DJANGO_ALLOWED_HOSTS',
    ['graviquest.com', 'www.graviquest.com', '127.0.0.1', 'localhost'],
)
CSRF_TRUSTED_ORIGINS = _csv_env(
    'DJANGO_CSRF_TRUSTED_ORIGINS',
    ['https://graviquest.com', 'https://www.graviquest.com'],
)

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'core',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'core.public_session.PublicSessionMiddleware',
    'core.execution_history.ExecutionActorMiddleware',
    'core.studio_project_middleware.StudioProjectMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'gravitas_backend.urls'
WSGI_APPLICATION = 'gravitas_backend.wsgi.application'

TEMPLATES = [{
    'BACKEND': 'django.template.backends.django.DjangoTemplates',
    'DIRS': [],
    'APP_DIRS': True,
    'OPTIONS': {'context_processors': [
        'django.template.context_processors.request',
        'django.contrib.auth.context_processors.auth',
        'django.contrib.messages.context_processors.messages',
    ]},
}]

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': os.environ.get('DJANGO_DB_NAME', 'gravitas'),
        'USER': os.environ.get('DJANGO_DB_USER', 'gravitas'),
        'PASSWORD': os.environ.get('DJANGO_DB_PASSWORD', ''),
        'HOST': os.environ.get('DJANGO_DB_HOST', ''),
        'PORT': os.environ.get('DJANGO_DB_PORT', ''),
    }
}


def _json_map_env(name):
    """Operator-managed settings only; never constructed from request values."""
    try:
        obj = json.loads(os.environ.get(name) or '{}')
    except (TypeError, ValueError):
        return {}
    return obj if isinstance(obj, dict) else {}


GRAVITAS_PROJECT_GITHUB_TOKENS = _json_map_env('GRAVITAS_PROJECT_GITHUB_TOKENS_JSON')
GRAVITAS_PROJECT_GITHUB_ALLOWED_REPOS = _json_map_env('GRAVITAS_PROJECT_GITHUB_ALLOWED_REPOS_JSON')
GRAVITAS_PROJECT_DATABASE_ALIASES = _json_map_env('GRAVITAS_PROJECT_DATABASE_ALIASES_JSON')
GRAVITAS_PROJECT_DATABASE_DATASETS = _json_map_env('GRAVITAS_PROJECT_DATABASE_DATASETS_JSON')
GRAVITAS_PRIVATE_PULSAR_MERGE_ENABLED = os.environ.get('GRAVITAS_PRIVATE_PULSAR_MERGE_ENABLED', '0') == '1'
GRAVITAS_PRIVATE_PULSAR_MODEL = os.environ.get('GRAVITAS_PRIVATE_PULSAR_MODEL', '')
GRAVITAS_PRIVATE_PULSAR_PORT = int(os.environ.get('GRAVITAS_PRIVATE_PULSAR_PORT', '11434'))

# The operator must configure a dedicated read-only DB role on the remote
# server. This only opens a connection for SELECT 1 checks; no SQL surface is
# exposed to project members. SSL is mandatory for nonlocal connections.
for _name, _config in _json_map_env('GRAVITAS_PROJECT_REMOTE_DATABASES_JSON').items():
    if not (isinstance(_name, str) and _name.startswith('research_')
            and _name.replace('_', '').isalnum() and isinstance(_config, dict)):
        continue
    if not all(isinstance(_config.get(k), str) and _config.get(k)
               for k in ('NAME', 'USER', 'HOST', 'PASSWORD')):
        continue
    DATABASES[_name] = {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': _config['NAME'],
        'USER': _config['USER'],
        'PASSWORD': _config['PASSWORD'],
        'HOST': _config['HOST'],
        'PORT': str(_config.get('PORT') or '5432'),
        'OPTIONS': {'sslmode': 'verify-full' if _config.get('SSLROOTCERT') else 'require',
                    **({'sslrootcert': _config['SSLROOTCERT']} if _config.get('SSLROOTCERT') else {})},
        'CONN_MAX_AGE': 0,
    }

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator', 'OPTIONS': {'min_length': 10}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]
LANGUAGE_CODE = os.environ.get('DJANGO_LANGUAGE_CODE', 'en-us')
TIME_ZONE = os.environ.get('DJANGO_TIME_ZONE', 'UTC')
USE_I18N = True
USE_TZ = True
STATIC_URL = '/django-static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STORAGES = {
    'staticfiles': {
        'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage',
    }
}
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
SECURE_SSL_REDIRECT = not DEBUG
SECURE_HSTS_SECONDS = int(os.environ.get('DJANGO_SECURE_HSTS_SECONDS', '31536000')) if not DEBUG else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = False
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SAMESITE = 'Lax'
SESSION_COOKIE_NAME = os.environ.get('DJANGO_SESSION_COOKIE_NAME', 'sessionid')
CSRF_COOKIE_NAME = os.environ.get('DJANGO_CSRF_COOKIE_NAME', 'csrftoken')

EMAIL_BACKEND = os.environ.get(
    'DJANGO_EMAIL_BACKEND',
    'django.core.mail.backends.smtp.EmailBackend',
)
EMAIL_HOST = os.environ.get('EMAIL_HOST', 'smtp.strato.de')
EMAIL_PORT = int(os.environ.get('EMAIL_PORT', '465'))
EMAIL_USE_SSL = os.environ.get('EMAIL_USE_SSL', '1') == '1'
EMAIL_USE_TLS = False
EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', 'webmaster@gravitasplus.com')
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD', '')
DEFAULT_FROM_EMAIL = os.environ.get('DEFAULT_FROM_EMAIL', 'GraviQuest <webmaster@gravitasplus.com>')
SERVER_EMAIL = DEFAULT_FROM_EMAIL
PUBLIC_BASE_URL = os.environ.get('PUBLIC_BASE_URL', 'https://graviquest.com').rstrip('/')
PASSWORD_RESET_TIMEOUT = int(os.environ.get('PASSWORD_RESET_TIMEOUT', '3600'))
GOOGLE_OAUTH_CLIENT_ID = os.environ.get('GOOGLE_OAUTH_CLIENT_ID', '')
GOOGLE_OAUTH_CLIENT_SECRET = os.environ.get('GOOGLE_OAUTH_CLIENT_SECRET', '')
GOOGLE_OAUTH_REDIRECT_URI = os.environ.get(
    'GOOGLE_OAUTH_REDIRECT_URI',
    f'{PUBLIC_BASE_URL}/api/auth/google/callback/',
)

GRAVITAS_DEFAULT_QUOTA_BYTES = int(os.environ.get('GRAVITAS_DEFAULT_QUOTA_BYTES', str(5 * 1024 ** 3)))
GRAVITAS_MAX_UPLOAD_BYTES = int(os.environ.get('GRAVITAS_MAX_UPLOAD_BYTES', str(250 * 1024 ** 2)))
TOPIC_MEDIA_ROOT = Path(os.environ.get('TOPIC_MEDIA_ROOT', '/var/lib/gravitas/topic-media'))
CORE_UPLOAD_ROOT = Path(os.environ.get('CORE_UPLOAD_ROOT', '/var/lib/gravitas/core-uploads'))
CONTENT_ATTACHMENT_MAX_BYTES = 10 * 1024 * 1024
CORE_ASSET_MAX_BYTES = int(os.environ.get('CORE_ASSET_MAX_BYTES', str(250 * 1024 ** 2)))
CORE_ASSET_NEXTCLOUD_MOUNTPOINT = os.environ.get('CORE_ASSET_NEXTCLOUD_MOUNTPOINT', 'Gravitas Assets')
CORE_ASSET_NEXTCLOUD_GROUP = os.environ.get('CORE_ASSET_NEXTCLOUD_GROUP', 'gravitas-core-assets')
LMS_MEDIA_ROOT = Path(os.environ.get('LMS_MEDIA_ROOT', '/var/lib/gravitas/lms-media'))
LMS_ASSET_MAX_BYTES = int(os.environ.get('LMS_ASSET_MAX_BYTES', str(500 * 1024 ** 2)))
LMS_ASSET_NEXTCLOUD_MOUNTPOINT = os.environ.get('LMS_ASSET_NEXTCLOUD_MOUNTPOINT', 'Gravitas Learning')
LMS_ASSET_NEXTCLOUD_GROUP = os.environ.get('LMS_ASSET_NEXTCLOUD_GROUP', 'gravitas-lms-assets')
LMS_JUPYTER_PUBLIC_URL = os.environ.get('LMS_JUPYTER_PUBLIC_URL', '').rstrip('/')
LMS_MATHEMATICA_PUBLIC_URL = os.environ.get('LMS_MATHEMATICA_PUBLIC_URL', '').rstrip('/')
LMS_JUPYTER_EXEC_URL = os.environ.get('LMS_JUPYTER_EXEC_URL', '').rstrip('/')
LMS_JUPYTER_EXEC_TOKEN = os.environ.get('LMS_JUPYTER_EXEC_TOKEN', '')
LMS_MATHEMATICA_EXEC_URL = os.environ.get('LMS_MATHEMATICA_EXEC_URL', '').rstrip('/')
LMS_MATHEMATICA_EXEC_TOKEN = os.environ.get('LMS_MATHEMATICA_EXEC_TOKEN', '')
LMS_LINKEDIN_API_VERSION = os.environ.get('LMS_LINKEDIN_API_VERSION', '202609')
OPENEDX_ENABLED = os.environ.get('OPENEDX_ENABLED', '0') == '1'
OPENEDX_LMS_URL = os.environ.get('OPENEDX_LMS_URL', 'https://learn.graviquest.com').rstrip('/')
OPENEDX_CMS_URL = os.environ.get('OPENEDX_CMS_URL', 'https://studio.graviquest.com').rstrip('/')
OPENEDX_INTERNAL_URL = os.environ.get('OPENEDX_INTERNAL_URL', 'http://127.0.0.1:8181').rstrip('/')
OPENEDX_CLIENT_ID = os.environ.get('OPENEDX_CLIENT_ID', '')
OPENEDX_CLIENT_SECRET = os.environ.get('OPENEDX_CLIENT_SECRET', '')
OPENEDX_SERVICE_USERNAME = os.environ.get('OPENEDX_SERVICE_USERNAME', 'gravitas_bridge')
OPENEDX_TIMEOUT = int(os.environ.get('OPENEDX_TIMEOUT', '30'))
DATA_UPLOAD_MAX_MEMORY_SIZE = max(GRAVITAS_MAX_UPLOAD_BYTES, LMS_ASSET_MAX_BYTES) + (1024 * 1024)
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
NEXTCLOUD_INTERNAL_URL = os.environ.get('NEXTCLOUD_INTERNAL_URL', 'http://127.0.0.1:8081').rstrip('/')
NEXTCLOUD_PUBLIC_URL = os.environ.get('NEXTCLOUD_PUBLIC_URL', f'{PUBLIC_BASE_URL}/nextcloud').rstrip('/')
NEXTCLOUD_ADMIN_USER = os.environ.get('NEXTCLOUD_ADMIN_USER', '')
NEXTCLOUD_ADMIN_PASSWORD = os.environ.get('NEXTCLOUD_ADMIN_PASSWORD', '')
GRAVITAS_NEXTCLOUD_EVENT_SECRET = os.environ.get('GRAVITAS_NEXTCLOUD_EVENT_SECRET', '')
NEXTCLOUD_CONNECT_TIMEOUT = int(os.environ.get('NEXTCLOUD_CONNECT_TIMEOUT', '5'))
NEXTCLOUD_READ_TIMEOUT = int(os.environ.get('NEXTCLOUD_READ_TIMEOUT', '300'))
NEXTCLOUD_OIDC_LOGOUT_ENABLED = os.getenv('GQ_PRODUCTION_NEXTCLOUD_OIDC_LOGOUT_ENABLED') == '1'
NEXTCLOUD_OIDC_PROVIDER_ID = os.environ.get('NEXTCLOUD_OIDC_PROVIDER_ID', '')
GRAVITAS_OIDC_ISSUER = os.environ.get('GRAVITAS_OIDC_ISSUER', f'{PUBLIC_BASE_URL}/api/oidc').rstrip('/')
GRAVITAS_OIDC_CLIENT_ID = os.environ.get('GRAVITAS_OIDC_CLIENT_ID', 'gravitas-nextcloud')
GRAVITAS_OIDC_CLIENT_SECRET = os.environ.get('GRAVITAS_OIDC_CLIENT_SECRET', '')
GRAVITAS_OIDC_PRIVATE_KEY_B64 = os.environ.get('GRAVITAS_OIDC_PRIVATE_KEY_B64', '')

CLOUDFLARE_AI_ACCOUNT_ID = os.environ.get('CLOUDFLARE_AI_ACCOUNT_ID', '')
CLOUDFLARE_AI_API_TOKEN = os.environ.get('CLOUDFLARE_AI_API_TOKEN', '')
CLOUDFLARE_AI_MODEL = os.environ.get('CLOUDFLARE_AI_MODEL', '@cf/meta/llama-3.3-70b-instruct-fp8-fast')
CLOUDFLARE_AI_TIMEOUT = int(os.environ.get('CLOUDFLARE_AI_TIMEOUT', '45'))
# Keep the existing public assistant active during the Core-only pilot.
GQ_PULSAR_V11_PILOT = os.environ.get('GQ_PULSAR_V11_PILOT', '0') == '1'
GQ_PULSAR_V11_PUBLIC = GQ_PULSAR_V11_PILOT and os.environ.get('GQ_PULSAR_V11_PUBLIC', '0') == '1'
GQ_PULSAR_OBSERVATIONS = GQ_PULSAR_V11_PILOT
GQ_PULSAR_CAPTURE_CONTENT = GQ_PULSAR_V11_PILOT and os.environ.get('GQ_PULSAR_CAPTURE_CONTENT', '0') == '1'
GQ_PULSAR_RETENTION_DAYS = os.environ.get('GQ_PULSAR_RETENTION_DAYS', '7')
GQ_PULSAR_DAILY_CALLS = max(1, min(160, int(os.environ.get('GQ_PULSAR_DAILY_CALLS', '40'))))
GQ_PULSAR_BURST_CALLS = max(1, min(8, int(os.environ.get('GQ_PULSAR_BURST_CALLS', '4'))))
GQ_PULSAR_CF_MODELS = {
    'fast': os.environ.get('GQ_PULSAR_CF_MODEL_FAST', '@cf/meta/llama-3.3-70b-instruct-fp8-fast'),
    'general': os.environ.get('GQ_PULSAR_CF_MODEL_GENERAL', '@cf/google/gemma-4-26b-a4b-it'),
    'deep': os.environ.get('GQ_PULSAR_CF_MODEL_DEEP', '@cf/google/gemma-4-26b-a4b-it'),
}
PULSAR_MODEL_FAST = os.environ.get('PULSAR_MODEL_FAST', '')
PULSAR_MODEL_GENERAL = os.environ.get('PULSAR_MODEL_GENERAL', '')
PULSAR_MODEL_DEEP = os.environ.get('PULSAR_MODEL_DEEP', '')
PULSAR_MODEL_FALLBACK = os.environ.get('PULSAR_MODEL_FALLBACK', '')
PULSAR_MODEL_PRICING_JSON = os.environ.get('PULSAR_MODEL_PRICING_JSON', '')
PULSAR_PROVIDER_ORDER = os.environ.get(
    'PULSAR_PROVIDER_ORDER',
    'cloudflare,openai,anthropic,gemini',
)
PULSAR_PROVIDER_FAST = os.environ.get('PULSAR_PROVIDER_FAST', '')
PULSAR_PROVIDER_GENERAL = os.environ.get('PULSAR_PROVIDER_GENERAL', '')
PULSAR_PROVIDER_DEEP = os.environ.get('PULSAR_PROVIDER_DEEP', '')

PULSAR_CLOUDFLARE_MODEL_FALLBACK = os.environ.get('PULSAR_CLOUDFLARE_MODEL_FALLBACK', '')

PULSAR_OPENAI_API_KEY = os.environ.get('PULSAR_OPENAI_API_KEY', '')
PULSAR_OPENAI_BASE_URL = os.environ.get('PULSAR_OPENAI_BASE_URL', 'https://api.openai.com/v1').rstrip('/')
PULSAR_OPENAI_TIMEOUT = int(os.environ.get('PULSAR_OPENAI_TIMEOUT', '45'))
PULSAR_OPENAI_MODEL_FAST = os.environ.get('PULSAR_OPENAI_MODEL_FAST', '')
PULSAR_OPENAI_MODEL_GENERAL = os.environ.get('PULSAR_OPENAI_MODEL_GENERAL', '')
PULSAR_OPENAI_MODEL_DEEP = os.environ.get('PULSAR_OPENAI_MODEL_DEEP', '')
PULSAR_OPENAI_MODEL_FALLBACK = os.environ.get('PULSAR_OPENAI_MODEL_FALLBACK', '')

PULSAR_ANTHROPIC_API_KEY = os.environ.get('PULSAR_ANTHROPIC_API_KEY', '')
PULSAR_ANTHROPIC_BASE_URL = os.environ.get('PULSAR_ANTHROPIC_BASE_URL', 'https://api.anthropic.com').rstrip('/')
PULSAR_ANTHROPIC_TIMEOUT = int(os.environ.get('PULSAR_ANTHROPIC_TIMEOUT', '45'))
PULSAR_ANTHROPIC_VERSION = os.environ.get('PULSAR_ANTHROPIC_VERSION', '2023-06-01')
PULSAR_ANTHROPIC_MODEL_FAST = os.environ.get('PULSAR_ANTHROPIC_MODEL_FAST', '')
PULSAR_ANTHROPIC_MODEL_GENERAL = os.environ.get('PULSAR_ANTHROPIC_MODEL_GENERAL', '')
PULSAR_ANTHROPIC_MODEL_DEEP = os.environ.get('PULSAR_ANTHROPIC_MODEL_DEEP', '')
PULSAR_ANTHROPIC_MODEL_FALLBACK = os.environ.get('PULSAR_ANTHROPIC_MODEL_FALLBACK', '')

PULSAR_GEMINI_API_KEY = os.environ.get('PULSAR_GEMINI_API_KEY', '')
PULSAR_GEMINI_BASE_URL = os.environ.get(
    'PULSAR_GEMINI_BASE_URL',
    'https://generativelanguage.googleapis.com',
).rstrip('/')
PULSAR_GEMINI_TIMEOUT = int(os.environ.get('PULSAR_GEMINI_TIMEOUT', '45'))
PULSAR_GEMINI_MODEL_FAST = os.environ.get('PULSAR_GEMINI_MODEL_FAST', '')
PULSAR_GEMINI_MODEL_GENERAL = os.environ.get('PULSAR_GEMINI_MODEL_GENERAL', '')
PULSAR_GEMINI_MODEL_DEEP = os.environ.get('PULSAR_GEMINI_MODEL_DEEP', '')
PULSAR_GEMINI_MODEL_FALLBACK = os.environ.get('PULSAR_GEMINI_MODEL_FALLBACK', '')

PULSAR_SEMANTIC_ENABLED = os.environ.get('PULSAR_SEMANTIC_ENABLED', '0') == '1'
PULSAR_EMBEDDING_BASE_URL = os.environ.get(
    'PULSAR_EMBEDDING_BASE_URL',
    PULSAR_OPENAI_BASE_URL,
).rstrip('/')
PULSAR_EMBEDDING_API_KEY = os.environ.get(
    'PULSAR_EMBEDDING_API_KEY',
    PULSAR_OPENAI_API_KEY,
)
PULSAR_EMBEDDING_MODEL = os.environ.get('PULSAR_EMBEDDING_MODEL', '')
PULSAR_EMBEDDING_TIMEOUT = int(os.environ.get('PULSAR_EMBEDDING_TIMEOUT', '30'))
PULSAR_EMBEDDING_MAX_CHARS = int(os.environ.get('PULSAR_EMBEDDING_MAX_CHARS', '16000'))
PULSAR_SEMANTIC_MIN_SCORE = float(os.environ.get('PULSAR_SEMANTIC_MIN_SCORE', '0.25'))
PULSAR_DECISION_PROVIDER = os.environ.get('PULSAR_DECISION_PROVIDER', 'deterministic')
PULSAR_DECISION_MODEL = os.environ.get('PULSAR_DECISION_MODEL', '')
SYSTEM_ONE_BASE_URL = os.environ.get('SYSTEM_ONE_BASE_URL', 'https://system-one.dev/v1').rstrip('/')
SYSTEM_ONE_API_KEY = os.environ.get('SYSTEM_ONE_API_KEY', os.environ.get('JEV_API_KEY', ''))
PULSAR_DECISION_TIMEOUT = int(os.environ.get('PULSAR_DECISION_TIMEOUT', '12'))
PULSAR_DECISION_MIN_CONFIDENCE = float(
    os.environ.get('PULSAR_DECISION_MIN_CONFIDENCE', '0.55')
)

GRAVITAS_TELEGRAM_BOT_TOKEN = os.environ.get('GRAVITAS_TELEGRAM_BOT_TOKEN', '')
GRAVITAS_TELEGRAM_BOT_USERNAME = os.environ.get('GRAVITAS_TELEGRAM_BOT_USERNAME', '')
GRAVITAS_TELEGRAM_WEBHOOK_SECRET = os.environ.get('GRAVITAS_TELEGRAM_WEBHOOK_SECRET', '')
# Explicit manager target for Pulsar tasks that cannot be mapped to a Key Result.
GRAVITAS_PROJECT_MANAGER_EMAIL = os.environ.get('GRAVITAS_PROJECT_MANAGER_EMAIL', '')

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'production': {
            'format': '{asctime} {levelname} {name} {message}',
            'style': '{',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'production',
        },
    },
    'root': {
        'handlers': ['console'],
        'level': os.environ.get('DJANGO_LOG_LEVEL', 'INFO'),
    },
    'loggers': {
        'django.request': {
            'handlers': ['console'],
            'level': 'WARNING',
            'propagate': False,
        },
        'django.security': {
            'handlers': ['console'],
            'level': 'WARNING',
            'propagate': False,
        },
    },
}

# Reporting cadence follows the team's local work day, independent of server TZ.
GRAVITAS_DAILY_REPORT_TIMEZONE = os.environ.get('GRAVITAS_DAILY_REPORT_TIMEZONE', 'Asia/Tehran')
GRAVITAS_DAILY_REPORT_HOUR = int(os.environ.get('GRAVITAS_DAILY_REPORT_HOUR', '18'))
# Release gate: live DAV/ACL and cross-file recovery acceptance are still pending.
GRAVITAS_CANONICAL_ADOPTION_ENABLED = os.environ.get('GRAVITAS_CANONICAL_ADOPTION_ENABLED', 'false').lower() == 'true'

# Production Research Workspace project for the first public Topic.
TOPIC_01_RESEARCH_PROJECT_ID = int(os.environ.get('TOPIC_01_RESEARCH_PROJECT_ID', '213'))


# Separate feature switches keep application rollout independent of data import.
WORKSPACE_STUDIO_ENABLED = os.getenv('WORKSPACE_STUDIO_ENABLED', '1') == '1'
WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS = WORKSPACE_STUDIO_ENABLED and os.getenv('WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS') == '1'
WORKSPACE_STUDIO_CALENDAR_ENABLED = WORKSPACE_STUDIO_ENABLED and os.getenv('WORKSPACE_STUDIO_CALENDAR_ENABLED', '1') == '1'
GOOGLE_MEETINGS_CALENDAR_ID = os.getenv('GOOGLE_MEETINGS_CALENDAR_ID', '').strip()

OPENEDX_OIDC_CLIENT_SECRET = os.getenv('OPENEDX_OIDC_CLIENT_SECRET', '')
READLY_OIDC_CLIENT_SECRET = os.getenv('READLY_OIDC_CLIENT_SECRET', '')
STAGING_RP_SECRET = os.getenv('STAGING_RP_SECRET', '')
READLY_ALLOWED_CORE_IDS = frozenset(filter(None, os.getenv('READLY_ALLOWED_CORE_IDS', '').split(',')))

# Local, copy-only projection. No application deployment authority.
COPY_STAGING_URL = os.environ.get('COPY_STAGING_URL', 'https://staging.graviquest.com').rstrip('/')
COPY_PRODUCTION_URL = os.environ.get('COPY_PRODUCTION_URL', 'https://graviquest.com').rstrip('/')
RELEASE_CENTER_ENABLED = os.environ.get('GQ_COPY_STUDIO_ENABLED', '1') == '1'
GQ_PUBLISH_REVIEWED_COPY = os.environ.get('GQ_PUBLISH_REVIEWED_COPY', '1') == '1'

# Enable only after separately provisioning and validating the paired forum.
GRAVITAS_ANNOTATION_FORUM_ENABLED = os.getenv('GRAVITAS_ANNOTATION_FORUM_ENABLED') == '1'
GRAVITAS_ANNOTATION_FORUM_API_KEY = os.getenv('GRAVITAS_ANNOTATION_FORUM_API_KEY', '')
GRAVITAS_ANNOTATION_FORUM_WEBHOOK_SECRET = os.getenv('GRAVITAS_ANNOTATION_FORUM_WEBHOOK_SECRET', '')
