from datetime import date, timedelta
from . import studio_scope
import json
import re
from uuid import uuid4
from django.views.decorators.http import require_GET

from django.http import JsonResponse
from django.views.decorators.http import require_POST

from . import operating_api
from .canonical_models import CanonicalFile, CanonicalProject
from .canonical_projects import suppress
from .canonical_studio_exports import studio_audit
from .canonical_task_outbox import queue_task_sync
from .models import Workspace, WorkspaceStudioIdea, WorkspaceStudioPreferences
from .operating_models import OperatingProcess, OperatingTask, OperatingTaskConsolidation, WorkStatus
from .platform_access import can_edit, can_view
from .platform_runtime_v3 import core_role
from .studio_storage import team_folder_pending
from .task_board_api import _log
from .workspace_studio_api import _body, _projects_for_workspace, error, studio_access
from .workspace_studio_projects import _create_project
from .workspace_studio_trash_models import exclude_trashed


COLUMN_STATUSES = {WorkStatus.BLOCKED, WorkStatus.DRAFT, WorkStatus.READY, WorkStatus.ACTIVE, WorkStatus.WAITING, WorkStatus.DONE}


def _update_columns(user, payload):
    proposed = payload.get('columns')
    if not isinstance(proposed, list) or len(proposed) > 12:
        return error('invalid_my_work_columns', 400)
    columns = []
    for column in proposed:
        if not isinstance(column, dict) or set(column) != {'status', 'label'}:
            return error('invalid_my_work_columns', 400)
        status, label = column['status'], column['label']
        if (not isinstance(status, str) or (status not in COLUMN_STATUSES and not re.fullmatch(r'custom-[a-f0-9-]{36}', status))
                or not isinstance(label, str) or not 1 <= len(label.strip()) <= 30):
            return error('invalid_my_work_columns', 400)
        columns.append({'status': status, 'label': label.strip()})
    if columns and ('blocked' not in {item['status'] for item in columns} or len({item['status'] for item in columns}) != len(columns)
                    or len({item['label'].casefold() for item in columns}) != len(columns)):
        return error('invalid_my_work_columns', 400)
    preferences, _ = WorkspaceStudioPreferences.objects.select_for_update().get_or_create(user=user)
    if preferences.my_work_columns != payload.get('expected'):
        return error('my_work_columns_changed', 409)
    preferences.my_work_columns = columns
    preferences.placements = {k: v for k, v in preferences.placements.items() if v in {c['status'] for c in columns}}
    preferences.save(update_fields=['my_work_columns', 'placements'])
    return JsonResponse({'ok': True, 'columns': columns})


def _selected_tasks(workspace, user, selected):
    if not isinstance(selected, list) or not 1 <= len(selected) <= 40:
        return error('invalid_my_work_selection', 400), None
    expected = {}
    for item in selected:
        if (not isinstance(item, dict) or set(item) != {'id', 'expected_updated_at'}
                or type(item['id']) is not int or not 1 <= item['id'] <= 2**63 - 1
                or not isinstance(item['expected_updated_at'], str) or len(item['expected_updated_at']) > 40
                or item['id'] in expected):
            return error('invalid_my_work_selection', 400), None
        expected[item['id']] = item['expected_updated_at']
    candidates = OperatingTask.objects.filter(
        workspace=workspace, owner=user, pk__in=expected, project__isnull=True,
    ).exclude(status=WorkStatus.ARCHIVED).exclude(
        pk__in=OperatingTaskConsolidation.objects.values('source_id'),
    )
    tasks = list(exclude_trashed(candidates, workspace, 'task').select_for_update().order_by('pk'))
    if len(tasks) != len(expected) or not all(can_view(user, task) and can_edit(user, task) for task in tasks):
        return error('standalone_task_unavailable', 404), None
    if any(task.updated_at.isoformat() != expected[task.pk] for task in tasks):
        return error('task_changed_elsewhere', 409), None
    if (any(task.parent_id or task.work_package_id or task.milestone_id for task in tasks)
            or OperatingTask.objects.filter(parent_id__in=expected).exists()):
        return error('standalone_task_has_links', 409), None
    if CanonicalFile.objects.filter(object_type='OperatingTask', object_id__in=expected, deleted=False).exists():
        return error('standalone_task_has_native_file', 409), None
    return None, tasks


def _eligible_project(workspace, user, project_id):
    if type(project_id) is not int or not 1 <= project_id <= 2**63 - 1:
        return None
    project = _projects_for_workspace(workspace).select_for_update(of=('self',), no_key=True).filter(
        pk=project_id, archived=False,
    ).exclude(pk__in=WorkspaceStudioIdea.objects.filter(workspace=workspace, promoted_at__isnull=True, project__isnull=False)
              .values('project_id')).first()
    return project if project and can_edit(user, project) else None


def _move_tasks(request, project, tasks, *, create):
    sync_needed = team_folder_pending(project.pk) or CanonicalProject.objects.filter(project=project, enabled=True).exists()
    for task in tasks:
        task.project = project
        fields = ['project', 'updated_at']
        changes = {'project_id': {'from': None, 'to': project.pk}}
        if task.status == WorkStatus.DRAFT:
            changes['status'] = {'from': task.status, 'to': WorkStatus.READY}
            task.status = WorkStatus.READY
            fields.append('status')
        # A first attachment has no old remote file or ACL to revoke. The
        # worker applies the existing task policy before exporting the task.
        with suppress():
            task.save(update_fields=fields)
        if sync_needed:
            queue_task_sync(task)
        _log(request, task, 'task.updated', {'changes': changes})
        studio_audit(project, request.user, 'studio_standalone_task_linked', task)
    response = JsonResponse({
        'ok': True, 'project_id': project.pk, 'task_ids': [task.pk for task in tasks],
        **({'canonical_sync': 'pending'} if sync_needed else {}),
    }, status=201 if create else 200)
    if sync_needed:
        response['X-Canonical-Sync'] = 'pending'
    return response


@require_POST
@studio_access
def studio_my_work(request, workspace):
    payload = _body(request)
    if payload is None:
        return error('invalid_payload', 400)
    if not operating_api._editable(request, workspace):
        return error('permission_denied', 403)
    user = request.user
    action = payload.get('action')
    if action == 'columns':
        return _update_columns(user, payload)
    if action in ('check-add', 'check-date16', 'check-toggle', 'check-remove', 'move'):
        prefs, _ = WorkspaceStudioPreferences.objects.select_for_update().get_or_create(user=user)
        if action == 'move':
            return move_card(request, workspace, prefs, payload)
        checks = prefs.personal_checks
        row = next((x for x in checks if x['id'] == payload.get('id')), None)
        text = payload.get('text')
        period = {}
        if action == 'check-date16' or (action == 'check-add' and any(
                key in payload for key in ('date16', 'scope16', 'ref16'))):
            scope = payload.get('scope16')
            try:
                day = date.fromisoformat(payload.get('date16'))
            except (TypeError, ValueError):
                return error('invalid_personal_check', 400)
            if scope not in ('month', 'week', 'day'):
                return error('invalid_personal_check', 400)
            if scope == 'month':
                day = day.replace(day=1)
            elif scope == 'week':
                day -= timedelta(days=day.weekday())
            period = {'scope16': scope, 'date16': day.isoformat()}
        if action == 'check-date16' and row:
            row.update(period)
        elif action == 'check-add' and isinstance(text, str) and 0 < len(text.strip()) <= 160 and len(checks) < 100:
            ref = payload.get('ref16', '')
            if ref != '':
                match = isinstance(ref, str) and re.fullmatch(r'(task|project):([1-9][0-9]{0,18})', ref)
                if not match or int(match[2]) >= 2**63:
                    return error('invalid_personal_check', 400)
                rows = studio_scope.tasks(workspace) if match[1] == 'task' else studio_scope.projects(workspace)
                linked = rows.filter(pk=int(match[2])).first()
                if not linked or not can_view(user, linked):
                    return error('reference_unavailable', 404)
                period['ref16'] = ref
            checks.append({'id': str(uuid4()), 'text': text.strip(), 'done': False, **period})
        elif action == 'check-remove' and row:
            checks.remove(row)
        elif action == 'check-toggle' and row and type(payload.get('done')) is bool:
            row['done'] = payload['done']
        else:
            return error('invalid_personal_check', 400)
        prefs.save(update_fields=['personal_checks'])
        return JsonResponse({'ok': True})
    if action not in ('attach', 'create_workflow') or payload.get('confirm_access') is not True:
        return error('invalid_my_work_action', 400)
    selected = payload.get('tasks')
    failure, tasks = _selected_tasks(workspace, user, selected)
    if failure:
        return failure
    if action == 'attach':
        project = _eligible_project(workspace, user, payload.get('project_id'))
        if project is None:
            return error('project_edit_required', 403)
    else:
        if len(tasks) < 2:
            return error('invalid_my_work_selection', 400)
        process_id = payload.get('process_id')
        if process_id is not None and (type(process_id) is not int or not 1 <= process_id <= 2**63 - 1):
            return error('invalid_work_area', 400)
        Workspace.objects.select_for_update().get(pk=workspace.pk)
        if core_role(user, workspace) not in ('owner', 'admin') and not OperatingProcess.objects.select_for_update().filter(
                pk=process_id, active=True, workspace=workspace, owner=user,
        ).exists():
            return error('permission_denied', 403)
        created = _create_project(request, workspace, {
            'title': payload.get('title'), 'description': payload.get('description', ''),
            'owner_id': user.pk, 'process_id': process_id, 'start_date': payload.get('start_date'),
        })
        if created.status_code != 201:
            return created
        project = _projects_for_workspace(workspace).get(pk=json.loads(created.content)['id'])
    return _move_tasks(request, project, tasks, create=action == 'create_workflow')


@require_GET
@studio_access
def peer_board(request, workspace, member_id):
    if core_role(request.user, workspace) not in ('admin', 'owner'):
        return error('permission_denied', 403)
    member = workspace.memberships.filter(user_id=member_id, user__is_active=True).select_related('user').first()
    if not member:
        return error('member_not_found', 404)
    prefs = WorkspaceStudioPreferences.objects.filter(user=member.user).first()
    placements = {}
    if prefs and prefs.placements:
        tasks = studio_scope.tasks(workspace).filter(pk__in=prefs.placements).exclude(status='archived')
        for task in exclude_trashed(tasks, workspace, 'task'):
            if can_view(request.user, task) and can_view(member.user, task):
                placements[str(task.pk)] = prefs.placements[str(task.pk)]
    return JsonResponse({'ok': True, 'columns': prefs.my_work_columns if prefs else [], 'placements': placements})


def move_card(request, workspace, prefs, data):
    from .workspace_studio_api import studio_task, _predecessors
    target, pk = data.get('target'), data.get('id')
    allowed = {c['status'] for c in prefs.my_work_columns} or COLUMN_STATUSES
    if type(pk) is not int or not isinstance(target, str) or target not in allowed | {'blocked'}:
        return error('invalid_my_work_columns', 400)
    row = exclude_trashed(studio_scope.tasks(workspace).select_for_update().filter(
        workspace=workspace, pk=pk), workspace, 'task').exclude(status='archived').first()
    if (not row or not can_view(request.user, row) or not can_edit(request.user, row)
            or row.workflow_state == 'approved' or row.project_id and row.project.archived
            or row.owner_id != request.user.pk and not row.studio_contributors.filter(pk=request.user.pk).exists()):
        return error('permission_denied', 403)
    if row.updated_at.isoformat() != data.get('expected_updated_at'):
        return error('task_changed_elsewhere', 409)
    if target != 'blocked' and any(v not in ('done', 'archived') for v in _predecessors(workspace, [row])[pk].values()):
        return error('task_prerequisites_incomplete', 409)
    if target.startswith('custom-'):
        if row.status == 'blocked':
            return error('task_prerequisites_incomplete', 409)
        prefs.placements[str(pk)] = target
    else:
        from copy import copy
        patch = copy(request)
        patch.method = 'PATCH'
        patch._body = json.dumps({'status': target, 'expected_updated_at': row.updated_at.isoformat(),
                                  'blocked_reason': (row.blocked_reason or 'Blocked on My Work board')
                                  if target == 'blocked' else ''}).encode()
        response = studio_task(patch, pk)
        if response.status_code >= 400:
            return response
        prefs.placements.pop(str(pk), None)
    prefs.save(update_fields=['placements'])
    return JsonResponse({'ok': True})
