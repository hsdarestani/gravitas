from django.core.management.base import BaseCommand

from core.studio_native_retirement import process_next
from core.studio_storage import provision_next_team_folder


class Command(BaseCommand):
    help = 'Provision the next queued Workspace Studio Nextcloud Team Folder.'

    def handle(self, *args, **options):
        if process_next():
            self.stdout.write('studio_team_folder=processed_retirement')
            return
        self.stdout.write('studio_team_folder=' + provision_next_team_folder())
