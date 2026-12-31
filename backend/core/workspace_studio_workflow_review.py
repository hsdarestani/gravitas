"""Approval of immutable Studio workflow revisions without changing task QA."""
import hashlib
import json

from django.conf import settings
from django.db.models import OuterRef, Q, Subquery
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods

from .canonical_projects import suppress
from .canonical_studio_exports import queue_studio_export
from .models import (
    Workspace, WorkspaceMembership, WorkspaceStudioCanvas, WorkspaceStudioIdea,
    WorkspaceStudioWorkflowReview,
)
from .operating_models import OperatingMilestone, OperatingTask, OperatingTaskConsolidation, WorkStatus
from .platform_access import access_batch, can_edit, can_manage, can_view
from .platform_api import _audit
from .platform_runtime_v3 import core_access, core_role
from .workspace_studio_api import _body, _predecessors, _projects_for_workspace, error, studio_access

Review = WorkspaceStudioWorkflowReview
Status = Review.Status
ADMIN_ROLES = ('owner', 'admin')
REVIEW_ACTIONS = {
    'approve': (Status.APPROVED, 'approved'),
    'request_changes': (Status.CHANGES, 'changes_requested'),
    'reject': (Status.CHANGES, 'rejected'),
}


def create_workflow_draft(project):
    Review.objects.create(project=project, revision=0, status=Status.DRAFT)


def _latest(project_id):
    return Review.objects.filter(project_id=project_id).order_by('-revision').first()


def workflow_is_operational(project_id):
    if not project_id:
        return True
    latest = _latest(project_id)
    return not latest or latest.keeps_active or latest.status == Status.ACTIVE


def _summary(review, *, archived=False):
    return {
        'state': Status.ARCHIVED if archived else review.status if review else Status.ACTIVE,
        'revision': review.revision if review else 0,
        'active': not archived and (not review or review.keeps_active or review.status == Status.ACTIVE),
    }


def workflow_review_summaries(project_ids):
    """Callers pass already-authorized project IDs. Summary contains no content."""
    latest_ids = Review.objects.filter(project_id=OuterRef('project_id')).order_by('-revision').values('pk')[:1]
    return {
        row.project_id: _summary(row)
        for row in Review.objects.filter(project_id__in=project_ids, pk=Subquery(latest_ids))
        .only('project_id', 'status', 'revision', 'keeps_active')
    }


def workflow_review_report(project_id):
    """Provide report metadata after the caller has authorized the project."""
    rows = Review.objects.filter(project_id=project_id, revision__gt=0).defer(
        'snapshot', 'fingerprint', 'comment',
    ).order_by('-revision')[:80]
    return [_revision_json(row) for row in rows]


def _can_review(user, workspace, project, role=None):
    if not core_access(user, workspace) or not can_view(user, project):
        return False
    return (role or core_role(user, workspace)) in ADMIN_ROLES or (
        user.pk != project.owner_id and can_manage(user, project)
    )


def _can_submit(user, project):
    return can_edit(user, project)


def _review_projects(workspace):
    ideas = WorkspaceStudioIdea.objects.filter(workspace=workspace, promoted_at__isnull=True).values('project_id')
    return _projects_for_workspace(workspace).exclude(pk__in=ideas.exclude(project_id=None))


def _project_link(project_id):
    return f'/workspace/core/studio#page=area&project={project_id}&view=workflow-review'


def _workflow_tasks(workspace, project):
    return list(
        OperatingTask.objects.filter(workspace=workspace, project=project)
        .exclude(status=WorkStatus.ARCHIVED)
        .exclude(pk__in=OperatingTaskConsolidation.objects.values('source_id'))
        .select_related('workspace', 'project__workspace', 'parent', 'owner')
        .order_by('pk')
    )


def _snapshot(workspace, project, tasks):
    parents = _predecessors(workspace, tasks)
    canvas = WorkspaceStudioCanvas.objects.filter(project=project).values_list('canvas', flat=True).first() or {}
    return {
        'title': project.title,
        'description': project.description,
        'owner_id': project.owner_id,
        'schedule': {key: canvas.get(key) for key in ('start_date', 'end_time', 'deadline', 'duration_days')},
        'tasks': [
            {
                'id': task.pk, 'title': task.title, 'description': task.description,
                'definition_of_done': task.definition_of_done, 'owner_id': task.owner_id,
                'parent_id': task.parent_id, 'duration_days': task.studio_duration_days,
                'start_date': task.source_metadata.get('studio_schedule', {}).get('start_date'),
                'due_date': task.due_date.isoformat() if task.due_date else None,
                'predecessor_ids': sorted(parents[task.pk]),
            }
            for task in tasks
        ],
        'groups': sorted(canvas.get('groups', []), key=lambda group: group['id']),
        'handoffs': sorted(canvas.get('handoffs', [])),
        'loops': sorted(({key: value for key, value in loop.items() if key != 'count'}
                         for loop in canvas.get('loops', [])), key=lambda loop: loop['id']),
        'linked_projects': sorted(
            ({key: link[key] for key in ('id', 'targetProjectId', 'milestoneId')} for link in canvas.get('nodes', [])),
            key=lambda link: link['id'],
        ),
    }


def _fingerprint(snapshot):
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _snapshot_access(user, workspace, snapshot, current_tasks=()):
    if not snapshot:
        return False
    task_ids = {row['id'] for row in snapshot['tasks']}
    task_ids.update(pk for row in snapshot['tasks']
                    for pk in [row['parent_id'], *row['predecessor_ids']] if pk is not None)
    all_tasks = {row.pk: row for row in current_tasks if row.pk in task_ids}
    extra_tasks = OperatingTask.objects.filter(workspace=workspace, pk__in=task_ids - all_tasks.keys()).select_related(
        'workspace', 'project__workspace', 'parent',
    )
    all_tasks.update((row.pk, row) for row in extra_tasks)
    if set(all_tasks) != task_ids:
        return False
    linked_project_ids = {int(row['targetProjectId']) for row in snapshot.get('linked_projects', [])}
    linked_projects = list(_projects_for_workspace(workspace).filter(pk__in=linked_project_ids))
    if {row.pk for row in linked_projects} != linked_project_ids:
        return False
    linked_milestone_ids = {int(row['milestoneId']) for row in snapshot.get('linked_projects', []) if row['milestoneId']}
    milestones = list(OperatingMilestone.objects.filter(
        workspace=workspace, project_id__in=linked_project_ids, pk__in=linked_milestone_ids,
    ).select_related('workspace', 'project__workspace'))
    if {row.pk for row in milestones} != linked_milestone_ids:
        return False
    task_projects = [row.project for row in all_tasks.values() if row.project_id]
    objects = [*all_tasks.values(), *task_projects, *linked_projects, *milestones]
    with access_batch(user, objects):
        return all(can_view(user, row) for row in objects)


def _revision_json(row, *, viewer=None, workspace=None, project=None):
    # Decisions may discuss restricted tasks. If any object in the immutable
    # revision can no longer be read, keep only its status and timestamps.
    full = viewer is not None and _snapshot_access(viewer, workspace, row.snapshot)
    return {
        'revision': row.revision, 'state': row.status, 'decision': row.decision,
        'submitted_by': row.submitted_by_id, 'submitted_at': row.submitted_at,
        'reviewed_by': row.reviewed_by_id, 'reviewed_at': row.reviewed_at,
        'activated_by': row.activated_by_id, 'activated_at': row.activated_at,
        'comment': row.comment if full else '',
        'snapshot': row.snapshot if full else None,
        'link': _project_link(project.pk) if project else None,
    }


def _notice(workspace, project, review, actor, users, kind, title):
    from .workspace_studio_mentions import notify_studio_members

    from .task_notifications import _user_name
    from .operating_models import TaskNotificationPreference, TaskNotificationOutbox

    key = f'workflow-review:{review.pk}:{kind}'
    link = _project_link(project.pk)
    absolute = settings.PUBLIC_BASE_URL.rstrip('/') + '/api/workspace-v2/studio/' + link[link.index('#'):]
    users = {u.pk: u for u in users if u and u.pk != actor.pk and u.is_active and can_view(u, project)}
    summary = f'Revision {review.revision}'
    notify_studio_members(
        workspace, actor, users.values(), event_key=key,
        event_type=f'workflow_review.{kind}', context={'type': 'project', 'id': str(project.pk)},
        title=title, body=summary, target=link,
    )
    # Reuse the opted-in channel. Never copy review comments or task snapshots.
    for pref in TaskNotificationPreference.objects.filter(
        user_id__in=users, telegram_enabled=True, task_changes_enabled=True, telegram_chat_id__isnull=False,
    ):
        TaskNotificationOutbox.objects.get_or_create(
            recipient_id=pref.user_id, channel=TaskNotificationOutbox.Channel.TELEGRAM, event_key=key,
            defaults=dict(event_type=f'workflow_review.{kind}', subject=f'{title} · {project.title}'[:300],
                          body=f'{_user_name(actor)} · {summary}\n\nOpen review: {absolute}',
                          payload={'url': absolute, 'project_id': project.pk, 'review_id': review.pk,
                                   'workspace_id': workspace.pk}),
        )


def review_delivery_allowed(row):
    """Suppress withdrawn/superseded requests and decisions after access revocation."""
    data = row.payload
    workspace = Workspace.objects.filter(pk=data.get('workspace_id')).first()
    if not workspace or not core_access(row.recipient, workspace):
        return False
    project = _review_projects(workspace).filter(pk=data.get('project_id')).first()
    if not project or not can_view(row.recipient, project):
        return False
    latest = _latest(project.pk)
    if not latest or latest.pk != data.get('review_id') or not _snapshot_access(row.recipient, workspace, latest.snapshot):
        return False
    if row.event_type == 'workflow_review.submitted':
        return latest.status == Status.PENDING and _can_review(row.recipient, workspace, project)
    return row.event_type == f'workflow_review.{latest.decision}'


def _reviewers(workspace, project, snapshot):
    memberships = WorkspaceMembership.objects.filter(workspace=workspace, user__is_active=True).filter(
        # Project managers with explicit membership are eligible reviewers.
        Q(role__in=ADMIN_ROLES) | Q(user__gravitas_project_memberships__project=project)
    ).select_related('user').distinct()
    return [
        member.user for member in memberships
        if _can_review(member.user, workspace, project, member.role)
        and _snapshot_access(member.user, workspace, snapshot)
    ]


def _audit_review(project, actor, revision, action):
    with suppress():
        event = _audit(project, actor, f'studio_workflow_{action}', revision,
                       revision=revision.revision, decision=revision.decision)
    queue_studio_export(event)


def _view(request, workspace, project, latest):
    raw_revision = request.GET.get('revision')
    if raw_revision and (not raw_revision.isascii() or not raw_revision.isdecimal() or len(raw_revision) > 9):
        return error('invalid_workflow_revision', 400)
    row = Review.objects.filter(project=project, revision=int(raw_revision)).first() if raw_revision else latest
    if raw_revision and row is None:
        return error('workflow_revision_not_found', 404)
    tasks = _workflow_tasks(workspace, project)
    current = _snapshot(workspace, project, tasks)
    full = _snapshot_access(request.user, workspace, current, tasks)
    changed = bool(full and latest and latest.fingerprint and latest.fingerprint != _fingerprint(current))
    return JsonResponse({
        'ok': True, 'project_id': project.pk,
        'summary': _summary(latest, archived=project.archived),
        'revision': _revision_json(row, viewer=request.user, workspace=workspace, project=project) if row else None,
        'history': workflow_review_report(project.pk),
        'material_changes': changed,
        'can_submit': not project.archived and bool(tasks) and full and _can_submit(request.user, project),
        'can_review': not project.archived and _can_review(request.user, workspace, project),
        'can_activate': not project.archived and full and _can_submit(request.user, project),
    })


@require_http_methods(['GET', 'POST'])
@studio_access
def studio_workflow_review(request, workspace, project_id):
    projects = _review_projects(workspace)
    if request.method == 'POST':
        # Canvas, graph dependencies and Studio task construction use this
        # lock. Read the immutable snapshot after those commits are visible.
        Workspace.objects.select_for_update().get(pk=workspace.pk)
        projects = projects.select_for_update(of=('self',), no_key=True)
    project = projects.filter(pk=project_id).first()
    if not project or not can_view(request.user, project):
        return error('project_not_found', 404)
    latest = _latest(project.pk)
    if request.method == 'GET':
        return _view(request, workspace, project, latest)
    if project.archived:
        return error('workflow_archived', 409)
    payload = _body(request) or {}
    action = payload.get('action')
    if action not in (*REVIEW_ACTIONS, 'submit', 'activate', 'withdraw'):
        return error('invalid_workflow_review_action', 400)
    if type(payload.get('revision')) is not int or payload['revision'] != (latest.revision if latest else 0):
        return error('workflow_review_changed', 409)
    if action in REVIEW_ACTIONS:
        if not latest or latest.status != Status.PENDING or not _can_review(request.user, workspace, project):
            return error('workflow_review_unavailable', 403)
    elif not _can_submit(request.user, project):
        return error('permission_denied', 403)

    tasks = _workflow_tasks(workspace, project)
    snapshot = _snapshot(workspace, project, tasks)
    fingerprint = _fingerprint(snapshot)
    full = _snapshot_access(request.user, workspace, snapshot, tasks)
    if not full or latest and latest.snapshot and action != 'submit' and not _snapshot_access(request.user, workspace, latest.snapshot, tasks):
        return error('workflow_review_scope_required', 403)
    comment = payload.get('comment', '')
    if not isinstance(comment, str) or len(comment) > 4000 or action in ('request_changes', 'reject') and not comment.strip():
        return error('workflow_review_comment_required', 400)
    now = timezone.now()
    if action == 'submit':
        if not tasks:
            return error('workflow_review_tasks_required', 400)
        if latest and latest.status in (Status.PENDING, Status.APPROVED, Status.ACTIVE) and latest.fingerprint == fingerprint:
            return JsonResponse({'ok': True, 'summary': _summary(latest), 'replayed': True})
        reviewers = _reviewers(workspace, project, snapshot)
        if not reviewers and not _can_review(request.user, workspace, project):
            return error('workflow_review_no_reviewer', 409)
        active = _summary(latest)['active']
        if latest and latest.status == Status.PENDING:
            latest.status, latest.decision = Status.ARCHIVED, 'superseded'
            latest.save(update_fields=['status', 'decision'])
        latest = Review.objects.create(
            project=project, revision=(latest.revision if latest else 0) + 1,
            status=Status.PENDING, keeps_active=active,
            snapshot=snapshot, fingerprint=fingerprint,
            submitted_by=request.user, submitted_at=now,
        )
        _notice(workspace, project, latest, request.user, reviewers, 'submitted', 'Workflow submitted for review')
    elif action == 'activate':
        if not latest or latest.status != Status.APPROVED:
            return error('workflow_activation_requires_approval', 409)
        if latest.fingerprint != fingerprint:
            return error('workflow_review_material_changed', 409)
        latest.status = Status.ACTIVE
        latest.activated_by = request.user
        latest.activated_at = now
        latest.save(update_fields=['status', 'activated_by', 'activated_at'])
    elif action == 'withdraw':
        if not latest or latest.status != Status.PENDING or request.user.pk not in (latest.submitted_by_id, project.owner_id):
            return error('workflow_review_unavailable', 403)
        latest.status, latest.decision = Status.ARCHIVED, 'withdrawn'
        latest.save(update_fields=['status', 'decision'])
        latest = Review.objects.create(
            project=project, revision=latest.revision + 1, status=Status.DRAFT, keeps_active=latest.keeps_active,
        )
    else:
        if action == 'approve' and latest.fingerprint != fingerprint:
            return error('workflow_review_material_changed', 409)
        latest.status, latest.decision = REVIEW_ACTIONS[action]
        latest.reviewed_by, latest.reviewed_at, latest.comment = request.user, now, comment.strip()
        latest.save(update_fields=['status', 'decision', 'reviewed_by', 'reviewed_at', 'comment'])
        from .workspace_studio_mentions import studio_mentioned_users

        mentioned = studio_mentioned_users(
            workspace, comment, lambda user: can_view(user, project) and _snapshot_access(user, workspace, latest.snapshot),
        )
        recipients = [latest.submitted_by, *mentioned]
        title = dict(approve='Workflow approved', request_changes='Changes requested for your workflow',
                     reject='Workflow submission rejected')[action]
        _notice(workspace, project, latest, request.user, recipients, latest.decision, title)
    _audit_review(project, request.user, latest, action)
    return JsonResponse({'ok': True, 'summary': _summary(latest)})


@require_GET
@studio_access
def studio_workflow_review_queue(request, workspace):
    user = request.user
    role = core_role(user, workspace)
    cursor = request.GET.get('after', '')
    if cursor and (not cursor.isascii() or not cursor.isdecimal() or len(cursor) > 19 or int(cursor) >= 2**63):
        return error('invalid_review_cursor', 400)
    pending = Review.objects.filter(
        status=Status.PENDING, project__archived=False,
        project_id__in=_review_projects(workspace).values('pk'),
    ).select_related('project__workspace', 'submitted_by').order_by('-pk')
    if cursor:
        pending = pending.filter(pk__lt=int(cursor))
    result = []
    for row in pending.iterator(chunk_size=30):
        if not _can_review(user, workspace, row.project, role):
            continue
        if not _snapshot_access(user, workspace, row.snapshot):
            continue
        result.append({
            'id': row.pk, 'project_id': row.project_id, 'title': row.project.title,
            **_summary(row), 'submitted_by': row.submitted_by_id, 'submitted_at': row.submitted_at,
            'task_count': len(row.snapshot['tasks']), 'link': _project_link(row.project_id),
        })
        if len(result) > 30:
            break
    return JsonResponse({'ok': True, 'items': result[:30], 'next': result[29]['id'] if len(result) > 30 else None})
