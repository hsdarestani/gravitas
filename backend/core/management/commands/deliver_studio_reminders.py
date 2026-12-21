from django.conf import settings
from django.core.management.base import BaseCommand
from core.models import Workspace
from core.studio_reminders import deliver


class Command(BaseCommand):
    help = 'Deliver due Workspace Studio reminders to the existing Inbox.'

    def handle(self, **options):
        if settings.WORKSPACE_STUDIO_ENABLED:
            for workspace in Workspace.objects.filter(platform_profile__purpose='core', platform_profile__is_default=True):
                self.stdout.write(str(deliver(workspace)))
