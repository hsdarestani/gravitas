import logging

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand

from core.studio_native_retirement import process_next
from core.studio_storage import provision_next_team_folder


class Command(BaseCommand):
    help = 'Provision the next queued Workspace Studio Nextcloud Team Folder.'

    def handle(self, *args, **options):
        # The installed staging timer runs this entry point on each active release.
        # Keep the existing folder and retirement work independent of Inbox failures.
        if getattr(settings, 'STUDIO_REMINDERS_ON_WORKER', False):
            try:
                call_command('deliver_studio_reminders', stdout=self.stdout)
            except Exception:
                logging.getLogger(__name__).exception('Studio reminder sweep failed')
        if process_next():
            self.stdout.write('studio_team_folder=processed_retirement')
            return
        self.stdout.write('studio_team_folder=' + provision_next_team_folder())
