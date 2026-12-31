"""Workspace Studio request handling, restricted to the V9 API prefix."""
from . import canonical_middleware as legacy
from .canonical_middleware import project_scope_for
import re
import json
from django.core.exceptions import ValidationError, ImproperlyConfigured
from django.db import transaction
from django.conf import settings
from django.http import JsonResponse
from . import cloud
from .canonical_projects import CanonicalConflict, _pending, refresh_workflow_scope
from .canonical_models import CanonicalProject
from .platform_access import can_view
from .canonical_journal import write_batch, commit_witness
from .studio_storage import StudioStoragePending, pending_task_write, team_folder_pending


@transaction.atomic
def deferred_task_patch(request, view_func, view_args, view_kwargs, *, studio=True):
    """Commit a task edit or first project attachment with a durable sync witness.

    Lock before choosing the boundary: concurrent project moves must not turn a
    first attachment into an unjournalled move. Existing native files in another
    project still require the strict move/archive boundary.
    """
    from .operating_models import OperatingTask
    from .canonical_models import CanonicalFile
    from .canonical_task_outbox import queue_task_sync
    import json
    import time

    task_id = view_kwargs.get('task_id')
    # Acquire the graph lock before any task row lock. Opposing concurrent
    # edges must not both validate against the old graph, or deadlock while
    # each editor holds its own task and waits for the other's FK lock.
    try:
        graph_payload = json.loads(request.body or b'{}')
    except (ValueError, UnicodeDecodeError):
        graph_payload = {}
    if isinstance(graph_payload, dict) and graph_payload.get('dependency_id'):
        from .models import Workspace
        workspace_id = OperatingTask.objects.filter(pk=task_id).values_list('workspace_id', flat=True).first()
        if workspace_id:
            Workspace.objects.select_for_update().get(pk=workspace_id)
    task = OperatingTask.objects.select_for_update().filter(pk=task_id).only('id', 'project_id', 'owner_id', 'workflow_position').first()
    if task is None:
        return None
    try:
        incoming = json.loads(request.body or b'{}')
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(incoming, dict):
        return None
    if studio:
        if 'visibility' in incoming or 'allowed_members' in incoming:
            return None
        if task.project_id and task.workflow_position is None and incoming.get('owner_id', task.owner_id) != task.owner_id:
            from .nextcloud_bridge import _visibility, native_acl_uses_object_owner

            # Inherited task folders do not derive native permissions from
            # the task owner. Restricted folders may revoke the old owner's
            # access, so they retain the verified synchronous ACL boundary.
            if native_acl_uses_object_owner(_visibility(task)):
                return None
    destination = incoming.get('project_id', task.project_id)
    if isinstance(destination, bool):
        return None
    try:
        destination = int(destination) if destination not in (None, '') else None
    except (ValueError, TypeError, OverflowError):
        return None
    scoped_project = view_kwargs.get('project_id')
    if scoped_project is not None and scoped_project != task.project_id:
        return None
    first_attachment = task.project_id is None and destination is not None
    if first_attachment and CanonicalFile.objects.filter(
            object_type='OperatingTask', object_id=task_id, deleted=False).exists():
        return None
    if not first_attachment and destination != task.project_id:
        return None
    sync_project_id = destination
    if not sync_project_id:
        return None
    # Read the queue first. Adoption enables canonical storage and clears the
    # queue in one transaction, so either observation covers that transition.
    provisioning = studio and not first_attachment and team_folder_pending(sync_project_id)
    if not provisioning and not CanonicalProject.objects.filter(project_id=sync_project_id, enabled=True).exists():
        return None
    started = time.monotonic()
    with transaction.atomic():
        pending = []
        token = _pending.set(pending)
        task_token = pending_task_write.set((sync_project_id, task_id) if provisioning else None)
        try:
            response = view_func(request, *view_args, **view_kwargs)
            if response.status_code >= 400:
                transaction.set_rollback(True)
            else:
                if OperatingTask.objects.filter(pk=task_id).values_list('project_id', flat=True).first() != sync_project_id:
                    transaction.set_rollback(True)
                    return JsonResponse({'ok': False, 'error': 'unsupported_canonical_task_edit'}, status=409)
                # Do not queue unknown canonical writes: only the
                # named task's own save is covered by this boundary.
                def covered_task_edit(item):
                    if item[0] != 'save':
                        return False
                    if item[1].__name__ == 'OperatingTask':
                        return item[2] == task_id
                    if item[1].__name__ == 'ProjectAuditEvent':
                        # The worker also mirrors this task's
                        # immutable audit rows before acknowledging sync.
                        from .platform_models import ProjectAuditEvent
                        return ProjectAuditEvent.objects.filter(
                            pk=item[2], project_id=sync_project_id,
                            object_type='OperatingTask', object_id=str(task_id),
                            action='task_updated',
                        ).exists()
                    return False
                unexpected = [item for item in pending if not covered_task_edit(item)]
                if unexpected:
                    transaction.set_rollback(True)
                    return JsonResponse({'ok': False, 'error': 'unsupported_canonical_task_edit'}, status=409)
                task.project_id = sync_project_id
                queue_task_sync(task)
                response['X-Canonical-Sync'] = 'pending'
                # Distinguish confirmed database persistence from
                # an asynchronously pending native file revision.
                if response.get('Content-Type', '').startswith('application/json'):
                    body = json.loads(response.content)
                    body['canonical_sync'] = 'pending'
                    response.content = json.dumps(body)
                response['Server-Timing'] = (
                    'task_write;dur=%.1f' % ((time.monotonic() - started) * 1000)
                )
            return response
        finally:
            pending_task_write.reset(task_token)
            _pending.reset(token)




class StudioProjectMiddleware(legacy.CanonicalProjectMiddleware):
    def process_exception(self, request, exception):
        if request.path.startswith('/api/workspace-v2/') and isinstance(exception, StudioStoragePending):
            return JsonResponse({'ok': False, 'error': exception.code}, status=409)
        return None

    def process_view(self, request, view_func, view_args, view_kwargs):
        if not request.path.startswith('/api/workspace-v2/'):
            return super().process_view(request, view_func, view_args, view_kwargs)
        if not settings.WORKSPACE_STUDIO_ENABLED or not request.user.is_authenticated:
            return None
        relevant = any(token in request.path for token in ('projects/', 'notes/', 'tasks/'))
        if request.path.startswith('/api/workspace-v2/ideas/') and request.method == 'PATCH':
            from .models import WorkspaceStudioIdea
            try:
                payload = json.loads(request.body or '{}')
            except (ValueError, UnicodeDecodeError):
                payload = None
            if isinstance(payload, dict) and payload.get('action') == 'note':
                return None
            idea_id = view_kwargs.get('idea_id')
            project_id = WorkspaceStudioIdea.objects.filter(pk=idea_id).values_list('project_id', flat=True).first()
            # Scope native journaling without passing an extra argument to the view.
            project_scope = {project_id} if project_id else set()
            relevant = True
        else:
            project_scope = set()
        # The portable workflow replaces project/task projections, not just
        # its canvas. Preview and commit must enter the same canonical journal
        # boundary as other native project writes, even for large documents.
        workflow_replace = False
        if request.method == 'POST' and request.path == '/api/workspace-v2/templates/':
            from .workspace_studio_api import _body
            payload = _body(request)
            if isinstance(payload, dict) and payload.get('action') in (
                'preview_workflow_replacement', 'replace_workflow',
            ):
                workflow_replace = True
                relevant = True
                project_id = payload.get('project_id')
                if type(project_id) is int and project_id > 0:
                    project_scope = {project_id}
        if not relevant:
            return None
        # Studio details, task notes and checklists use Django records. The
        # Studio view still enforces the project and task permissions.
        if re.fullmatch(r'/api/workspace-v2/tasks/\d+/(?:details|comments|checklist(?:/\d+)?)/', request.path):
            return None
        # A new Studio task has no existing native revision to refresh. Its
        # view commits the complete task and a durable export job together,
        # including its initial ACL. Never crawl the whole project or flush
        # every existing file's ACL before acknowledging a create.
        if request.method == 'POST' and request.path == '/api/workspace-v2/tasks/':
            return None
        # Studio canvas is a DB-only projection. Review passes queue changes
        # to task projections and never write native files in the request.
        if re.fullmatch(r'/api/workspace-v2/projects/\d+/(?:canvas|review)/', request.path):
            return None
        # New notes and their audit records are committed with durable
        # export jobs. Milestones themselves have no canonical file.
        if re.fullmatch(r'/api/workspace-v2/projects/\d+/(?:notes|milestones(?:/\d+)?)/', request.path):
            return None
        # Workflow history lives in Django. The workflow transactions queue
        # canonical task snapshots for each created or completed subtask.

        if re.fullmatch(r'/api/workspace-v2/tasks/\d+/workflow/', request.path):
            return None
        if request.method in ('GET', 'HEAD') and re.fullmatch(r'/api/workspace-v2/projects/\d+/', request.path):
            return None
        studio_patch = bool(re.fullmatch(r'/api/workspace-v2/tasks/\d+/', request.path))
        if request.method == 'PATCH' and studio_patch:
            try:
                response = deferred_task_patch(request, view_func, view_args, view_kwargs, studio=studio_patch)
            except StudioStoragePending as exc:
                return self.process_exception(request, exc)
            if response is not None:
                return response
        # Report totals use the same committed task projection as the Board.
        # Recover the journal and refresh the root, without a DAV crawl per preview.
        report_read = request.method == 'GET' and re.fullmatch(
            r'/api/workspace-v2/projects/\d+/report-data/', request.path,
        )
        studio_root_write = False
        if request.method == 'PATCH' and re.fullmatch(r'/api/workspace-v2/projects/\d+/', request.path):
            try:
                payload = json.loads(request.body or '{}')
            except (ValueError, UnicodeDecodeError):
                payload = None
            action = payload.get('action') if isinstance(payload, dict) else None
            if action in ('kpis', 'report', 'post_update', 'resolve_decision', 'move_area'):
                return None
            studio_root_write = action in (
                'access', 'access_bulk', 'access_policy', 'edit', 'done', 'failed', 'reopen',
            )
        project_ids = project_scope if workflow_replace else project_scope | project_scope_for(request, view_kwargs)
        if project_ids:
            from .workspace_studio_trash_models import WorkspaceStudioTrash
            if WorkspaceStudioTrash.objects.filter(kind='project', object_id__in=map(str, project_ids)).exists():
                return JsonResponse({'ok': False, 'error': 'project_not_found'}, status=404)
        if not project_ids and request.method in ('GET', 'HEAD', 'OPTIONS'):
            # A global list is a database snapshot, not an implicit full
            # Nextcloud crawl.
            return None
        # Unscoped writes still get a journal/write_batch transaction: signals
        # can guard a canonical object even when its project was not in the
        # route. We simply skip the remote refresh of unrelated projects.
        try:
            with write_batch() as batch, transaction.atomic():
                states = (
                    CanonicalProject.objects.select_for_update()
                    .filter(enabled=True, project_id__in=project_ids)
                    .select_related('project')
                )
                for state in states:
                    if can_view(request.user, state.project):
                        if workflow_replace:
                            refresh_workflow_scope(state.project, request.user)
                        elif studio_root_write or report_read:
                            # Recover any unfinished journal and refresh the root;
                            # do not crawl unrelated files for root metadata changes.
                            # Native writes and ACL reconciliation still precede confirmation.
                            legacy.refresh_task_scope(state.project, request.user)
                        elif studio_patch:
                            # A restricted task update still verifies native ACLs
                            # synchronously, but reads only its own projection.
                            legacy.refresh_task_scope(state.project, request.user, view_kwargs['task_id'],
                                               require_task_file=False)
                        else:
                            legacy.refresh_project(state.project, request.user)
                pending = []
                token = _pending.set(pending)
                try:
                    response = view_func(request, *view_args, **view_kwargs)
                    if response.status_code >= 400:
                        transaction.set_rollback(True)
                    else:
                        from .canonical_signals import flush_pending
                        flush_pending(pending, request.user)
                        commit_witness(batch)
                    return response
                finally:
                    _pending.reset(token)
        except StudioStoragePending as exc:
            return self.process_exception(request, exc)
        except CanonicalConflict as exc:
            return JsonResponse({'ok': False, 'error': 'canonical_file_conflict', 'conflict': exc.detail}, status=409)
        except (cloud.CloudError, ImproperlyConfigured) as exc:
            return JsonResponse({'ok': False, 'error': 'canonical_storage_unavailable', 'detail': str(exc)}, status=503)
        except (ValueError, ValidationError) as exc:
            from .operating_models import WorkflowTaskError
            if isinstance(exc, WorkflowTaskError):
                from .task_workflow_api import workflow_error
                return workflow_error(exc)
            return JsonResponse({'ok': False, 'error': 'canonical_file_invalid', 'detail': str(exc)}, status=409)
