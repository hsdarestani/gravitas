"""Staging-only end-to-end test of a real Nextcloud Markdown file event."""
import re

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone

from core.canonical_models import TopicEssayFileEvent, TopicEssaySyncQueue
from core.models import TopicEssayPublication
from core.topic_essay_sources import SOURCE_DIRECTORY, shared_nextcloud_reader


class Command(BaseCommand):
    help = 'Prepare, verify or remove a private staging publication for a native Nextcloud test event.'

    def add_arguments(self, parser):
        parser.add_argument('action', choices=('prepare', 'verify', 'cleanup'))
        parser.add_argument('token')

    def handle(self, *args, **options):
        project_id = settings.TOPIC_01_RESEARCH_PROJECT_ID
        if (connection.settings_dict['NAME'] != 'gravitas_workspace_staging'
                or project_id != 17 or not shared_nextcloud_reader()):
            raise CommandError('This fixture requires the isolated staging database and shared reader.')

        token = options['token']
        if not re.fullmatch(r'[a-f0-9]{32}', token):
            raise CommandError('Invalid native event fixture token.')
        relative = f'{SOURCE_DIRECTORY}/gq-event-probe-{token}.md'
        fixture = TopicEssayPublication.objects.filter(
            depth='event-probe', project_id=project_id, source_path=relative,
        )
        events = TopicEssayFileEvent.objects.filter(project_id=project_id, source_path=relative)
        if options['action'] == 'prepare':
            publication = TopicEssayPublication.objects.create(
                depth='event-probe', project_id=project_id, source_path=relative,
                markdown='# Awaiting Nextcloud fixture', published_at=timezone.now(),
            )
            self.stdout.write(str(publication.pk))
        elif options['action'] == 'cleanup':
            with transaction.atomic():
                fixture.delete()
                events.delete()
        else:
            publication = fixture.get()
            event = events.filter(event_type__in=['created', 'written']).earliest('occurred_at')
            if publication.markdown.strip() != f'# GraviQuest event fixture {token}':
                try:
                    error = publication.event_sync_queue.last_error
                except TopicEssaySyncQueue.DoesNotExist:
                    error = 'no targeted synchronization job'
                raise CommandError(f'Native event did not publish the fixture: {error}')
            latency = (publication.published_at - event.occurred_at).total_seconds() * 1000
            if latency < 0:
                raise CommandError('Invalid latency. Check Nextcloud and application host clocks.')
            self.stdout.write(f'staging_native_event_to_publication_ms={round(latency)}')
            if latency >= 5000:
                raise CommandError('Native event exceeded the 5000 ms staging target.')
