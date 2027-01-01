"""Production issues only an opaque account reference to the staging site."""
from django.conf import settings

CLIENT = 'gq-staging'
CALLBACK = 'https://staging.graviquest.com/api/auth/core/callback/'


def registration():
    secret = getattr(settings, 'STAGING_RP_SECRET', '')
    if (getattr(settings, 'GRAVIQUEST_STAGING', False)
            or settings.PUBLIC_BASE_URL != 'https://graviquest.com'
            or settings.GRAVITAS_OIDC_ISSUER != 'https://graviquest.com/api/oidc'
            or len(secret) < 48 or settings.GRAVITAS_OIDC_CLIENT_ID == CLIENT
            or secret in {settings.SECRET_KEY, settings.GRAVITAS_OIDC_CLIENT_SECRET,
                          settings.READLY_OIDC_CLIENT_SECRET, settings.OPENEDX_OIDC_CLIENT_SECRET,
                          settings.OPENEDX_CLIENT_SECRET}):
        return None
    return CLIENT, CALLBACK, secret
