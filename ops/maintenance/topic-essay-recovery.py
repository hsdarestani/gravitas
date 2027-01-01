"""One-time, scoped recovery of already public Topic 01 releases."""
import json
import os
import sys
from pathlib import PurePosixPath
from urllib.request import urlopen

import django
django.setup()
from django.conf import settings
from django.db import connection, transaction
from core.models import ResearchProject, TopicEssayPublication
from core.topic_essay_sources import SOURCE_PATHS

SLOTS = ('overview', 'deep')
STAGING_PROJECTS = {16: 'Research Topic 01', 17: 'Essay Topic 01'}

def stop(message):
    raise SystemExit(message)

def export():
    if settings.SETTINGS_MODULE != 'gravitas_backend.settings':
        stop('Unexpected production settings')
    from core.topic_essay_api import _public_essay

    with transaction.atomic():
        with connection.cursor() as c:
            c.execute('SHOW transaction_read_only')
            if c.fetchone()[0] != 'on':
                stop('Production connection is not read-only')
        rows = list(TopicEssayPublication.objects.filter(depth__in=SLOTS)
                    .select_related('project').order_by('depth'))
        if {row.depth for row in rows} != set(SLOTS) or len(rows) != 2 or any(
                not row.project_id or row.project_id != settings.TOPIC_01_RESEARCH_PROJECT_ID
                or row.source_path != SOURCE_PATHS[row.depth] or not row.markdown.strip()
                for row in rows):
            stop('Production approved snapshot differs from expected slots')
        rendered = {row.depth: _public_essay(row) for row in rows}
    with urlopen('https://graviquest.com/api/topics/answer-that-looked-right/essays/', timeout=15) as response:
        published = json.load(response)['essays']
    if any(not published.get(slot, {}).get('html') or any(
            published[slot].get(field) != rendered[slot][field] for field in ('title', 'html')) for slot in SLOTS):
        stop('Production snapshots do not match both public essays')
    print(json.dumps({'slots': {
        row.depth: {'path': row.source_path, 'markdown': row.markdown} for row in rows}}))

def recover(selection):
    if (settings.SETTINGS_MODULE != 'gravitas_backend.workspace_staging_settings'
            or connection.settings_dict['NAME'] != 'gravitas_workspace_staging'
            or settings.PUBLIC_BASE_URL != 'https://staging.graviquest.com'):
        stop('Not the isolated staging application')
    from core import cloud, nextcloud_bridge
    from core.canonical_models import CanonicalFile
    from core.models import NextcloudIdentity
    from core.platform_access import downloads_allowed
    from core.topic_essay_api import _source_markdown
    from core.topic_essay_versions import record_publication
    from core.studio_storage import require_team_folder_ready

    payload = json.load(sys.stdin)
    if set(payload['slots']) != set(SLOTS):
        stop('Invalid recovery payload')
    for slot in SLOTS:
        row = payload['slots'][slot]
        if (row['path'] != SOURCE_PATHS[slot] or not row['markdown'].strip()
                or len(row['markdown'].encode()) > 1024 * 1024 or '\x00' in row['markdown']):
            stop('Invalid approved publication')

    # Never overwrite an existing stage publication.
    existing = {row.depth: row for row in TopicEssayPublication.objects.all()}
    bound_ids = {row.project_id for row in existing.values()}
    candidates = {project.pk: project for project in ResearchProject.objects.filter(
        pk__in=STAGING_PROJECTS, archived=False,
    ).select_related('owner') if project.title == STAGING_PROJECTS[project.pk]}
    requested = set() if selection == 'auto' else {int(selection)}
    configured = settings.TOPIC_01_RESEARCH_PROJECT_ID
    if configured in STAGING_PROJECTS:
        requested.add(configured)
    if bound_ids or requested:
        target_ids = bound_ids | requested
        if len(target_ids) != 1 or not target_ids <= candidates.keys():
            stop('Existing staging project mapping conflicts with the requested recovery project')
    elif len(candidates) == 1:
        target_ids = set(candidates)
    else:
        target_ids = set()
        for candidate in candidates.values():
            if not downloads_allowed(candidate) or not any(
                    user.pk == candidate.owner_id for user in nextcloud_bridge.project_users(candidate)):
                continue
            identity = NextcloudIdentity.objects.filter(user=candidate.owner).first()
            if identity and any(cloud.path_exists(
                    identity, f'{cloud.project_mountpoint(candidate)}/{SOURCE_PATHS[slot]}') for slot in SLOTS):
                target_ids.add(candidate.pk)
        if len(target_ids) != 1:
            stop('Staging project mapping is ambiguous; confirm an existing Topic 01 project before retrying')
    expected_id = target_ids.pop()
    project = candidates[expected_id]
    if not downloads_allowed(project) or not any(user.pk == project.owner_id for user in nextcloud_bridge.project_users(project)):
        stop('Project owner or download policy is restricted')
    require_team_folder_ready(project)
    for slot, old in existing.items():
        if slot not in SLOTS or old.project_id != expected_id or old.source_path != SOURCE_PATHS[slot] or old.markdown != payload['slots'][slot]['markdown']:
            stop('Existing staging publications differ; no overwrite')
    print(f'staging_project_id={expected_id}', flush=True)
    identity = nextcloud_bridge.ensure_user(project.owner)
    mount = cloud.project_mountpoint(project)
    auth = cloud._auth(identity)

    def exists(path):
        with cloud._request('PROPFIND', cloud._dav_url(identity, path), auth=auth,
                            expected={207, 404}, headers={'Depth': '0'}) as response:
            return response.status_code == 207
    if not exists(mount):
        # Use the established project entitlement/Team Folder repair, not a new
        # storage architecture or a wider permission grant.
        result = nextcloud_bridge.ensure_project_space(project)
        if result.get('warnings') or not exists(mount):
            stop('Existing project native ACL could not be reconciled')
    def source_etag(path):
        with cloud._request('GET', cloud._dav_url(identity, path), auth=auth,
                expected={200, 404}, stream=True) as response:
            if response.status_code == 404:
                return None
            return response.headers.get('ETag', '')
    # Check every existing source before restoring missing ones.
    missing = []
    for slot in SLOTS:
        row = payload['slots'][slot]
        full = f"{mount}/{row['path']}"
        found = source_etag(full)
        if found is None:
            if CanonicalFile.objects.filter(project=project, path=row['path']).exists():
                stop('Existing canonical note has no available original and needs individual review')
            missing.append(slot)
        elif not found or len(found) > 255 or _source_markdown(
                project, project.owner, row['path'], found) != row['markdown']:
            stop(f'Existing staging Markdown differs: {slot}; not overwritten')
    for slot in missing:
        row = payload['slots'][slot]
        full = f"{mount}/{row['path']}"
        cloud.make_folder(identity, str(PurePosixPath(full).parent))
        with cloud._request('PUT', cloud._dav_url(identity, full), auth=auth,
                expected={201, 204, 412}, headers={'If-None-Match': '*', 'Content-Type': 'text/markdown; charset=utf-8'},
                data=row['markdown'].encode()) as response:
            if response.status_code == 412:
                stop('Concurrent source creation; retry without overwriting')
    sources = {}
    for slot in SLOTS:
        row = payload['slots'][slot]
        current = source_etag(f"{mount}/{row['path']}")
        if not current or len(current) > 255:
            stop('Source readback failed')
        # Exercise the normal editor read path with its native ACL and ETag.
        if _source_markdown(project, project.owner, row['path'], current) != row['markdown']:
            stop('Editor source verification failed')
        sources[slot] = current
    with transaction.atomic():
        locked = ResearchProject.objects.select_for_update().get(pk=expected_id, archived=False)
        if not downloads_allowed(locked):
            stop('Project policy changed during recovery')
        for slot in SLOTS:
            row = payload['slots'][slot]
            old = TopicEssayPublication.objects.select_for_update().filter(depth=slot).first()
            if old:
                if old.project_id != expected_id or old.source_path != row['path'] or old.markdown != row['markdown']:
                    stop('Concurrent publication changed; no overwrite')
                continue
            record_publication(None, depth=slot, project=locked, path=row['path'], etag=sources[slot],
                               markdown=row['markdown'], change_note='Restore existing public edition to staging')
    print(f'staging_essay_publications=2 restored_sources={len(missing)}', flush=True)

if __name__ == '__main__':
    try:
        if sys.argv[1:] == ['export']:
            export()
        elif len(sys.argv) == 3 and sys.argv[1] == 'recover' and sys.argv[2] in ('auto', '16', '17'):
            recover(sys.argv[2])
        else:
            stop('Unknown operation')
    except Exception as exc:
        # Never emit raw exceptions, credentials, personal content or Markdown.
        print(f'Recovery stopped: {type(exc).__name__}', file=sys.stderr)
        sys.exit(1)
