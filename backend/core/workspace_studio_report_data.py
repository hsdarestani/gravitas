"""Current collaboration and review details for authorized Workspace reports."""

from django.http import JsonResponse
from django.views.decorators.http import require_GET

from .layer_models import ActivityEvent
from .operating_models import OperatingTask, OperatingTaskChecklistItem, OperatingTaskComment, OperatingTaskConsolidation
from .platform_access import access_batch, can_view
from .studio_checklists import RELATIONS
from .task_board_api import _checklist_item_json, _comment_json
from .workspace_studio_api import _projects_for_workspace, error, studio_access
from .workspace_studio_trash_models import exclude_trashed
from .workspace_studio_workflow_review import workflow_review_report




@require_GET
@studio_access
def studio_project_report_data(request, workspace, project_id):
    from .platform_runtime_v3 import core_role
    from .workspace_studio_api import _predecessors
    from .workspace_studio_context_notes import _rows, _projection, _context_for, _can_read
    from .workspace_studio_projects import meeting_records
    from .operating_models import OperatingMilestone

    user = request.user
    if core_role(user, workspace) not in ('owner', 'admin'):
        return error('permission_denied', 403)
    project = _projects_for_workspace(workspace).filter(pk=project_id).first()
    if not project or not can_view(user, project):
        return error('project_not_found', 404)
    from . import studio_scope
    tasks = list(exclude_trashed(studio_scope.tasks(workspace).filter(project=project)
                                .exclude(status__in=['archived', 'draft']).exclude(pk__in=OperatingTaskConsolidation.objects.values('source_id')),
                                workspace, 'task').select_related('workspace', 'project__workspace'))
    with access_batch(user, tasks):
        readable = [task.pk for task in tasks if can_view(user, task)]
    steps = [task for task in tasks if task.pk in readable]
    predecessors = _predecessors(workspace, steps)
    evidence = [{'id': task.pk, 'title': task.title, 'status': task.status, 'owner_id': task.owner_id,
                 'started_at': task.started_at, 'completed_at': task.completed_at, 'due_date': task.due_date,
                 'definition_of_done': task.definition_of_done,
                 'predecessor_ids': [pk for pk in predecessors[task.pk] if pk in readable]} for task in steps]
    milestones = []
    for item in exclude_trashed(OperatingMilestone.objects.filter(workspace=workspace, project=project)
                                .exclude(status='archived').prefetch_related('studio_linked_tasks'), workspace, 'milestone'):
        if can_view(user, item):
            linked = {task.pk for task in item.studio_linked_tasks.all() if task.pk in readable}
            linked.update(task.pk for task in steps if task.milestone_id == item.pk)
            milestones.append({'title': item.title, 'status': item.status, 'task_ids': sorted(linked),
                               'updated_at': item.updated_at})
    feedback = []
    for note in _rows(workspace).filter(source_project_id=project.pk, resolved_at__isnull=False,
                                         deleted_at=None, parent=None).exclude(context_type='personal'):
        context = _context_for(workspace, note)
        if context and _can_read(workspace, user, note, context) and (not context.task or context.task.pk in readable):
            feedback.append(_projection(note, context, user, admin=True))
    sessions, _ = meeting_records(workspace, {project.pk}, set(), set())
    meetings = [{k: row[k] for k in ('title','status','notes','decisions','scheduled_for')} for row in sessions
                if row['status'] == 'done' and (row['refs'] or row['followups'])]
    comments = exclude_trashed(OperatingTaskComment.objects.filter(task_id__in=readable), workspace, 'comment')
    comments = list(comments.select_related('author').prefetch_related('mentions').order_by('-pk'))
    checklists = exclude_trashed(OperatingTaskChecklistItem.objects.filter(task_id__in=readable), workspace, 'checklist')
    checklists = list(checklists.select_related(*RELATIONS).order_by('-updated_at', '-pk'))
    events = ActivityEvent.objects.filter(layer='core', object_type='operating_task', object_id__in=map(str, readable),
                                          action__in=('task.schedule_changed', 'task.checklist_item_completed',
                                                      'task.checklist_item_reopened', 'task.dependencies_changed'))
    recent = [{'task_id': row.object_id, 'action': row.action, 'actor_id': row.actor_id, 'at': row.created_at}
              for row in events.order_by('-created_at', '-pk')[:50]]
    return JsonResponse({'ok': True, 'tasks': evidence, 'meetings': meetings, 'milestones': milestones,
                         'feedback': feedback, 'notes': [_comment_json(row) for row in comments],
                         'checklist': [_checklist_item_json(row) for row in checklists],
                         'activity': recent, 'review': workflow_review_report(project.pk),
                         'limited': False})
