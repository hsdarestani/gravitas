import json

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


COLUMN_STATUSES = {WorkStatus.DRAFT, WorkStatus.READY, WorkStatus.ACTIVE, WorkStatus.WAITING, WorkStatus.DONE}


def _update_columns(user, payload):
    proposed = payload.get('columns')
    if not isinstance(proposed, list) or len(proposed) not in (0, len(COLUMN_STATUSES)):
        return error('invalid_my_work_columns', 400)
    columns = []
    for column in proposed:
        if not isinstance(column, dict) or set(column) != {'status', 'label'}:
            return error('invalid_my_work_columns', 400)
        status, label = column['status'], column['label']
        if (not isinstance(status, str) or status not in COLUMN_STATUSES
                or not isinstance(label, str) or not 1 <= len(label.strip()) <= 30):
            return error('invalid_my_work_columns', 400)
        columns.append({'status': status, 'label': label.strip()})
    if columns and (len({item['status'] for item in columns}) != len(COLUMN_STATUSES)
                    or len({item['label'].casefold() for item in columns}) != len(COLUMN_STATUSES)):
        return error('invalid_my_work_columns', 400)
    preferences, _ = WorkspaceStudioPreferences.objects.select_for_update().get_or_create(user=user)
    if preferences.my_work_columns != payload.get('expected'):
        return error('my_work_columns_changed', 409)
    preferences.my_work_columns = columns
    preferences.save(update_fields=['my_work_columns'])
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
