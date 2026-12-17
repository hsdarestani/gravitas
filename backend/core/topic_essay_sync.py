"""Event-triggered Nextcloud essay synchronization.

This module never scans Nextcloud. A native Nextcloud event is authenticated,
persisted, and coalesced per publication; PostgreSQL NOTIFY wakes the worker.
"""
import hashlib
import logging
import os
import tempfile
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from . import cloud, nextcloud_bridge
from .canonical_models import CanonicalFile, TopicEssayFileEvent, TopicEssaySyncQueue
from .canonical_projects import acl_object, object_for
from .models import ResearchProject, TopicEssayPublication
from .platform_access import can_edit, downloads_allowed
from .topic_essay_api import _source_markdown, read_essay_markdown
from .topic_essay_figures import prepare_asset_markdown
from .topic_essay_sources import SLOTS, SOURCE_DIRECTORY, shared_nextcloud_read, shared_nextcloud_reader
from .topic_essay_render import render_essay
from .topic_essay_versions import record_publication

logger = logging.getLogger(__name__)
MAX_SOURCE_PATH = 800
MAX_ASSET_BYTES = 10 * 1024 * 1024
EVENT_CHANNEL = 'topic_essay_sync'


class EssaySyncError(Exception):
    pass


def _clean_source_path(path):
    clean = PurePosixPath(str(path or ''))
    if (clean.is_absolute() or '..' in clean.parts or clean.suffix.lower() != '.md'
            or len(str(clean)) > MAX_SOURCE_PATH
            or not str(clean).startswith(SOURCE_DIRECTORY + '/')):
        raise EssaySyncError('invalid_essay_source_path')
    return str(clean)


def _dav_path(project, relative):
    return f'{cloud.project_mountpoint(project)}/{relative}'


def _dav_read(method, identity, project, relative, **kwargs):
    if shared_nextcloud_reader():
        return shared_nextcloud_read(method, relative, **kwargs)
    path = _dav_path(project, relative)
    return cloud._request(method, cloud._dav_url(identity, path), auth=cloud._auth(identity), **kwargs)


def _dav_metadata(identity, project, relative):
    with _dav_read(
        'PROPFIND', identity, project, relative,
        expected={207, 403, 404},
        headers={'Depth': '0', 'Content-Type': 'application/xml'},
        data=b'<d:propfind xmlns:d="DAV:" xmlns:oc="http://owncloud.org/ns"><d:prop><d:getetag/><d:resourcetype/><oc:fileid/></d:prop></d:propfind>',
    ) as response:
        if response.status_code == 403:
            raise EssaySyncError('nextcloud_source_forbidden')
        if response.status_code == 404:
            raise EssaySyncError('nextcloud_source_missing')
        try:
            root = ElementTree.fromstring(response.content)
        except ElementTree.ParseError as exc:
            raise EssaySyncError('nextcloud_invalid_dav_metadata') from exc
        if root.find('.//{DAV:}collection') is not None:
            raise EssaySyncError('nextcloud_source_is_folder')
        etag = (root.findtext('.//{DAV:}getetag') or '').strip()
        file_id = (root.findtext('.//{http://owncloud.org/ns}fileid') or '').strip()
        if not etag or len(etag) > 255:
            raise EssaySyncError('nextcloud_source_etag_missing')
        return etag, file_id


def _read_asset(identity, project, source_path, asset_relative):
    asset = PurePosixPath(asset_relative)
    if (asset.is_absolute() or '..' in asset.parts or len(asset.parts) != 2
            or asset.parts[0] != 'figures' or asset.suffix.lower() not in {'.svg', '.jpg'}):
        raise EssaySyncError('invalid_essay_figure_path')
    relative = str(PurePosixPath(source_path).parent / asset)
    if not shared_nextcloud_reader():
        canonical = CanonicalFile.objects.filter(project=project, path=relative).first()
        if canonical:
            obj = object_for(canonical) if not canonical.deleted else None
            if (not obj or not can_edit(project.owner, acl_object(obj))
                    or not downloads_allowed(obj)):
                raise EssaySyncError('essay_figure_access_required')

    etag, file_id = _dav_metadata(identity, project, relative)
    with _dav_read(
        'GET', identity, project, relative,
        expected={200, 403, 404, 412},
        headers={'If-Match': etag, 'Accept-Encoding': 'identity'},
        stream=True,
    ) as response:
        if response.status_code == 403:
            raise EssaySyncError('nextcloud_figure_forbidden')
        if response.status_code == 404:
            raise EssaySyncError('nextcloud_figure_missing')
        if response.status_code == 412 or response.headers.get('ETag') != etag:
            raise EssaySyncError('nextcloud_figure_changed_during_read')
        raw = bytearray()
        for chunk in response.iter_content(chunk_size=65536):
            raw.extend(chunk)
            if len(raw) > MAX_ASSET_BYTES:
                raise EssaySyncError('nextcloud_figure_too_large')
        if not raw:
            raise EssaySyncError('nextcloud_figure_empty')
        return bytes(raw), etag, file_id


def _publish_media(media):
    root = Path(settings.TOPIC_MEDIA_ROOT)
    root.mkdir(parents=True, exist_ok=True)
    for name, raw in media.items():
        target = root / name
        if target.exists():
            if target.read_bytes() != raw:
                raise EssaySyncError('topic_media_hash_collision')
            continue
        fd, temporary = tempfile.mkstemp(prefix='.essay-media-', dir=root)
        try:
            with os.fdopen(fd, 'wb') as handle:
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temporary, 0o644)
            try:
                os.link(temporary, target)
            except FileExistsError:
                if target.read_bytes() != raw:
                    raise EssaySyncError('topic_media_hash_collision')
        finally:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass


def _validate_snapshot(markdown, depth, asset_count):
    if not markdown.strip() or '\x00' in markdown:
        raise EssaySyncError('essay_markdown_required')
    _title, rendered = render_essay(markdown, f'essay-{depth}')
    if not rendered.strip():
        raise EssaySyncError('essay_empty_render')
    asset_figures = rendered.count('ta-essay-figure--asset')
    if asset_figures != asset_count:
        raise EssaySyncError('essay_figure_render_count_mismatch')
    if ('ta-figure-unavailable' in rendered or 'Asset-Wide:' in rendered
            or 'Asset-Narrow:' in rendered or 'Asset-Image:' in rendered):
        raise EssaySyncError('essay_figure_render_validation_failed')
    return rendered


def _resolve_source_path(publication, file_id):
    """Follow ordered rename events for the source node, never an asset node."""
    path = publication.source_path
    if not file_id:
        return path
    events = TopicEssayFileEvent.objects.filter(
        project_id=publication.project_id, file_id=file_id, event_type='renamed',
    ).order_by('occurred_at', 'received_at')
    for event in events:
        if event.source_path == path and event.target_path:
            try:
                path = _clean_source_path(event.target_path)
            except EssaySyncError:
                continue
    return path


def sync_publication(publication_id, *, source_file_id=''):
    publication = TopicEssayPublication.objects.select_related('project', 'project__owner').get(pk=publication_id)
    project = publication.project
    if (not project or project.archived or project.pk != settings.TOPIC_01_RESEARCH_PROJECT_ID
            or not downloads_allowed(project)):
        raise EssaySyncError('essay_project_not_syncable')
    path = _resolve_source_path(publication, source_file_id or publication.source_file_id)
    path = _clean_source_path(path)
    use_shared_source = bool(shared_nextcloud_reader())
    identity = None if use_shared_source else nextcloud_bridge.ensure_user(project.owner)
    event_file_id = source_file_id
    source_etag, source_file_id = _dav_metadata(identity, project, path)
    source_file_id = source_file_id or event_file_id
    if use_shared_source:
        with _dav_read('GET', identity, project, path, expected={200, 403, 404, 412},
                       headers={'If-Match': source_etag}, stream=True) as response:
            if response.status_code != 200 or response.headers.get('ETag') != source_etag:
                raise EssaySyncError('essay_source_changed_during_read')
            source = read_essay_markdown(response)
    else:
        source = _source_markdown(project, project.owner, path, source_etag)
    if source is None:
        raise EssaySyncError('essay_source_changed_during_read')

    def read_asset(asset_relative):
        return _read_asset(identity, project, path, asset_relative)

    prepared, manifest, media, asset_count = prepare_asset_markdown(source, read_asset)
    rendered = _validate_snapshot(prepared, publication.depth, asset_count)

    # Recheck the Markdown and every dependency after reading the complete bundle.
    if _dav_metadata(identity, project, path) != (source_etag, source_file_id):
        raise EssaySyncError('essay_source_changed_during_read')
    for relative, item in manifest.items():
        full_relative = str(PurePosixPath(path).parent / relative)
        if _dav_metadata(identity, project, full_relative) != (item['etag'], item.get('file_id', '')):
            raise EssaySyncError('essay_figure_changed_during_read')

    _publish_media(media)
    with transaction.atomic():
        locked_project = ResearchProject.objects.select_for_update().get(pk=project.pk, archived=False)
        current = TopicEssayPublication.objects.select_for_update().get(pk=publication_id)
        if current.project_id != locked_project.pk:
            raise EssaySyncError('essay_publication_binding_changed')
        content_changed = current.markdown != prepared
        assets_changed = current.asset_manifest != manifest
        path_changed = current.source_path != path
        now = timezone.now()
        if content_changed or assets_changed:
            changes = []
            if current.markdown != source:
                changes.append('Markdown')
            if assets_changed:
                changes.append('figure assets')
            if not changes:
                changes.append('publication snapshot')
            record_publication(
                current, depth=current.depth, project=locked_project, path=path,
                etag=source_etag, markdown=prepared, publisher=None,
                publisher_name='Nextcloud event synchronization',
                source_file_id=source_file_id, asset_manifest=manifest,
                change_note='Automatic Nextcloud event sync: ' + ' and '.join(changes),
            )
        else:
            current.source_path = path
            current.source_etag = source_etag
            current.source_file_id = source_file_id
            current.asset_manifest = manifest
            current.save(update_fields=['source_path', 'source_etag', 'source_file_id', 'asset_manifest'])
        current.sync_checked_at = now
        current.sync_error = ''
        current.save(update_fields=['sync_checked_at', 'sync_error'])

    # Public essay APIs are decorated with Django's never_cache; JPG figures
    # use SHA-256 content-addressed immutable URLs and SVGs are inlined in the
    # no-store publication response. There is no stale server-side essay cache
    # to purge, and no global cache flush is needed.
    return {'publication': publication_id, 'depth': publication.depth,
            'changed': content_changed or assets_changed, 'path_changed': path_changed,
            'figures': asset_count, 'rendered_bytes': len(rendered.encode('utf-8'))}


def _notify_job(queue_id):
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_notify(%s, %s)', [EVENT_CHANNEL, str(queue_id)])


def process_queue_item(queue_id):
    with transaction.atomic():
        job = TopicEssaySyncQueue.objects.select_for_update().select_related('publication').filter(pk=queue_id).first()
        if not job or job.state != TopicEssaySyncQueue.State.PENDING:
            return False
        generation = job.generation
        publication_id = job.publication_id
        file_id = job.source_file_id
        event_id = job.last_event_id
        job.state = TopicEssaySyncQueue.State.PROCESSING
        job.attempts += 1
        job.last_error = ''
        job.completed_at = None
        job.last_latency_ms = 0
        job.save(update_fields=['state', 'attempts', 'last_error', 'completed_at', 'last_latency_ms', 'updated_at'])

    result = None
    error_code = ''
    retryable = False
    for attempt in range(3):
        try:
            result = sync_publication(publication_id, source_file_id=file_id)
            break
        except EssaySyncError as exc:
            error_code = str(exc)[:160]
            retryable = error_code in {
                'essay_source_changed_during_read',
                'essay_figure_changed_during_read',
            }
            break
        except Exception as exc:
            error_code = type(exc).__name__[:160]
            retryable = True
            logger.warning('Transient essay event sync failure: queue=%s attempt=%s error=%s',
                           queue_id, attempt + 1, error_code)
            if attempt < 2:
                import time
                time.sleep(0.25 * (2 ** attempt))

    retry_after_commit = False
    with transaction.atomic():
        job = TopicEssaySyncQueue.objects.select_for_update().filter(pk=queue_id).first()
        if not job:
            return False
        if result is None:
            job.last_error = error_code or 'essay_sync_failed'
            if job.generation > generation:
                job.state = TopicEssaySyncQueue.State.PENDING
                _notify_job(job.pk)
            elif retryable and job.attempts < 4:
                job.state = TopicEssaySyncQueue.State.PENDING
                retry_after_commit = True
            else:
                job.state = TopicEssaySyncQueue.State.FAILED
            TopicEssayPublication.objects.filter(pk=publication_id).update(
                sync_checked_at=timezone.now(), sync_error=job.last_error,
            )
        else:
            job.processed_generation = max(job.processed_generation, generation)
            job.last_error = ''
            if job.generation == generation:
                event = TopicEssayFileEvent.objects.filter(pk=event_id).first() if event_id else None
                job.completed_at = timezone.now()
                job.last_latency_ms = max(0, int((job.completed_at - event.occurred_at).total_seconds() * 1000)) if event else 0
            TopicEssayPublication.objects.filter(pk=publication_id).update(
                sync_checked_at=timezone.now(), sync_error='',
            )
            if job.generation > generation:
                job.state = TopicEssaySyncQueue.State.PENDING
                _notify_job(job.pk)
            else:
                job.state = TopicEssaySyncQueue.State.IDLE
        attempts = job.attempts
        job.save(update_fields=[
            'processed_generation', 'state', 'last_error', 'completed_at', 'last_latency_ms', 'updated_at',
        ])
    if retry_after_commit:
        import time
        time.sleep(min(8, 2 ** max(0, attempts - 1)))
        _notify_job(queue_id)
    if result is None:
        logger.error('Nextcloud essay event sync failed: publication=%s queue=%s error=%s retry_scheduled=%s',
                     publication_id, queue_id, error_code, retry_after_commit)
    else:
        latency = TopicEssaySyncQueue.objects.filter(pk=queue_id).values_list('last_latency_ms', flat=True).first()
        logger.info('Nextcloud essay event sync complete: publication=%s queue=%s changed=%s figures=%s latency_ms=%s',
                    publication_id, queue_id, result['changed'], result['figures'], latency)
    return result is not None


def recover_pending_jobs():
    with transaction.atomic():
        TopicEssaySyncQueue.objects.filter(
            state=TopicEssaySyncQueue.State.PROCESSING,
        ).update(state=TopicEssaySyncQueue.State.PENDING)
        pending = list(TopicEssaySyncQueue.objects.filter(
            state=TopicEssaySyncQueue.State.PENDING,
        ).values_list('pk', flat=True))
        for queue_id in pending:
            _notify_job(queue_id)
    return len(pending)


def enqueue_unverified_publications(*, limit=100):
    """One-time event-worker bootstrap for existing publication rows.

    This is not a scanner or recurring schedule: deployment invokes it once
    after the event listener and worker are installed. Already-verified
    publications are left untouched; failed/unverified rows are queued through
    the same durable queue and LISTEN/NOTIFY path as native file events.
    """
    limit = max(1, min(int(limit), 500))
    publication_ids = list(
        TopicEssayPublication.objects.filter(
            project_id=settings.TOPIC_01_RESEARCH_PROJECT_ID, depth__in=SLOTS,
        ).filter(
            Q(sync_checked_at__isnull=True) | ~Q(sync_error='')
            | Q(depth='deep', asset_manifest={})
            | Q(depth='deep', markdown__startswith='```markdown'),
        ).order_by('pk').values_list('pk', flat=True)[:limit]
    )
    queued = []
    for publication_id in publication_ids:
        with transaction.atomic():
            publication = TopicEssayPublication.objects.select_for_update().get(
                pk=publication_id,
                project_id=settings.TOPIC_01_RESEARCH_PROJECT_ID,
            )
            job, _created = TopicEssaySyncQueue.objects.select_for_update().get_or_create(
                publication=publication,
            )
            job.generation += 1
            if job.state != TopicEssaySyncQueue.State.PROCESSING:
                job.state = TopicEssaySyncQueue.State.PENDING
            job.source_file_id = publication.source_file_id
            job.last_event_id = None
            job.attempts = 0
            job.last_error = ''
            job.completed_at = None
            job.last_latency_ms = 0
            job.save()
            _notify_job(job.pk)
            queued.append(job.pk)
    return queued
