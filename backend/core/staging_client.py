"""Production issues only an opaque account reference to the staging site."""
from django.conf import settings
from django.contrib.auth.signals import user_logged_out
from django.dispatch import receiver
from django.utils import timezone
from .oidc_models import OIDCAccessToken, OIDCAuthorizationCode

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


@receiver(user_logged_out, dispatch_uid='staging_rp.revoke')
def revoke(sender, user, **kwargs):
    if user is not None and user.pk:
        now = timezone.now()
        OIDCAccessToken.objects.filter(client_id=CLIENT, user=user, expires_at__gt=now).update(expires_at=now)
        OIDCAuthorizationCode.objects.filter(client_id=CLIENT, user=user, used_at=None).update(used_at=now)
