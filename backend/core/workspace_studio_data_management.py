"""Reversible Studio deletion with explicit ownership and dependency rules."""

from dataclasses import dataclass

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models.deletion import Collector, ProtectedError, RestrictedError
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from . import operating_api
from .canonical_models import CanonicalStudioExport, CanonicalTaskSyncOutbox
from .layer_models import ActivityEvent
from .models import (
    KnowledgeResource, ProjectMembership, ResearchProject, Workspace, WorkspaceStudioCalendarNote,
    WorkspaceStudioCanvas, WorkspaceStudioIdea, WorkspaceStudioMeetingDetails, WorkspaceStudioMeetingSeries,
    WorkspaceStudioNotebook, WorkspaceStudioProject, WorkspaceStudioTemplate, WorkspaceStudioTemplateRevision,
)
from .operating_models import (
    GoogleTaskDeleteOutbox, Initiative, KeyResult, OperatingCycle, OperatingMeeting,
    OperatingMilestone, OperatingProcess, OperatingTask, OperatingTaskAttachment,
    OperatingTaskChecklistItem, OperatingTaskComment, OperatingTaskExternalLink,
    OperatingTaskPredecessor, StrategicObjective,
)
from .platform_access import access_batch, can_edit, can_manage, can_view, policy_for
from .platform_models import ObjectPolicy, ProjectAuditEvent, ResearchProjectProfile
from .platform_runtime_v3 import core_role
from .task_board_api import _can_delete_task
from .task_consolidation import canonical_id
from .workspace_studio_api import _body, _projects_for_workspace, studio_access
from .workspace_studio_trash_models import WorkspaceStudioTrash, exclude_trashed, is_trashed


@dataclass(frozen=True)
class Entity:
    model: type
    title: str
    label: str
    scope: str = 'workspace'
    owner: str = 'owner_id'


ENTITIES = {
    'area': Entity(OperatingProcess, 'name', 'Work areas'),
    'project': Entity(ResearchProject, 'title', 'Projects and workflows'),
    'task': Entity(OperatingTask, 'title', 'Tasks and subtasks'),
    'meeting': Entity(OperatingMeeting, 'title', 'Meetings'),
    'series': Entity(WorkspaceStudioMeetingSeries, 'first__title', 'Meeting series', 'first__workspace'),
    'project-note': Entity(KnowledgeResource, 'title', 'Project notes', 'project'),
    'calendar-note': Entity(WorkspaceStudioCalendarNote, 'text', 'Calendar notes', owner='author_id'),
    'checklist': Entity(OperatingTaskChecklistItem, 'title', 'Checklist items', 'task__workspace', 'created_by_id'),
    'comment': Entity(OperatingTaskComment, 'body', 'Task notes and comments', 'task__workspace', 'author_id'),
    'attachment': Entity(OperatingTaskAttachment, 'name', 'Task attachments', 'task__workspace', 'uploader_id'),
    'external-link': Entity(OperatingTaskExternalLink, 'title', 'Task links', 'task__workspace'),
    'dependency': Entity(OperatingTaskPredecessor, 'task__title', 'Task dependencies', 'task__workspace'),
    'objective': Entity(StrategicObjective, 'title', 'OKRs'),
    'result': Entity(KeyResult, 'title', 'Key results', 'objective__workspace'),
    'milestone': Entity(OperatingMilestone, 'title', 'Milestones'),
    'template': Entity(WorkspaceStudioTemplate, 'name', 'Saved templates', owner='author_id'),
    'idea': Entity(WorkspaceStudioIdea, 'title', 'Ideas', owner='author_id'),
    'notebook': Entity(WorkspaceStudioNotebook, 'date', 'Personal notebook entries', owner='user_id'),
}

BATCH_SIZE = 50
DB_MAX_ID = 2**63 - 1
AREA_LINKS = {
    'projects': (WorkspaceStudioProject, False),
    'initiatives': (Initiative, True),
    'cycles': (OperatingCycle, True),
    'meetings': (OperatingMeeting, False),
    'ideas': (WorkspaceStudioIdea, False),
}


class DataConflict(Exception):
    def __init__(self, code, message, status=409):
        self.code, self.message, self.status = code, message, status


def _admin(request, workspace):
    return core_role(request.user, workspace) in ('owner', 'admin')


def _rows(request, workspace, kind):
    entity = ENTITIES[kind]
    projects = _projects_for_workspace(workspace, include_trashed=True)
    if kind == 'project':
        return projects
    if kind == 'notebook':
        # Personal notebooks are account-scoped, including for Core admins.
        return entity.model.objects.filter(user=request.user)
    if kind == 'project-note':
        return entity.model.objects.filter(
            project__in=projects, kind=KnowledgeResource.Kind.NOTE, metadata__studio_note=True,
        ).select_related('workspace', 'project', 'owner')
    rows = entity.model.objects.filter(**{entity.scope: workspace})
    if kind == 'task':
        return rows.select_related('project', 'workspace')
    if entity.scope == 'task__workspace':
        return rows.select_related('task__project', 'task__workspace')
    if kind == 'series':
        return rows.select_related('first')
    if kind in ('idea', 'milestone'):
        return rows.select_related('project', 'workspace')
    return rows


def _visible(request, workspace, kind, row):
    task = row if kind == 'task' else getattr(row, 'task', None)
    if task and (not can_view(request.user, task) or task.project_id and not can_view(request.user, task.project)):
        return False
    if kind == 'dependency':
        return row.predecessor.workspace_id == workspace.pk and can_view(request.user, row.predecessor)
    if kind in ('project', 'project-note', 'milestone'):
        return can_view(request.user, row)
    if kind == 'idea' and row.project_id:
        return can_view(request.user, row.project)
    if kind == 'meeting':
        external = getattr(row, 'studio_google_event', None)
        return not external or external.sync_error != 'google_event_not_shared'
    if kind == 'calendar-note':
        return row.visibility == 'team' or request.user.pk == row.author_id
    return True


def _manageable(request, workspace, kind, row):
    user = request.user
    admin = _admin(request, workspace)
    if kind == 'area':
        return admin
    if kind == 'project':
        return can_manage(user, row)
    if kind == 'task':
        return _can_delete_task(request, workspace, row) and canonical_id(row.pk) == row.pk
    if kind in ('objective', 'result'):
        return admin
    if kind == 'project-note':
        return row.owner_id == user.pk or can_manage(user, row.project)
    if kind == 'milestone':
        return row.project_id and (user.pk == row.project.owner_id or admin)
    if kind == 'series':
        return row.first.owner_id == user.pk or admin
    if kind == 'dependency':
        return can_edit(user, row.task) and operating_api._editable(request, workspace)
    if ENTITIES[kind].scope == 'task__workspace':
        return can_edit(user, row.task) and (admin or row.task.owner_id == user.pk
                                             or getattr(row, ENTITIES[kind].owner, None) == user.pk)
    return admin or getattr(row, ENTITIES[kind].owner, None) == user.pk


def _entity(request, workspace, kind, identity, *, lock=False):
    rows = _rows(request, workspace, kind)
    if lock:
        rows = rows.select_for_update(of=('self',), no_key=True)
    row = rows.filter(pk=identity).first()
    if not row or not _visible(request, workspace, kind, row) or not _manageable(request, workspace, kind, row):
        raise DataConflict('record_not_found', 'The record is unavailable or you no longer have permission to manage it.', 404)
    return row


def _title(kind, row):
    value = row
    for field in ENTITIES[kind].title.split('__'):
        value = getattr(value, field)
    return str(value).strip().split('\n', 1)[0][:220] or f'Record {row.pk}'


def _area_links(area):
    return {key: model.objects.filter(process=area) for key, (model, _) in AREA_LINKS.items()}


def _project_external(row):
    from .canonical_projects import active
    from .studio_storage import team_folder_pending

    profile = getattr(row, 'platform_profile', None)
    return bool(active(row) or team_folder_pending(row.pk)
                or profile and profile.nextcloud_root and settings.NEXTCLOUD_ADMIN_USER)


def _dependencies(workspace, kind, row):
    if kind == 'area':
        return _area_links(row)
    if kind == 'project':
        return {
            'tasks': OperatingTask.objects.filter(project=row),
            'notes and resources': row.resources.all(),
            'milestones': row.operating_milestones.all(),
            'project memberships': row.memberships.exclude(user_id=row.owner_id),
        }
    if kind == 'task':
        return {
            'subtasks': exclude_trashed(row.subtasks.all(), workspace, 'task'),
            'tasks using this prerequisite': exclude_trashed(row.dependants.all(), workspace, 'task'),
            'additional dependency edges': exclude_trashed(row.additional_dependants.all(), workspace, 'dependency'),
            'checklist items': exclude_trashed(row.checklist_items.all(), workspace, 'checklist'),
            'comments': exclude_trashed(row.board_comments.all(), workspace, 'comment'),
            'attachments': exclude_trashed(row.board_attachments.all(), workspace, 'attachment'),
        }
    if kind == 'meeting':
        return {'action items': row.action_items.all(), 'recurrence': WorkspaceStudioMeetingSeries.objects.filter(first=row)}
    if kind == 'series':
        return {'materialized meetings': OperatingMeeting.objects.filter(studio_details__series=row)}
    if kind == 'objective':
        return {'key results': exclude_trashed(row.key_results.all(), workspace, 'result')}
    if kind == 'result':
        return {'initiatives': row.initiatives.all(), 'check-ins': row.studio_checkins.all(), 'linked projects': row.studio_links.all()}
    if kind == 'milestone':
        return {'tasks': row.tasks.all(), 'linked tasks': row.studio_linked_tasks.all()}
    if kind == 'comment':
        return {'replies': exclude_trashed(row.replies.all(), workspace, 'comment')}
    if kind == 'project-note':
        return {'replies': exclude_trashed(row.project.resources.filter(
            metadata__studio_note=True, metadata__studio_parent_id=row.pk,
        ), workspace, 'project-note')}
    if kind == 'idea':
        return {'associated projects': ResearchProject.objects.filter(pk=row.project_id)}
    return {}


def _protected(project, row, kind):
    if kind == 'project':
        if _project_external(row):
            return 'This project has native storage or pending synchronization. Its files and access require reconciliation first.'
    if kind in ('task', 'project-note') and project and _project_external(project):
        return 'This record has a native file or pending export. Its file and revision history require reconciliation first.'
    if kind == 'meeting' and getattr(row, 'studio_google_event', None):
        return 'This meeting is managed by Google Calendar. Its calendar event must be reconciled first.'
    if kind == 'task' and row.workflow_position is not None:
        return 'Generated workflow steps are managed by their parent workflow.'
    return ''


def _project(kind, row):
    if kind == 'project':
        return row
    if ENTITIES[kind].scope == 'task__workspace':
        return row.task.project
    return getattr(row, 'project', None)


def _inspect(workspace, kind, row):
    counts = {name: rows.count() for name, rows in _dependencies(workspace, kind, row).items()}
    choices = ['retain']
    if kind == 'area' and any(counts.values()):
        choices = ['move']
        if not any(counts[key] for key, (_, required) in AREA_LINKS.items() if required):
            choices.append('unassign')
    protected = _protected(_project(kind, row), row, kind)
    if kind == 'task' and (counts.get('subtasks') or counts.get('tasks using this prerequisite')
                           or counts.get('additional dependency edges')):
        protected = 'Move subtasks and remove incoming dependency edges before deleting this task.'
    if kind == 'objective' and counts.get('key results'):
        protected = 'Move or delete the key results before deleting this objective.'
    if kind == 'result' and any(counts.values()):
        protected = 'Resolve existing initiative, project and check-in references before deleting this key result.'
    if kind == 'meeting' and counts.get('recurrence'):
        protected = 'Delete the meeting series first to remove the recurrence.'
    if kind == 'meeting' and (details := getattr(row, 'studio_details', None)) and details.series_id:
        if not is_trashed(workspace, 'series', details.series_id):
            protected = 'Delete the meeting series first to prevent this occurrence from being recreated.'
    if kind == 'area' and row.active and not OperatingProcess.objects.filter(workspace=workspace, active=True).exclude(pk=row.pk).exists():
        protected = 'Keep at least one active work area for operational planning.'
    return {'dependencies': {name: count for name, count in counts.items() if count}, 'choices': choices, 'blocked': protected}


def _destination(workspace, identity, kind, label):
    code = _identity(identity)
    target = exclude_trashed(OperatingProcess.objects.select_for_update().filter(
        workspace=workspace, active=True, pk=code,
    ), workspace, kind).first()
    if not target:
        raise DataConflict('invalid_destination', f'Select an active {label} in this workspace.', 400)
    return target


def _trash(request, workspace, kind, row, op):
    plan = _inspect(workspace, kind, row)
    if plan['blocked']:
        raise DataConflict('record_protected', plan['blocked'])
    mode = op.get('mode', 'retain')
    if mode not in plan['choices']:
        raise DataConflict('dependency_action_required', 'Choose how to handle the dependent records.')
    if kind == 'area':
        target = _destination(workspace, op.get('destination'), kind, 'destination work area') if mode == 'move' else None
        if target and target.pk == row.pk:
            raise DataConflict('invalid_destination', 'Select a different work area.', 400)
        links = _area_links(row)
        projects = _projects_for_workspace(workspace, include_trashed=True).filter(
            pk__in=links['projects'].values('project_id'),
        )
        with access_batch(request.user, projects):
            if any(not can_manage(request.user, project) for project in projects) or projects.count() != links['projects'].count():
                raise DataConflict('area_has_restricted_projects', 'The area has linked projects you cannot move.')
        for rows in links.values():
            rows.update(process=target)
        OperatingProcess.objects.filter(pk=row.pk).update(active=False)
    WorkspaceStudioTrash.objects.create(workspace=workspace, kind=kind, object_id=str(row.pk), actor=request.user)
    _audit(request, workspace, kind, row, 'trashed')


def _audit(request, workspace, kind, row, action):
    project = _project(kind, row)
    task = row if kind == 'task' else getattr(row, 'task', None)
    policy = policy_for(task) if task else None
    restricted = (policy and policy.visibility in (ObjectPolicy.Visibility.PRIVATE, ObjectPolicy.Visibility.SPECIFIC)
                  or kind == 'notebook' or kind == 'calendar-note' and row.visibility != 'team')
    ActivityEvent.objects.create(
        layer=ActivityEvent.Layer.CORE, actor=request.user, action=f'studio.data.{action}',
        object_type='studio_data_management', object_id=str(row.pk),
        detail={'workspace_id': workspace.pk, 'entity_type': kind,
                **({'project_id': project.pk} if project else {}),
                **({'task_id': task.pk} if task else {}), **({'restricted': True} if restricted else {})},
    )


def _restore(request, workspace, entry, row):
    kind = entry.kind
    project = _project(kind, row)
    if project and kind != 'project' and is_trashed(workspace, 'project', project.pk):
        raise DataConflict('restore_parent_first', 'Restore the parent project before restoring this record.')
    nontask_parent = ENTITIES[kind].scope == 'task__workspace' and row.task_id
    task_parent = row.parent_id if kind == 'task' else nontask_parent
    if task_parent and is_trashed(workspace, 'task', task_parent):
        raise DataConflict('restore_parent_first', 'Restore the parent task before restoring this record.')
    if kind == 'area':
        existing = OperatingProcess.objects.filter(workspace=workspace, active=True, name__iexact=row.name)
        if existing.exclude(pk=row.pk).exists():
            raise DataConflict('area_name_exists', 'An active work area now uses this name.')
        OperatingProcess.objects.filter(pk=row.pk).update(active=True)
    _audit(request, workspace, kind, row, 'restored')
    entry.delete()


def _purge(request, workspace, entry, row):
    kind = entry.kind
    protected = _protected(_project(kind, row), row, kind)
    if protected:
        raise DataConflict('record_protected', protected)
    if kind == 'area' and row.key in OperatingProcess.Key.values:
        # The operating model initializes missing built-in keys. Keeping the
        # inactive key prevents automatic recreation after irreversible removal.
        OperatingProcess.objects.filter(pk=row.pk).update(owner=None, flow=[], cadence=[], kpis=[], studio_task_presets=[])
    elif kind == 'template' and row.past_revisions.exists():
        # Named revisions are durable history. Keep them inaccessible through
        # both the operating catalogue and Trash after permanent deletion.
        _retire_retained(request, workspace, entry, row)
        return
    elif kind == 'project' and row.audit_events.exists():
        if any(rows.exists() for rows in _dependencies(workspace, kind, row).values()):
            raise DataConflict('record_has_dependents', 'Move or delete project records before permanent retirement.')
        _retire_retained(request, workspace, entry, row)
        return
    else:
        if kind == 'attachment':
            raise DataConflict('native_storage_reconciliation_required', 'The attachment requires file cleanup before permanent deletion.')
        if kind == 'meeting' and row.action_items.exists():
            raise DataConflict('record_has_dependents', 'Move or remove the action items before permanently deleting this meeting.')
        if kind == 'series':
            WorkspaceStudioMeetingDetails.objects.filter(series=row).update(series=None, slot=None)
        if kind == 'task':
            for link in row.google_task_links.values('user_id', 'tasklist_id', 'google_task_id'):
                GoogleTaskDeleteOutbox.objects.get_or_create(
                    **link, defaults={'task_id_at_deletion': row.pk},
                )
        # Fail closed on any unforeseen cascades or SET_NULL effects. Internal
        # join rows can disappear with their parent. Audit/revision records and
        # dependent records with their own identities remain intact.
        collector = Collector(using=row._state.db)
        collector.collect([row])
        cascades = set(collector.data) | {query.model for query in collector.fast_deletes if query.exists()}
        changes_other_rows = any(
            values.exists() if hasattr(values, 'exists') else bool(values)
            for groups in collector.field_updates.values() for values in groups
        )
        technical = {
            'project': {ProjectMembership, ResearchProjectProfile, WorkspaceStudioProject, WorkspaceStudioCanvas},
            'meeting': {WorkspaceStudioMeetingDetails},
        }.get(kind, set())
        if changes_other_rows or any(model is not type(row) and model not in technical
                                     and not model._meta.auto_created for model in cascades):
            raise DataConflict('record_has_dependents', 'Linked records or retained history still require this record.')
        if kind == 'project-note':
            CanonicalStudioExport.objects.filter(
                project=row.project, object_type='KnowledgeResource', object_id=row.pk,
            ).delete()
        if kind == 'task':
            CanonicalTaskSyncOutbox.objects.filter(project_id=row.project_id, task_id=row.pk).delete()
        _audit(request, workspace, kind, row, 'purged')
        collector.delete()
        entry.delete()
        return
    _audit(request, workspace, kind, row, 'purged')
    entry.delete()


def _retire_retained(request, workspace, entry, row):
    _audit(request, workspace, entry.kind, row, 'purged')
    entry.purged_at = timezone.now()
    entry.save(update_fields=['purged_at'])


def _identity(value):
    if type(value) is int and 0 < value <= DB_MAX_ID:
        return value
    raise DataConflict('invalid_record_id', 'Select a valid record.', 400)


def _page(request, workspace, *, trash=False):
    raw_cursor = request.GET.get('after', '0')
    if not raw_cursor.isascii() or not raw_cursor.isdecimal() or len(raw_cursor) > 18:
        raise DataConflict('invalid_page', 'This results page has expired.', 400)
    cursor = int(raw_cursor)
    kind = request.GET.get('kind', '')
    if kind and kind not in ENTITIES:
        raise DataConflict('invalid_entity_type', 'Select an entity type.', 400)
    if trash:
        entries = WorkspaceStudioTrash.objects.filter(workspace=workspace, pk__gt=cursor, purged_at__isnull=True)
        if kind:
            entries = entries.filter(kind=kind)
        if not _admin(request, workspace):
            entries = entries.filter(actor=request.user)
        page = list(entries.order_by('pk')[:BATCH_SIZE + 1])
        results = []
        for entry in page[:BATCH_SIZE]:
            try:
                row = _entity(request, workspace, entry.kind, int(entry.object_id))
            except DataConflict:
                continue
            results.append({'id': row.pk, 'kind': entry.kind, 'title': _title(entry.kind, row),
                            'removed_at': entry.removed_at.isoformat(), 'trash_id': entry.pk})
    else:
        if not _admin(request, workspace):
            raise DataConflict('permission_denied', 'Data Management is available to Core administrators.', 403)
        kind = kind or 'area'
        rows = exclude_trashed(_rows(request, workspace, kind), workspace, kind).filter(pk__gt=cursor)
        if kind == 'area':
            rows = rows.filter(active=True)
        query = request.GET.get('q', '').strip()[:100]
        if query and kind != 'notebook':
            rows = rows.filter(**{ENTITIES[kind].title + '__icontains': query})
        page = list(rows.order_by('pk')[:BATCH_SIZE + 1])
        results = [{'id': row.pk, 'kind': kind, 'title': _title(kind, row)} for row in page[:BATCH_SIZE]
                   if _visible(request, workspace, kind, row) and _manageable(request, workspace, kind, row)]
    return {'items': results, 'next': page[BATCH_SIZE - 1].pk if len(page) > BATCH_SIZE else None}


def _action(request, workspace, payload):
    action = payload.get('action')
    if action not in ('preview', 'trash', 'restore', 'purge', 'empty'):
        raise DataConflict('invalid_action', 'This data management action is unavailable.', 400)
    if action == 'empty':
        if not _admin(request, workspace):
            raise DataConflict('permission_denied', 'Only Core administrators may empty the Trash.', 403)
        if payload.get('confirm') != 'EMPTY':
            raise DataConflict('confirmation_required', 'Confirm emptying the Trash first.', 400)
        ids = WorkspaceStudioTrash.objects.filter(workspace=workspace, purged_at__isnull=True).order_by('pk').values_list('pk', flat=True)
        if ids.count() > BATCH_SIZE:
            raise DataConflict('batch_size_exceeded', 'Select up to 50 records at a time for permanent deletion.')
        targets = [{'trash_id': pk} for pk in ids[:BATCH_SIZE]]
    else:
        targets = payload.get('items')
        if not isinstance(targets, list) or not 1 <= len(targets) <= BATCH_SIZE or not all(isinstance(item, dict) for item in targets):
            raise DataConflict('invalid_selection', 'Select between 1 and 50 records.', 400)
    if action == 'purge' and payload.get('confirm') != 'DELETE':
        raise DataConflict('confirmation_required', 'Confirm permanent deletion first.', 400)

    results = []
    for item in targets:
        try:
            with transaction.atomic():
                if action in ('preview', 'trash'):
                    kind = item.get('kind')
                    if not isinstance(kind, str) or kind not in ENTITIES:
                        raise DataConflict('invalid_entity_type', 'Select an entity type.', 400)
                    identity = _identity(item.get('id'))
                    if kind == 'area' and action == 'trash':
                        Workspace.objects.select_for_update(no_key=True).get(pk=workspace.pk)
                    row = _entity(request, workspace, kind, identity, lock=action == 'trash')
                    if is_trashed(workspace, kind, identity):
                        raise DataConflict('already_trashed', 'This record is already in Trash.')
                    details = {'kind': kind, 'id': identity, 'title': _title(kind, row)}
                    if action == 'preview':
                        details.update(_inspect(workspace, kind, row))
                    else:
                        _trash(request, workspace, kind, row, item)
                else:
                    identity = _identity(item.get('trash_id'))
                    entry = WorkspaceStudioTrash.objects.select_for_update().filter(
                        workspace=workspace, pk=identity, purged_at__isnull=True,
                    ).first()
                    if not entry or (not _admin(request, workspace) and entry.actor_id != request.user.pk):
                        raise DataConflict('trash_entry_not_found', 'This Trash entry is unavailable.', 404)
                    row = _entity(request, workspace, entry.kind, int(entry.object_id), lock=True)
                    details = {'kind': entry.kind, 'id': row.pk, 'trash_id': entry.pk}
                    (_restore if action == 'restore' else _purge)(request, workspace, entry, row)
                results.append({'ok': True, **details})
        except DataConflict as exc:
            results.append({'ok': False, 'item': item, 'error': exc.code, 'message': exc.message, 'status': exc.status})
        except (ProtectedError, RestrictedError, IntegrityError):
            results.append({'ok': False, 'item': item, 'error': 'record_has_dependents',
                            'message': 'A linked record or concurrent change prevented this operation.', 'status': 409})
    return {'results': results, 'changed': sum(result['ok'] for result in results) if action != 'preview' else 0}


def trash_studio_record(request, workspace, kind, identity):
    """Keep the existing inline delete entry points on the same lifecycle."""
    result = _action(request, workspace, {'action': 'trash', 'items': [{'kind': kind, 'id': identity}]})['results'][0]
    return JsonResponse(result, status=result.get('status', 200))


@require_http_methods(['GET', 'POST'])
@studio_access
def studio_data_management(request, workspace):
    try:
        if request.method == 'GET':
            response = _page(request, workspace, trash=request.GET.get('trash') == '1')
            response['kinds'] = [{'id': kind, 'label': value.label} for kind, value in ENTITIES.items()]
        else:
            response = _action(request, workspace, _body(request) or {})
        return JsonResponse({'ok': True, **response})
    except DataConflict as exc:
        return JsonResponse({'ok': False, 'error': exc.code, 'message': exc.message}, status=exc.status)
