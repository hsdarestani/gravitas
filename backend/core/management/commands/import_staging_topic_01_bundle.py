"""Import the supplied editorial bundle into the existing isolated staging Topic."""
import mimetypes
import os
import tempfile
from pathlib import Path, PurePosixPath

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from core import cloud, nextcloud_bridge
from core.canonical_models import CanonicalFile
from core.models import NextcloudIdentity, ResearchProject, TopicEssayPublication
from core.platform_access import downloads_allowed
from core.studio_storage import require_team_folder_ready
from core.topic_essay_api import _source_markdown
from core.topic_essay_bundle import digest, load_bundle
from core.topic_essay_render import render_essay
from core.topic_essay_sources import SOURCE_DIRECTORY, SOURCE_PATHS
from core.topic_essay_versions import record_publication


class Command(BaseCommand):
    help = 'Validate or import the two editorial essays on isolated staging only.'

    def add_arguments(self, parser):
        parser.add_argument('bundle')
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--repair-existing-project-space', action='store_true')
        for slot in ('overview', 'deep'):
            parser.add_argument(f'--replace-{slot}-sha', default='')

    def handle(self, *args, **opts):
        if (settings.SETTINGS_MODULE != 'gravitas_backend.workspace_staging_settings'
                or connection.settings_dict['NAME'] != 'gravitas_workspace_staging'
                or settings.PUBLIC_BASE_URL != 'https://staging.graviquest.com'):
            raise CommandError('Not the isolated staging application')
        if getattr(settings, 'TOPIC_ESSAY_SHARED_NEXTCLOUD_READER', None):
            raise CommandError('The shared Nextcloud essay source is read-only on staging.')
        project_id = settings.TOPIC_01_RESEARCH_PROJECT_ID
        if project_id not in {16, 17}:
            raise CommandError('Resolve the existing Topic 01 project mapping first')
        project = ResearchProject.objects.select_related('owner').get(pk=project_id, archived=False)
        if (not downloads_allowed(project) or not any(u.pk == project.owner_id
                for u in nextcloud_bridge.project_users(project))):
            raise CommandError('Project owner or download policy is restricted')
        if opts['repair_existing_project_space'] and not opts['apply']:
            raise CommandError('Repair requires explicit --apply')
        sources, assets, media = load_bundle(opts['bundle'])
        for slot, markdown in sources.items():
            _, rendered = render_essay(markdown, f'essay-{slot}')
            if 'ta-figure-unavailable' in rendered or 'Asset-Wide:' in rendered:
                raise CommandError('Figure validation failed')
        self.stdout.write(f'Validated {len(sources)} sources, {len(assets)} original assets, {len(media)} public JPGs.')
        # Only the existing normal project ACL reconciliation may repair access.
        require_team_folder_ready(project)
        if opts['repair_existing_project_space']:
            repair = nextcloud_bridge.ensure_project_space(project)
            if repair.get('warnings'):
                raise CommandError('Existing project ACL reconciliation incomplete')
        identity = NextcloudIdentity.objects.filter(user=project.owner).first()
        if not identity:
            raise CommandError('Existing project owner identity is unavailable')
        mount = cloud.project_mountpoint(project)
        if not cloud.path_exists(identity, mount):
            raise CommandError('Existing project mount inaccessible; reconcile its native ACL')
        auth = cloud._auth(identity)

        def read(relative):
            path = f'{mount}/{relative}'
            with cloud._request('GET', cloud._dav_url(identity, path), auth=auth,
                                expected={200, 404}, stream=True) as response:
                if response.status_code == 404:
                    return None
                raw = bytearray()
                for chunk in response.iter_content(chunk_size=65536):
                    raw.extend(chunk)
                    if len(raw) > 2 * 1024 * 1024:
                        raise CommandError('Existing file exceeds import bound')
                etag = response.headers.get('ETag', '')
                if not etag or len(etag) > 255:
                    raise CommandError('Existing file has no valid ETag')
                return bytes(raw), etag

        def write(relative, data, old, content_type):
            path = f'{mount}/{relative}'
            if old and old[0] == data:
                return
            cloud.make_folder(identity, str(PurePosixPath(path).parent))
            headers = {'Content-Type': content_type}
            headers.update({'If-Match': old[1]} if old else {'If-None-Match': '*'})
            with cloud._request('PUT', cloud._dav_url(identity, path), auth=auth,
                                expected={200, 201, 204, 412}, headers=headers, data=data) as response:
                if response.status_code == 412:
                    raise CommandError('Concurrent source change; revalidate before retrying')

        with transaction.atomic():
            locked = ResearchProject.objects.select_for_update().get(pk=project_id, archived=False)
            if not downloads_allowed(locked):
                raise CommandError('Project policy changed')
            existing = {row.depth: row for row in TopicEssayPublication.objects.select_for_update()
                        .filter(depth__in=sources)}
            prior = {}
            for slot, markdown in sources.items():
                source_path = SOURCE_PATHS[slot]
                row = existing.get(slot)
                if row and (row.project_id != project_id or row.source_path != source_path):
                    raise CommandError('Existing publication binding differs; no rebind')
                if CanonicalFile.objects.filter(project=project, path=source_path).exists():
                    raise CommandError('Canonical note must be edited with its existing editor, not overwritten')
                found = read(source_path)
                prior[slot] = found
                if found and found[0] != markdown.encode():
                    current_hash = digest(found[0])
                    self.stdout.write(f'{slot} existing source SHA256: {current_hash}')
                    if opts[f'replace_{slot}_sha'] != current_hash:
                        raise CommandError('Existing source differs; use the reviewed source hash to replace')
                if row and row.markdown != markdown:
                    old_hash = digest(row.markdown.encode())
                    self.stdout.write(f'{slot} existing publication SHA256: {old_hash}')
                    if opts[f'replace_{slot}_sha'] != old_hash:
                        raise CommandError('Existing published revision differs; review before replacing')
            asset_prior = {}
            for name, data in assets.items():
                path = f'{SOURCE_DIRECTORY}/{name}'
                if CanonicalFile.objects.filter(project=project, path=path).exists():
                    raise CommandError('Existing canonical attachment requires individual review')
                old = read(path)
                if old and old[0] != data:
                    raise CommandError(f'Existing asset differs: {name}; no overwrite')
                asset_prior[name] = old

            media_root = Path(settings.TOPIC_MEDIA_ROOT)
            for name, raw in media.items():
                target = media_root / name
                if target.exists() and target.read_bytes() != raw:
                    raise CommandError('Existing public media hash collision')
            if not opts['apply']:
                self.stdout.write('Dry run complete; nothing written.')
                return

            for name, raw in assets.items():
                write(f'{SOURCE_DIRECTORY}/{name}', raw, asset_prior[name],
                      mimetypes.guess_type(name)[0] or 'application/octet-stream')
            for name, raw in assets.items():
                current_asset = read(f'{SOURCE_DIRECTORY}/{name}')
                if not current_asset or current_asset[0] != raw:
                    raise CommandError(f'Asset readback failed: {name}')
            media_root.mkdir(parents=True, exist_ok=True)
            for name, raw in media.items():
                target = media_root / name
                # Publish a complete, immutable file atomically, never a partial image.
                fd, temp = tempfile.mkstemp(prefix='.essay-import-', dir=media_root)
                try:
                    with os.fdopen(fd, 'wb') as handle:
                        handle.write(raw)
                        handle.flush()
                        os.fsync(handle.fileno())
                    os.chmod(temp, 0o644)
                    try:
                        os.link(temp, target)
                    except FileExistsError:
                        if target.read_bytes() != raw:
                            raise CommandError('Concurrent media hash collision')
                finally:
                    os.unlink(temp)
            for slot, markdown in sources.items():
                path = SOURCE_PATHS[slot]
                data = markdown.encode()
                write(path, data, prior[slot], 'text/markdown; charset=utf-8')
                current = read(path)
                if not current or current[0] != data or _source_markdown(
                        project, project.owner, path, current[1]) != markdown:
                    raise CommandError('Canonical source readback failed')
                old = existing.get(slot)
                if old and old.markdown == markdown:
                    if old.source_etag != current[1]:
                        old.source_etag = current[1]
                        old.save(update_fields=['source_etag'])
                else:
                    record_publication(old, depth=slot, project=locked, path=path, etag=current[1],
                                       markdown=markdown, publisher=None,
                                       change_note='Import reviewed Topic 01 editorial figure bundle on staging')
            self.stdout.write('Both existing Topic 01 slots published with version history.')
