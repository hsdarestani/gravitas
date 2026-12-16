"""Reversible Studio deletion with explicit ownership and dependency rules."""

import json
import logging
import re
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from itertools import islice
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.db.models.deletion import Collector, ProtectedError, RestrictedError
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from . import operating_api
from .canonical_models import CanonicalFile, CanonicalStudioExport, CanonicalTaskSyncOutbox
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
    OperatingTaskPredecessor, StrategicObjective, WorkStatus,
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
    'initiative': Entity(Initiative, 'title', 'Initiatives'),
    'cycle': Entity(OperatingCycle, 'name', 'Operating cycles'),
    'resource': Entity(KnowledgeResource, 'title', 'Project resources', 'project'),
    'project-membership': Entity(ProjectMembership, 'user__username', 'Project memberships', 'project'),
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

logger = logging.getLogger(__name__)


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
    if kind == 'project-membership':
        return entity.model.objects.filter(project__in=projects).exclude(user_id=F('project__owner_id')).select_related(
            'project', 'user',
        )
    if kind == 'resource':
        return entity.model.objects.filter(project__in=projects).exclude(
            kind=KnowledgeResource.Kind.NOTE, metadata__studio_note=True,
        ).select_related('workspace', 'project', 'owner')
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
    if kind == 'project-membership':
        return can_manage(request.user, row.project)
    if kind in ('project', 'project-note', 'resource', 'milestone'):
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
    if kind in ('objective', 'result', 'initiative', 'cycle'):
        return admin
    if kind == 'project-membership':
        return False  # Memberships are included only with a retired project; its ACL is suspended atomically.
    if kind in ('project-note', 'resource'):
        return row.owner_id == user.pk or can_manage(user, row.project)
    if kind == 'milestone':
        return admin or (row.project_id and user.pk == row.project.owner_id) or row.owner_id == user.pk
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
            'prerequisite task': exclude_trashed(OperatingTask.objects.filter(pk=row.dependency_id), workspace, 'task'),
            'tasks using this prerequisite': exclude_trashed(row.dependants.all(), workspace, 'task'),
            'additional dependency edges': exclude_trashed(
                OperatingTaskPredecessor.objects.filter(Q(task=row) | Q(predecessor=row)), workspace, 'dependency'),
            'checklist items': exclude_trashed(row.checklist_items.all(), workspace, 'checklist'),
            'comments': exclude_trashed(row.board_comments.all(), workspace, 'comment'),
            'attachments': exclude_trashed(row.board_attachments.all(), workspace, 'attachment'),
        }
    if kind == 'meeting':
        details = getattr(row, 'studio_details', None)
        series = WorkspaceStudioMeetingSeries.objects.filter(pk=details.series_id if details and details.slot else None)
        return {'action items': row.action_items.all(), 'recurrence': exclude_trashed(series, workspace, 'series')}
    if kind == 'series':
        return {'materialized meetings': exclude_trashed(OperatingMeeting.objects.filter(studio_details__series=row), workspace, 'meeting')}
    if kind == 'objective':
        return {'key results': exclude_trashed(row.key_results.all(), workspace, 'result')}
    if kind == 'initiative':
        return {'tasks': row.tasks.all(), 'milestones': row.milestones.all()}
    if kind == 'cycle':
        return {'tasks using this cycle': row.tasks.all(), 'milestones using this cycle': row.milestones.all()}
    if kind == 'result':
        return {'initiatives': exclude_trashed(row.initiatives.all(), workspace, 'initiative'), 'check-ins': row.studio_checkins.all(), 'linked projects': row.studio_links.all()}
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
        choices = ['tree-all', 'tree-selected', 'move']
        if not any(counts[key] for key, (_, required) in AREA_LINKS.items() if required):
            choices.append('unassign')
    protected = _protected(_project(kind, row), row, kind)
    if kind == 'task' and (row.dependency_id or counts.get('subtasks') or counts.get('tasks using this prerequisite')
                           or counts.get('additional dependency edges')):
        choices = ['detach', 'cascade'] if counts.get('subtasks') else ['unlink']
        if counts.get('subtasks'):
            choices.insert(1, 'reparent')
    if kind == 'task' and any(counts.get(name) for name in ('subtasks', 'checklist items', 'comments', 'attachments')):
        choices.append('tree-all')
    if kind == 'objective' and counts.get('key results'):
        choices = ['tree-all', 'retire-results']
    if kind == 'result' and counts.get('initiatives'):
        choices = ['tree-all', 'retain']
    if kind in ('project', 'initiative') and any(counts.values()):
        choices = ['tree-all']
    if kind == 'area' and counts.get('initiatives', 0) + counts.get('cycles', 0) == 0:
        choices = [mode for mode in choices if mode not in ('tree-all', 'tree-selected')]
    if kind == 'series':
        choices = ['retain', 'entire-series']
    if kind == 'meeting' and counts.get('recurrence'):
        choices = ['occurrence', 'future', 'entire-series']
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


def _preview_records(request, workspace, kind, row):
    samples = {}
    for name, related in _dependencies(workspace, kind, row).items():
        names = []
        for item in related.order_by('pk')[:12]:
            target = (item.predecessor if item.task_id == row.pk else item.task
                      ) if isinstance(item, OperatingTaskPredecessor) else item
            if isinstance(target, WorkspaceStudioProject):
                target = target.project
            if isinstance(target, WorkspaceStudioMeetingSeries):
                target = target.first
            if isinstance(target, OperatingMeeting) and not _visible(request, workspace, 'meeting', target):
                continue
            if isinstance(target, (OperatingTask, ResearchProject, KnowledgeResource, OperatingMilestone)):
                if not can_view(request.user, target) or isinstance(target, OperatingTask) and not _visible(request, workspace, 'task', target):
                    continue
            task = getattr(target, 'task', None)
            if task and not _visible(request, workspace, 'task', task):
                continue
            title = getattr(target, 'title', None) or getattr(target, 'name', None) or getattr(target, 'body', None)
            if title:
                names.append({'id': target.pk, 'title': str(title)[:180]})
        samples[name] = names
    return samples


def _trash_task_links(request, workspace, row, mode, destination):
    edges = list(OperatingTaskPredecessor.objects.filter(Q(task=row) | Q(predecessor=row)))
    related_ids = {edge.task_id for edge in edges} | {edge.predecessor_id for edge in edges}
    related_ids.discard(row.pk)
    incoming = OperatingTask.objects.filter(dependency=row, workspace=workspace)
    related_ids.update(incoming.values_list('pk', flat=True))
    related = OperatingTask.objects.filter(pk__in=related_ids, workspace=workspace).select_related('project', 'workspace')
    if len(related_ids) != len(related) or any(not _visible(request, workspace, 'task', task) or
            not can_edit(request.user, task) for task in related):
        raise DataConflict('dependency_permission_required', 'A linked task requires edit access before its dependency can be removed.', 403)
    children = list(exclude_trashed(row.subtasks.select_for_update(), workspace, 'task'))
    parent = None
    if mode == 'reparent':
        parent = _entity(request, workspace, 'task', _identity(destination), lock=True)
        ancestry = set()
        ancestor = parent
        while ancestor and ancestor.pk not in ancestry:
            ancestry.add(ancestor.pk)
            ancestor = ancestor.parent
        if row.pk in ancestry or parent.project_id != row.project_id or is_trashed(workspace, 'task', parent.pk):
            raise DataConflict('invalid_destination', 'Choose an accessible task in the same project outside this task’s subtree.', 400)
    for child in children:
        if mode == 'cascade':
            child = _entity(request, workspace, 'task', child.pk, lock=True)
            _trash(request, workspace, 'task', child, {'mode': 'cascade'})
        else:
            if not _visible(request, workspace, 'task', child) or not can_edit(request.user, child):
                raise DataConflict('child_permission_required', 'A subtask requires edit access before it can be moved.', 403)
            if child.workflow_position is not None:
                raise DataConflict('workflow_step_protected', 'A generated step must remain in its parent workflow.')
            child.parent = parent
            try:
                child.clean()
                child.validate_constraints()
            except ValidationError as exc:
                raise DataConflict('invalid_child_parent', 'A subtask cannot be assigned to that parent. Choose another destination.') from exc
            from .canonical_projects import suppress
            with suppress():
                child.save(update_fields=['parent', 'updated_at'])
            _queue_native_change('task', child)
    incoming_ids = set(incoming.values_list('pk', flat=True))
    incoming.update(dependency=None, updated_at=timezone.now())
    for task in related:
        if task.pk in incoming_ids:
            _queue_native_change('task', task)
    OperatingTask.objects.filter(pk=row.pk).update(dependency=None)
    OperatingTaskPredecessor.objects.filter(pk__in=[edge.pk for edge in edges]).delete()


def _trash_meeting_scope(request, workspace, row, mode):
    details = row.studio_details
    series = WorkspaceStudioMeetingSeries.objects.select_for_update().get(pk=details.series_id, first__workspace=workspace)
    if mode == 'occurrence':
        return
    records = OperatingMeeting.objects.filter(workspace=workspace, studio_details__series=series).exclude(pk=row.pk)
    if mode == 'future':
        records = records.filter(studio_details__slot__gte=details.slot)
    _trash_series_meetings(request, workspace, records)
    if mode == 'future':
        series.defaults = {**series.defaults, 'retired_from': details.slot.isoformat(), 'retired_anchor': row.pk}
        series.save(update_fields=['defaults'])
    else:
        _trash(request, workspace, 'series', _entity(request, workspace, 'series', series.pk, lock=True), {'mode':'retain'})


def _trash_series_meetings(request, workspace, records):
    for meeting in exclude_trashed(records, workspace, 'meeting'):
        record = _entity(request, workspace, 'meeting', meeting.pk, lock=True)
        if _protected(None, record, 'meeting'):
            raise DataConflict('external_calendar', 'A related meeting still belongs to a connected calendar.')
        WorkspaceStudioTrash.objects.create(workspace=workspace, kind='meeting', object_id=str(record.pk), actor=request.user)
        _audit(request, workspace, 'meeting', record, 'trashed')


def _virtual_meeting(request, workspace, key, *, lock):
    from .workspace_studio_projects import studio_meeting_record

    match = re.fullmatch(r'weekly:([1-9][0-9]{0,18}):(\d{4}-\d{2}-\d{2})', key)
    if not match:
        raise DataConflict('invalid_selection', 'Select a meeting occurrence.', 400)
    series = _entity(request, workspace, 'series', _identity(int(match[1])), lock=lock)
    try:
        slot = date.fromisoformat(match[2])
    except ValueError as exc:
        raise DataConflict('invalid_selection', 'Select a valid meeting date.', 400) from exc
    if (is_trashed(workspace, 'series', series.pk) or slot < series.start or
            (series.end and slot > series.end) or (slot - series.start).days % 7 or
            (series.defaults.get('retired_from') and match[2] >= series.defaults['retired_from'])):
        raise DataConflict('record_not_found', 'This meeting occurrence is no longer available.', 404)
    existing = WorkspaceStudioMeetingDetails.objects.filter(series=series, slot=slot).first()
    if existing:
        if is_trashed(workspace, 'meeting', existing.meeting_id):
            raise DataConflict('already_trashed', 'This meeting is already in Trash.')
        return _entity(request, workspace, 'meeting', existing.meeting_id, lock=lock)
    if lock:
        return studio_meeting_record(workspace, key)
    return {
        'kind': 'meeting', 'id': key, 'title': series.defaults.get('title', series.first.title),
        'choices': ['occurrence', 'future', 'entire-series'], 'blocked': '',
        'dependencies': {'recurrence': 1},
        'dependency_records': {'recurrence': [{'id': series.pk, 'title': series.first.title}]},
    }


def _owned_children(workspace, kind, row):
    """Only explicit ownership can expand the operation; shared edges cannot."""
    children = {
        'area': lambda: {'initiative': row.initiatives.all(), 'cycle': row.cycles.all()},
        'project': lambda: {
            'task': OperatingTask.objects.filter(project=row, workspace=workspace, parent__isnull=True),
            'project-note': row.resources.filter(kind=KnowledgeResource.Kind.NOTE, metadata__studio_note=True),
            'resource': row.resources.exclude(kind=KnowledgeResource.Kind.NOTE, metadata__studio_note=True),
            'milestone': row.operating_milestones.filter(workspace=workspace),
            'project-membership': row.memberships.exclude(user_id=row.owner_id),
        },
        'initiative': lambda: {
            'task': row.tasks.filter(project__isnull=True, parent__isnull=True),
            'milestone': row.milestones.filter(project__isnull=True),
        },
        'task': lambda: {
            'task': row.subtasks.filter(workspace=workspace, project_id=row.project_id),
            'checklist': row.checklist_items.all(),
            'comment': row.board_comments.filter(parent__isnull=True),
            'attachment': row.board_attachments.all(),
            'external-link': row.external_links.all(),
        },
        'objective': lambda: {'result': row.key_results.all()},
        'result': lambda: {'initiative': row.initiatives.all()},
        'comment': lambda: {'comment': row.replies.all()},
    }.get(kind)
    if not children:
        return []
    return [(related_kind, item) for related_kind, rows in children().items()
            for item in exclude_trashed(rows, workspace, related_kind).order_by('pk')]


def _walk_owned(request, workspace, kind, row, *, lock=False):
    """Check permissions for every descendant before returning a plan."""
    visited = {(kind, row.pk)}

    def visit(parent_kind, parent, depth):
        nodes = []
        if depth > 80:
            raise DataConflict('tree_too_deep', 'This hierarchy exceeds the supported depth.')
        for child_kind, child in _owned_children(workspace, parent_kind, parent):
            key = (child_kind, child.pk)
            if key in visited:
                continue
            visited.add(key)
            if child_kind == 'project-membership':
                # Memberships are scoped by the authorized project and never touch user accounts.
                if lock:
                    child = ProjectMembership.objects.select_for_update().get(pk=child.pk)
            else:
                child = _entity(request, workspace, child_kind, child.pk, lock=lock)
            nodes.append((child_kind, child, visit(child_kind, child, depth + 1)))
        return nodes

    return visit(kind, row, 0)


def _tree_json(nodes):
    return [{'id': row.pk, 'kind': kind, 'title': _title(kind, row), 'children': _tree_json(children)}
            for kind, row, children in nodes]


def _tree_receipt(nodes):
    identity = [(kind, row.pk, _tree_receipt(children)) for kind, row, children in nodes]
    return sha256(json.dumps(identity, separators=(',', ':')).encode()).hexdigest()


def _record_owned(request, workspace, root, nodes):
    for kind, child, descendants in nodes:
        WorkspaceStudioTrash.objects.create(workspace=workspace, kind=kind, object_id=str(child.pk),
                                            actor=request.user, cascade_root=root)
        if root.kind != 'project':
            _queue_native_change(kind, child)
        _audit(request, workspace, kind, child, 'trashed')
        _record_owned(request, workspace, root, descendants)


def _trash(request, workspace, kind, row, op):
    plan = _inspect(workspace, kind, row)
    if plan['blocked']:
        raise DataConflict('record_protected', plan['blocked'])
    mode = op.get('mode', 'retain')
    if mode == 'cascade' and kind == 'task' and 'cascade' not in plan['choices']:
        mode = 'unlink' if 'unlink' in plan['choices'] else 'retain'
    if mode not in plan['choices']:
        raise DataConflict('dependency_action_required', 'Choose how to handle the dependent records.')
    tree = []
    if mode in ('tree-all', 'tree-selected'):
        selection = None
        if mode == 'tree-selected':
            values = op.get('dependents')
            if not isinstance(values, list) or not values or any(not isinstance(value, str) for value in values):
                raise DataConflict('select_dependents', 'Select at least one owned record to move to Trash.', 400)
            selection = set(values)
        tree = _walk_owned(request, workspace, kind, row, lock=True)
        if op.get('tree_receipt') != _tree_receipt(tree):
            raise DataConflict('selection_changed', 'Owned records changed. Open the preview and review the hierarchy again.')
        if selection is not None:
            tree = [(child_kind, child, descendants) for child_kind, child, descendants in tree
                    if f'{child_kind}:{child.pk}' in selection]
        if selection is not None and selection != {f'{child_kind}:{child.pk}' for child_kind, child, _ in tree}:
            raise DataConflict('selection_changed', 'Owned records changed. Open the preview and select them again.')
    if kind == 'area':
        target = _destination(workspace, op.get('destination'), kind, 'destination work area') if op.get('destination') and mode in ('move', 'tree-selected') else None
        if mode == 'move' and not target:
            raise DataConflict('invalid_destination', 'Select a destination work area.', 400)
        if target and target.pk == row.pk:
            raise DataConflict('invalid_destination', 'Select a different work area.', 400)
        links = _area_links(row)
        projects = _projects_for_workspace(workspace, include_trashed=True).filter(
            pk__in=links['projects'].values('project_id'),
        )
        with access_batch(request.user, projects):
            if any(not can_manage(request.user, project) for project in projects) or projects.count() != links['projects'].count():
                raise DataConflict('area_has_restricted_projects', 'The area has linked projects you cannot move.')
        for name, rows in links.items():
            dependent_kind = {'initiatives': 'initiative', 'cycles': 'cycle'}.get(name)
            if dependent_kind:
                rows = exclude_trashed(rows, workspace, dependent_kind)
                rows = rows.exclude(pk__in=[child.pk for child_kind, child, _ in tree if child_kind == dependent_kind])
                if not target:
                    if rows.exists():
                        raise DataConflict('remaining_required_children', 'Select all remaining initiatives and cycles or choose a destination.')
                    continue
            rows.update(process=target)
        OperatingProcess.objects.filter(pk=row.pk).update(active=False)
    if kind == 'task' and mode not in ('retain', 'tree-all'):
        _trash_task_links(request, workspace, row, mode, op.get('destination'))
    if kind == 'meeting' and mode in ('occurrence', 'future', 'entire-series'):
        _trash_meeting_scope(request, workspace, row, mode)
    if kind == 'series' and mode == 'entire-series':
        records = OperatingMeeting.objects.filter(workspace=workspace, studio_details__series=row)
        _trash_series_meetings(request, workspace, records)
    if kind == 'objective' and mode == 'retire-results':
        for result in exclude_trashed(row.key_results.select_for_update(), workspace, 'result'):
            WorkspaceStudioTrash.objects.create(workspace=workspace, kind='result', object_id=str(result.pk), actor=request.user)
            _audit(request, workspace, 'result', result, 'trashed')
    root = WorkspaceStudioTrash.objects.create(workspace=workspace, kind=kind, object_id=str(row.pk), actor=request.user)
    _record_owned(request, workspace, root, tree)
    if kind == 'project' and _project_external(row):
        from .studio_native_retirement import queue
        queue(root, 'trash')
    _queue_native_change(kind, row)
    _audit(request, workspace, kind, row, 'trashed')
    return root


def _queue_native_change(kind, row):
    if kind == 'task' and row.project_id and _project_external(row.project):
        from .canonical_task_outbox import queue_task_sync
        queue_task_sync(row)
    if kind in ('project-note', 'resource'):
        from .canonical_studio_exports import queue_studio_export
        queue_studio_export(row)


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
    if entry.native_operation:
        if entry.native_operation != 'trash' or entry.native_state != 'complete':
            raise DataConflict('native_retirement_pending', 'Finish the native Trash operation before restoring the hierarchy.')
        from .studio_native_retirement import queue
        queue(entry, 'restore')
        _audit(request, workspace, kind, row, 'restore_requested')
        return
    project = _project(kind, row)
    if project and kind != 'project' and is_trashed(workspace, 'project', project.pk):
        raise DataConflict('restore_parent_first', 'Restore the parent project before restoring this record.')
    nontask_parent = ENTITIES[kind].scope == 'task__workspace' and row.task_id
    task_parent = row.parent_id if kind == 'task' else nontask_parent
    if task_parent and is_trashed(workspace, 'task', task_parent):
        raise DataConflict('restore_parent_first', 'Restore the parent task before restoring this record.')
    if kind == 'dependency':
        from .studio_canvas import validate_dependency_addition

        if is_trashed(workspace, 'task', row.predecessor_id):
            raise DataConflict('restore_parent_first', 'Restore the prerequisite task before restoring this dependency.')
        if row.task.project_id != row.predecessor.project_id or row.task_id == row.predecessor_id:
            raise DataConflict('invalid_dependency', 'Choose two different tasks in the same project.')
        if row.task.status in (WorkStatus.ACTIVE, WorkStatus.DONE) and row.predecessor.status != WorkStatus.DONE:
            raise DataConflict('task_already_started', 'A task already started cannot gain an unfinished prerequisite.')
        Workspace.objects.select_for_update().get(pk=workspace.pk)
        try:
            validate_dependency_addition(workspace, row.task.project_id, row.predecessor_id, row.task_id)
        except ValidationError as exc:
            raise DataConflict(exc.messages[0], 'Restoring this dependency would conflict with the current workflow.') from exc
    if kind == 'result' and is_trashed(workspace, 'objective', row.objective_id):
        raise DataConflict('restore_parent_first', 'Restore the parent objective before restoring the key result.')
    if kind == 'meeting':
        series_id = getattr(getattr(row, 'studio_details', None), 'series_id', None)
        if series_id and not is_trashed(workspace, 'series', series_id):
            series = WorkspaceStudioMeetingSeries.objects.select_for_update().get(pk=series_id)
            if series.defaults.get('retired_anchor') == row.pk:
                series.defaults = {key: value for key, value in series.defaults.items()
                                   if key not in ('retired_from', 'retired_anchor')}
                series.save(update_fields=['defaults'])
    if kind == 'area':
        existing = OperatingProcess.objects.filter(workspace=workspace, active=True, name__iexact=row.name)
        if existing.exclude(pk=row.pk).exists():
            raise DataConflict('area_name_exists', 'An active work area now uses this name.')
        OperatingProcess.objects.filter(pk=row.pk).update(active=True)
    _audit(request, workspace, kind, row, 'restored')
    for child in entry.cascade_members.all():
        if child.kind in ('task', 'project-note', 'resource'):
            _queue_native_change(child.kind, ENTITIES[child.kind].model.objects.get(pk=child.object_id))
    entry.cascade_members.all().delete()
    entry.delete()
    _queue_native_change(kind, row)


def _remove_uploaded_file(workspace_id, row_id, path):
    try:
        path.unlink(missing_ok=True)
    except OSError:
        logger.exception('Could not remove retired attachment %s in workspace %s', row_id, workspace_id)


def _purge(request, workspace, entry, row):
    kind = entry.kind
    if entry.native_operation:
        if entry.native_operation != 'trash' or entry.native_state != 'complete':
            raise DataConflict('native_retirement_pending', 'Finish the native Trash operation before permanently deleting the hierarchy.')
        from .studio_native_retirement import queue
        queue(entry, 'purge')
        _audit(request, workspace, kind, row, 'purge_requested')
        return
    if entry.cascade_members.exists() or kind in ('cycle', 'initiative'):
        entry.cascade_members.update(purged_at=timezone.now())
        _retire_retained(request, workspace, entry, row)
        return
    protected = _protected(_project(kind, row), row, kind)
    if protected:
        raise DataConflict('record_protected', protected)
    project = _project(kind, row)
    if kind in ('task', 'project-note', 'resource') and project and _project_external(project):
        if (CanonicalFile.objects.filter(project=project, object_type=type(row).__name__, object_id=row.pk, deleted=False).exists()
                or kind == 'task' and CanonicalTaskSyncOutbox.objects.filter(project=project, task_id=row.pk).exists()
                or kind in ('project-note', 'resource') and CanonicalStudioExport.objects.filter(
                    project=project, object_type='KnowledgeResource', object_id=row.pk,
                ).exists()):
            raise DataConflict('native_retirement_pending', 'File retirement is pending or requires a Nextcloud revision check. The record remains in Trash.')
        _retire_retained(request, workspace, entry, row)
        return
    if kind == 'area' and row.key in OperatingProcess.Key.values:
        # The operating model initializes missing built-in keys. Keeping the
        # inactive key prevents automatic recreation after irreversible removal.
        OperatingProcess.objects.filter(pk=row.pk).update(owner=None, flow=[], cadence=[], kpis=[], studio_task_presets=[])
    elif kind in ('task', 'meeting', 'objective', 'result', 'project-note', 'comment') and any(
            rows.exists() for rows in _dependencies(workspace, kind, row).values()):
        _retire_retained(request, workspace, entry, row)
        return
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
            root = (Path(settings.CORE_UPLOAD_ROOT) / 'tasks' / str(row.task_id)).resolve()
            path = Path(row.storage_path).resolve()
            if path.parent != root or row.storage_path and Path(row.storage_path).is_symlink():
                raise DataConflict('attachment_storage_unknown', 'This file is outside the task upload directory and requires storage reconciliation.')
            if OperatingTaskAttachment.objects.filter(storage_path=row.storage_path).exclude(pk=row.pk).exists():
                raise DataConflict('attachment_storage_shared', 'Another attachment uses this file and must be preserved.')
            transaction.on_commit(lambda: _remove_uploaded_file(workspace.pk, row.pk, path))
        if kind == 'meeting' and row.action_items.exists():
            _retire_retained(request, workspace, entry, row)
            return
        if kind == 'meeting' and getattr(row, 'studio_details', None) and row.studio_details.series_id:
            if not is_trashed(workspace, 'series', row.studio_details.series_id):
                _retire_retained(request, workspace, entry, row)
                return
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
        if kind in ('project-note', 'resource'):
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
        entries = WorkspaceStudioTrash.objects.filter(workspace=workspace, pk__gt=cursor, purged_at__isnull=True, cascade_root__isnull=True)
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
                            'removed_at': entry.removed_at.isoformat(), 'trash_id': entry.pk,
                            'native_state': entry.native_state, 'native_operation': entry.native_operation})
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
    if action not in ('preview', 'trash', 'restore', 'purge', 'empty', 'retry'):
        raise DataConflict('invalid_action', 'This data management action is unavailable.', 400)
    if action == 'empty':
        if not _admin(request, workspace):
            raise DataConflict('permission_denied', 'Only Core administrators may empty the Trash.', 403)
        if payload.get('confirm') != 'EMPTY':
            raise DataConflict('confirmation_required', 'Confirm emptying the Trash first.', 400)
        ids = WorkspaceStudioTrash.objects.filter(workspace=workspace, purged_at__isnull=True, cascade_root__isnull=True).order_by('pk').values_list('pk', flat=True)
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
                    raw_id = item.get('id')
                    virtual = kind == 'meeting' and isinstance(raw_id, str) and raw_id.startswith('weekly:')
                    identity = raw_id if virtual else _identity(raw_id)
                    if kind == 'area' and action == 'trash':
                        Workspace.objects.select_for_update(no_key=True).get(pk=workspace.pk)
                    row = (_virtual_meeting(request, workspace, identity, lock=action == 'trash') if virtual
                           else _entity(request, workspace, kind, identity, lock=action == 'trash'))
                    if isinstance(row, dict):
                        results.append({'ok': True, **row})
                        continue
                    if is_trashed(workspace, kind, row.pk):
                        raise DataConflict('already_trashed', 'This record is already in Trash.')
                    details = {'kind': kind, 'id': identity, 'title': _title(kind, row)}
                    if action == 'preview':
                        details.update(_inspect(workspace, kind, row))
                        details['dependency_records'] = _preview_records(request, workspace, kind, row)
                        if 'tree-all' in details['choices']:
                            tree = _walk_owned(request, workspace, kind, row)
                            details['tree'] = _tree_json(tree)
                            details['tree_receipt'] = _tree_receipt(tree)
                        details['native'] = kind == 'project' and _project_external(row)
                        if 'reparent' in details['choices']:
                            candidates = exclude_trashed(OperatingTask.objects.filter(
                                workspace=workspace, project_id=row.project_id,
                            ).exclude(Q(pk=row.pk) | Q(parent=row)).order_by('title', 'pk'), workspace, 'task')
                            authorized = (task for task in candidates.iterator() if _visible(request, workspace, 'task', task)
                                          and can_edit(request.user, task))
                            details['destinations'] = [{'id': task.pk, 'title': task.title} for task in islice(authorized, 100)]
                            if not details['destinations']:
                                details['choices'].remove('reparent')
                    else:
                        entry = _trash(request, workspace, kind, row, item)
                        details['queued'] = entry.native_state == 'queued'
                else:
                    identity = _identity(item.get('trash_id'))
                    entry = WorkspaceStudioTrash.objects.select_for_update().filter(
                        workspace=workspace, pk=identity, purged_at__isnull=True, cascade_root__isnull=True,
                    ).first()
                    if not entry or (not _admin(request, workspace) and entry.actor_id != request.user.pk):
                        raise DataConflict('trash_entry_not_found', 'This Trash entry is unavailable.', 404)
                    row = _entity(request, workspace, entry.kind, int(entry.object_id), lock=True)
                    details = {'kind': entry.kind, 'id': row.pk, 'trash_id': entry.pk}
                    if action == 'retry':
                        if entry.native_state != 'failed' or not entry.native_operation:
                            raise DataConflict('native_retry_unavailable', 'This record is not waiting for a retry.')
                        from .studio_native_retirement import queue
                        queue(entry, entry.native_operation)
                    else:
                        (_restore if action == 'restore' else _purge)(request, workspace, entry, row)
                    details['queued'] = entry.native_state == 'queued'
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
            response['kinds'] = [{'id': kind, 'label': value.label} for kind, value in ENTITIES.items()
                                 if kind != 'project-membership']
        else:
            response = _action(request, workspace, _body(request) or {})
        return JsonResponse({'ok': True, **response})
    except DataConflict as exc:
        return JsonResponse({'ok': False, 'error': exc.code, 'message': exc.message}, status=exc.status)
