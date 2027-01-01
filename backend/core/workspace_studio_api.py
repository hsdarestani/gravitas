"""Workspace Studio's authenticated adapter over the canonical Core records."""

import hashlib
import json
import re
from collections import defaultdict
from contextlib import nullcontext
from functools import wraps
from time import perf_counter

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import prefetch_related_objects
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_http_methods
from django.utils import timezone
from django.utils.text import slugify

from . import operating_api, studio_scope
from .models import KnowledgeResource, ResearchProject, Workspace, WorkspaceMembership, WorkspaceStudioCanvas, WorkspaceStudioNotebook, WorkspaceStudioPreferences, WorkspaceStudioIdea, WorkspaceStudioTemplate
from .operating_models import (
    OperatingMeeting, OperatingMilestone, OperatingProcess, OperatingTask, OperatingTaskPredecessor,
    WorkStatus,
)
from .platform_access import INHERIT_VISIBILITY, access_batch, access_flags, can_comment, can_edit, can_manage, can_view, content_type_for, policy_for
from .platform_models import AccessGrant, ObjectPolicy, WorkspaceProfile
from .platform_runtime_v3 import _canonical_workspace, core_role
from .task_board_api import (
    _board_read_tasks, _log, _readonly_task_workspace, _task_for as _board_task_for, _task_json, _validated_create_key, task_board,
    task_board_detail,
)
from .task_consolidation import canonical_id
from .workspace_studio_trash_models import WorkspaceStudioTrash, exclude_trashed, is_trashed
from .task_notifications import enqueue_studio_task_notice, studio_notice, task_in_app_notifications
from .pulsar_runtime.observation import enabled as pulsar_observations_enabled
from .studio_canvas import (incomplete_project_handoff, valid_position, validate_canvas,
                            validate_dependency_addition, validate_links, visible_canvas)
from .studio_scheduling import (
    WORKFLOW_FIELDS, changes_between, date_value, save_task_date_batch, schedule_date, task_schedule,
    validate_task_dates, validate_workflow_schedule,
)


def error(code, status):
    return JsonResponse({'ok': False, 'error': code}, status=status)


def studio_access(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not settings.WORKSPACE_STUDIO_ENABLED:
            response = error('studio_preview_unavailable', 404)
        elif not request.user.is_authenticated:
            response = error('authentication_required', 401)
        elif (workspace := _readonly_task_workspace(request)) is None:
            response = error('core_workspace_required', 403)
        elif request.method in ('GET','HEAD','OPTIONS'):
            response = view(request, workspace, *args, **kwargs)
        else:
            with transaction.atomic():
                response = view(request, workspace, *args, **kwargs)
                if response.status_code >= 400:
                    transaction.set_rollback(True)
        response['Cache-Control'] = 'private, no-store'
        response['X-Robots-Tag'] = 'noindex, nofollow'
        return response
    return wrapped



def studio_save_timing(metric):
    def decorate(view):
        @wraps(view)
        def timed(request, *args, **kwargs):
            started = perf_counter()
            response = view(request, *args, **kwargs)
            response['Server-Timing'] = f'{metric};dur={(perf_counter() - started) * 1000:.1f}'
            return response
        return timed
    return decorate

@require_GET
def canonical_studio_redirect(request):
    """Send the old Core landing route to the canonical Work Studio URL."""
    query = request.META.get('QUERY_STRING', '')
    return redirect('/workspace/core/studio' + ('?' + query if query else ''), permanent=False)


@require_GET
@ensure_csrf_cookie
def studio_shell(request):
    if not settings.WORKSPACE_STUDIO_ENABLED:
        return error('studio_preview_unavailable', 404)
    response = render(request, 'core/workspace_v2.html')
    response['Cache-Control'] = 'private, no-store'
    response['X-Robots-Tag'] = 'noindex, nofollow'
    return response


def _person(user, role='member'):
    email = user.email.strip().lower()
    return {
        'qa_assignment_identity': bool(re.fullmatch(r'workspace-staging-qa-[^@]+@example\.test', email)),
        'id': user.pk, 'name': user.get_full_name() or user.get_username(),
        'handle': f"{slugify(user.get_username().split('@')[0]) or 'member'}-{user.pk}", 'role': role,
    }


def _projects_for_workspace(workspace, *, include_trashed=False):
    return studio_scope.candidates(workspace) if include_trashed else studio_scope.projects(workspace)


def _task_for(request, task_id, **kwargs):
    workspace, task = _board_task_for(request, task_id, **kwargs)
    if task and not studio_scope.tasks(workspace).filter(pk=task.pk).exists():
        task = None
    if task and task.project_id and is_trashed(workspace, 'project', task.project_id):
        task = None
    return workspace, task


def _effort_summary(task, actor):
    """Hundredths of hours. Only the viewer gets a per-day breakdown."""
    records = task.source_metadata.get('studio_effort', {})
    own = records.get(str(actor.pk), {})
    totals = {
        key: {'estimate': record.get('estimate'), 'actual': sum(record.get('days', {}).values()) or None}
        for key, record in records.items()
    }
    return {'mine': own, 'totals': totals}


def _log_effort(request, task):
    from datetime import date
    from zoneinfo import ZoneInfo

    user = request.user
    if not (user.pk == task.owner_id or task.studio_contributors.filter(pk=user.pk).exists()):
        return error('permission_denied', 403)
    if task.status == 'archived' or canonical_id(task.pk) != task.pk:
        return error('task_not_editable', 409)
    payload = _body(request) or {}
    day = payload.get('day')
    try:
        work_date = date.fromisoformat(day)
    except (TypeError, ValueError):
        return error('invalid_effort', 400)
    estimate, actual = payload.get('estimate'), payload.get('actual')
    if (day != work_date.isoformat() or work_date > timezone.localdate(timezone=ZoneInfo('Asia/Tehran'))
            or type(actual) is not int or not 0 <= actual <= 2400
            or (estimate is not None and (type(estimate) is not int or not 0 <= estimate <= 10000000))):
        return error('invalid_effort', 400)
    records = task.source_metadata.get('studio_effort', {}).copy()
    key = str(user.pk)
    previous = records.get(key, {})
    if payload.get('revision') != previous.get('revision', 0):
        return error('effort_changed', 409)
    days = previous.get('days', {}).copy()
    if actual:
        days[day] = actual
    else:
        days.pop(day, None)
    records[key] = {'estimate': estimate or None, 'days': days, 'revision': previous.get('revision', 0) + 1}
    task.source_metadata = {**task.source_metadata, 'studio_effort': records}
    # Studio-only metadata, like studio_schedule on a metadata-only edit.
    # The task is locked. No DAV task field changed.
    OperatingTask.objects.filter(pk=task.pk).update(source_metadata=task.source_metadata, updated_at=timezone.now())
    _log(request, task, 'task.effort_updated', {'day': day})
    return JsonResponse({'ok': True, 'effort': _effort_summary(task, user)})


def _studio_task_summary(user, row, board_task, board_can_edit, members):
    """The same allowlisted task projection for initial state and confirmed writes."""
    task = {key: board_task[key] for key in (
        'id', 'title', 'description', 'priority', 'status', 'due_date',
        'definition_of_done', 'blocked_reason', 'project_id', 'checklist_count',
        'created_at', 'updated_at', 'started_at', 'completed_at',
        'workflow_state', 'workflow_position', 'board_order', 'milestone_id',
    )}
    task['owner_id'] = row.owner_id
    task['contributor_ids'] = [person.pk for person in row.studio_contributors.all() if person.pk in members]
    task['meeting_id'] = row.meeting_id
    task['milestone_id'] = row.milestone_id
    task['bank_source'] = row.source_metadata.get('bank_source')
    task['effort'] = _effort_summary(row, user)
    task['duration_days'] = row.studio_duration_days
    task['labels'] = row.studio_labels
    task['schedule_override'] = task_schedule(row)
    task['can_edit'] = bool(board_can_edit and can_edit(user, row))
    task['can_comment'] = can_comment(user, row)
    policy = policy_for(row)
    visibility = policy.visibility if policy else INHERIT_VISIBILITY
    task['private'] = visibility in (ObjectPolicy.Visibility.PRIVATE, ObjectPolicy.Visibility.SPECIFIC)
    task['can_edit_access'] = (not row.workflow_position and can_manage(user, row)
                               and (visibility == INHERIT_VISIBILITY or 'studio_task_access' in row.source_metadata))
    task['allowed_members'] = row.source_metadata.get('studio_task_access', {}).get('members', []) if task['can_edit_access'] else []
    task['predecessor_ids'] = []
    task['blocked_by_dependency'] = False
    return task


@require_GET
@studio_access
def studio_state(request, workspace):
    user = request.user
    if request.GET.get('view') == 'archive':
        return JsonResponse({'ok': True, 'archive': studio_scope.archive(workspace, user)})
    payload = _studio_payload(request, workspace)
    calendars = workspace.platform_profile.studio_calendars
    if calendars:
        allowed = _calendar_sources(payload)
        payload['shared_calendars'] = [
            {**row, 'refs': [key for key in row['refs'] if key in allowed]} for row in calendars
        ]
    return JsonResponse(payload)


def _calendar_sources(payload):
    return ({f"a:area-{row['id']}" for row in payload['areas']}
            | {f"p:{row['id']}" for row in payload['projects'] if not row.get('idea_id')}
            | {f"t:{row['id']}" for row in payload['tasks'] if not row.get('private')}
            | {f"m:{row['id']}" for row in payload['meetings']}
            | {f"n:{row['id']}" for row in payload['calendar_notes'] if row['visibility'] == 'team'})


def _studio_payload(request, workspace, *, calendar_only=False):
    user = request.user
    # Reuse the board's canonical consolidation and task ACLs. Studio builds
    # its own navigation and does not need V1's choice lists or JSON response.
    trashed = defaultdict(set)
    for kind, object_id in WorkspaceStudioTrash.objects.filter(workspace=workspace).values_list('kind', 'object_id'):
        trashed[kind].add(int(object_id))
    rows = _board_read_tasks(user, workspace, studio=True)
    board_can_edit = operating_api._editable(request, workspace)
    role = core_role(user, workspace)
    members = {
        row.user_id: _person(row.user, row.role)
        for row in WorkspaceMembership.objects.filter(workspace=workspace, user__is_active=True)
        .select_related('user').order_by('user__first_name', 'user_id')
    }
    members[user.pk] = _person(user, role)
    preferences = {row.user_id:row for row in WorkspaceStudioPreferences.objects.filter(user_id__in=members)}
    for identity, member in members.items():
        preference = preferences.get(identity)
        if preference:
            public_fields = {'name','color','photo','handle','roleTitle','pronouns','timeZone','availability'}
            if identity == user.pk:
                public_fields.add('gender')
            member.update({key:value for key,value in preference.profile.items() if key in public_fields})
    project_rows = list(_projects_for_workspace(workspace).order_by('title', 'pk'))
    with access_batch(user, project_rows):
        projects = []
        for project in project_rows:
            flags = access_flags(user, project)
            if flags['role']:
                projects.append({
                    'id': project.pk, 'title': project.title, 'description': project.description,
                    'owner_id': project.owner_id, 'archived': project.archived,
                    'can_edit': board_can_edit and flags['can_edit'],
                    'can_manage_access': flags['can_manage'],
                })
    project_ids = {project['id'] for project in projects}
    from .workspace_studio_workflow_review import workflow_review_summaries

    workflow_reviews = workflow_review_summaries(project_ids)
    visible_ids = {row.pk for row in rows if row.project_id in project_ids}
    prefetch_related_objects(rows, 'studio_contributors')
    tasks = []
    with access_batch(user, rows):
        for row in rows:
            if row.pk not in visible_ids or not can_view(user, row):
                continue
            task = _studio_task_summary(user, row, _task_json(row), board_can_edit, members)
            if row.parent_id in visible_ids:
                task['parent_id'] = row.parent_id
            tasks.append(task)
    from .operating_models import OperatingTaskChecklistItem
    checklists = defaultdict(list)
    for check in exclude_trashed(OperatingTaskChecklistItem.objects.filter(task_id__in=visible_ids),
                                  workspace, 'checklist').order_by('position','pk').values(
                                      'task_id', 'title', 'is_completed'):
        checklists[check.pop('task_id')].append(check)
    for item in tasks:
        item['workflow_checklist'] = checklists[item['id']]
    tasks.sort(key=lambda task: (task['board_order'], task['id']))
    predecessors = _predecessors(workspace, rows)
    for task in tasks:
        dependencies = predecessors.get(task['id'], {})
        task['predecessor_ids'] = [pk for pk in dependencies if pk in visible_ids]
        task['blocked_by_dependency'] = any(status != WorkStatus.DONE for status in dependencies.values())
    project_by_id = {project.pk: project for project in project_rows}
    ids_by_project = defaultdict(set)
    for task in tasks:
        ids_by_project[task['project_id']].add(str(task['id']))
    from .workspace_studio_projects import _project_json, _project_notes
    notes_by_project = _project_notes(user, project_ids, trashed=trashed['project-note'])
    ideas = WorkspaceStudioIdea.objects.filter(workspace=workspace, project_id__in=project_ids).exclude(
        pk__in=trashed['idea'],
    ).order_by('-pk')
    ideas_by_project = {idea.project_id:idea for idea in ideas}
    drafts = WorkspaceStudioIdea.objects.filter(workspace=workspace, promoted_at=None,
        project__archived=False, project__studio_project__process=None).exclude(
        pk__in=trashed['idea']).exclude(project_id__in=trashed['project']).select_related('project__workspace')
    for draft in drafts:
        if can_view(user, draft.project):
            ideas_by_project[draft.project_id] = draft
    for project in projects:
        row = project_by_id[project['id']]
        project['workflow_review'] = workflow_reviews.get(row.pk, {'state': 'active', 'revision': 0, 'active': True})
        if row.archived:
            project['workflow_review'] = {**project['workflow_review'], 'state': 'archived', 'active': False}
        project['notes'] = notes_by_project[project['id']]
        if idea := ideas_by_project.get(row.pk):
            project['idea_source' if idea.promoted_at else 'idea_id'] = idea.pk
        layout = getattr(row, 'studio_layout', None)
        project['canvas_revision'] = layout.revision if layout else 0
        allowed_projects = {str(pk) for pk in project_ids}
        project['canvas'] = visible_canvas(layout.canvas if layout else {}, ids_by_project[row.pk], allowed_projects)
        project['canvas_versions'] = [
            {**version, 'canvas':visible_canvas(version['canvas'], ids_by_project[row.pk], allowed_projects)}
            for version in (layout.versions if layout else [])
        ] if project['can_edit'] else []
        details = getattr(row, 'studio_project', None)
        if details:
            project.update(_project_json(row, details))
            project['completions'] = [{
                **entry, 'tasksAtClose': [task for task in entry.get('tasksAtClose', []) if task['id'] in ids_by_project[row.pk]],
            } for entry in project['completions']]
            if details.notebook:
                project['work_report'] = {
                    **details.notebook,
                    'blocks': [block for block in details.notebook.get('blocks', [])
                               if not block.get('task') or block['task'] in ids_by_project[row.pk]],
                }
        project['process_id'] = details.process_id

    from .project_schedule_api import _parse as parse_schedule
    schedule_notes = list(KnowledgeResource.objects.filter(project_id__in=project_ids,
        kind=KnowledgeResource.Kind.NOTE, metadata__pm_type='task_schedule_v1').select_related('workspace', 'project'))
    by_visible_id = {task['id']: task for task in tasks}
    with access_batch(user, schedule_notes):
        for note in schedule_notes:
            task = by_visible_id.get(note.metadata.get('task_id'))
            if task and task['project_id'] == note.project_id and can_view(user, note):
                try:
                    task['planned_schedule'] = parse_schedule(note)
                except ValueError:
                    continue

    from .task_workflows import TEMPLATES
    from .work_report_models import DailyWorkReport
    reports = DailyWorkReport.objects.filter(user=user, status='confirmed').order_by('-report_date', 'created_at')[:100]
    from .workspace_studio_projects import meeting_records, project_template_catalog, studio_template_data
    from .workspace_studio_evidence import calendar_notes
    from .layer_models import ActivityEvent
    meetings, series = meeting_records(workspace, project_ids, {task['id'] for task in tasks},
                                       {idea.pk for idea in ideas_by_project.values()})
    if calendar_only:
        return {"areas": studio_scope.areas(workspace).values("id"), "projects": projects,
                "tasks": tasks, "meetings": meetings, "calendar_notes": calendar_notes(workspace, user)}
    milestones = (OperatingMilestone.objects.filter(workspace=workspace, project_id__in=project_ids)
                  .exclude(pk__in=trashed['milestone'])
                  .exclude(status=WorkStatus.ARCHIVED).select_related('workspace', 'project__workspace').prefetch_related('studio_linked_tasks'))
    with access_batch(user, milestones):
        visible_milestones = [row for row in milestones if can_view(user, row)]
    milestone_tasks = defaultdict(set)
    for task in tasks:
        milestone_tasks[(task['project_id'], task['milestone_id'])].add(task['id'])
    activity_tasks = {str(task['id']): task for task in tasks}
    activity = ActivityEvent.objects.filter(
        layer=ActivityEvent.Layer.CORE, object_type='operating_task', object_id__in=activity_tasks,
    ).order_by('-created_at', '-pk')[:600]
    notification_response = task_in_app_notifications(request)
    notifications = [
        item for item in json.loads(notification_response.content)['notifications']
        if item['task_id'] is None or item['task_id'] in visible_ids
    ]
    from .workspace_studio_google_calendar import calendar_status

    areas = list(studio_scope.areas(workspace)
                 .values('id', 'key', 'name', 'owner_id', 'updated_at', 'studio_task_presets'))
    for area in areas:
        area['updated_at'] = area['updated_at'].isoformat()
    from .workspace_studio_okrs import studio_okr_state
    from .studio_bank import bank_state

    return {
        'ok': True,
        'workspace': {'id': workspace.pk, 'name': workspace.name},
        'pulsar_control': role in ('owner', 'admin') and pulsar_observations_enabled(),
        'actor': members[user.pk], 'members': list(members.values()), 'can_create_task': board_can_edit,
        'projects': projects, 'tasks': tasks,
        'templates': [{'id':key,'name':entry['label'],'steps':entry['steps']}
                      for key, entry in TEMPLATES.items() if entry['steps']],
        'project_templates': [{**row, 'projectTemplate': True} for row in project_template_catalog().values()],
        'ideas': [{'id':idea.pk, 'title':idea.title, 'body':idea.body, 'author':idea.author_id, 'process_id':idea.process_id,
                   'project_id':idea.project_id, 'state':'brought' if idea.promoted_at else 'sent' if idea.referred_at else 'draft',
                   'notes':idea.notes} for idea in ideas_by_project.values()],
        'saved_templates': [studio_template_data(row)
                            for row in WorkspaceStudioTemplate.objects.filter(workspace=workspace,author=user)
                            .exclude(pk__in=trashed['template']).order_by('name')],
        'notebooks': [{'date': entry.date, 'blocks': entry.blocks, 'revision': entry.revision, 'updatedAt': entry.updated_at}
                      for entry in WorkspaceStudioNotebook.objects.filter(user=user).exclude(pk__in=trashed['notebook']).order_by('-date')[:730]],
        'showroom_colors': preferences[user.pk].showroom if user.pk in preferences else {},
        'showroom_view': preferences[user.pk].showroom_view if user.pk in preferences else {},
        'my_work_placements': {key: value for key, value in preferences[user.pk].placements.items()
                               if str(key).isdigit() and int(key) in visible_ids} if user.pk in preferences else {},
        'personal_checklist': preferences[user.pk].personal_checks if user.pk in preferences else [],
        'my_reminders': list(studio_scope.reminders(workspace, user, preferences[user.pk].reminders)) if user.pk in preferences else [],
        'reminder_settings': preferences[user.pk].reminder_settings if user.pk in preferences else {},
        'inbox_preferences': (preferences[user.pk].profile.get('inbox', {}) if user.pk in preferences else {}),
        'talk': {'backend': 'nextcloud-talk', 'api': '/api/workspace-v2/talk/'},
        'content_bank': bank_state(workspace, ideas_by_project.values()),
        'my_work_columns': preferences[user.pk].my_work_columns if user.pk in preferences else [],
        'admin_review_days': workspace.platform_profile.studio_review_days,
        'daily_reports': [{'id':r.pk, 'date':r.report_date, 'text':r.original_text,
                           'at':r.confirmed_at or r.updated_at} for r in reports],
        'areas': areas,
        'meetings': meetings, 'meeting_series': series,
        'google_calendar': calendar_status(request, workspace),
        'calendar_notes': calendar_notes(workspace, user),
        'activity': [{'id': str(row.pk), 'actor': str(row.actor_id or ''), 'task': row.object_id,
                      'project': str(activity_tasks[row.object_id]['project_id'] or 'unassigned'),
                      'at': row.created_at, 'kind': 'activity',
                      'text': row.action.removeprefix('task.').replace('_', ' ').capitalize() + ' · ' + activity_tasks[row.object_id]['title']}
                     for row in activity],
        'milestones': [
            {'id': row.pk, 'project_id': row.project_id, 'title': row.title,
             'due_date': row.due_date, 'status': row.status, 'owner_id': row.owner_id, 'updated_at': row.updated_at.isoformat(),
             'task_ids': sorted(milestone_tasks[(row.project_id, row.pk)] | {
                 task.pk for task in row.studio_linked_tasks.all() if task.pk in visible_ids and task.project_id == row.project_id
             })}
            for row in visible_milestones
        ],
        'objectives': studio_okr_state(workspace, trashed, project_ids,
                                       {row.pk for row in visible_milestones},
                                       {row['id'] for row in tasks}, {row['id'] for row in areas}),
        'notifications': [studio_notice(row) for row in notifications],
    }


def _predecessors(workspace, rows):
    tasks = {row.pk: row for row in rows}
    from .workspace_studio_trash_models import exclude_retired_projects

    primary = {task.dependency_id for task in rows if task.dependency_id}
    active = studio_scope.tasks(workspace)
    primary_states = dict(active.filter(pk__in=primary).values_list('pk', 'status'))
    result = defaultdict(dict)
    for row in rows:
        if row.dependency_id in primary_states:
            result[row.pk][row.dependency_id] = primary_states.get(row.dependency_id)
    edges = OperatingTaskPredecessor.objects.filter(task_id__in=tasks, predecessor__in=active)
    for target, previous, status in exclude_trashed(edges, workspace, 'dependency').order_by('pk').values_list(
        'task_id', 'predecessor_id', 'predecessor__status',
    ):
        result[target][previous] = status
    return result


def _body(request):
    try:
        payload = json.loads(request.body)
    except (ValueError, UnicodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _duration(value):
    return value is None or type(value) is int and 1 <= value <= 3650


def _task_labels(value):
    if not isinstance(value, list) or len(value) > 10:
        raise ValueError('invalid_task_labels')
    labels = {}
    for label in value:
        if not isinstance(label, str) or not label.strip() or len(label.strip()) > 32:
            raise ValueError('invalid_task_labels')
        label = label.strip()
        labels.setdefault(label.casefold(), label)
    return list(labels.values())


def _sync_checklist(request, task, titles):
    if not titles:
        return
    existing = list(exclude_trashed(task.checklist_items.all(), task.workspace, 'checklist'))
    existing_titles = {item.title for item in existing}
    # Never re-create or delete historical completion records. The existing
    # checklist item endpoint handles individual changes and their audit events.
    for position, title in enumerate(titles, start=len(existing) + 1):
        if title not in existing_titles:
            row = task.checklist_items.create(title=title, position=position * 100, created_by=request.user)
            _log(request, task, 'task.checklist_item_added', {'checklist_item_id': row.pk, 'checklist_item_title': title})


def _task_project_edit(user, task):
    return not task.project_id or (not task.project.archived and can_view(user, task.project))


def _task_project_read(user, task):
    return not task.project_id or can_view(user, task.project)


def _save_studio_task_access(task, user, mode, members):
    metadata = task.source_metadata
    tracked = metadata.get('studio_task_access', {})
    grants = AccessGrant.objects.filter(content_type=content_type_for(task), object_id=task.pk)
    selected = set(members) | set(task.studio_contributors.values_list('pk', flat=True)) | {user.pk}
    selected.discard(task.owner_id)
    kept = []
    prior = grants.filter(pk__in=tracked.get('grants', [])).filter(role=AccessGrant.Role.VIEW, expires_at__isnull=True)
    if mode == 'private':
        prior.exclude(user_id__in=selected).delete()
        kept = list(prior.filter(user_id__in=selected).values_list('pk', flat=True))
        for member_id in selected:
            grant, created = grants.get_or_create(user_id=member_id, defaults={
                'content_type': content_type_for(task), 'object_id': task.pk, 'role': AccessGrant.Role.VIEW, 'granted_by': user,
            })
            if created:
                kept.append(grant.pk)
    else:
        prior.delete()
    visibility = ObjectPolicy.Visibility.PRIVATE if mode == 'private' else INHERIT_VISIBILITY
    policy = policy_for(task, create=True, created_by=user, default_visibility=visibility)
    if policy.visibility != visibility:
        policy.visibility = visibility
        policy.save(update_fields=['visibility', 'updated_at'])
    task.source_metadata = {**metadata, 'studio_task_access': {'grants': kept, 'members': members if mode == 'private' else []}}
    OperatingTask.objects.filter(pk=task.pk).update(source_metadata=task.source_metadata)


@require_http_methods(['POST', 'PATCH'])
@studio_access
@transaction.atomic
def studio_task(request, workspace, task_id=None):
    payload = _body(request)
    allowed = {'title', 'description', 'priority', 'status', 'definition_of_done', 'owner_id',
               'duration_days', 'checklist', 'contributor_ids', 'meeting_id', 'expected_updated_at', 'project_id', 'client_create_id',
               'blocked_reason', 'visibility', 'allowed_members', 'canvas_position', 'canvas_predecessor_id',
               'start_date', 'due_date', 'labels'}
    if payload is None or set(payload) - allowed:
        return error('invalid_payload', 400)
    create = request.method == 'POST' and task_id is None
    if not create and (request.method != 'PATCH' or task_id is None):
        return error('method_not_allowed', 405)
    has_start = 'start_date' in payload
    has_end = 'due_date' in payload
    try:
        start = schedule_date(payload.pop('start_date', None))
        deadline = schedule_date(payload.get('due_date'))
    except ValidationError as exc:
        return error(exc.messages[0], 400)
    schedule_updates = {}
    if has_start:
        schedule_updates['start_date'] = date_value(start)
    if has_end:
        schedule_updates['use_canonical_due'] = True
    position_specified = 'canvas_position' in payload
    position = payload.pop('canvas_position', None)
    predecessor_id = payload.pop('canvas_predecessor_id', None)
    if position_specified or predecessor_id is not None:
        if not create or not payload.get('project_id') or not valid_position(position):
            return error('invalid_canvas_positions', 400)
        if predecessor_id is not None and (type(predecessor_id) is not int or predecessor_id < 1):
            return error('invalid_dependency', 400)
    contributors = payload.pop('contributor_ids', None)
    visibility = payload.pop('visibility', None)
    allowed_members = payload.pop('allowed_members', [])
    if (visibility not in (None, 'private', 'workspace') or not isinstance(allowed_members, list)
            or len(allowed_members) > 100 or any(type(pk) is not int or pk < 1 for pk in allowed_members)
            or allowed_members and visibility != 'private'):
        return error('invalid_task_access', 400)
    if contributors is not None and (
        not isinstance(contributors, list) or len(contributors) > 100
        or any(type(pk) is not int or pk < 1 for pk in contributors)
        or WorkspaceMembership.objects.filter(workspace=workspace, user_id__in=contributors, user__is_active=True)
        .count() != len(set(contributors))
    ):
        return error('invalid_contributors', 400)
    duration = payload.pop('duration_days', None)
    if not _duration(duration):
        return error('invalid_duration', 400)
    try:
        labels = _task_labels(payload.pop('labels')) if 'labels' in payload else None
    except ValueError as exc:
        return error(str(exc), 400)
    titles = payload.pop('checklist', [])
    if not isinstance(titles, list) or len(titles) > 100 or any(
        not isinstance(title, str) or not title.strip() or len(title) > 500 for title in titles
    ):
        return error('invalid_checklist', 400)
    titles = list(dict.fromkeys(title.strip() for title in titles))
    user = request.user
    if not operating_api._editable(request, workspace):
        return error('permission_denied', 403)
    task = None
    predecessor = None
    if create and not payload.get('definition_of_done'):
        payload['definition_of_done'] = payload.get('title', '')
    if create:
        if payload.get('status') not in (WorkStatus.DRAFT, WorkStatus.READY) or 'meeting_id' in payload:
            return error('invalid_task_create_status', 400)
        project_id = payload.get('project_id')
        if project_id is None:
            return error('project_required', 400)
        if project_id is not None:
            if type(project_id) is not int or project_id < 1:
                return error('invalid_project', 400)
            project = _projects_for_workspace(workspace).filter(pk=project_id, archived=False).first()
            if not project or not can_edit(user, project):
                return error('project_edit_required', 403)
        payload.setdefault('priority', 'p2')
        payload.setdefault('owner_id', user.pk)
        key = _validated_create_key(payload.pop('client_create_id', None))
        if not key:
            return error('invalid_creation_request_id', 400)
        workspace = Workspace.objects.select_for_update().get(pk=workspace.pk)
        create_fields = [payload, duration, titles, contributors]
        if has_start:
            create_fields.append({'start_date': date_value(start)})
        if visibility is not None:
            create_fields.extend([visibility, allowed_members])
        if position is not None:
            create_fields.append({'position': position, 'predecessor_id': predecessor_id})
        if labels is not None:
            create_fields.append({'labels': labels})
        signature = hashlib.sha256(json.dumps(create_fields, sort_keys=True).encode()).hexdigest()
        prior = OperatingTask.objects.filter(
            workspace=workspace, source_metadata__studio_create_key=key,
            source_metadata__studio_create_actor=user.pk,
        ).first()
        if prior:
            if is_trashed(workspace, 'task', prior.pk) or not can_view(user, prior) or not _task_project_edit(user, prior):
                return error('task_not_found', 404)
            if prior.source_metadata.get('studio_create_signature') != signature:
                return error('creation_request_payload_mismatch', 409)
            return JsonResponse({'ok': True, 'id': prior.pk, 'replayed': True})
        if position is not None:
            project = _projects_for_workspace(workspace).select_for_update(of=('self',)).filter(
                pk=project_id, archived=False,
            ).first()
            if not project or not can_edit(user, project):
                return error('project_edit_required', 403)
        if predecessor_id is not None:
            predecessor = OperatingTask.objects.filter(
                workspace=workspace, project_id=project_id, pk=predecessor_id,
            ).exclude(status__in=(WorkStatus.DRAFT, WorkStatus.ARCHIVED)).select_related('workspace', 'project').first()
            if (not predecessor or not can_view(user, predecessor) or
                    canonical_id(predecessor.pk) != predecessor.pk):
                return error('task_not_found', 404)
    else:
        if 'project_id' in payload or 'client_create_id' in payload:
            return error('invalid_payload', 400)
        _, task = _task_for(request, task_id, counts=False, lock=True)
        if not task or not _task_project_edit(user, task):
            return error('task_not_found', 404)
        if not can_edit(user, task):
            return error('permission_denied', 403)
        if payload.get('definition_of_done') == '':
            payload['definition_of_done'] = payload.get('title') or task.title
        if visibility is not None:
            policy = policy_for(task)
            if task.workflow_position or not can_manage(user, task) or (
                policy and policy.visibility != INHERIT_VISIBILITY and 'studio_task_access' not in task.source_metadata
            ):
                return error('permission_denied', 403)
        if payload.get('expected_updated_at') != task.updated_at.isoformat():
            return error('task_changed_elsewhere', 409)
        if 'meeting_id' in payload:
            meeting_id = payload['meeting_id']
            meeting = (OperatingMeeting.objects.filter(workspace=workspace, pk=meeting_id)
                       .exclude(status__in=(WorkStatus.ARCHIVED, WorkStatus.DONE)).first()
                       if type(meeting_id) is int else None)
            if meeting is None:
                return error('meeting_not_found', 404)
            if meeting.owner_id != user.pk and core_role(user, workspace) not in ('owner', 'admin'):
                return error('permission_denied', 403)
        if payload.get('status') == WorkStatus.BLOCKED and not str(payload.get('blocked_reason', '')).strip():
            return error('blocked_reason_required', 400)
        if payload.get('status') in (WorkStatus.ACTIVE, WorkStatus.DONE) and payload['status'] != task.status:
            Workspace.objects.select_for_update().get(pk=workspace.pk)
            from .workspace_studio_workflow_review import workflow_is_operational

            if not workflow_is_operational(task.project_id):
                return error('workflow_activation_required', 409)
            if any(status != WorkStatus.DONE for status in _predecessors(workspace, [task])[task.pk].values()):
                return error('task_prerequisites_incomplete', 409)
            if task.project_id and incomplete_project_handoff(task):
                return error('project_handoff_incomplete', 409)
            if payload['status'] == WorkStatus.DONE:
                if exclude_trashed(task.checklist_items.filter(is_completed=False), workspace, 'checklist').exists():
                    return error('task_checklist_incomplete', 409)
                canvas = WorkspaceStudioCanvas.objects.filter(project_id=task.project_id).values_list('canvas', flat=True).first() or {}
                if any(loop['from']==str(task.pk) and not loop['optional'] and loop['count'] < loop['target']
                       for loop in canvas.get('loops', [])):
                    return error('review_pass_required', 409)
    if schedule_updates:
        try:
            validate_task_dates(task, start if has_start else schedule_date(task_schedule(task).get('start_date')) if task else None,
                                deadline if has_end else task.due_date if task else None)
        except ValidationError as exc:
            return error(exc.messages[0], 400)
    if visibility == 'private':
        assigned = set(allowed_members) | set(contributors if contributors is not None else
                                              task.studio_contributors.values_list('pk', flat=True) if task else [])
        assigned_members = WorkspaceMembership.objects.filter(workspace=workspace, user_id__in=assigned,
                                                             user__is_active=True).select_related('user')
        task_project = task.project if task else project if project_id is not None else None
        eligible = {row.user_id for row in assigned_members if not task_project or can_view(row.user, task_project)}
        if eligible != assigned:
            return error('invalid_task_access', 400)
    # Delegate the authoritative task write, including its V1 validation,
    # audit history, date tracking and canonical synchronization hooks.
    # The canonical middleware decides whether a PATCH can defer native
    # synchronization. A new task has no existing ACL to revoke.
    from .canonical_projects import suppress
    with suppress() if create else nullcontext():
        return _persist_studio_task(request, workspace, user, payload, create, task_id,
                                    duration, contributors, visibility, allowed_members,
                                    titles, key if create else None, signature if create else None, position,
                                    predecessor, schedule_updates=schedule_updates,
                                    previous_due=date_value(task.due_date) if task else None, labels=labels)


def _persist_studio_task(request, workspace, user, payload, create, task_id,
                         duration, contributors, visibility, allowed_members, titles,
                         key, signature, position, predecessor, *, schedule_updates, previous_due, labels):
    request._body = json.dumps(payload).encode()
    response = task_board(request) if create else task_board_detail(request, task_id)
    if response.status_code >= 400:
        transaction.set_rollback(True)
        return response
    board_task = json.loads(response.content)['task']
    task_id = board_task['id']
    task = OperatingTask.objects.select_related('workspace', 'project__workspace').get(
        workspace=workspace, pk=task_id,
    )
    changes = {}
    if duration is not None:
        changes['studio_duration_days'] = duration
    if labels is not None and task.studio_labels != labels:
        changes['studio_labels'] = labels
    if create:
        changes['source_metadata'] = {
            **task.source_metadata, 'studio_create_key': key, 'studio_create_actor': user.pk,
            'studio_create_signature': signature,
        }
    if schedule_updates:
        previous = task_schedule(task)
        metadata = changes.setdefault('source_metadata', {**task.source_metadata})
        metadata['studio_schedule'] = {**previous, **schedule_updates}
        before = {'start_date': previous.get('start_date'), 'due_date': previous_due}
        after = {'start_date': metadata['studio_schedule'].get('start_date'), 'due_date': date_value(task.due_date)}
        if schedule_changes := changes_between(before, after):
            _log(request, task, 'task.schedule_changed', {'changes': schedule_changes})
    if changes:
        OperatingTask.objects.filter(pk=task_id).update(**changes)
        if duration is not None:
            task.studio_duration_days = duration
        if 'source_metadata' in changes:
            task.source_metadata = changes['source_metadata']
        if 'studio_labels' in changes:
            task.studio_labels = labels
            if not create:
                _log(request, task, 'task.labels_changed')
    added_contributors = set()
    if contributors is not None:
        selected_contributors = set(contributors) - {task.owner_id}
        added_contributors = selected_contributors - set(task.studio_contributors.values_list('pk', flat=True))
        task.studio_contributors.set(selected_contributors)
    if visibility is not None:
        _save_studio_task_access(task, user, visibility, allowed_members)
    if added_contributors:
        enqueue_studio_task_notice(
            task, user, 'task.contributor_assigned', task.updated_at.isoformat(),
            added_contributors, 'You were added as a contributor',
        )
    _sync_checklist(request, task, titles)
    canvas_receipt = {}
    if position is not None:
        layout, _ = WorkspaceStudioCanvas.objects.get_or_create(project_id=task.project_id)
        layout.canvas.setdefault('positions', {})[str(task.pk)] = position
        layout.revision += 1
        layout.save(update_fields=['canvas', 'revision'])
        canvas_receipt = {'canvas_position': position, 'canvas_revision': layout.revision}
    if predecessor is not None:
        OperatingTaskPredecessor.objects.create(task=task, predecessor=predecessor)
        _log(request, task, 'task.dependencies_changed', {'action': 'add', 'predecessor_id': predecessor.pk})
    pending = False
    if create and task.project_id:
        from .canonical_models import CanonicalProject
        from .canonical_task_outbox import queue_task_sync
        from .studio_storage import team_folder_pending
        # Observe the provisioning marker first: adoption enables canonical
        # storage and clears this marker in the same transaction. The outbox
        # covers both states, including a task created during adoption.
        if team_folder_pending(task.project_id) or CanonicalProject.objects.filter(
                project_id=task.project_id, enabled=True).exists():
            queue_task_sync(task)
            pending = True
    result = {'ok': True, 'id': task_id, **canvas_receipt, **({'canonical_sync': 'pending'} if pending else {})}
    # A standalone edit has the same projection as a create. Linked records,
    # workflow steps and changes to access use the full authorized state read.
    local_status_change = ('status' in payload and not task.project_id
                           and not task.dependants.exists() and not task.additional_dependants.exists())
    metadata_only = not create and visibility is None and not schedule_updates and set(payload) <= {
        'title', 'description', 'priority', 'definition_of_done', 'owner_id', 'expected_updated_at',
    }
    standalone_projection = (
        not task.parent_id and not task.dependency_id and not task.workflow_position
        and (predecessor is not None or not OperatingTaskPredecessor.objects.filter(task_id=task.pk).exists())
    )
    if (metadata_only or (standalone_projection and
            (create or (visibility is None and ('status' not in payload or local_status_change)
                        and 'meeting_id' not in payload)))):
        with access_batch(user, [task]):
            if _task_project_read(user, task) and can_view(user, task):
                if create:
                    # The platform create response differs from the board projection.
                    from .task_board_api import _task_json
                    board_task = _task_json(task)
                members = set(WorkspaceMembership.objects.filter(
                    workspace=workspace, user__is_active=True).values_list('user_id', flat=True))
                members.add(user.pk)
                board_task['checklist_count'] = task.checklist_items.count()
                result['task'] = _studio_task_summary(user, task, board_task, True, members)
                result['task']['workflow_checklist'] = list(exclude_trashed(
                    task.checklist_items.all(),workspace,'checklist').order_by('position','pk').values('title','is_completed'))
                if metadata_only:
                    result['task_projection'] = 'metadata'
                    if not standalone_projection:
                        for field in ('parent_id', 'predecessor_ids', 'blocked_by_dependency'):
                            result['task'].pop(field, None)
                if predecessor is not None:
                    result['task']['predecessor_ids'] = [predecessor.pk]
                    result['task']['blocked_by_dependency'] = predecessor.status != WorkStatus.DONE
    response = JsonResponse(result, status=201 if create else 200)
    if pending:
        response['X-Canonical-Sync'] = 'pending'
    return response


@require_http_methods(['POST'])
@studio_save_timing('studio_schedule')
@studio_access
def studio_task_schedule(request, workspace):
    payload = _body(request)
    if not payload or set(payload) != {'tasks'}:
        return error('invalid_schedule_batch', 400)
    return save_task_date_batch(request, workspace, payload['tasks'])


@require_http_methods(['POST'])
@studio_access
@transaction.atomic
def studio_dependency(request, workspace):
    payload = _body(request) or {}
    changes = payload.get('changes', [payload])
    if not isinstance(changes, list) or not 1 <= len(changes) <= 100:
        return error('invalid_dependency', 400)
    for change in changes:
        if not isinstance(change, dict) or change.get('action') not in ('add', 'remove') or any(
            type(change.get(field)) is not int or change[field] < 1 for field in ('predecessor_id', 'task_id')
        ):
            return error('invalid_dependency', 400)
    target_ids = {change['task_id'] for change in changes}
    list(OperatingTask.objects.select_for_update().filter(workspace=workspace, pk__in=target_ids)
         .order_by('pk').values_list('pk', flat=True))
    Workspace.objects.select_for_update().get(pk=workspace.pk)
    for change in changes:
        failure = _change_dependency(request, workspace, change)
        if failure:
            transaction.set_rollback(True)
            return failure
    return JsonResponse({'ok': True})


def _change_dependency(request, workspace, payload):
    previous_id, target_id = payload['predecessor_id'], payload['task_id']
    action = payload['action']
    _, target = _task_for(request, target_id, counts=False, lock=True)
    if not target or not _task_project_edit(request.user, target):
        return error('task_not_found', 404)
    previous = studio_scope.tasks(workspace).filter(pk=previous_id).select_related('project').first()
    if not previous or is_trashed(workspace, 'task', previous.pk) or not can_view(request.user, previous) or not _task_project_edit(request.user, previous):
        return error('task_not_found', 404)
    if not operating_api._editable(request, workspace) or not can_edit(request.user, target):
        return error('permission_denied', 403)
    if canonical_id(target.pk) != target.pk or canonical_id(previous.pk) != previous.pk:
        return error('task_consolidated_read_only', 409)
    if action == 'add' and (target.pk == previous.pk or target.project_id != previous.project_id):
        return error('invalid_dependency', 400)
    dependencies = _predecessors(workspace, [target])[target.pk]
    if action == 'add' and previous_id not in dependencies:
        if target.status in (WorkStatus.ACTIVE, WorkStatus.DONE) and previous.status != WorkStatus.DONE:
            return error('task_already_started', 409)
        try:
            validate_dependency_addition(workspace, target.project_id, previous_id, target_id)
        except ValidationError as exc:
            return error(exc.messages[0], 409)
        edge, _ = OperatingTaskPredecessor.objects.get_or_create(task=target, predecessor=previous)
        WorkspaceStudioTrash.objects.filter(workspace=workspace, kind='dependency', object_id=str(edge.pk)).delete()
    elif action == 'remove' and previous_id in dependencies:
        if target.dependency_id == previous_id:
            from .canonical_task_outbox import queue_task_sync
            from .canonical_projects import suppress
            target.dependency_id = None
            with suppress():
                target.save(update_fields=['dependency', 'updated_at'])
            from .canonical_models import CanonicalProject
            from .studio_storage import team_folder_pending
            if (team_folder_pending(target.project_id)
                    or CanonicalProject.objects.filter(project_id=target.project_id, enabled=True).exists()):
                queue_task_sync(target)
        from .workspace_studio_data_management import trash_studio_record
        edge = OperatingTaskPredecessor.objects.filter(task=target, predecessor=previous).first()
        if edge:
            response = trash_studio_record(request, workspace, 'dependency', edge.pk)
            if response.status_code >= 400:
                return response
    else:
        return None
    _log(request, target, 'task.dependencies_changed', {'action': action, 'predecessor_id': previous_id})
    return None


@require_GET
@studio_access
def studio_task_details(request, workspace, task_id):
    from .task_board_api import _external_link_json, _attachment_json, _checklist_item_json, _comment_json, _task_activity_events
    from .studio_checklists import RELATIONS as checklist_relations
    from .task_workflow_api import task_workflow

    _, task = _task_for(request, task_id, counts=False)
    if not task or not _task_project_read(request.user, task):
        return error('task_not_found', 404)
    workflow = None
    if task.workflow_state:
        response = task_workflow(request, task_id, studio=True)
        if response.status_code == 200:
            workflow = json.loads(response.content)['workflow']
    comments = exclude_trashed(task.board_comments.select_related('author').prefetch_related('mentions'), workspace, 'comment')
    checklist = exclude_trashed(task.checklist_items.select_related(*checklist_relations), workspace, 'checklist')
    attachments = exclude_trashed(task.board_attachments.select_related('uploader'), workspace, 'attachment')
    return JsonResponse({
        'ok': True,
        'comments': [_comment_json(row) for row in comments[:500]],
        'checklist': [_checklist_item_json(row) for row in checklist[:500]],
        'links': [_external_link_json(row) for row in task.external_links.all()[:100]],
        'attachments': [{**_attachment_json(row),
                         'download_url': f'/api/workspace-v2/tasks/{task.pk}/attachments/{row.pk}/'}
                        for row in attachments[:300]],
        'events': [item for item in _task_activity_events(request, workspace, task) if item['origin_task_id'] == task.pk],
        'workflow': workflow,
    })


@studio_access
@transaction.atomic
def studio_task_content(request, workspace, task_id, kind, item_id=None):
    from .platform_access import downloads_allowed
    from .task_board_api import task_attachment_download, task_attachments, task_checklist, task_checklist_item, task_comments
    from .task_workflow_api import task_workflow

    _, task = _task_for(request, task_id, counts=False, lock=kind in ('effort', 'links'))
    scope = _task_project_read if request.method == 'GET' else _task_project_edit
    if not task or not scope(request.user, task):
        return error('task_not_found', 404)
    if kind == 'effort' and item_id is None and request.method == 'POST':
        if not operating_api._editable(request, workspace):
            return error('permission_denied', 403)
        return _log_effort(request, task)
    if kind == 'workflow' and item_id is None:
        return task_workflow(request, task_id, studio=True)
    if kind == 'comments' and request.method == 'PATCH' and item_id is not None:
        return _edit_studio_task_comment(request, workspace, task, item_id)
    if kind == 'comments' and request.method == 'POST' and item_id is None:
        if not can_comment(request.user, task):
            return error('permission_denied', 403)
        payload = _body(request)
        if not payload:
            return error('invalid_payload', 400)
        if payload.get('parent_id') is not None and is_trashed(workspace, 'comment', payload['parent_id']):
            return error('invalid_comment_parent', 400)
        mentions = payload.get('mention_user_ids', [])
        if not isinstance(mentions, list) or any(type(pk) is not int for pk in mentions) or len(mentions) > 100:
            return error('invalid_mentions', 400)
        mentioned = WorkspaceMembership.objects.filter(workspace=workspace, user_id__in=mentions).select_related('user')
        payload['mention_user_ids'] = [row.user_id for row in mentioned if can_view(row.user, task)]
        request._body = json.dumps(payload).encode()
        return task_comments(request, task_id)
    if kind == 'attachments' and request.method == 'GET' and item_id is not None:
        if is_trashed(workspace, 'attachment', item_id):
            return error('attachment_not_found', 404)
        if not downloads_allowed(task):
            return error('permission_denied', 403)
        return task_attachment_download(request, task_id, item_id)
    if not can_edit(request.user, task) or not operating_api._editable(request, workspace):
        return error('permission_denied', 403)
    if kind == 'links' and item_id is None and request.method in ('POST', 'DELETE'):
        from .task_board_api import task_external_links
        return task_external_links(request, task_id)
    if kind == 'attachments' and request.method == 'POST' and item_id is None:
        return task_attachments(request, task_id)
    if kind == 'checklist' and request.method == 'POST' and item_id is None:
        return task_checklist(request, task_id)
    if kind == 'checklist' and request.method in ('PATCH', 'DELETE') and item_id is not None:
        if not exclude_trashed(task.checklist_items.filter(pk=item_id), workspace, 'checklist').exists():
            return error('checklist_item_not_found', 404)
        if request.method == 'DELETE':
            from .workspace_studio_data_management import trash_studio_record
            return trash_studio_record(request, workspace, 'checklist', item_id)
        return task_checklist_item(request, task_id, item_id)
    return error('method_not_allowed', 405)


def _edit_studio_task_comment(request, workspace, task, item_id):
    from .task_board_api import _comment_json
    from .workspace_studio_mentions import notify_studio_members, studio_mentioned_users

    row = exclude_trashed(task.board_comments.select_for_update().filter(pk=item_id), workspace, 'comment').first()
    if not row:
        return error('note_not_found', 404)
    user = request.user
    if not can_comment(user, task) or (row.author_id != user.pk and core_role(user, workspace) not in ('owner', 'admin')):
        return error('permission_denied', 403)
    payload = _body(request) or {}
    body = payload.get('body')
    if not isinstance(body, str) or not 1 <= len(body.strip()) <= 10000:
        return error('invalid_note', 400)
    if payload.get('expected_updated_at') != row.updated_at.isoformat():
        return error('note_revision_changed', 409)
    body = body.strip()
    if body != row.body:
        previous = set(row.mentions.values_list('pk', flat=True))
        recipients = studio_mentioned_users(workspace, body, lambda member: can_view(member, task) and _task_project_read(member, task))
        row.mentions.set(recipients)
        row.body = body
        row.save(update_fields=['body', 'updated_at'])
        _log(request, task, 'task.comment_updated', {'comment_id': row.pk})
        notify_studio_members(workspace, user, [member for member in recipients if member.pk not in previous],
                              event_key=f'task-note:{row.pk}:{row.updated_at.isoformat()}', event_type='note-edited',
                              context={'type': 'task', 'id': task.pk}, title='Mention in a task note')
    return JsonResponse({'ok': True, 'comment': _comment_json(row)})


@require_GET
@studio_access
def studio_csrf(request, workspace):
    from django.middleware.csrf import get_token

    return JsonResponse({'ok': True, 'csrf_token': get_token(request)})


@require_http_methods(['PATCH'])
@studio_access
@transaction.atomic
def studio_project_canvas(request, workspace, project_id):
    from .layer_access import record_activity

    Workspace.objects.select_for_update().get(pk=workspace.pk)
    project = _projects_for_workspace(workspace).select_for_update(of=('self',)).filter(pk=project_id, archived=False).first()
    if not project or not can_view(request.user, project):
        return error('project_not_found', 404)
    if not can_edit(request.user, project) or not operating_api._editable(request, workspace):
        return error('permission_denied', 403)
    layout = WorkspaceStudioCanvas.objects.filter(project=project).first()
    expected_revision = layout.revision if layout else 0
    payload = _body(request) or {}
    if type(payload.get('revision')) is not int or payload['revision'] != expected_revision:
        return error('canvas_changed_elsewhere', 409)
    layout = layout or WorkspaceStudioCanvas(project=project)
    old = layout.canvas
    if payload.get('action') == 'schedule':
        try:
            proposed = payload.get('schedule')
            if isinstance(proposed, dict) and 'deadline_mode' in proposed:
                from .studio_scheduling import schedule_date
                mode = proposed.get('deadline_mode')
                if mode not in ('none','optional') or set(proposed) - {'deadline', 'deadline_mode'}:
                    return error('invalid_workflow_schedule', 400)
                deadline = old.get('deadline', '') if mode == 'none' else proposed.get('deadline', '')
                schedule_date(deadline)
                schedule = {'deadline_mode': mode, 'deadline': deadline}
            else:
                schedule = validate_workflow_schedule(proposed)
        except ValidationError as exc:
            return error(exc.messages[0], 400)
        previous = {key: old.get(key) for key in schedule}
        if changes := changes_between(previous, schedule):
            layout.canvas = {**old, **schedule}
            layout.revision += 1
            layout.save()
            record_activity(layer='core', action='studio.workflow_schedule_changed', actor=request.user,
                            object_type='project', object_id=project.pk, detail={'changes': changes})
        return JsonResponse({'ok': True, 'revision': layout.revision, 'schedule': schedule})
    rows = list(exclude_trashed(OperatingTask.objects.filter(workspace=workspace, project=project), workspace, 'task')
                .select_related('workspace', 'project'))
    with access_batch(request.user, rows):
        visible = {str(task.pk) for task in rows if can_view(request.user, task)}
    candidates = list(_projects_for_workspace(workspace).exclude(pk=project.pk))
    with access_batch(request.user, candidates):
        allowed_projects = {str(target.pk) for target in candidates if can_view(request.user, target)}
    if payload.get('action') == 'version':
        from uuid import uuid4
        from django.utils import timezone

        name = payload.get('name')
        if not isinstance(name, str) or not name.strip() or len(name) > 100 or len(layout.versions) >= 300:
            return error('invalid_canvas_version', 400)
        version = {'id':str(uuid4()),'name':name.strip(),'actor':str(request.user.pk),
                   'at':timezone.now().isoformat(),'canvas':old}
        layout.versions.insert(0,version)
        layout.save()
        return JsonResponse({'ok':True,'id':version['id'],'revision':layout.revision})
    canvas = payload.get('canvas')
    backup = None
    if payload.get('action') == 'restore':
        from uuid import uuid4
        from django.utils import timezone

        entry = next((version for version in layout.versions if version['id']==payload.get('version_id')), None)
        if not entry or len(layout.versions) >= 300:
            return error('canvas_version_not_found', 404)
        canvas = visible_canvas(entry['canvas'], visible, allowed_projects)
        # Review history and project scheduling continue independently of geometry.
        canvas['loops'] = visible_canvas(old, visible, allowed_projects).get('loops', [])
        canvas['start_date'] = old.get('start_date', '')
        canvas['end_time'] = old.get('end_time', '23:59')
        backup = {'id':str(uuid4()),'name':('Before restoring '+entry['name'])[:100],'actor':str(request.user.pk),
                  'at':timezone.now().isoformat(),'canvas':old}
    try:
        validate_canvas(canvas, visible, allowed_projects)
    except ValidationError as exc:
        return error(exc.messages[0], 400)
    for key in ('deadline', 'duration_days', 'deadline_mode'):
        if key in old:
            canvas[key] = old[key]
        else:
            canvas.pop(key, None)
    old_visible = visible_canvas(old, visible, allowed_projects)
    if 'arrow_labels' in canvas or 'arrow_labels' in old:
        previous_labels = old_visible.get('arrow_labels', {})
        hidden_labels = {k:v for k,v in old.get('arrow_labels', {}).items() if k not in previous_labels}
        allowed_edges = {'dependency:'+str(src)+'/'+str(dst) for dst, sources in _predecessors(workspace, rows).items()
                         for src in sources} | {'dependency:'+'/'.join(edge) for edge in canvas.get('handoffs', [])}
        canvas['arrow_labels'] = {**hidden_labels, **{k:v for k,v in canvas.get('arrow_labels', previous_labels).items()
                                  if not k.startswith('dependency:') or k in allowed_edges}}
    for key in ('groups', 'arrows', 'nodes', 'handoffs', 'loops'):
        hidden = [shape for shape in old.get(key, []) if shape not in old_visible.get(key, [])]
        if hidden and isinstance(hidden[0], dict):
            if {shape['id'] for shape in hidden} & {shape['id'] for shape in canvas.get(key, [])}:
                return error('canvas_shape_conflict', 409)
        if hidden:
            canvas.setdefault(key, []).extend(hidden)
    canvas['positions'].update({pk:point for pk, point in old.get('positions', {}).items() if pk not in visible})
    try:
        validate_links(project, workspace, canvas, rows, old)
    except ValidationError as exc:
        return error(exc.messages[0], 409)
    layout.canvas = canvas
    layout.revision += 1
    if backup:
        layout.versions.insert(0,backup)
    layout.save()
    revision = layout.revision
    record_activity(layer='core', action='studio.canvas_updated', actor=request.user,
                    object_type='project', object_id=project.pk, detail={'revision':revision})
    return JsonResponse({'ok':True, 'revision':revision})


@require_http_methods(['GET', 'POST'])
@studio_access
def studio_google_calendar(request, workspace):
    from .workspace_studio_google_calendar import calendar_view

    return calendar_view(request, workspace)


def _new_meeting_agenda_item(text, user):
    return {'text': text, 'done': False, 'author_id': user.pk, 'author_name': _person(user)['name'],
            'created_at': timezone.now().isoformat()}


def _edit_agenda_entry(entry, user):
    entry.update(edited_by_id=user.pk, edited_by_name=_person(user)['name'], edited_at=timezone.now().isoformat())


def _edited_meeting_agenda(payload, current, user):
    if not isinstance(payload, list) or len(payload) > 100:
        return None, 'invalid_meeting_agenda', 400
    by_text = {entry['text']: entry for entry in current}
    result = {}
    reused = set()
    for item in payload:
        previous = None
        if isinstance(item, str):
            text = item
        elif isinstance(item, dict) and not set(item) - {'text', 'previous'}:
            text = item.get('text')
            previous = item.get('previous')
            if previous is not None and (not isinstance(previous, str) or len(previous) > 160):
                return None, 'invalid_meeting_agenda', 400
        else:
            return None, 'invalid_meeting_agenda', 400
        if not isinstance(text, str) or len(text) > 160:
            return None, 'invalid_meeting_agenda', 400
        text = text.strip()
        if not text or text in result:
            continue
        if previous is not None and (previous not in by_text or previous in reused):
            return None, 'meeting_agenda_changed', 409
        source = previous if previous is not None else text
        original = by_text.get(source)
        if original and source not in reused:
            result[text] = {**original, 'text': text}
            if text != source:
                _edit_agenda_entry(result[text], user)
            reused.add(source)
        else:
            result[text] = _new_meeting_agenda_item(text, user)
    return list(result.values()), '', None


def _meeting_agenda_action(workspace, meeting, details, payload, actor, admin):
    from .layer_access import record_activity
    from .workspace_studio_context import resolve_context
    from .workspace_studio_mentions import notify_studio_members, studio_mentioned_users

    from .workspace_studio_projects import meeting_visible_reference, visible_agenda

    def response():
        return JsonResponse({'ok': True, 'agenda': visible_agenda(
            entries, lambda ref: meeting_visible_reference(workspace, actor, ref),
        )})

    if not admin and actor.pk != meeting.owner_id and actor.pk not in details.participant_ids:
        return error('permission_denied', 403)
    action = payload['agenda_action']
    if meeting.status in (WorkStatus.ARCHIVED, WorkStatus.DONE):
        return error('meeting_closed', 409)
    text = payload.get('agenda_text')
    entries = details.agenda
    ref = payload.get('workref')
    if 'workref' in payload:
        if (action != 'add' or not isinstance(ref, str)
                or not re.fullmatch(r'(task|workflow):[1-9][0-9]{0,17}', ref)
                or not meeting_visible_reference(workspace, actor, ref)):
            return error('invalid_meeting_reference', 400)
        if any(row.get('ref') == ref for row in entries):
            return response()
        # Never copy a restricted title into shared text, notifications or exports.
        label = 'Task' if ref.startswith('task:') else 'Project'
        used = {row['text'].casefold() for row in entries}
        text = next(f'{label} · {i}' for i in range(1, len(entries)+2) if f'{label} · {i}'.casefold() not in used)
    if not isinstance(text, str) or not text.strip() or len(text) > 160:
        return error('invalid_meeting_agenda', 400)
    if action == 'add':
        if len(entries) >= 100:
            return error('invalid_meeting_agenda', 400)
        if any(row['text'].casefold() == text.strip().casefold() for row in entries):
            return error('meeting_agenda_duplicate', 409)
        entry = _new_meeting_agenda_item(text.strip(), actor)
        if ref:
            entry['ref'] = ref
        entries.append(entry)
    else:
        index = payload.get('agenda_index')
        if type(index) is not int or not 0 <= index < len(entries) or entries[index]['text'] != text:
            return error('meeting_agenda_changed', 409)
        entry = entries[index]
        if not (admin or actor.pk in (meeting.owner_id, entry.get('author_id'))):
            return error('permission_denied', 403)
        if action == 'check':
            done = payload.get('agenda_done', not entry['done'])
            if type(done) is not bool:
                return error('invalid_meeting_agenda', 400)
            if done == entry['done']:
                return response()
            entry.update(done=done, completed_by_id=actor.pk if done else None,
                         completed_by_name=_person(actor)['name'] if done else None,
                         completed_at=timezone.now().isoformat() if done else None)
        elif action == 'delete':
            entries.pop(index)
        elif action == 'move':
            direction = payload.get('agenda_direction')
            target = index + (-1 if direction == 'up' else 1)
            if direction not in ('up', 'down') or not 0 <= target < len(entries):
                return error('invalid_meeting_agenda', 400)
            entries[index], entries[target] = entries[target], entries[index]
            _edit_agenda_entry(entry, actor)
        elif action == 'edit':
            updated = payload.get('agenda_updated_text')
            if not isinstance(updated, str) or not updated.strip() or len(updated) > 160:
                return error('invalid_meeting_agenda', 400)
            updated = updated.strip()
            if any(row is not entry and row['text'].casefold() == updated.casefold() for row in entries):
                return error('meeting_agenda_duplicate', 409)
            assigned_id = payload.get('agenda_assigned_to')
            assignee = None
            if assigned_id is not None:
                if type(assigned_id) is not int or not 1 <= assigned_id < 2**63:
                    return error('invalid_checklist_assignee', 400)
                membership = (WorkspaceMembership.objects.filter(workspace=workspace, user__is_active=True,
                                                                 user_id=assigned_id).select_related('user').first())
                if not membership:
                    return error('invalid_checklist_assignee', 400)
                assignee = membership.user
            if updated == text and assigned_id == entry.get('assigned_to_id'):
                return response()
            entry.update(text=updated, assigned_to_id=assigned_id, assigned_name=_person(assignee)['name'] if assignee else None)
            _edit_agenda_entry(entry, actor)
    details.save(update_fields=['agenda'])
    event = record_activity(layer='core', action=f'studio.meeting_checklist_{action}', actor=actor,
                            object_type='operating_meeting', object_id=meeting.pk, detail={'workspace_id': workspace.pk})
    if action in ('add', 'edit'):
        previous = {user.pk for user in studio_mentioned_users(workspace, text)} if action == 'edit' else set()
        recipients = [user for user in studio_mentioned_users(workspace, entry['text']) if user.pk not in previous]
        if action == 'edit' and assignee:
            recipients.append(assignee)
        if recipients:
            scope = resolve_context(workspace, 'meeting', str(meeting.pk))
            notify_studio_members(workspace, actor, recipients, event_key=f'meeting-agenda:{event.pk}',
                                  event_type='studio.checklist', context=scope, body=entry['text'], title='Meeting agenda update')
    return response()


def _meeting_schedule(values):
    from datetime import datetime, time
    from zoneinfo import ZoneInfo
    from django.utils.dateparse import parse_date

    try:
        date = parse_date(values.get('date', ''))
        start = time.fromisoformat(values.get('time', ''))
        stop = time.fromisoformat(values['end']) if values.get('end') else None
        if not date or start.tzinfo or stop is not None and (stop <= start or stop.tzinfo):
            raise ValueError
    except (TypeError, ValueError):
        return None
    local_start = datetime.combine(date, start)
    duration = int((datetime.combine(date, stop) - local_start).total_seconds() / 60) if stop else 60
    return local_start.replace(tzinfo=ZoneInfo('Asia/Tehran')), duration, stop


@require_http_methods(['POST', 'PATCH'])
@studio_access
@transaction.atomic
def studio_meeting(request, workspace, meeting_id=None):
    response = _save_studio_meeting(request, workspace, meeting_id)
    if response.status_code >= 400:
        # Resolving a virtual recurrence can materialize it inside this transaction.
        transaction.set_rollback(True)
    return response


def _save_studio_meeting(request, workspace, meeting_id):

    from django.utils.dateparse import parse_date
    from .models import WorkspaceStudioMeetingDetails, WorkspaceStudioMeetingSeries
    from .workspace_studio_projects import meeting_visible_reference, studio_meeting_record

    if not operating_api._editable(request, workspace):
        return error('permission_denied', 403)
    payload = _body(request)
    if not payload or set(payload) - {'status','title','notes','decisions','date','time','end','owner_id','agenda','agenda_original','refs','followups',
                                          'repeat','repeat_end','agenda_action','agenda_index','agenda_text','agenda_done','pinned',
                                          'agenda_direction','agenda_updated_text','agenda_assigned_to',
                                          'participant_ids','workref','append_task_reference','refs_original','followups_original','fields_original'}:
        return error('invalid_meeting', 400)
    create = request.method == 'POST' and meeting_id is None
    if 'pinned' in payload and core_role(request.user, workspace) not in ('owner', 'admin'):
        return error('permission_denied', 403)
    if 'workref' in payload and (create or payload.get('agenda_action') != 'add'):
        return error('invalid_meeting_reference', 400)
    if 'append_task_reference' in payload or ('pinned' in payload and (create or len(payload) != 1)):
        return error('invalid_meeting_reference', 400)
    meeting = None
    details = None
    if not create:
        if request.method != 'PATCH' or meeting_id is None:
            return error('method_not_allowed', 405)
        meeting = studio_meeting_record(workspace, meeting_id)
        if not meeting or getattr(getattr(meeting, 'studio_google_event', None), 'sync_error', '') == 'google_event_not_shared':
            return error('meeting_not_found', 404)
        details, _ = WorkspaceStudioMeetingDetails.objects.get_or_create(meeting=meeting)
        admin = core_role(request.user,workspace) in ('owner','admin')
        if payload.get('agenda_action') in ('add','check','edit','move','delete'):
            return _meeting_agenda_action(workspace, meeting, details, payload, request.user, admin)
        if 'pinned' in payload:
            if not admin or not meeting.notes or type(payload['pinned']) is not bool:
                return error('permission_denied',403)
            details.pinned=payload['pinned']
            details.save(update_fields=['pinned'])
            return JsonResponse({'ok':True})
        if meeting.owner_id != request.user.pk and not admin:
            return error('permission_denied', 403)
        if set(payload) == {'status'} and payload['status'] in (WorkStatus.ACTIVE, WorkStatus.DONE):
            request._body = json.dumps(payload).encode()
            return operating_api.meeting_detail(request, meeting.pk)
    title, notes = payload.get('title'), payload.get('notes', '')
    if not isinstance(title, str) or not title.strip() or len(title) > 220 or not isinstance(notes, str) or len(notes) > 10000:
        return error('invalid_meeting', 400)
    schedule = _meeting_schedule(payload)
    if not schedule:
        return error('invalid_meeting_time', 400)
    scheduled, duration, stop = schedule
    date, start = scheduled.date(), scheduled.time()
    owner_id = payload.get('owner_id')
    if type(owner_id) is not int or not WorkspaceMembership.objects.filter(
        workspace=workspace, user_id=owner_id, user__is_active=True,
    ).exists():
        return error('invalid_meeting_owner', 400)
    if create and owner_id != request.user.pk and core_role(request.user, workspace) not in ('owner', 'admin'):
        return error('permission_denied', 403)
    if meeting and owner_id != meeting.owner_id:
        return error('meeting_owner_change_unavailable', 400)
    participant_ids = payload.get('participant_ids', details.participant_ids if details else [])
    if (not isinstance(participant_ids, list) or len(participant_ids) > 250
            or any(type(pk) is not int or pk <= 0 for pk in participant_ids)):
        return error('invalid_meeting_participants', 400)
    participant_ids = list(dict.fromkeys(pk for pk in participant_ids if pk != owner_id))
    title, notes = title.strip(), notes.strip()
    original = payload.get('fields_original')
    if 'fields_original' in payload:
        strings = {'title', 'notes', 'date', 'time', 'end'}
        if 'decisions' in payload:
            strings.add('decisions')
        if (create or not isinstance(original, dict) or set(original) != strings | {'participant_ids'}
                or not all(isinstance(original[key], str) for key in strings)):
            return error('invalid_meeting', 400)
        original_schedule = _meeting_schedule(original)
        original_participants = original['participant_ids']
        if (not original_schedule or not isinstance(original_participants, list)
                or len(original_participants) > 250 or any(type(pk) is not int or pk <= 0 for pk in original_participants)):
            return error('invalid_meeting', 400)
        submitted = (title.strip(), notes.strip(), (scheduled, duration), set(participant_ids))
        before = (original['title'].strip(), original['notes'].strip(), original_schedule[:2], set(original_participants))
        current = (meeting.title, meeting.notes, (meeting.scheduled_for, meeting.duration_minutes),
                   set(details.participant_ids))
        if any(value != base and latest not in (base, value)
               for value, base, latest in zip(submitted, before, current)):
            return error('meeting_fields_changed', 409)
        title, notes, (scheduled, duration), confirmed_participants = [
            latest if value == base else value for value, base, latest in zip(submitted, before, current)
        ]
        if confirmed_participants == current[3]:
            participant_ids = details.participant_ids
    if ('participant_ids' in payload and (original is None or participant_ids != details.participant_ids)
            and set(participant_ids) != set(WorkspaceMembership.objects.filter(
        workspace=workspace, user__is_active=True, user_id__in=participant_ids,
    ).values_list('user_id', flat=True))):
        return error('invalid_meeting_participants', 400)
    changes = {'title': title, 'notes': notes, 'scheduled_for': scheduled.isoformat(), 'duration_minutes': duration}
    if 'decisions' in payload:
        decisions = payload['decisions']
        if not isinstance(decisions, str) or len(decisions) > 10000:
            return error('invalid_meeting', 400)
        decisions = decisions.strip()
        if original:
            prior = original['decisions'].strip()
            if decisions == prior:
                decisions = meeting.decisions
            elif meeting.decisions not in (prior, decisions):
                return error('meeting_fields_changed', 409)
        changes['decisions'] = decisions
    if create:
        changes.update({'owner_id':owner_id, 'kind':OperatingMeeting.Kind.WEEKLY})
    current_agenda = details.agenda if details else []
    agenda_payload = payload.get('agenda', [])
    agenda_original = payload.get('agenda_original')
    if original is not None and isinstance(agenda_original, list) and isinstance(agenda_payload, list) and agenda_payload == [
        {'text': text, 'previous': text} for text in agenda_original
    ]:
        agenda = current_agenda
    else:
        if 'agenda_original' in payload and agenda_original != [entry['text'] for entry in current_agenda]:
            return error('meeting_agenda_changed', 409)
        agenda, agenda_error, agenda_status = _edited_meeting_agenda(agenda_payload, current_agenda, request.user)
        if agenda_error:
            return error(agenda_error, agenda_status)
    refs, followups = payload.get('refs',[]), payload.get('followups',[])
    visible = lambda ref: isinstance(ref, str) and ref.startswith('workflow:') and meeting_visible_reference(workspace, request.user, ref)
    for collection in (refs,followups):
        if not isinstance(collection,list) or len(collection)>120 or not all(map(visible,collection)):
            return error('invalid_meeting_reference',400)
    refs, followups = list(dict.fromkeys(refs)), list(dict.fromkeys(followups))
    reference_updates = {}
    for key, field, selected in (('refs', 'references', refs), ('followups', 'followups', followups)):
        current = getattr(details, field) if details else []
        original_key = f'{key}_original'
        if create or original_key not in payload:
            updated = [*(ref for ref in current if not visible(ref)), *selected]
        else:
            original = payload[original_key]
            if (not isinstance(original, list) or len(original) > 120
                    or any(not isinstance(ref, str) or len(ref) > 100 for ref in original)):
                return error('invalid_meeting_reference', 400)
            # Apply only changes made in this editor. A task may have been
            # linked after the form opened, and hidden links must stay intact.
            removed = set(original) - set(selected)
            added = [ref for ref in selected if ref not in original]
            updated = [*(ref for ref in current if ref not in removed or not visible(ref)), *added]
        reference_updates[field] = list(dict.fromkeys(updated))
        if len(reference_updates[field]) > max(120, len(current)):
            return error('invalid_meeting_reference', 400)
    repeats = payload.get('repeat') == 'weekly'
    try:
        until = parse_date(payload['repeat_end']) if payload.get('repeat_end') else None
        if until and until < date:
            raise ValueError
    except (ValueError,TypeError):
        return error('invalid_series_end',400)
    shared_changed = meeting is not None and (
        title.strip() != meeting.title or scheduled != meeting.scheduled_for
        or duration != meeting.duration_minutes or set(participant_ids) != set(details.participant_ids)
    )
    request._body = json.dumps(changes).encode()
    response = operating_api.meetings(request) if create else operating_api.meeting_detail(request, meeting.pk)
    if response.status_code >= 400:
        return response
    result = json.loads(response.content)
    if create:
        details = WorkspaceStudioMeetingDetails(meeting_id=result['meeting']['id'])
    details.participant_ids = participant_ids
    details.agenda = agenda
    details.references = reference_updates['references']
    details.followups = reference_updates['followups']
    if repeats and create:
        details.series=WorkspaceStudioMeetingSeries.objects.create(
            first_id=details.meeting_id,start=date,end=until,
            defaults={'title':title.strip(),'time':start.strftime('%H:%M'),'end':stop.strftime('%H:%M') if stop else '',
                      'owner':str(owner_id),'duration':duration,'agenda':[entry['text'] for entry in details.agenda],
                      'agenda_authors': {entry['text']: {'author_id': entry['author_id'], 'author_name': entry['author_name']}
                                         for entry in details.agenda},
                      'participant_ids':participant_ids,
                      'refs':details.references},
        )
        details.slot=date
    details.save()
    if create:
        from .workspace_studio_google_calendar import queue_new_meeting
        queue_new_meeting(details)
    elif shared_changed:
        from .workspace_studio_google_calendar import queue_meeting_edit
        queue_meeting_edit(details.meeting_id)
    if details.series_id and details.slot:
        result['studio_id']=f'weekly:{details.series_id}:{details.slot.isoformat()}'
    return JsonResponse(result,status=response.status_code)
