"""Transactional actions on a selection of authorized Studio tasks."""
import json
from copy import copy
from uuid import UUID, uuid5

from django.db import transaction
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from . import operating_api
from .models import Workspace, WorkspaceStudioCanvas
from .operating_models import OperatingTask, OperatingTaskPredecessor, WorkStatus
from .platform_access import INHERIT_VISIBILITY, can_edit, can_manage, can_view, policy_for
from .studio_canvas import valid_position
from .studio_scheduling import task_schedule
from .task_board_api import _log
from .task_consolidation import canonical_id
from .workspace_studio_api import (
    _body, _change_dependency, _predecessors, _projects_for_workspace, _task_for,
    error, studio_access, studio_task, studio_task_content,
)
from .workspace_studio_trash_models import exclude_trashed


def _operation(request, method, fields):
    child = copy(request)
    child.method = method
    child._body = json.dumps(fields).encode()
    return child


def _finish(request, workspace, tasks):
    # Apply the same checklist, prerequisite, QA and transition policies as
    # individual edits. Any rejected transition rolls back the entire set.
    for task in tasks:
        if task.status not in (WorkStatus.READY, WorkStatus.ACTIVE):
            return error('transfer_conflict', 409)
        checks = exclude_trashed(task.checklist_items.filter(is_completed=False), workspace, 'checklist')
        for check in checks:
            child = _operation(request, 'PATCH', {'is_completed': True, 'expected_updated_at': check.updated_at.isoformat()})
            response = studio_task_content(child, task.pk, 'checklist', check.pk)
            if response.status_code >= 400:
                return response
        steps = [WorkStatus.DONE] if task.status == WorkStatus.ACTIVE else [WorkStatus.ACTIVE, WorkStatus.DONE]
        for status in steps:
            task.refresh_from_db(fields=['updated_at'])
            child = _operation(request, 'PATCH', {'status': status, 'expected_updated_at': task.updated_at.isoformat()})
            response = studio_task(child, task.pk)
            if response.status_code >= 400:
                return response
    return JsonResponse({'ok': True, 'ids': [t.pk for t in tasks]})


def _copy_tasks(request, workspace, tasks, destination, positions, nonce):
    mapped = {}
    for task in tasks:
        checklist = exclude_trashed(task.checklist_items.all(), workspace, 'checklist')
        fields = {
            'project_id': destination.pk, 'title': task.title, 'description': task.description,
            'owner_id': task.owner_id, 'priority': task.priority, 'status': WorkStatus.READY,
            'contributor_ids': list(task.studio_contributors.values_list('pk', flat=True)),
            'definition_of_done': task.definition_of_done, 'labels': task.studio_labels,
            'checklist': list(checklist.values_list('title', flat=True)),
            'duration_days': task.studio_duration_days, 'canvas_position': positions[str(task.pk)],
            'client_create_id': str(uuid5(nonce, str(task.pk))),
        }
        if task.due_date:
            fields['due_date'] = task.due_date.isoformat()
        start = task_schedule(task).get('start_date')
        if start:
            fields['start_date'] = str(start)
        response = studio_task(_operation(request, 'POST', fields))
        if response.status_code >= 400:
            return response
        mapped[task.pk] = json.loads(response.content)['id']
    for target, sources in _predecessors(workspace, tasks).items():
        for source in sources:
            if source in mapped:
                failure = _change_dependency(request, workspace, {
                    'action': 'add', 'predecessor_id': mapped[source], 'task_id': mapped[target],
                })
                if failure:
                    return failure
    return JsonResponse({'ok': True, 'ids': list(mapped.values())})


def _move_tasks(request, workspace, tasks, destination, positions):
    ids = {t.pk for t in tasks}
    source = tasks[0].project
    if not can_manage(request.user, source) or not can_manage(request.user, destination):
        return error('permission_denied', 403)
    layout, _ = WorkspaceStudioCanvas.objects.select_for_update().get_or_create(project=source)
    if source.pk != destination.pk:
        from .canonical_models import CanonicalProject
        from .studio_storage import team_folder_pending

        # Do not silently leave a bound document in a previous team folder.
        if (CanonicalProject.objects.filter(project_id__in=[source.pk, destination.pk], enabled=True).exists()
                or team_folder_pending(source.pk) or team_folder_pending(destination.pk)):
            return error('transfer_conflict', 409)
        # Project-specific relationships and external bindings must not dangle.
        edges = OperatingTaskPredecessor.objects
        if (edges.filter(task_id__in=ids).exclude(predecessor_id__in=ids).exists()
                or edges.filter(predecessor_id__in=ids).exclude(task_id__in=ids).exists()
                or OperatingTask.objects.filter(dependency_id__in=ids).exclude(pk__in=ids).exists()):
            return error('transfer_conflict', 409)
        canvas = layout.canvas
        for t in tasks:
            if (t.dependency_id and t.dependency_id not in ids or t.meeting_id or t.milestone_id
                    or t.work_package_id or t.initiative_id or t.cycle_id or t.source_key
                    or t.source_metadata.get('bank_source') or t.subtasks.exists()
                    or t.external_links.exists() or t.board_comments.exists() or t.board_attachments.exists()
                    or any(str(t.pk) in group['members'] for group in canvas.get('groups', []))
                    or any(str(t.pk) in (loop['from'], loop['to']) for loop in canvas.get('loops', []))
                    or any(str(t.pk) in pair for pair in canvas.get('handoffs', []))
                    or any(str(t.pk) in key.partition(':')[2].split('/') for key in canvas.get('arrow_labels', {}))):
                return error('transfer_conflict', 409)
            if not can_view(t.owner, destination) or any(not can_view(u, destination) for u in t.studio_contributors.all()):
                return error('transfer_restricted', 403)
        for t in tasks:
            canvas.get('positions', {}).pop(str(t.pk), None)
        layout.revision += 1
        layout.save(update_fields=['canvas', 'revision'])
        layout, _ = WorkspaceStudioCanvas.objects.select_for_update().get_or_create(project=destination)
        # Update internal edges together, then use normal saves for validation,
        # audit and synchronization in the destination.
        OperatingTask.objects.filter(workspace=workspace, pk__in=ids).update(project=destination)
        for t in tasks:
            t.refresh_from_db()
            t.save(update_fields=['project', 'updated_at'])
            _log(request, t, 'task.project_changed', {'from': source.pk, 'to': destination.pk})
    layout.canvas.setdefault('positions', {}).update(positions)
    layout.revision += 1
    layout.save(update_fields=['canvas', 'revision'])
    return JsonResponse({'ok': True, 'ids': [t.pk for t in tasks]})


@require_POST
@studio_access
@transaction.atomic
def studio_selection(request, workspace):
    body = _body(request) or {}
    action = body.get('action')
    rows = body.get('tasks')
    if (action not in ('copy', 'cut', 'finish') or not isinstance(rows, list) or not 1 <= len(rows) <= 100
            or any(not isinstance(row, dict) or type(row.get('id')) is not int or
                   not 0 < row['id'] < 2**63 for row in rows)
            or len({row['id'] for row in rows}) != len(rows)):
        return error('invalid_payload', 400)
    if not operating_api._editable(request, workspace):
        return error('permission_denied', 403)
    tasks = []
    for row in sorted(rows, key=lambda r: r['id']):
        _, t = _task_for(request, row['id'], counts=False, lock=True)
        if not t or not can_edit(request.user, t) or canonical_id(t.pk) != t.pk:
            return error('permission_denied', 403)
        if (t.updated_at.isoformat() != row.get('revision') or t.status == WorkStatus.ARCHIVED
                or not t.project_id or t.project.archived or not can_view(request.user, t.project)
                or tasks and t.project_id != tasks[0].project_id):
            return error('transfer_conflict', 409)
        tasks.append(t)
    Workspace.objects.select_for_update().get(pk=workspace.pk)
    if action == 'finish':
        return _finish(request, workspace, tasks)
    target = body.get('destination')
    if type(target) is not int or not 0 < target < 2**63:
        return error('invalid_project', 400)
    destination = _projects_for_workspace(workspace).select_for_update(of=('self',)).filter(pk=target, archived=False).first()
    if not destination or not can_edit(request.user, destination) or not can_edit(request.user, tasks[0].project):
        return error('project_edit_required', 403)
    for task in tasks:
        policy = policy_for(task)
        if (task.parent_id or hasattr(task, 'workflow') or task.workflow_state or task.workflow_position is not None
                or policy and policy.visibility != INHERIT_VISIBILITY):
            return error('transfer_restricted', 403)
    positions = {str(r['id']): r.get('position') for r in rows}
    if not all(valid_position(p) for p in positions.values()):
        return error('invalid_canvas_positions', 400)
    if action == 'cut':
        return _move_tasks(request, workspace, tasks, destination, positions)
    try:
        nonce = UUID(str(body.get('nonce')))
    except ValueError:
        return error('invalid_creation_request_id', 400)
    return _copy_tasks(request, workspace, tasks, destination, positions, nonce)
