from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from core import openedx_import_jobs


class Command(BaseCommand):
    help = 'Process one queued private staging OLX import and poll one actual Studio task.'

    def handle(self, *args, **options):
        if not getattr(settings, 'GRAVIQUEST_STAGING', False):
            raise CommandError('This worker may only run with isolated staging settings.')
        openedx_import_jobs.process_queued()
        openedx_import_jobs.process_statuses()
