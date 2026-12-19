"""Guard adopted project projections at the API boundary, including legacy APIs.

DB writes roll back if a canonical file save conflicts. Requests refresh the
permitted file projections first. Cloud failure is visible; an adopted project
never silently falls back to independent database content. Service writes from
jobs use the same signals; callers must use transaction.atomic for operations
spanning multiple projections.
"""
import re
import json
from django.core.exceptions import ValidationError, ImproperlyConfigured
from django.db import transaction
from django.http import JsonResponse
from . import cloud
from .canonical_projects import CanonicalConflict, refresh_project, refresh_task_scope, _pending
from .canonical_models import CanonicalProject
from .platform_access import can_view
from .canonical_journal import write_batch, commit_witness
from .studio_storage import StudioStoragePending, pending_task_write, team_folder_pending



def project_scope_for(request, kwargs):
    """Only refresh projects this request actually addresses.

    Previously any GET of /notes, /tasks or the command palette refreshed
    *every* canonical project and its *every* file over Nextcloud DAV while
    holding the database transaction open. This can exceed the Gunicorn worker
    timeout, and a single slow Nextcloud request blocks unrelated screens.
    """
    from .models import KnowledgeResource
    from .operating_models import OperatingTask

    values = set()

    def add(value):
        try:
            if value not in (None, '') and int(value) > 0:
                values.add(int(value))
        except (ValueError, TypeError, OverflowError):
            pass

    for key in ('project_id', 'research_project_id'):
        add(kwargs.get(key))
    for key in ('project', 'project_id'):
        add(request.GET.get(key))
    if kwargs.get('resource_id'):
        add(KnowledgeResource.objects.filter(pk=kwargs['resource_id'])
            .values_list('project_id', flat=True).first())
    if kwargs.get('task_id'):
        add(OperatingTask.objects.filter(pk=kwargs['task_id'])
            .values_list('project_id', flat=True).first())

    # A create/move may name its project only in JSON. Read at most 256 KiB,
    # and do not parse multipart uploads or unrelated large requests.
    if request.method not in ('GET', 'HEAD') and (request.content_type or '').startswith('application/json'):
        try:
            declared_size = int(request.META.get('CONTENT_LENGTH') or '0')
        except (ValueError, TypeError):
            declared_size = 262145
        if 0 <= declared_size <= 262144:
            try:
                import json
                payload = json.loads(request.body or b'{}')
            except (ValueError, UnicodeDecodeError):
                payload = {}
            if isinstance(payload, dict):
                add(payload.get('project_id'))
                add(payload.get('research_project_id'))
    return values


def _committed_task_snapshot_read(request):
    """Read confirmed Core task state without a synchronous Nextcloud refresh.

    GET task cards, side panels and Google Calendar status are read-only
    summaries of the already-committed Django projection. Previously each
    endpoint refreshed a canonical Research project over DAV *inside* a DB
    transaction, including unrelated project files for Calendar status.
    This routinely blocked many independent calls for 30-60 seconds.
    Every mutation (PATCH/POST/DELETE) still goes through the canonical
    revision/journal boundary in process_view below. Native document editors
    and explicit project live reads retain their existing sync behavior.
    """
    if request.method not in ('GET', 'HEAD'):
        return False
    path = request.path
    return bool(
        re.fullmatch(r'/api/operating/task-board/\d+/', path)
        or re.fullmatch(r'/api/operating/execution/(?:settings/)?', path)
        or re.fullmatch(r'/api/platform/projects/\d+/execution/', path)
        or re.fullmatch(
            r'/api/operating/tasks/\d+/(?:history|comments|attachments|checklist|external-links)/'
            r'(?:\d+/(?:download/)?)?', path,
        )
        or re.fullmatch(r'/api/calendar/google/tasks/\d+/status/', path)
        or re.fullmatch(r'/api/platform/tasks/\d+/', path)
    )


def _research_project_panel_snapshot_read(request):
    """Read committed, ACL-scoped Research panel projections without DAV I/O.

    The canonical Research project snapshot already supports an explicit
    read_mode=snapshot. Structured discussions, milestones, tasks, folders,
    research experiments, journals, and managed/allowlisted database panels
    read committed DB state with their own ACL checks. Synchronous full-project
    Nextcloud DAV crawling before these GETs blocks Gunicorn workers and yields
    502/504 for unrelated workspaces. Write and native-document routes retain
    their canonical revision checks; missing data is never fabricated.
    """
    if request.method not in ('GET', 'HEAD'):
        return False
    path = request.path
    # A centralized inventory for DB-backed Research read panels. New
    # projection-only screens belong here rather than inheriting a full DAV
    # project refresh and a 60-second Gunicorn worker timeout.
    return bool(
        re.fullmatch(
            r'/api/platform/projects/\d+/'
            r'(?:discussions|milestones|deliverables|folders|access-candidates|tasks)/',
            path,
        )
        or re.fullmatch(
            r'/api/platform/projects/\d+/tools/'
            r'(?:git(?:/commits)?|private-git/commits|builtin|providers|plugins|status)/',
            path,
        )
        or re.fullmatch(r'/api/platform/projects/\d+/experiments/', path)
        or re.fullmatch(r'/api/platform/projects/\d+/experiments/\d+/journal/', path)
        or re.fullmatch(r'/api/platform/projects/\d+/tools/data/tables/', path)
        or re.fullmatch(r'/api/platform/projects/\d+/tools/data/tables/\d+/rows/', path)
        or re.fullmatch(r'/api/platform/projects/\d+/tools/external/datasets/', path)
        or re.fullmatch(
            r'/api/platform/projects/\d+/tools/external/datasets/[A-Za-z_][A-Za-z0-9_]{0,62}/rows/',
            path,
        )
    )



@transaction.atomic
def deferred_task_patch(request, view_func, view_args, view_kwargs, *, studio=False):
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



class CanonicalProjectMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        if isinstance(exception, StudioStoragePending):
            return JsonResponse({'ok': False, 'error': exception.code}, status=409)
        return None

    def process_view(self, request, view_func, view_args, view_kwargs):
        if not request.path.startswith('/api/') or not request.user.is_authenticated:
            return None
        # Do not query every project for unrelated auth/LMS/notification reads.
        relevant = any(token in request.path for token in ('projects/', 'resources/', 'mindmaps/', 'work-reports', 'notes/', 'pages/', 'tasks/', 'task-board/', 'assistant/', 'pulsar/', 'platform/share/', 'platform/folders/'))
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
        if re.fullmatch(r'/api/(?:workspace-v2/tasks|operating/tasks|platform/projects/\d+/tasks)/\d+/workflow/', request.path):
            return None
        if request.method == 'POST' and re.fullmatch(
            r'/api/(?:operating/(?:tasks|task-board)|platform/projects/\d+/tasks)/', request.path,
        ):
            try:
                payload = json.loads(request.body or '{}')
            except (ValueError, UnicodeDecodeError):
                payload = None
            if isinstance(payload, dict) and payload.get('workflow') is not None:
                return None
        # Project tool picks are standalone ResearchProjectProfile metadata.
        # Their dedicated PATCH does not write canonical project or permission
        # objects, so a project-wide DAV refresh would only block the request.
        # All other project edits continue through the canonical journal.
        if (request.method == 'PATCH'
                and re.fullmatch(
                    r'/api/platform/projects/\d+/tools/selection/', request.path,
                )):
            return None
        # Essay publication and restore only write Django snapshots. The
        # publisher reads its selected file over DAV with the editor's own
        # credentials and If-Match. History and restore need no DAV at all.
        if re.fullmatch(r'/api/platform/projects/\d+/topic-essays/(?:[A-Za-z0-9_-]+/versions/)?', request.path):
            return None
        # Studio project access inventory is an ACL-checked committed DB
        # projection, not a native document read or permission mutation.
        if request.method in ('GET', 'HEAD') and re.fullmatch(r'/api/workspace-v2/projects/\d+/', request.path):
            return None
        # Core task reads use persisted confirmed state. Never hold a SQL
        # lock while a read-only task popup waits for remote Nextcloud I/O.
        if _committed_task_snapshot_read(request):
            return None
        # Experiment lists and managed dataset reads share the same committed
        # snapshot contract; the caller's object ACL is checked by each view.
        # Keep POST/PATCH/DELETE behind the native canonical write boundary.
        if _research_project_panel_snapshot_read(request):
            return None
        # The project overview immediately reads independent tool status and
        # approved provider catalogs after a selection save. These endpoints
        # already enforce project ACL and read their own database/config state;
        # syncing full Nextcloud project files here would reintroduce stalls.
        if (request.method in ('GET', 'HEAD')
                and re.fullmatch(
                    r'/api/platform/projects/\d+/tools/(?:status|plugins|providers)/',
                    request.path,
                )):
            return None
        if request.method in ('GET', 'HEAD'):
            # Portfolio/cockpit navigation reads the committed projection,
            # just like the global task board. This is an explicit read mode,
            # never a fallback after a failed native refresh. Item reads and
            # every mutation retain their revision checks and journal boundary.
            cockpit_snapshot = (
                request.GET.get('read_mode') == 'snapshot'
                and re.fullmatch(r'/api/platform/projects/\d+/(?:cockpit|schedules|work-time)/', request.path)
            )
            # The folder endpoint already performs a live, caller-scoped DAV
            # listing. Reading every file first adds no listing correctness.
            native_listing = re.fullmatch(r'/api/platform/projects/\d+/structure/', request.path)
            if cockpit_snapshot or native_listing:
                return None
        # Task form PATCHes must acknowledge a *durably committed database write*
        # without holding the HTTP request open for Nextcloud/WebDAV.
        # Both Core and project-scoped editors use the same isolated task
        # field-edit operation and retain their own view-level ACL checks; changing a task's
        # between existing projects still uses the strict canonical boundary.
        studio_patch = bool(re.fullmatch(r'/api/workspace-v2/tasks/\d+/', request.path))
        if request.method == 'PATCH' and (studio_patch or re.fullmatch(
                r'/api/(?:operating/task-board/\d+|platform/projects/\d+/tasks/\d+)/', request.path)):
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
        project_ids = project_scope | project_scope_for(request, view_kwargs)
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
                        if studio_root_write or report_read:
                            # Recover any unfinished journal and refresh the root;
                            # do not crawl unrelated files for root metadata changes.
                            # Native writes and ACL reconciliation still precede confirmation.
                            refresh_task_scope(state.project, request.user)
                        elif studio_patch:
                            # A restricted task update still verifies native ACLs
                            # synchronously, but reads only its own projection.
                            refresh_task_scope(state.project, request.user, view_kwargs['task_id'],
                                               require_task_file=False)
                        elif ('/operating/task-board/' in request.path or
                                re.fullmatch(r'/api/platform/projects/\d+/tasks/\d+/', request.path) or
                                re.fullmatch(
                                    r'/api/operating/tasks/\d+/(?:comments|checklist|attachments|history)/'
                                    r'(?:\d+/(?:download/)?)?',
                                    request.path,
                                )):
                            # Updating one Research task must not refresh every
                            # note, attachment and task in the project over DAV.
                            refresh_task_scope(state.project, request.user, view_kwargs.get('task_id'))
                        else:
                            refresh_project(state.project, request.user)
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
