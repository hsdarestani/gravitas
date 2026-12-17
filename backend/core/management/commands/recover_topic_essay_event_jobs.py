from django.core.management.base import BaseCommand
from core.topic_essay_sync import recover_pending_jobs


class Command(BaseCommand):
    help = 'Re-notify the event worker about durable essay jobs once during deployment.'

    def handle(self, *args, **options):
        count = recover_pending_jobs()
        self.stdout.write(f'topic_essay_event_jobs_notified={count}')
