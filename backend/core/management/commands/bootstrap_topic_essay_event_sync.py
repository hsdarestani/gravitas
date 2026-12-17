import json
import os
import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from core.canonical_models import TopicEssaySyncQueue
from core.topic_essay_sync import enqueue_unverified_publications


class Command(BaseCommand):
    help = 'One-time deployment bootstrap: enqueue only unverified essay publications through PostgreSQL notifications.'

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=100)
        parser.add_argument('--timeout', type=int, default=90)

    def handle(self, *args, **options):
        is_staging = os.environ.get('DJANGO_SETTINGS_MODULE', '').endswith('workspace_staging_settings')
        if is_staging and settings.TOPIC_01_RESEARCH_PROJECT_ID not in (16, 17):
            raise CommandError('Staging bootstrap must use the isolated GRV-000016 or GRV-000017 mapping.')
        if not is_staging and settings.TOPIC_01_RESEARCH_PROJECT_ID != 213:
            raise CommandError('Production bootstrap project mapping must be GRV-000213.')
        job_ids = enqueue_unverified_publications(limit=options['limit'])
        deadline = time.monotonic() + max(10, min(int(options['timeout']), 180))
        while job_ids and time.monotonic() < deadline:
            jobs = list(TopicEssaySyncQueue.objects.filter(pk__in=job_ids))
            failed = [job for job in jobs if job.state == TopicEssaySyncQueue.State.FAILED]
            if failed:
                details = ', '.join(f'{job.publication_id}:{job.last_error}' for job in failed)
                raise CommandError(f'Initial Nextcloud essay synchronization failed: {details}')
            if len(jobs) == len(job_ids) and all(
                job.state == TopicEssaySyncQueue.State.IDLE
                and job.processed_generation >= job.generation
                for job in jobs
            ):
                break
            time.sleep(0.2)
        else:
            if job_ids:
                raise CommandError('Timed out waiting for initial event-driven essay synchronization.')

        summary = {
            'project_id': settings.TOPIC_01_RESEARCH_PROJECT_ID,
            'queued': len(job_ids),
            'completed': len(job_ids),
            'status': 'ready',
        }
        self.stdout.write(json.dumps(summary, sort_keys=True))
