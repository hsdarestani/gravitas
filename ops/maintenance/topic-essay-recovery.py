"""One-time, scoped recovery of already public Topic 01 releases."""
import json
import os
import sys
from pathlib import PurePosixPath

import django
django.setup()
from django.conf import settings
from django.db import connection, transaction
from core.models import ResearchProject, TopicEssayPublication
from core.topic_essay_sources import SOURCE_PATHS

SLOTS = ('overview', 'deep')

def stop(message):
    raise SystemExit(message)

def export():
    if settings.SETTINGS_MODULE != 'gravitas_backend.settings':
        stop('Unexpected production settings')
    with transaction.atomic():
        with connection.cursor() as c:
            c.execute('SHOW transaction_read_only')
            if c.fetchone()[0] != 'on':
                stop('Production connection is not read-only')
        rows = list(TopicEssayPublication.objects.filter(depth__in=SLOTS)
                    .select_related('project').order_by('depth'))
        if len(rows) != 2 or any(not row.project or row.project_id != settings.TOPIC_01_RESEARCH_PROJECT_ID
                or row.source_path != SOURCE_PATHS[row.depth] or not row.markdown.strip()
                for row in rows):
            stop('Production approved snapshot differs from expected slots')
        titles = {row.project.title for row in rows}
        if len(titles) != 1 or not titles <= {'Research Topic 01', 'Essay Topic 01'}:
            stop('Unexpected production project title')
        print(json.dumps({'project': titles.pop(), 'slots': {
            row.depth: {'path': row.source_path, 'markdown': row.markdown} for row in rows}}))

def recover():
    if (settings.SETTINGS_MODULE != 'gravitas_backend.workspace_staging_settings'
            or connection.settings_dict['NAME'] != 'gravitas_workspace_staging'
            or settings.PUBLIC_BASE_URL != 'https://staging.graviquest.com'):
        stop('Not the isolated staging application')
    from core import cloud, nextcloud_bridge
    from core.canonical_models import CanonicalFile
    from core.platform_access import downloads_allowed
    from core.topic_essay_api import read_essay_markdown, _source_markdown
    from core.topic_essay_versions import record_publication
    from core.studio_storage import require_team_folder_ready

    payload = json.load(sys.stdin)
    title = payload['project']
    if title not in {'Research Topic 01', 'Essay Topic 01'} or set(payload['slots']) != set(SLOTS):
        stop('Invalid recovery payload')
    expected_id = {'Research Topic 01': 16, 'Essay Topic 01': 17}[title]
    project = ResearchProject.objects.get(pk=expected_id, title=title, archived=False)
    if not downloads_allowed(project) or not any(user.pk == project.owner_id for user in nextcloud_bridge.project_users(project)):
        stop('Project owner or download policy is restricted')
    require_team_folder_ready(project)
    for slot in SLOTS:
        row = payload['slots'][slot]
        if (row['path'] != SOURCE_PATHS[slot] or not row['markdown'].strip()
                or len(row['markdown'].encode()) > 1024 * 1024 or '\x00' in row['markdown']):
            stop('Invalid approved publication')
        if CanonicalFile.objects.filter(project=project, path=row['path']).exists():
            stop('Existing canonical note needs individual review')
    # Never overwrite an existing stage publication.
    existing = {row.depth: row for row in TopicEssayPublication.objects.all()}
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
    def read(path):
        with cloud._request('GET', cloud._dav_url(identity, path), auth=auth,
                expected={200, 404}, stream=True) as response:
            if response.status_code == 404:
                return None
            return read_essay_markdown(response), response.headers.get('ETag', '')
    # Check every existing source before restoring missing ones.
    missing = []
    for slot in SLOTS:
        row = payload['slots'][slot]
        full = f"{mount}/{row['path']}"
        found = read(full)
        if found is None:
            missing.append(slot)
        elif found[0] != row['markdown']:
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
        current = read(f"{mount}/{row['path']}")
        if current is None or current[0] != row['markdown'] or not current[1] or len(current[1]) > 255:
            stop('Source readback failed')
        # Exercise the normal editor read path with its native ACL and ETag.
        if _source_markdown(project, project.owner, row['path'], current[1]) != row['markdown']:
            stop('Editor source verification failed')
        sources[slot] = current[1]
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
        elif sys.argv[1:] == ['recover']:
            recover()
        else:
            stop('Unknown operation')
    except Exception as exc:
        # Never emit raw exceptions, credentials, personal content or Markdown.
        print(f'Recovery stopped: {type(exc).__name__}', file=sys.stderr)
        sys.exit(1)
