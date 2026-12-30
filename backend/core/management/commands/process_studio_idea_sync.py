import json
from django.core.management.base import BaseCommand, CommandError
from core.studio_idea_sync import process_outbox

class Command(BaseCommand):
    help = 'Process durable Idea Bank synchronization outbox entries.'

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=50)

    def handle(self, *args, **options):
        limit = max(1, min(int(options['limit']), 500))
        result = process_outbox(limit=limit)
        self.stdout.write(json.dumps(result, sort_keys=True, default=str))
        if result.get('failed') and result.get('pending', 0) == 0:
            raise CommandError('Idea Bank synchronization has failed entries; inspect the visible sync state.')
