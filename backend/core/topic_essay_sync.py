"""Poll canonical Nextcloud essay sources and version validated public snapshots."""
import logging
import os
import re
import tempfile
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import cloud, nextcloud_bridge
from .canonical_models import CanonicalFile
from .canonical_projects import acl_object, object_for
from .models import ResearchProject, TopicEssayPublication
from .platform_access import can_edit, downloads_allowed
from .topic_essay_api import _source_markdown
from .topic_essay_figures import prepare_asset_markdown
from .topic_essay_sources import SOURCE_DIRECTORY
from .topic_essay_render import render_essay
from .topic_essay_versions import record_publication

logger = logging.getLogger(__name__)
MAX_SOURCE_PATH = 800
MAX_ASSET_BYTES = 10 * 1024 * 1024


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


def _etag(identity, project, relative):
    path = _dav_path(project, relative)
    with cloud._request(
        'PROPFIND', cloud._dav_url(identity, path), auth=cloud._auth(identity),
        expected={207, 403, 404},
        headers={'Depth': '0', 'Content-Type': 'application/xml'},
        data=b'<d:propfind xmlns:d="DAV:"><d:prop><d:getetag/><d:resourcetype/></d:prop></d:propfind>',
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
        if not etag or len(etag) > 255:
            raise EssaySyncError('nextcloud_source_etag_missing')
        return etag


def _read_asset(identity, project, source_path, asset_relative):
    asset = PurePosixPath(asset_relative)
    if (asset.is_absolute() or '..' in asset.parts or len(asset.parts) != 2
            or asset.parts[0] != 'figures' or asset.suffix.lower() not in {'.svg', '.jpg'}):
        raise EssaySyncError('invalid_essay_figure_path')
    relative = str(PurePosixPath(source_path).parent / asset)
    canonical = CanonicalFile.objects.filter(project=project, path=relative).first()
    if canonical:
        obj = object_for(canonical) if not canonical.deleted else None
        if (not obj or not can_edit(project.owner, acl_object(obj))
                or not downloads_allowed(obj)):
            raise EssaySyncError('essay_figure_access_required')

    etag = _etag(identity, project, relative)
    path = _dav_path(project, relative)
    with cloud._request(
        'GET', cloud._dav_url(identity, path), auth=cloud._auth(identity),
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
        return bytes(raw), etag, relative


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
    asset_figures = rendered.count('ta-essay-figure--asset')
    if asset_figures != asset_count:
        raise EssaySyncError('essay_figure_render_count_mismatch')
    if 'ta-figure-unavailable' in rendered or re.search(r'(?m)^Asset-(?:Wide|Narrow|Image):', rendered):
        raise EssaySyncError('essay_figure_render_validation_failed')
    return rendered


def sync_publication(publication_id):
    publication = TopicEssayPublication.objects.select_related('project', 'project__owner').get(pk=publication_id)
    project = publication.project
    if (not project or project.archived or project.pk != settings.TOPIC_01_RESEARCH_PROJECT_ID
            or not downloads_allowed(project)):
        raise EssaySyncError('essay_project_not_syncable')
    path = _clean_source_path(publication.source_path)
    identity = nextcloud_bridge.ensure_user(project.owner)
    source_etag = _etag(identity, project, path)
    source = _source_markdown(project, project.owner, path, source_etag)
    if source is None:
        raise EssaySyncError('essay_source_changed_during_read')

    def read_asset(asset_relative):
        raw, etag, _relative = _read_asset(identity, project, path, asset_relative)
        return raw, etag

    prepared, manifest, media, asset_count = prepare_asset_markdown(source, read_asset)
    rendered = _validate_snapshot(prepared, publication.depth, asset_count)

    # DAV has no multi-file transaction. Recheck every ETag so a mixed figure
    # set cannot be committed if an editor is replacing an asset concurrently.
    if _etag(identity, project, path) != source_etag:
        raise EssaySyncError('essay_source_changed_during_read')
    for relative, item in manifest.items():
        full_relative = str(PurePosixPath(path).parent / relative)
        if _etag(identity, project, full_relative) != item['etag']:
            raise EssaySyncError('essay_figure_changed_during_read')

    _publish_media(media)
    with transaction.atomic():
        locked_project = ResearchProject.objects.select_for_update().get(pk=project.pk, archived=False)
        current = TopicEssayPublication.objects.select_for_update().get(pk=publication_id)
        if current.project_id != locked_project.pk or current.source_path != path:
            raise EssaySyncError('essay_publication_binding_changed')
        content_changed = current.markdown != prepared
        source_changed = current.source_etag != source_etag
        assets_changed = current.asset_manifest != manifest
        now = timezone.now()
        if content_changed:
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
                publisher_name='Nextcloud synchronization',
                asset_manifest=manifest,
                change_note='Automatic Nextcloud sync: ' + ' and '.join(changes),
            )
        elif source_changed or assets_changed:
            current.source_etag = source_etag
            current.asset_manifest = manifest
            current.save(update_fields=['source_etag', 'asset_manifest'])
        current.sync_checked_at = now
        current.sync_error = ''
        current.save(update_fields=['sync_checked_at', 'sync_error'])
    return {'publication': publication_id, 'depth': publication.depth,
            'changed': content_changed, 'figures': asset_count,
            'rendered_bytes': len(rendered.encode('utf-8'))}


def sync_publications(*, limit=100):
    limit = max(1, min(int(limit), 500))
    ids = list(
        TopicEssayPublication.objects.filter(
            project_id=settings.TOPIC_01_RESEARCH_PROJECT_ID,
        ).order_by('pk').values_list('pk', flat=True)[:limit]
    )
    result = {'checked': 0, 'updated': 0, 'unchanged': 0, 'failed': 0, 'items': []}
    for publication_id in ids:
        result['checked'] += 1
        try:
            item = sync_publication(publication_id)
            result['updated' if item['changed'] else 'unchanged'] += 1
            result['items'].append(item)
        except Exception as exc:
            result['failed'] += 1
            code = str(exc) if isinstance(exc, EssaySyncError) else type(exc).__name__
            TopicEssayPublication.objects.filter(
                pk=publication_id, project_id=settings.TOPIC_01_RESEARCH_PROJECT_ID,
            ).update(sync_checked_at=timezone.now(), sync_error=code[:1000])
            logger.exception('Nextcloud essay synchronization failed: publication=%s project=%s error=%s',
                             publication_id, settings.TOPIC_01_RESEARCH_PROJECT_ID, code)
            result['items'].append({'publication': publication_id, 'error': code})
    return result
