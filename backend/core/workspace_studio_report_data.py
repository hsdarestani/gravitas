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


REPORT_LIMIT = 200


@require_GET
@studio_access
def studio_project_report_data(request, workspace, project_id):
    user = request.user
    project = _projects_for_workspace(workspace).filter(pk=project_id).first()
    if not project or not can_view(user, project):
        return error('project_not_found', 404)
    tasks = list(exclude_trashed(OperatingTask.objects.filter(workspace=workspace, project=project)
                                .exclude(pk__in=OperatingTaskConsolidation.objects.values('source_id')),
                                workspace, 'task').select_related('workspace', 'project__workspace'))
    with access_batch(user, tasks):
        readable = [task.pk for task in tasks if can_view(user, task)]
    comments = exclude_trashed(OperatingTaskComment.objects.filter(task_id__in=readable), workspace, 'comment')
    comments = list(comments.select_related('author').prefetch_related('mentions').order_by('-pk')[:REPORT_LIMIT+1])
    checklists = exclude_trashed(OperatingTaskChecklistItem.objects.filter(task_id__in=readable), workspace, 'checklist')
    checklists = list(checklists.select_related(*RELATIONS).order_by('-updated_at', '-pk')[:REPORT_LIMIT+1])
    events = ActivityEvent.objects.filter(layer='core', object_type='operating_task', object_id__in=map(str, readable),
                                          action__in=('task.schedule_changed', 'task.checklist_item_completed',
                                                      'task.checklist_item_reopened', 'task.dependencies_changed'))
    recent = [{'task_id': row.object_id, 'action': row.action, 'actor_id': row.actor_id, 'at': row.created_at}
              for row in events.order_by('-created_at', '-pk')[:50]]
    return JsonResponse({'ok': True, 'notes': [_comment_json(row) for row in comments[:REPORT_LIMIT]],
                         'checklist': [_checklist_item_json(row) for row in checklists[:REPORT_LIMIT]],
                         'activity': recent, 'review': workflow_review_report(project.pk),
                         'limited': len(comments) > REPORT_LIMIT or len(checklists) > REPORT_LIMIT})
