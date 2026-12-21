"""Paginated Studio audit, with current object ACLs and safe event metadata."""
from collections import Counter
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db.models import Count, Q
from django.db.models.functions import TruncDay, TruncWeek
from django.http import JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from django.views.decorators.http import require_GET

from .layer_models import ActivityEvent
from .models import KnowledgeResource, WorkspaceMembership, WorkspaceStudioContextNote
from .operating_models import OperatingMeeting, OperatingMilestone, OperatingProcess, OperatingTask
from .platform_access import access_batch, can_view
from .platform_models import ProjectAuditEvent
from .platform_runtime_v3 import core_role
from .workspace_studio_api import _projects_for_workspace, _person, error, studio_access
from .workspace_studio_context import resolve_context

LOCAL_ZONE = ZoneInfo('Asia/Tehran')
PAGE_SIZE = 30
PROJECT_EVENT_ENTITIES = {
    'ResearchProject': 'project',
    'OperatingTask': 'task',
    'OperatingMilestone': 'milestone',
    'WorkspaceStudioWorkflowReview': 'workflow',
    'KnowledgeResource': 'note',
}
STREAM_EVENT_ENTITIES = {
    'project': 'project',
    'research_project': 'project',
    'operating_task': 'task',
    'operating_process': 'area',
    'operating_meeting': 'meeting',
    'user': 'member',
}
ENTITY_VALUES = frozenset({
    *PROJECT_EVENT_ENTITIES.values(), *STREAM_EVENT_ENTITIES.values(),
    'trash', 'context_note', 'checklist',
})
USER_ACTIONS = ('user.access_updated', 'studio.member_added', 'team.member_added', 'team.member_updated', 'team.member_removed')


def _number(raw):
    if not raw:
        return None
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 19 or not 0 < int(raw) < 2**63:
        raise ValueError
    return int(raw)


def _local_time(raw):
    timestamp = parse_datetime(raw)
    if timestamp is not None:
        return timestamp if timezone.is_aware(timestamp) else timestamp.replace(tzinfo=LOCAL_ZONE)
    day = parse_date(raw)
    if day is None:
        raise ValueError
    return datetime.combine(day, time.min, LOCAL_ZONE)


def _window(query):
    today = timezone.localdate(timezone=LOCAL_ZONE)
    kind = query.get('period', 'today')
    if kind == 'custom':
        start = _local_time(query.get('start', ''))
        end = _local_time(query.get('end', ''))
        if len(query['end']) == 10:
            end += timedelta(days=1)
        if start >= end:
            raise ValueError
        return start, end
    raw_day = query.get('day', '')
    day = parse_date(raw_day) if raw_day else today
    if day is None:
        raise ValueError
    if kind == 'today':
        start = today
        end = today + timedelta(days=1)
    elif kind == 'yesterday':
        start = today - timedelta(days=1)
        end = today
    elif kind == 'day':
        start, end = day, day + timedelta(days=1)
    elif kind == 'week':
        start = day - timedelta(days=day.weekday())
        end = start + timedelta(days=7)
    elif kind == 'month':
        start = day.replace(day=1)
        end = (start + timedelta(days=32)).replace(day=1)
    else:
        raise ValueError
    return datetime.combine(start, time.min, LOCAL_ZONE), datetime.combine(end, time.min, LOCAL_ZONE)


def _cursor(raw):
    if not raw:
        return None
    timestamp_text, stream, raw_id = raw.split('|')
    timestamp = parse_datetime(timestamp_text)
    pk = _number(raw_id)
    if timestamp is None or timezone.is_naive(timestamp) or stream not in ('a', 'p') or pk is None:
        raise ValueError
    return timestamp, stream, pk


def _visible(user, rows):
    values = list(rows)
    with access_batch(user, values):
        return {str(value.pk): value for value in values if can_view(user, value)}


def _scope(workspace, user, project_id, area_id):
    projects = _projects_for_workspace(workspace)
    areas = OperatingProcess.objects.filter(workspace=workspace)
    if area_id:
        projects = projects.filter(studio_project__process_id=area_id)
        areas = areas.filter(pk=area_id)
    if project_id:
        projects = projects.filter(pk=project_id)
    projects = _visible(user, projects)
    project_filter = Q(project_id__in=projects)
    if not project_id and not area_id:
        project_filter |= Q(project_id__isnull=True)
    tasks = OperatingTask.objects.filter(project_filter, workspace=workspace).select_related(
        'workspace', 'project__workspace', 'parent',
    )
    meetings = OperatingMeeting.objects.filter(workspace=workspace) if not project_id and not area_id else []
    notes = KnowledgeResource.objects.filter(project_id__in=projects).select_related('workspace', 'project__workspace', 'collection')
    milestones = OperatingMilestone.objects.filter(workspace=workspace, project_id__in=projects).select_related(
        'workspace', 'project__workspace',
    )
    return {
        'project': projects, 'task': _visible(user, tasks), 'area': {} if project_id else {str(row.pk): row for row in areas},
        'milestone': _visible(user, milestones), 'note': _visible(user, notes),
        'member': {} if project_id or area_id else {
            str(row.user_id): row.user for row in WorkspaceMembership.objects.filter(workspace=workspace).select_related('user')
        },
        'meeting': _visible(user, meetings),
    }


def _sources(workspace, scope, restrictions):
    stream = (
        Q(object_type__in=('project', 'research_project'), object_id__in=scope['project'])
        | Q(object_type='operating_task', object_id__in=scope['task'])
        | Q(object_type='operating_process', object_id__in=scope['area'])
        | Q(object_type='operating_meeting', object_id__in=scope['meeting'])
        | Q(object_type='user', action__in=USER_ACTIONS, object_id__in=scope['member'])
    )
    direct_scope = not restrictions['project'] and not restrictions['area']
    if direct_scope:
        stream |= Q(object_type='user', action__in=USER_ACTIONS, detail__workspace_id=workspace.pk)
    organization_event = Q(detail__workspace_id=workspace.pk, object_type='studio_data_management')
    organization_event &= (
        ~Q(detail__restricted=True) & (Q(detail__task_id__isnull=True) | Q(detail__task_id=None))
        | Q(detail__task_id__in=[row.pk for row in scope['task'].values()])
    )
    if not direct_scope:
        organization_event &= Q(detail__project_id__in=[row.pk for row in scope['project'].values()])
    else:
        organization_event &= (
            Q(detail__project_id__in=[row.pk for row in scope['project'].values()])
            | Q(detail__project_id__isnull=True)
        )
    stream |= organization_event
    note_event = Q(object_type='studio_context_note', detail__workspace_id=workspace.pk,
                   object_id__in=scope['context_note'])
    stream |= note_event
    # Keep ProjectAuditEvent rows keyed to the protected subject of the event.
    # A project role by itself does not imply access to task or note history.
    project_events = (
        Q(object_type__in=('ResearchProject', 'WorkspaceStudioWorkflowReview'))
        | Q(object_type='OperatingTask', object_id__in=scope['task'])
        | Q(object_type='OperatingMilestone', object_id__in=scope['milestone'])
        | Q(object_type='KnowledgeResource', object_id__in=scope['note'], action__startswith='studio_')
    )
    entity = restrictions['entity']
    if entity:
        stream_types = [key for key, value in STREAM_EVENT_ENTITIES.items() if value == entity]
        project_types = [key for key, value in PROJECT_EVENT_ENTITIES.items() if value == entity]
        allowed_stream = Q(object_type__in=stream_types)
        if entity == 'project':
            allowed_stream &= ~Q(action__in=('studio.canvas_updated', 'studio.workflow_schedule_changed'))
        if entity == 'workflow':
            allowed_stream |= Q(object_type='project', action__in=('studio.canvas_updated', 'studio.workflow_schedule_changed'))
        if entity == 'trash':
            allowed_stream |= Q(object_type='studio_data_management')
        if entity == 'context_note':
            allowed_stream |= Q(object_type='studio_context_note')
        if entity == 'checklist':
            allowed_stream |= Q(object_type='operating_task', action__startswith='task.checklist_item_')
        if entity == 'task':
            allowed_stream &= ~Q(action__startswith='task.checklist_item_')
        stream &= allowed_stream
        project_events &= Q(object_type__in=project_types)
    if restrictions['workflow']:
        stream &= Q(object_type='operating_task') | Q(object_type='project', action__startswith='studio.') | organization_event | note_event
        project_events &= ~Q(object_type='ResearchProject') | Q(action__startswith='studio_project_')

    activity = ActivityEvent.objects.filter(stream, layer__in=(ActivityEvent.Layer.CORE, ActivityEvent.Layer.RESEARCH))
    audit = ProjectAuditEvent.objects.filter(project_events, project_id__in=scope['project'])
    result = []
    for code, rows in (('a', activity), ('p', audit)):
        rows = rows.filter(created_at__gte=restrictions['start'], created_at__lt=restrictions['end']).order_by()
        if actor := restrictions['actor']:
            rows = rows.filter(Q(actor_id=actor) | Q(subject_user_id=actor)) if code == 'a' else rows.filter(actor_id=actor)
        if action := restrictions['action']:
            rows = rows.filter(action=action)
        if search := restrictions['search']:
            rows = rows.filter(Q(action__icontains=search) | Q(actor__first_name__icontains=search)
                               | Q(actor__last_name__icontains=search))
        result.append((code, rows))
    return result


def _context_notes(workspace, user, scope, *, start, end, project, area):
    keys = ActivityEvent.objects.filter(
        object_type='studio_context_note', detail__workspace_id=workspace.pk,
        created_at__gte=start, created_at__lt=end,
    )
    if project:
        keys = keys.filter(detail__project_id=project)
    if area:
        keys = keys.filter(detail__area_id=area)
    note_ids = {int(pk) for pk in keys.values_list('object_id', flat=True).distinct() if pk.isdecimal() and len(pk) < 19}
    notes = WorkspaceStudioContextNote.objects.filter(workspace=workspace, pk__in=note_ids).values_list(
        'pk', 'context_type', 'context_id', 'context_anchor', 'source_project_id',
    )
    checked = {}
    visible = {}
    for pk, kind, identity, anchor, source_project in notes:
        key = (kind, identity, anchor)
        if key not in checked:
            context = resolve_context(workspace, *key)
            checked[key] = context if context and context.can_read(user, member=True) else None
        context = checked[key]
        if context and (not source_project or source_project == getattr(context.project, 'pk', None)
                        or str(source_project) in scope['project']):
            visible[str(pk)] = context.data()['url']
    return visible


def _page(sources, cursor):
    candidates = []
    for code, queryset in sources:
        if cursor:
            timestamp, stream, identity = cursor
            earlier = Q(created_at__lt=timestamp)
            if code < stream:
                earlier |= Q(created_at=timestamp)
            elif code == stream:
                earlier |= Q(created_at=timestamp, pk__lt=identity)
            queryset = queryset.filter(earlier)
        candidates += [(row.created_at, code, row.pk, row) for row in
                       queryset.select_related('actor').order_by('-created_at', '-pk')[:PAGE_SIZE + 1]]
    candidates.sort(key=lambda row: row[:3], reverse=True)
    next_cursor = None
    if len(candidates) > PAGE_SIZE:
        at, stream, pk, _ = candidates[PAGE_SIZE - 1]
        next_cursor = f'{at.isoformat()}|{stream}|{pk}'
    return [(code, row) for _, code, _, row in candidates[:PAGE_SIZE]], next_cursor


def _safe_details(entry):
    details = {}
    raw = entry.detail if isinstance(entry.detail, dict) else {}
    if isinstance(raw.get('revision'), int):
        details['revision'] = raw['revision']
    if raw.get('decision') in ('approved', 'changes_requested', 'rejected', 'withdrawn', 'superseded'):
        details['decision'] = raw['decision']
    if entry.object_type == 'studio_data_management':
        kind = raw.get('entity_type')
        if isinstance(kind, str) and kind.replace('_', '').replace('-', '').isalnum() and len(kind) < 40:
            details['entity'] = kind
    changes = raw.get('changes')
    if isinstance(changes, dict):
        for key in ('due_date', 'start_date', 'deadline'):
            change = changes.get(key)
            if isinstance(change, dict) and set(change) == {'from', 'to'}:
                for value in change.values():
                    try:
                        if value is not None and (not isinstance(value, str) or not parse_date(value) or len(value) != 10):
                            break
                    except ValueError:
                        break
                else:
                    details[key] = change
    return details


def _event(code, event, scope):
    detail = _safe_details(event)
    if code == 'a':
        entity = STREAM_EVENT_ENTITIES.get(event.object_type)
        if event.object_type == 'studio_data_management':
            entity = 'trash'
        elif event.object_type == 'studio_context_note':
            entity = 'context_note'
        elif event.action.startswith('task.checklist_item_'):
            entity = 'checklist'
        elif event.action in ('studio.canvas_updated', 'studio.workflow_schedule_changed'):
            entity = 'workflow'
    else:
        entity = PROJECT_EVENT_ENTITIES[event.object_type]

    object_id = str(event.object_id)
    project_id = getattr(event, 'project_id', None)
    if entity in ('task', 'checklist'):
        obj = scope['task'].get(object_id)
        if obj:
            project_id = obj.project_id
        link = f'/workspace-v2#task={object_id}' if obj else None
    elif entity in ('workflow', 'project'):
        if not project_id:
            project_id = object_id
        obj = scope['project'].get(str(project_id))
        view = 'workflow-review' if event.object_type == 'WorkspaceStudioWorkflowReview' else 'summary'
        link = f'/workspace-v2#page=area&project={project_id}&view={view}' if obj else None
    elif entity == 'area':
        obj = scope['area'].get(object_id)
        link = f'/workspace-v2#page=area&area=area-{object_id}' if obj else None
    elif entity == 'meeting':
        obj = scope['meeting'].get(object_id)
        link = '/workspace-v2#page=meetings' if obj else None
    elif entity == 'member':
        obj = None
        link = '/workspace-v2#page=admin&view=people'
    else:
        obj = scope.get(entity, {}).get(object_id)
        if entity in ('trash', 'context_note'):
            raw = event.detail if isinstance(event.detail, dict) else {}
            project_id = raw.get('project_id')
        link = f'/workspace-v2#page=area&project={project_id}&view=summary' if str(project_id) in scope['project'] else None
        if entity == 'context_note':
            link = scope['context_note'].get(object_id)

    title = '' if entity == 'note' else getattr(obj, 'title', getattr(obj, 'name', ''))
    project = scope['project'].get(str(project_id))
    return {
        'id': f'{code}{event.pk}', 'entity': entity, 'action': event.action, 'at': event.created_at,
        'actor': _person(event.actor) if event.actor_id and str(event.actor_id) in scope['actor'] else None,
        'title': title, 'project': project.title if project else '', 'link': link, 'details': detail,
    }


def _summaries(sources, scope):
    days, weeks, actors = Counter(), Counter(), Counter()
    actions = set()
    for _, rows in sources:
        for unit, values in ((TruncDay, days), (TruncWeek, weeks)):
            grouped = rows.annotate(period=unit('created_at', tzinfo=LOCAL_ZONE)).values('period').annotate(count=Count('pk'))
            for row in grouped:
                values[row['period'].date().isoformat()] += row['count']
        actors.update(dict(rows.values('actor_id').annotate(count=Count('pk')).values_list('actor_id', 'count')))
        actions.update(rows.values_list('action', flat=True).distinct())
    return {
        'total': sum(days.values()),
        'days': [{'date': day, 'count': days[day]} for day in sorted(days, reverse=True)],
        'weeks': [{'date': week, 'count': weeks[week]} for week in sorted(weeks, reverse=True)],
        'people': [{'actor': _person(scope['actor'][str(pk)]), 'count': count}
                   for pk, count in actors.most_common() if str(pk) in scope['actor']],
        'actions': sorted(actions),
    }


@require_GET
@studio_access
def studio_admin_activity(request, workspace):
    if core_role(request.user, workspace) not in ('owner', 'admin'):
        return error('permission_denied', 403)
    query = request.GET
    try:
        start, end = _window(query)
        project, area, workflow = (_number(query.get(key)) for key in ('project', 'area', 'workflow'))
        actor = _number(query.get('actor'))
        cursor = _cursor(query.get('after'))
        entity, action, search = (query.get(key, '').strip() for key in ('entity', 'action', 'q'))
        if entity and entity not in ENTITY_VALUES or len(action) > 100 or len(search) > 100 or project and workflow and project != workflow:
            raise ValueError
    except (ValueError, KeyError, TypeError, OverflowError):
        return error('invalid_activity_filter', 400)
    scope = _scope(workspace, request.user, project or workflow, area)
    scope['context_note'] = _context_notes(workspace, request.user, scope, start=start, end=end,
                                           project=project or workflow, area=area)
    scope['actor'] = scope['member'] or {
        str(row.user_id): row.user for row in WorkspaceMembership.objects.filter(workspace=workspace).select_related('user')
    }
    sources = _sources(workspace, scope, {
        'start': start, 'end': end, 'project': project or workflow, 'area': area, 'workflow': workflow,
        'actor': actor, 'entity': entity, 'action': action, 'search': search,
    })
    events, next_cursor = _page(sources, cursor)
    return JsonResponse({
        'ok': True, 'events': [_event(code, event, scope) for code, event in events], 'next': next_cursor,
        'summary': _summaries(sources, scope) if not cursor else None,
    })
