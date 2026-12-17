"""Staging-only end-to-end test of a real Nextcloud Markdown file event."""
import json
import time
import uuid

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from core import cloud, nextcloud_bridge
from core.models import ResearchProject, TopicEssayPublication, TopicEssayVersion
from core.canonical_models import TopicEssaySyncQueue
from core.topic_essay_sync import _dav_metadata, _dav_path
from core.topic_essay_render import render_essay


class Command(BaseCommand):
    help = 'Modify and restore one staging essay through Nextcloud WebDAV; verify event-driven publication latency.'

    def add_arguments(self, parser):
        parser.add_argument('--timeout', type=int, default=45)
        parser.add_argument('--max-latency-ms', type=int, default=5000)

    def handle(self, *args, **options):
        project_id = settings.TOPIC_01_RESEARCH_PROJECT_ID
        if project_id == 213:
            raise CommandError('This destructive acceptance test is forbidden on production.')
        if project_id not in (16, 17):
            raise CommandError(f'Unexpected staging project mapping: {project_id}')

        project = ResearchProject.objects.filter(pk=project_id, archived=False).select_related('owner').first()
        if not project:
            raise CommandError('The configured staging research project does not exist.')
        publication = TopicEssayPublication.objects.filter(project=project, depth='overview').first()
        if not publication:
            raise CommandError('No staging essay publication is available for the event test.')

        identity = nextcloud_bridge.ensure_user(project.owner)
        path = publication.source_path
        source_etag, _source_file_id = _dav_metadata(identity, project, path)
        dav_path = _dav_path(project, path)
        with cloud._request(
            'GET', cloud._dav_url(identity, dav_path), auth=cloud._auth(identity),
            expected={200}, headers={'If-Match': source_etag, 'Accept-Encoding': 'identity'},
        ) as response:
            original = response.content
        if not original:
            raise CommandError('The selected staging Markdown source is empty.')

        marker = f'<!-- gq-event-acceptance:{uuid.uuid4()} -->'.encode()
        baseline_versions = TopicEssayVersion.objects.filter(publication=publication).count()
        queue = TopicEssaySyncQueue.objects.filter(publication=publication).first()
        baseline_generation = queue.generation if queue else 0
        timeout = max(10, min(int(options['timeout']), 120))
        max_latency = max(1000, min(int(options['max_latency_ms']), 15000))

        def write_source(content):
            etag, _file_id = _dav_metadata(identity, project, path)
            with cloud._request(
                'PUT', cloud._dav_url(identity, dav_path), auth=cloud._auth(identity),
                expected={201, 204},
                headers={'If-Match': etag, 'Content-Type': 'text/markdown; charset=utf-8'},
                data=content,
            ):
                pass

        def wait_for(predicate, label):
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                publication.refresh_from_db()
                current = TopicEssaySyncQueue.objects.filter(publication=publication).first()
                if current and current.state == TopicEssaySyncQueue.State.FAILED:
                    raise CommandError(f'{label} failed validation: {current.last_error}')
                if current and predicate(current):
                    return current
                time.sleep(0.1)
            raise CommandError(f'Timed out waiting for {label}.')

        changed = original.rstrip(b'\r\n') + b'\n' + marker + b'\n'
        result = {}
        source_changed = False
        try:
            write_source(changed)
            source_changed = True
            job = wait_for(
                lambda current: current.generation > baseline_generation
                and current.processed_generation >= current.generation
                and current.state == TopicEssaySyncQueue.State.IDLE
                and marker.decode() in publication.markdown,
                'Nextcloud event publication',
            )
            _title, rendered = render_essay(publication.markdown, 'essay-overview')
            figure_count = rendered.count('ta-essay-figure--asset')
            if figure_count != 6:
                raise CommandError(f'Expected six rendered essay figures; found {figure_count}.')
            wide_count = rendered.count('ta-figure-wide')
            narrow_count = rendered.count('ta-figure-narrow')
            if wide_count != narrow_count or (wide_count + narrow_count) // 2 + rendered.count('<img') != 6:
                raise CommandError('Responsive SVG variants or JPG figure assets are incomplete.')
            if rendered.count('alt=') + rendered.count('aria-label=') < 6 or rendered.count('<figcaption') < 6:
                raise CommandError('One or more figures are missing accessible alt text or captions.')
            versions_after = TopicEssayVersion.objects.filter(publication=publication).count()
            latency_ms = job.last_latency_ms
            if versions_after <= baseline_versions:
                raise CommandError('The event did not create a new immutable publication version.')
            if latency_ms > max_latency:
                raise CommandError(f'Event-to-publication latency exceeded target: {latency_ms} ms.')
            result = {
                'project_id': project_id,
                'publication_id': publication.pk,
                'event_id': str(job.last_event_id or ''),
                'latency_ms': latency_ms,
                'max_latency_ms': max_latency,
                'versions_added': versions_after - baseline_versions,
                'rendered_figures': figure_count,
                'status': 'accepted',
            }
        finally:
            # Restore only if the file still contains our exact test bytes.
            # Never overwrite a concurrent editor's staging change.
            if source_changed:
                current_etag, _current_file_id = _dav_metadata(identity, project, path)
                with cloud._request(
                    'GET', cloud._dav_url(identity, dav_path), auth=cloud._auth(identity),
                    expected={200}, headers={'If-Match': current_etag, 'Accept-Encoding': 'identity'},
                ) as current_response:
                    current_content = current_response.content
                if current_content != changed:
                    raise CommandError('Staging essay changed concurrently; refusing to overwrite it during test cleanup.')
                write_source(original)
                wait_for(
                    lambda current: current.state == TopicEssaySyncQueue.State.IDLE
                    and current.processed_generation >= current.generation
                    and marker.decode() not in publication.markdown,
                    'staging source restoration',
                )

        self.stdout.write(json.dumps(result, sort_keys=True))
