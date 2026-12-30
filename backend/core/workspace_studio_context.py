"""Resolve a Studio discussion target against the workspace and canonical ACLs."""

import re
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlencode

from .models import (
    WorkspaceStudioIdea, WorkspaceStudioMeetingDetails, WorkspaceStudioMeetingSeries,
    WorkspaceStudioTemplate,
)
from .operating_models import (
    KeyResult, OperatingMeeting, OperatingMilestone, OperatingProcess, OperatingTask,
    OperatingTaskChecklistItem, StrategicObjective, WorkStatus,
)
from .platform_access import can_comment, can_view
from .platform_runtime_v3 import core_access, core_role
from .workspace_studio_trash_models import is_trashed

PERSONAL_PAGES = frozenset(('mine', 'inbox', 'daily', 'profile'))
WORKSPACE_PAGES = frozenset((
    'allgraph', 'areas', 'archive', 'calendar', 'ideas', 'meetings', 'okrs', 'showroom',
    'templates', 'workload',
))
PROJECT_VIEWS = frozenset((
    'flow', 'stages', 'board', 'updates', 'project-notes', 'project-report', 'calendar', 'timeline', 'list', 'summary', 'workflow-review',
))
TASK_VIEWS = frozenset(('details', 'notes', 'activity', 'workflow', 'files'))
OBJECT_TOKEN = re.compile(r'[a-zA-Z0-9_:.-]{1,100}', re.ASCII)


def studio_id(raw):
    if type(raw) is int:
        return raw if 0 < raw < 2**63 else None
    if isinstance(raw, str) and re.fullmatch(r'[1-9][0-9]{0,18}', raw) and int(raw) < 2**63:
        return int(raw)
    return None


@dataclass(frozen=True)
class StudioContext:
    workspace: object
    kind: str
    identity: str
    title: str
    subject: object = None
    project: object = None
    task: object = None
    extra_boundary: object = None
    area_id: int = None
    owner_ids: tuple = ()
    personal_user: int = None
    admin_only: bool = False
    anchor: int = 0

    def can_read(self, user, *, member=False):
        if not user.is_active or not (member or core_access(user, self.workspace)):
            return False
        if self.personal_user is not None and user.pk != self.personal_user:
            return False
        if self.admin_only and core_role(user, self.workspace) not in ('owner', 'admin'):
            return False
        targets = {obj for obj in (self.subject, self.project, self.task, self.extra_boundary) if obj is not None}
        return all(can_view(user, target) for target in targets)

    def can_post(self, user):
        return self.can_read(user, member=True) and (
            self.subject is None or can_comment(user, self.subject)
        ) and (self.task is None or can_comment(user, self.task)) and (
            self.project is None or can_comment(user, self.project)
        )

    def can_download(self, user):
        from .platform_access import downloads_allowed
        return self.can_read(user, member=True) and all(
            downloads_allowed(obj) for obj in (self.subject, self.task, self.project, self.extra_boundary) if obj
        )

    def data(self, *, page='', view='', note_id=None):
        task_id = self.task.pk if self.task else None
        project_id = self.project.pk if self.project else None
        route = {}
        if project_id:
            route = {'page': 'area', 'project': project_id, 'view': view if view in PROJECT_VIEWS else 'flow'}
        elif self.kind == 'area':
            route = {'page': 'area', 'area': f'area-{self.identity}'}
        elif self.kind in ('meeting', 'meeting-series'):
            route = {'page': 'meetings', 'meeting': self.identity if self.kind == 'meeting' else ''}
        elif self.kind in ('objective', 'result'):
            route = {'page': 'okrs', 'objective': self.subject.pk if self.subject else self.identity}
            if self.kind == 'result':
                route['result'] = self.identity
        elif self.kind == 'idea':
            route = {'page': 'ideas', 'idea': self.identity}
        elif self.kind == 'template':
            route = {'page': 'templates'}
        elif self.kind == 'page':
            route = {'page': self.identity}
        elif self.kind == 'personal':
            route = {'page': page if page in PERSONAL_PAGES else 'mine'}
        if task_id:
            route.update(task=task_id, detail=view if view in TASK_VIEWS else 'details')
        if self.kind in ('canvas', 'kpi', 'milestone', 'checklist'):
            route.update(noteObject=self.identity, noteType=self.kind)
        if note_id:
            route['contextNote'] = str(note_id)
        return {
            'type': self.kind, 'id': self.identity, 'anchor': self.anchor,
            'title': self.title, 'page': page or route.get('page', 'mine'), 'view': view,
            'task_id': task_id, 'project_id': project_id, 'workflow_id': project_id, 'area_id': self.area_id,
            'object_id': self.identity if self.kind in ('canvas', 'kpi', 'milestone', 'checklist') else None,
            'url': '/workspace/core/studio' + ('#' + urlencode(route) if route else ''),
        }


def _project(workspace, identity):
    from .workspace_studio_api import _projects_for_workspace

    return _projects_for_workspace(workspace).filter(pk=identity).first()


def _project_scope(workspace, kind, identity, project, **fields):
    metadata = getattr(project, 'studio_project', None)
    if metadata:
        fields.setdefault('area_id', metadata.process_id)
    fields['owner_ids'] = tuple(dict.fromkeys((*fields.get('owner_ids', ()), project.owner_id)))
    return StudioContext(workspace, kind, identity, project=project, **fields)


def _meeting_scope(workspace, identity):
    if pk := studio_id(identity):
        meeting = OperatingMeeting.objects.filter(workspace=workspace, pk=pk).exclude(
            studio_google_event__sync_error='google_event_not_shared',
        ).select_related('workspace', 'studio_details').first()
        from .studio_scope import areas
        if meeting and meeting.process_id and not areas(workspace).filter(pk=meeting.process_id).exists():
            return None
        if not meeting or is_trashed(workspace, 'meeting', pk):
            return None
        details = getattr(meeting, 'studio_details', None)
        if (details and details.series_id and details.slot and
                not is_trashed(workspace, 'series', details.series_id)):
            identity = f'weekly:{details.series_id}:{details.slot.isoformat()}'
        return StudioContext(workspace, 'meeting', identity, meeting.title, subject=meeting,
                             area_id=meeting.process_id, owner_ids=(meeting.owner_id,))
    match = re.fullmatch(r'weekly:([1-9][0-9]{0,18}):(\d{4}-\d{2}-\d{2})', identity)
    if not match or not studio_id(match[1]):
        return None
    try:
        slot = date.fromisoformat(match[2])
    except ValueError:
        return None
    series = WorkspaceStudioMeetingSeries.objects.filter(pk=match[1], first__workspace=workspace).select_related(
        'first__workspace',
    ).first()
    if (not series or is_trashed(workspace, 'series', series.pk) or slot < series.start
            or (series.end and slot > series.end) or (slot - series.start).days % 7):
        return None
    details = WorkspaceStudioMeetingDetails.objects.filter(series=series, slot=slot).select_related(
        'meeting__workspace', 'meeting__studio_google_event',
    ).first()
    if details and is_trashed(workspace, 'meeting', details.meeting_id):
        return None
    if not details and series.defaults.get('retired_from') and match[2] >= series.defaults['retired_from']:
        return None
    meeting = details.meeting if details else series.first
    if getattr(getattr(meeting, 'studio_google_event', None), 'sync_error', '') == 'google_event_not_shared':
        return None
    return StudioContext(workspace, 'meeting', identity, meeting.title, subject=meeting,
                         area_id=meeting.process_id, owner_ids=(meeting.owner_id,))


def resolve_context(workspace, kind, identity='', anchor=0):
    """IDs in routes are untrusted. Resolve all parents and related boundaries."""
    if not isinstance(kind, str) or not isinstance(identity, (str, int)) or len(str(identity)) > 100:
        return None
    identity = str(identity)
    pk = studio_id(identity)
    trash_kind = {'meeting-series': 'series', 'objective': 'objective', 'result': 'result', 'meeting': 'meeting',
                  'task': 'task', 'checklist': 'checklist', 'milestone': 'milestone', 'idea': 'idea', 'template': 'template'}.get(kind)
    if pk and trash_kind and is_trashed(workspace, trash_kind, pk):
        return None
    if kind == 'workspace' and not identity:
        return StudioContext(workspace, kind, '', 'Workspace')
    if kind == 'personal' and pk:
        return StudioContext(workspace, kind, identity, 'Only me', personal_user=pk)
    if kind == 'page':
        if identity in WORKSPACE_PAGES:
            return StudioContext(workspace, kind, identity, identity.replace('allgraph', 'all work graph').title())
        if identity == 'admin':
            return StudioContext(workspace, kind, identity, 'Admin', admin_only=True)
    if kind == 'project' and pk and (project := _project(workspace, pk)):
        return _project_scope(workspace, kind, identity, project, title=project.title, subject=project)
    if kind in ('canvas', 'kpi') and studio_id(anchor) and OBJECT_TOKEN.fullmatch(identity):
        project = _project(workspace, anchor)
        if not project:
            return None
        if kind == 'kpi':
            metadata = getattr(project, 'studio_project', None)
            item = next((entry for entry in metadata.kpis if entry['id'] == identity), None) if metadata else None
            if item:
                return _project_scope(workspace, kind, identity, project, title=item['label'], subject=project, anchor=int(anchor))
            return None
        layout = getattr(project, 'studio_layout', None)
        if not layout:
            return None
        type_, _, object_id = identity.partition(':')
        collection = {'frame': 'frames', 'group': 'groups', 'loop': 'loops', 'node': 'nodes'}.get(type_)
        item = next((entry for entry in layout.canvas.get(collection, []) if entry.get('id') == object_id), None)
        if not item:
            return None
        other = _project(workspace, item['targetProjectId']) if collection == 'nodes' else None
        if collection == 'nodes' and not other:
            return None
        return _project_scope(
            workspace, kind, identity, project, title=other.title if other else item.get('label', item.get('name', type_.title())),
            subject=project, extra_boundary=other, anchor=int(anchor),
        )
    if kind in ('task', 'checklist') and pk:
        from . import studio_scope
        tasks = studio_scope.tasks(workspace).select_related(
            'workspace', 'project__workspace', 'project__studio_project', 'initiative',
        )
        if kind == 'task':
            task = tasks.filter(pk=pk).first()
            item = None
        else:
            item = OperatingTaskChecklistItem.objects.filter(pk=pk, task__workspace=workspace).first()
            task = tasks.filter(pk=item.task_id).first() if item else None
        if not task or (item and is_trashed(workspace, 'task', task.pk)):
            return None
        fields = {'title': item.title if item else task.title, 'subject': task, 'task': task,
                  'owner_ids': (task.owner_id,), 'area_id': task.initiative.process_id if task.initiative_id else None}
        if item and item.assigned_to_id:
            fields['owner_ids'] += (item.assigned_to_id,)
        if task.project:
            if is_trashed(workspace, 'project', task.project_id):
                return None
            if not fields['area_id']:
                fields.pop('area_id')
            return _project_scope(workspace, kind, identity, task.project, **fields)
        return StudioContext(workspace, kind, identity, **fields)
    if kind == 'milestone' and pk:
        row = OperatingMilestone.objects.filter(workspace=workspace, pk=pk).select_related(
            'workspace', 'initiative', 'project__workspace', 'project__studio_project',
        ).first()
        if row and (not row.project_id or _project(workspace, row.project_id)):
            fields = {'title': row.title, 'subject': row, 'owner_ids': (row.owner_id,), 'area_id': row.initiative.process_id}
            if row.project:
                return _project_scope(workspace, kind, identity, row.project, **fields)
            return StudioContext(workspace, kind, identity, **fields)
    if kind == 'area' and pk:
        row = OperatingProcess.objects.filter(workspace=workspace, pk=pk, active=True).select_related('workspace').first()
        if row:
            return StudioContext(workspace, kind, identity, row.name, subject=row, area_id=pk, owner_ids=(row.owner_id,))
    if kind == 'meeting':
        return _meeting_scope(workspace, identity)
    if kind == 'meeting-series' and pk:
        row = WorkspaceStudioMeetingSeries.objects.filter(pk=pk, first__workspace=workspace).select_related('first__workspace').first()
        if row:
            return StudioContext(workspace, kind, identity, row.first.title, subject=row.first, area_id=row.first.process_id,
                                 owner_ids=(row.first.owner_id,))
    if kind == 'objective' and pk:
        row = StrategicObjective.objects.filter(workspace=workspace, pk=pk).select_related('workspace').first()
        if row and row.status != WorkStatus.ARCHIVED:
            return StudioContext(workspace, kind, identity, row.title, subject=row, owner_ids=(row.owner_id,))
    if kind == 'result' and pk:
        row = KeyResult.objects.filter(objective__workspace=workspace, pk=pk).select_related('objective__workspace').first()
        if row and row.objective.status != WorkStatus.ARCHIVED:
            return StudioContext(workspace, kind, identity, row.title, subject=row.objective,
                                 owner_ids=(row.owner_id, row.objective.owner_id))
    if kind == 'idea' and pk:
        row = WorkspaceStudioIdea.objects.filter(workspace=workspace, pk=pk).select_related(
            'project__workspace', 'project__studio_project',
        ).first()
        if row and row.project_id:
            return _project_scope(workspace, kind, identity, row.project, title=row.title, subject=row.project,
                                  owner_ids=(row.author_id,), area_id=row.process_id)
    if kind == 'template' and pk:
        row = WorkspaceStudioTemplate.objects.filter(workspace=workspace, pk=pk).first()
        if row:
            return StudioContext(workspace, kind, identity, row.name, personal_user=row.author_id, owner_ids=(row.author_id,))
    return None


def normalize_context(workspace, user, payload):
    if not isinstance(payload, dict) or set(payload) - {'type', 'id', 'anchor', 'page', 'view'}:
        return None
    kind, identity = payload.get('type'), payload.get('id', '')
    if kind == 'personal' and not identity:
        identity = user.pk
    context = resolve_context(workspace, kind, identity, payload.get('anchor', 0))
    if not context or not context.can_read(user, member=True):
        return None
    return context
