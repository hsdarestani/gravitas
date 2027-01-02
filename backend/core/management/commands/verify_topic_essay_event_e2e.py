"""Verify a native Nextcloud event using a private disposable publication."""
import re

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone

from core import cloud
from core.canonical_models import TopicEssayFileEvent, TopicEssaySyncQueue
from core.models import ResearchProject, TopicEssayPublication
from core.topic_essay_sources import SOURCE_DIRECTORY, shared_nextcloud_reader


class Command(BaseCommand):
    help = 'Prepare, verify or remove a private publication for a native Nextcloud test event.'

    def add_arguments(self, parser):
        parser.add_argument('action', choices=('prepare', 'write', 'verify', 'cleanup'))
        parser.add_argument('token')
        parser.add_argument('--production-fixture', action='store_true')

    def handle(self, *args, **options):
        project_id = settings.TOPIC_01_RESEARCH_PROJECT_ID
        production = options['production_fixture']
        database = connection.settings_dict['NAME']
        if production:
            if (database != 'gravitas' or project_id != 213
                    or settings.PUBLIC_BASE_URL != 'https://graviquest.com'
                    or settings.SETTINGS_MODULE != 'gravitas_backend.settings'):
                raise CommandError('The production fixture must use the canonical application and database.')
        elif (database != 'gravitas_workspace_staging' or project_id != 17
              or not shared_nextcloud_reader()):
            raise CommandError('This fixture requires the isolated staging database and shared reader.')

        token = options['token']
        if not re.fullmatch(r'[a-f0-9]{32}', token):
            raise CommandError('Invalid native event fixture token.')
        relative = f'{SOURCE_DIRECTORY}/gq-event-probe-{token}.md'
        fixture = TopicEssayPublication.objects.filter(
            depth='event-probe', project_id=project_id, source_path=relative,
        )
        events = TopicEssayFileEvent.objects.filter(project_id=project_id, source_path=relative)
        payload = f'# GraviQuest event fixture {token}\n\nNative Nextcloud event publication check.'
        if options['action'] == 'prepare':
            publication = TopicEssayPublication.objects.create(
                depth='event-probe', project_id=project_id, source_path=relative,
                markdown='# Awaiting Nextcloud fixture', published_at=timezone.now(),
            )
            self.stdout.write(str(publication.pk))
        elif options['action'] == 'write':
            if not production:
                raise CommandError('Staging cannot write to the shared Nextcloud source.')
            if not fixture.exists():
                raise CommandError('Prepare the production fixture before writing the source.')
            self._fixture_source(relative, payload, delete=False)
        elif options['action'] == 'cleanup':
            # Nextcloud delivers the delete event while handling the DAV
            # request. Let the receiver lock the fixture before cleanup.
            if production and fixture.exists():
                self._fixture_source(relative, payload, delete=True)
            with transaction.atomic():
                publication = fixture.select_for_update().first()
                if publication:
                    if (publication.published_by_id is not None
                            or publication.markdown.strip() not in {payload, '# Awaiting Nextcloud fixture'}):
                        raise CommandError('The fixture publication has unexpected content or authorship.')
                    versions = publication.versions.select_for_update()
                    if any(version.project_id != project_id or version.source_path != relative
                           or version.markdown.strip() != payload or version.published_by_id is not None
                           for version in versions):
                        raise CommandError('The fixture has a version that is not part of this test.')
                    versions.delete()
                    publication.delete()
                events.delete()
        else:
            publication = fixture.get()
            event = events.filter(event_type__in=['created', 'written']).order_by('occurred_at').first()
            if event is None:
                raise CommandError('No native Nextcloud write event reached this environment for the fixture.')
            if publication.markdown.strip() != payload:
                try:
                    error = publication.event_sync_queue.last_error
                except TopicEssaySyncQueue.DoesNotExist:
                    error = 'no targeted synchronization job'
                raise CommandError(f'Native event did not publish the fixture: {error}')
            latency = (publication.published_at - event.occurred_at).total_seconds() * 1000
            if latency < 0:
                raise CommandError('Invalid latency. Check Nextcloud and application host clocks.')
            environment = 'production' if production else 'staging'
            self.stdout.write(f'{environment}_native_event_to_publication_ms={round(latency)}')
            if production:
                self.stdout.write(f'production_native_event_id={event.pk}')
            if latency >= 5000:
                raise CommandError('Native event exceeded the 5000 ms publication target.')

    def _fixture_source(self, relative, payload, *, delete):
        project = ResearchProject.objects.select_related('owner').get(pk=213, archived=False)
        if cloud.project_mountpoint(project) != 'GRV-000213':
            raise CommandError('Unexpected Nextcloud mount for the production fixture.')
        identity = project.owner.gravitas_nextcloud
        auth = cloud._auth(identity)
        url = cloud._dav_url(identity, f'GRV-000213/{relative}')
        body = (payload + '\n').encode()
        if not delete:
            with cloud._request('PUT', url, auth=auth, expected={201},
                                headers={'If-None-Match': '*', 'Content-Type': 'text/markdown'},
                                data=body, allow_redirects=False):
                return

        with cloud._request('GET', url, auth=auth, expected={200, 404},
                            allow_redirects=False, stream=True) as response:
            if response.status_code == 404:
                return
            etag = response.headers.get('ETag')
            if not etag or response.raw.read(len(body) + 1) != body:
                raise CommandError('The fixture source changed and requires manual cleanup.')
        with cloud._request('DELETE', url, auth=auth, expected={204},
                            headers={'If-Match': etag}, allow_redirects=False):
            return
