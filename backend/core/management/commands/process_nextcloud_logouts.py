from django.core.management.base import BaseCommand

from core.nextcloud_oidc_logout import retry_pending


class Command(BaseCommand):
    help = 'Retry pending session-scoped Nextcloud logout deliveries.'

    def handle(self, *args, **options):
        retry_pending()
