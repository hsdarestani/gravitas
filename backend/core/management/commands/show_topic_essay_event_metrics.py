import json

from django.core.management.base import BaseCommand
from core.canonical_models import TopicEssaySyncQueue


class Command(BaseCommand):
    help = 'Show recent event-driven essay synchronization latency and failures.'

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=20)

    def handle(self, *args, **options):
        limit = max(1, min(int(options['limit']), 100))
        rows = TopicEssaySyncQueue.objects.select_related('publication').order_by('-updated_at')[:limit]
        data = [{
            'publication_id': row.publication_id,
            'depth': row.publication.depth,
            'state': row.state,
            'generation': row.generation,
            'processed_generation': row.processed_generation,
            'latency_ms': row.last_latency_ms,
            'completed_at': row.completed_at.isoformat() if row.completed_at else None,
            'last_error': row.last_error,
        } for row in rows]
        self.stdout.write(json.dumps(data, sort_keys=True))
