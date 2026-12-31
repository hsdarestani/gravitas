"""File-first project content with existing database objects as typed projections.

The stable Team Folder is retained. Content lives in project.md and individual
Markdown/JSON files under 02_Working/Research. Stable domain IDs in filenames
and immutable headers retain every existing relation. Authorization stays in
platform_access; direct Nextcloud files receive the corresponding object ACL.

Adoption is explicit and fails closed. Existing projects remain on their current
storage contract until a verified backup, export, readback and ACL pass. Saves
use DAV conditions rather than comparing a hash followed by an unconditional
PUT. A revision cache enables conservative three-way merging. Conflicting
versions are returned to the caller; no force flag can silently overwrite.
"""
import contextvars
import difflib
import json
from contextlib import contextmanager
from pathlib import PurePosixPath
from xml.etree import ElementTree
from django.apps import apps
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.utils import timezone
from . import cloud, nextcloud_bridge
from .canonical_models import CanonicalFile, CanonicalFileRevision, CanonicalProject, CanonicalTaskSyncOutbox
from .models import ResearchProject, KnowledgeResource
from .platform_access import can_edit, can_view, downloads_allowed
from .canonical_journal import journal_transaction

_suppressed = contextvars.ContextVar('canonical_import', default=False)
_pending = contextvars.ContextVar('canonical_pending', default=None)
ROOT = '02_Working/Research'
SPECS = {
    'ResearchProjectProfile': ('metadata', ('category', 'status', 'research_question', 'client_name', 'requester_name', 'requester_email', 'deadline', 'budget', 'currency', 'required_skills', 'compensation_text')),
    'KnowledgeResource': ('notes', ('title', 'description', 'body', 'source_url', 'metadata')),
    'OperatingTask': ('tasks', ('title', 'description', 'priority', 'status', 'due_date', 'definition_of_done', 'blocked_reason', 'completed_at', 'owner_id', 'dependency_id', 'parent_id', 'source_key', 'source_metadata', 'created_at', 'started_at', 'date_provenance')),
    'ProjectDiscussionMessage': ('discussions', ('body', 'resolved')),
    'ResearchExperiment': ('outputs', ('title', 'hypothesis', 'protocol', 'status', 'result_summary', 'metadata', 'started_at', 'completed_at')),
    'MindMap': ('mindmap', ('title', 'description')),
    'MindMapNode': ('mindmap/nodes', ('title', 'body', 'kind', 'x', 'y')),
    'MindMapEdge': ('mindmap/edges', ('relation', 'label')),
    'DocumentAnnotation': ('annotations', ('body', 'anchor', 'resolved')),
    'ProjectAuditEvent': ('activity', ('action', 'object_type', 'object_id', 'detail')),
}


class CanonicalConflict(Exception):
    def __init__(self, path, base, mine, remote, etag):
        self.detail = {'path': path, 'base': base, 'mine': mine, 'remote': remote, 'etag': etag}
        super().__init__('canonical_file_conflict')


@contextmanager
def suppress():
    token = _suppressed.set(True)
    try:
        yield
    finally:
        _suppressed.reset(token)


def project_for(obj):
    if isinstance(obj, ResearchProject):
        return obj
    if hasattr(obj, 'mind_map'):
        return obj.mind_map.project
    return getattr(obj, 'project', None)


def acl_object(obj):
    if obj.__class__.__name__ == 'OperatingTask' and obj.workflow_position is not None:
        return obj.parent
    if hasattr(obj, 'mind_map'):
        return obj.mind_map
    if obj.__class__.__name__ in {'ResearchProjectProfile', 'ProjectDiscussionMessage', 'ResearchExperiment', 'ProjectAuditEvent'}:
        return obj.project
    return obj


def active(project):
    return bool(project and project.pk and CanonicalProject.objects.filter(project=project, enabled=True).exists())


def relative_path(obj):
    if isinstance(obj, ResearchProject):
        return 'project.md'
    name = obj.__class__.__name__
    folder = SPECS[name][0]
    ext = 'json'
    if name == 'KnowledgeResource':
        folder = {'note': 'notes', 'paper': 'sources', 'file': 'attachments', 'dataset': 'datasets'}[obj.kind]
        ext = 'md' if obj.kind == 'note' else 'json'
    return f'{ROOT}/{folder}/{name}-{obj.pk}/content.{ext}'


def encode(obj):
    if isinstance(obj, ResearchProject):
        header = {'schema': 1, 'type': 'ResearchProject', 'id': obj.pk, 'fields': {'title': obj.title}}
        return '<!-- gravitas:' + json.dumps(header, ensure_ascii=False, sort_keys=True) + ' -->\n' + obj.description
    name = obj.__class__.__name__
    payload = {'schema': 3 if name == 'OperatingTask' else 1, 'type': name, 'id': obj.pk, 'project_id': project_for(obj).pk,
               'fields': {field: getattr(obj, field) for field in SPECS[name][1]}}
    if name == 'KnowledgeResource':
        # Native Notes mirror bookkeeping changes independently of content.
        # It belongs in the DB projection, not the canonical text document.
        payload['fields']['metadata'] = {
            key: value for key, value in (obj.metadata or {}).items()
            if key != 'nextcloud_notes'
        }
        payload['kind'] = obj.kind
        payload['attachment_path'] = obj.storage_path
        if obj.kind == 'note':
            payload['fields'].pop('body')
            return '<!-- gravitas:' + json.dumps(payload, cls=DjangoJSONEncoder, ensure_ascii=False, sort_keys=True) + ' -->\n' + obj.body
    return json.dumps(payload, cls=DjangoJSONEncoder, ensure_ascii=False, sort_keys=True, indent=2) + '\n'


def decode(obj, content):
    if isinstance(obj, ResearchProject):
        if content.startswith('<!-- gravitas:'):
            header, sep, body = content.partition('\n')
            if not sep or not header.endswith(' -->'):
                raise ValueError('invalid_project_header')
            data = json.loads(header[len('<!-- gravitas:'):-len(' -->')])
            if not isinstance(data, dict) or data.get('schema') != 1 or data.get('type') != 'ResearchProject' or data.get('id') != obj.pk or not isinstance(data.get('fields'), dict) or set(data['fields']) != {'title'} or not isinstance(data['fields']['title'], str):
                raise ValueError('canonical_identity_changed')
            title = obj._meta.get_field('title').clean(data['fields']['title'], obj)
            return {'title': title, 'description': body}
        # Existing plain Markdown remains valid without rewriting its title.
        return {'description': content}
    name = obj.__class__.__name__
    if name == 'KnowledgeResource' and obj.kind == 'note':
        header, sep, body = content.partition('\n')
        if not sep or not header.startswith('<!-- gravitas:') or not header.endswith(' -->'):
            raise ValueError('invalid_canonical_note_header')
        data = json.loads(header[len('<!-- gravitas:'):-len(' -->')])
        if not isinstance(data, dict) or not isinstance(data.get('fields'), dict):
            raise ValueError('invalid_canonical_note_header')
        data.get('fields', {})['body'] = body
    else:
        data = json.loads(content)
    if not isinstance(data, dict) or data.get('schema') not in ((1, 2, 3) if name == 'OperatingTask' else (1,)) or data.get('id') != obj.pk or data.get('type') != name or data.get('project_id') != project_for(obj).pk:
        raise ValueError('canonical_identity_changed')
    if name == 'KnowledgeResource' and (data.get('kind') != obj.kind or data.get('attachment_path') != obj.storage_path):
        raise ValueError('canonical_ownership_or_attachment_changed')
    fields = data.get('fields')
    if name == 'OperatingTask' and data['schema'] in (1, 2):
        new_fields = {'created_at', 'started_at', 'date_provenance'}
        if data['schema'] == 1:
            new_fields |= {'owner_id', 'dependency_id', 'parent_id', 'source_key', 'source_metadata'}
        if not isinstance(fields, dict) or set(fields) != set(SPECS[name][1]) - new_fields:
            raise ValueError('invalid_canonical_fields')
        # A v1 file has no authority to erase relations/provenance it cannot encode.
        fields = {**fields, **{key: getattr(obj, key) for key in new_fields}}
    # Backward compatible with canonical notes created before mirror separation.
    if name == 'KnowledgeResource' and isinstance(fields, dict) and isinstance(fields.get('metadata'), dict):
        fields = dict(fields)
        fields['metadata'] = {
            key: value for key, value in fields['metadata'].items()
            if key != 'nextcloud_notes'
        }
    if not isinstance(fields, dict) or set(fields) != set(SPECS[name][1]):
        raise ValueError('invalid_canonical_fields')
    for field, value in fields.items():
        obj._meta.get_field(field).clean(value, obj)
    if name == 'OperatingTask':
        from .models import WorkspaceMembership, ProjectMembership
        from .operating_models import OperatingTask
        import copy
        if obj.source_key and fields['source_key'] != obj.source_key:
            raise ValueError('canonical_source_identity_changed')
        if fields['owner_id'] != obj.owner_id:
            if not WorkspaceMembership.objects.filter(workspace_id=obj.workspace_id, user_id=fields['owner_id'], user__is_active=True).exists():
                raise ValueError('invalid_task_owner')
            if not (project_for(obj).owner_id == fields['owner_id'] or ProjectMembership.objects.filter(project=project_for(obj), user_id=fields['owner_id']).exists()):
                raise ValueError('owner_must_be_project_member')
        dependency = fields['dependency_id']
        seen = {obj.pk}
        while dependency:
            if dependency in seen:
                raise ValueError('dependency_cycle')
            seen.add(dependency)
            row = OperatingTask.objects.filter(pk=dependency, project_id=obj.project_id, workspace_id=obj.workspace_id).first()
            if row is None:
                raise ValueError('invalid_dependency')
            dependency = row.dependency_id
        candidate = copy.copy(obj)
        for key, value in fields.items():
            setattr(candidate, key, value)
        candidate.clean()
    return fields


def dav_read(path, etag=None):
    response = cloud._request('GET', cloud._admin_dav_url(path), auth=cloud._admin_auth(), expected={200, 304, 404},
                              headers={'Accept-Encoding': 'identity', **({'If-None-Match': etag} if etag else {})})
    if response.status_code == 404:
        return None
    if response.status_code == 304:
        return {'unchanged': True}
    if len(response.content) > 4 * 1024 * 1024:
        raise ValueError('canonical_file_too_large')
    etag = response.headers.get('ETag') or response.headers.get('OC-ETag', '')
    file_id = response.headers.get('OC-FileId', '')
    if not file_id:
        # Nextcloud sends OC-FileId after writes, not necessarily on GET.
        # Obtain the immutable identity from DAV properties, binding it to
        # the same revision as the content we just read.
        metadata = cloud._request('PROPFIND', cloud._admin_dav_url(path), auth=cloud._admin_auth(), expected={207, 404},
            headers={'Depth': '0', 'Content-Type': 'application/xml; charset=utf-8'},
            data=b'<d:propfind xmlns:d="DAV:" xmlns:oc="http://owncloud.org/ns"><d:prop><d:getetag/><oc:id/></d:prop></d:propfind>')
        if metadata.status_code != 207:
            raise cloud.CloudError('canonical_file_identity_missing')
        try:
            root = ElementTree.fromstring(metadata.content)
            properties = [p.find('{DAV:}prop') for p in root.findall('.//{DAV:}propstat')
                if ' 200 ' in (p.findtext('{DAV:}status') or '')]
            file_id = next((p.findtext('{http://owncloud.org/ns}id') for p in properties if p is not None and p.findtext('{http://owncloud.org/ns}id')), '')
            native_etag = next((p.findtext('{DAV:}getetag') for p in properties if p is not None and p.findtext('{DAV:}getetag')), '')
        except ElementTree.ParseError as exc:
            raise cloud.CloudError('canonical_file_identity_invalid') from exc
        if not file_id or not etag or native_etag != etag:
            raise cloud.CloudError('canonical_read_revision_changed')
    return {'content': response.content.decode('utf-8'), 'etag': etag, 'file_id': file_id}



class NativeWriteReceiptPending(cloud.CloudError):
    def __init__(self, etag):
        super().__init__('canonical_write_readback_unavailable')
        self.etag = etag

def dav_write(path, content, etag=None):
    parent = str(PurePosixPath(path).parent)
    if not etag:
        cloud.admin_make_folder(parent)
    response = cloud._request('PUT', cloud._admin_dav_url(path), auth=cloud._admin_auth(), expected={200, 201, 204, 412},
                              headers={'Accept-Encoding': 'identity', **({'If-Match': etag} if etag else {'If-None-Match': '*'})}, data=content.encode('utf-8'))
    if response.status_code == 412:
        return None
    accepted_etag = response.headers.get('ETag') or response.headers.get('OC-ETag')
    try:
        result = dav_read(path)
    except cloud.CloudError as exc:
        # Keep the conditional PUT receipt even if the following GET times out.
        # The journal can later restore this exact revision under If-Match.
        if accepted_etag and accepted_etag.startswith('"') and accepted_etag.endswith('"'):
            raise NativeWriteReceiptPending(accepted_etag) from exc
        raise
    if not result or result['content'] != content or not result['etag']:
        raise cloud.CloudError('canonical_write_readback_failed')
    return result


def merge_text(base, mine, remote):
    if mine == base or mine == remote:
        return remote
    if remote == base:
        return mine
    original = base.splitlines(keepends=True)
    def edits(value):
        target = value.splitlines(keepends=True)
        return [(i, j, target[a:b]) for op, i, j, a, b in difflib.SequenceMatcher(None, original, target, autojunk=False).get_opcodes() if op != 'equal']
    left, right = edits(mine), edits(remote)
    for a, b, _ in left:
        for c, d, _ in right:
            # Adjacent edits, especially insertion at a boundary, are kept
            # conservative rather than pretending they have a safe ordering.
            if max(a, c) <= min(b, d):
                return None
    merged = list(original)
    for i, j, value in sorted(left + right, reverse=True):
        merged[i:j] = value
    return ''.join(merged)


def without_ephemeral_note_mirror(obj, content):
    """Normalize old native Notes headers without changing actual note text."""
    if not isinstance(obj, KnowledgeResource) or obj.kind != 'note':
        return content
    header, separator, body = content.partition('\\n')
    if not separator or not header.startswith('<!-- gravitas:') or not header.endswith(' -->'):
        return content
    try:
        data = json.loads(header[len('<!-- gravitas:'):-len(' -->')])
    except (ValueError, TypeError):
        return content
    metadata = (data.get('fields') or {}).get('metadata')
    if not isinstance(metadata, dict) or 'nextcloud_notes' not in metadata:
        return content
    data['fields']['metadata'] = {key: value for key, value in metadata.items()
                                  if key != 'nextcloud_notes'}
    return '<!-- gravitas:' + json.dumps(data, cls=DjangoJSONEncoder,
        ensure_ascii=False, sort_keys=True) + ' -->\\n' + body


def merge_content(obj, base, mine, remote):
    if isinstance(obj, KnowledgeResource) and obj.kind == 'note':
        base, mine, remote = (
            without_ephemeral_note_mirror(obj, content)
            for content in (base, mine, remote)
        )
    if mine == base or mine == remote:
        return remote
    if remote == base:
        return mine
    if isinstance(obj, ResearchProject):
        return merge_text(base, mine, remote)
    if isinstance(obj, KnowledgeResource) and obj.kind == 'note':
        # A legacy mirror change must never appear to be a conflicting
        # human edit to the note header during three-way merging.
        return merge_text(
            without_ephemeral_note_mirror(obj, base),
            without_ephemeral_note_mirror(obj, mine),
            without_ephemeral_note_mirror(obj, remote),
        )
    try:
        b, m, r = (decode(obj, value) for value in (base, mine, remote))
        fields = {}
        for key in b:
            if m[key] == b[key] or m[key] == r[key]:
                fields[key] = r[key]
            elif r[key] == b[key]:
                fields[key] = m[key]
            else:
                return None
        data = json.loads(mine); data['fields'] = fields
        return json.dumps(data, cls=DjangoJSONEncoder, ensure_ascii=False, sort_keys=True, indent=2) + '\n'
    except (ValueError, TypeError, ValidationError):
        return None


def apply(obj, content):
    fields = decode(obj, content)
    if isinstance(obj, KnowledgeResource) and 'metadata' in fields:
        # Preserve up-to-date local Notes sync state while applying native
        # edits to canonical title, body and meaningful metadata keys.
        mirror = (obj.metadata or {}).get('nextcloud_notes')
        if mirror is not None:
            fields['metadata'] = {**fields['metadata'], 'nextcloud_notes': mirror}
    with suppress():
        for field, value in fields.items():
            setattr(obj, field, obj._meta.get_field(field).to_python(value))
        if obj.__class__.__name__ == 'OperatingTask':
            supplied = json.loads(content).get('fields', {})
            obj._explicit_date_fields = {key for key in ('created_at', 'started_at', 'completed_at')
                                         if supplied.get(key)}
        obj.full_clean(exclude=['source_url'] if isinstance(obj, KnowledgeResource) else [])
        obj.save()


def cache(file, remote, actor=None, source='gravitas'):
    if file.base_content != remote['content'] or file.etag != remote['etag']:
        CanonicalFileRevision.objects.create(file=file, etag=remote['etag'], content=remote['content'], actor=actor, source=source)
    file.base_content, file.etag = remote['content'], remote['etag']
    file.file_id = remote.get('file_id') or file.file_id
    file.save()


def file_acl(obj, path):
    project = project_for(obj)
    boundary = acl_object(obj)
    visibility = nextcloud_bridge._visibility(boundary)
    roles = nextcloud_bridge._acl_user_roles(boundary, project, visibility)
    # Audit content can mention restricted child objects. Keep its files
    # manager-only until a per-event content redaction policy is available.
    if obj.__class__.__name__ == 'ProjectAuditEvent':
        roles = {nextcloud_bridge.ensure_user(u).username: 'manage' for u in nextcloud_bridge._manager_users(project)}
        visibility = 'specific'
    from .canonical_journal import _batch, RecoveryRequired
    from .canonical_acl import desired_rules
    batch = _batch.get()
    if not batch:
        raise RecoveryRequired('canonical_acl_requires_transaction')
    batch.acl(project, cloud.project_mountpoint(project) + '/' + path,
              desired_rules(cloud.project_group_id(project), roles, visibility, cloud.canonical_native_groups(project).values()))


@transaction.atomic
def export_object(obj, actor=None, adopting=False, *, reject_external_changes=False):
    project = project_for(obj)
    if _suppressed.get() or not project or (not adopting and not active(project)):
        return
    path = relative_path(obj)
    file, created = CanonicalFile.objects.get_or_create(project=project, path=path,
        defaults={'object_type': obj.__class__.__name__, 'object_id': obj.pk})
    file = CanonicalFile.objects.select_for_update().get(pk=file.pk)
    parent = str(PurePosixPath(path).parent)
    if path != 'project.md':
        cloud.admin_make_folder(cloud.project_mountpoint(project) + '/' + parent)
        file_acl(obj, parent)
    mine = encode(obj)
    full = cloud.project_mountpoint(project) + '/' + path
    remote = dav_read(full)
    etag = remote['etag'] if remote else None
    if remote and not etag:
        raise cloud.CloudError('canonical_revision_missing')
    if file.deleted and remote:
        # A new file at a retired path belongs to its current author until reviewed.
        raise CanonicalConflict(path, file.base_content, mine, remote['content'], etag)
    if created and remote and remote['content'] != mine:
        raise CanonicalConflict(path, '', mine, remote['content'], etag)
    if not created and remote and etag != file.etag:
        # Background task edits must NEVER silently replace a newer native
        # revision or overwrite newer local database edits during a merge.
        # Defer conflicts to review while keeping the accepted DB edit intact.
        if reject_external_changes:
            # A journal restore can give the same file and bytes a new ETag.
            if not file.file_id or remote['file_id'] != file.file_id or remote['content'] != file.base_content:
                raise CanonicalConflict(path, file.base_content, mine, remote['content'], remote['etag'])
        else:
            merged = merge_content(obj, file.base_content, mine, remote['content'])
            if merged is None:
                raise CanonicalConflict(path, file.base_content, mine, remote['content'], etag)
            decode(obj, merged)  # Validate before touching remote content.
            mine = merged
    elif not created and not remote and not file.deleted:
        # External deletes are an explicit conflict, never recreation from DB.
        raise CanonicalConflict(path, file.base_content, mine, '', '')
    if not remote or remote['content'] != mine:
        # Keep the old revision before PUT, including edits made externally.
        if remote:
            cache(file, remote, actor, 'before_save')
        from .canonical_journal import guarded_put
        remote = guarded_put(project, full, mine, etag)
        if remote is None:
            latest = dav_read(full) or {'content': '', 'etag': ''}
            raise CanonicalConflict(path, file.base_content, mine, latest['content'], latest['etag'])
    file.deleted = False
    cache(file, remote, actor)
    # Any merged remote change must also be reflected in the database cache.
    if encode(obj) != mine:
        apply(obj, mine)
    return file


def object_for(file):
    if not file.object_type or file.object_type not in {'ResearchProject', *SPECS}:
        return None
    obj = apps.get_model('core', file.object_type).objects.filter(pk=file.object_id).first()
    return obj if obj and project_for(obj).pk == file.project_id else None


@transaction.atomic
def refresh_file(file, user=None):
    file = CanonicalFile.objects.select_for_update().get(pk=file.pk)
    obj = object_for(file)
    if not obj or user and not can_view(user, acl_object(obj)):
        return
    remote = dav_read(cloud.project_mountpoint(file.project) + '/' + file.path, file.etag if file.file_id else None)
    if remote is None:
        raise CanonicalConflict(file.path, file.base_content, encode(obj), '', '')
    if remote.get('unchanged'):
        return
    if not remote['etag']:
        raise cloud.CloudError('canonical_revision_missing')
    if file.object_type == 'OperatingTask' and CanonicalTaskSyncOutbox.objects.filter(
            project_id=file.project_id, task_id=file.object_id).exists():
        # A confirmed local edit is durable while its native write is pending
        # or conflicted. A later GET must not import over that edit merely
        # because a different native revision appeared in the meantime.
        local = encode(obj)
        if remote['content'] != local:
            raise CanonicalConflict(file.path, file.base_content, local, remote['content'], remote['etag'])
        cache(file, remote, source='nextcloud')
        return
    decode(obj, remote['content'])
    apply(obj, remote['content'])
    cache(file, remote, source='nextcloud')


@transaction.atomic
def refresh_project(project, user=None):
    if not active(project):
        return
    CanonicalProject.objects.select_for_update().get(project=project)
    from .canonical_journal import recover_project
    recover_project(project)
    for file in CanonicalFile.objects.filter(project=project, deleted=False).select_related('project'):
        refresh_file(file, user)


@transaction.atomic
def refresh_workflow_scope(project, user=None):
    """Refresh only native projections that the portable workflow can replace."""
    if not active(project):
        return
    CanonicalProject.objects.select_for_update().get(project=project)
    from .canonical_journal import recover_project
    recover_project(project)
    for file in CanonicalFile.objects.filter(
        project=project, deleted=False, object_type__in=('ResearchProject', 'OperatingTask'),
    ).select_related('project').order_by('object_type', 'pk'):
        refresh_file(file, user)


@transaction.atomic
def refresh_task_scope(project, user=None, task_id=None, *, require_task_file=True):
    """Refresh the addressed Core task, without crawling unrelated history."""
    if not active(project):
        return
    CanonicalProject.objects.select_for_update().get(project=project)
    from .canonical_journal import recover_project
    from django.db.models import Q
    recover_project(project)
    wanted=Q(object_type='ResearchProject',object_id=project.pk)
    if task_id is not None:
        wanted |= Q(object_type='OperatingTask',object_id=task_id)
        if require_task_file and not CanonicalFile.objects.filter(
                project=project, object_type='OperatingTask', object_id=task_id, deleted=False).exists():
            raise cloud.CloudError('canonical_task_projection_file_missing')
    for file in CanonicalFile.objects.filter(wanted,project=project,deleted=False).select_related('project'):
        refresh_file(file,user)


def project_objects(project):
    yield project
    for name in SPECS:
        model = apps.get_model('core', name)
        query = {'mind_map__project': project} if name in {'MindMapNode', 'MindMapEdge'} else {'project': project}
        yield from model.objects.filter(**query).order_by('pk')


@journal_transaction
def adopt_project(project, actor):
    from .platform_access import can_manage
    if not can_manage(actor, project):
        raise PermissionError('project_manage_required')
    if not getattr(settings, 'GRAVITAS_CANONICAL_ADOPTION_ENABLED', False):
        raise ValueError('canonical_adoption_pending_operational_validation')
    state, _ = CanonicalProject.objects.get_or_create(project=project)
    state = CanonicalProject.objects.select_for_update().get(pk=state.pk)
    from .workspace_studio_trash_models import project_is_trashed
    if project_is_trashed(project.pk):
        return state
    if state.enabled:
        refresh_project(project, actor)
        return state
    nextcloud_bridge.ensure_project_space(project)
    from .canonical_journal import recover_project
    recover_project(project)
    stamp = timezone.now().strftime('%Y%m%dT%H%M%S%f')
    backup_path = cloud.project_mountpoint(project) + '/06_Archive/CanonicalMigration/' + stamp + '.json'
    objects = list(project_objects(project))
    backup = json.dumps([{'type': o.__class__.__name__, 'id': o.pk, 'content': encode(o)} for o in objects], ensure_ascii=False)
    # Backup folder is service-only BEFORE content is written, preventing an
    # intermediate inherited folder from exposing restricted note bodies.
    cloud.admin_make_folder(str(PurePosixPath(backup_path).parent))
    from .canonical_acl import protect_service_folder
    protect_service_folder(project, '06_Archive/CanonicalMigration')
    if not dav_write(backup_path, backup):
        raise cloud.CloudError('migration_backup_failed')
    for obj in objects:
        path = relative_path(obj)
        cloud.admin_make_folder(cloud.project_mountpoint(project) + '/' + str(PurePosixPath(path).parent))
        # Deny inherited access before the first write; replace with exact ACL
        # only after successful file content/readback validation.
        if path != 'project.md':
            protect_service_folder(project, str(PurePosixPath(path).parent))
        export_object(obj, actor, adopting=True)
    if CanonicalFile.objects.filter(project=project, deleted=False).count() != len(objects):
        raise ValueError('migration_count_mismatch')
    state.enabled, state.activated_at, state.migration_backup_path = True, timezone.now(), backup_path
    state.last_error = ''; state.save()
    return state
