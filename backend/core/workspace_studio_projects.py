"""Project lifecycle for Studio over canonical ResearchProject records."""

import json
import hashlib
import re
from datetime import date
from contextlib import nullcontext
from functools import lru_cache
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from . import nextcloud_bridge, studio_scope
from .operating_models import OperatingMilestone
from .canonical_projects import active, suppress
from .canonical_studio_exports import queue_studio_export, studio_audit
from .layer_access import module_access
from .layer_models import ModuleGrant
from .models import (
    KnowledgeResource, ProjectMembership, ResearchProject, Workspace, WorkspaceMembership,
    WorkspaceStudioCanvas, WorkspaceStudioIdea, WorkspaceStudioNotebook, WorkspaceStudioPreferences, WorkspaceStudioProject,
)
from .operating_models import OperatingProcess, OperatingTask, WorkStatus
from .platform_access import access_batch, can_edit, can_manage, can_view, content_type_for, effective_role, grant_role, policy_for, studio_core_admin
from .platform_api import _audit, ensure_project_folder_structure
from .platform_models import AccessGrant, ObjectPolicy, ResearchProjectProfile, ShareLink, WorkspaceProfile
from .platform_runtime_v3 import _canonical_workspace, core_role
from .studio_storage import queue_team_folder
from .workspace_studio_api import _body, _projects_for_workspace, error, studio_access, studio_save_timing
from .workspace_studio_trash_models import WorkspaceStudioTrash, exclude_trashed, is_trashed


@lru_cache(maxsize=1)
def project_template_catalog():
    path = Path(__file__).with_name('workspace_studio_templates.json')
    return {item['id']: item for item in json.loads(path.read_text(encoding='utf-8'))}


def _text(value, limit, required=False):
    return isinstance(value, str) and len(value) <= limit and (not required or bool(value.strip()))


def _valid_kpis(items):
    return isinstance(items, list) and len(items) <= 80 and all(
        isinstance(item, dict) and set(item) <= {'id', 'label', 'target', 'result', 'direction', 'measuredAt'}
        and _text(item.get('id'), 80, True) and re.fullmatch(r'[a-zA-Z0-9-]+', item['id'])
        and _text(item.get('label'), 90, True) and _text(item.get('target'), 140, True)
        and _text(item.get('result', ''), 160)
        and item.get('direction', '') in ('', 'min', 'max')
        and _text(item.get('measuredAt', ''), 40)
        for item in items
    ) and len({item['id'] for item in items}) == len(items)


def _project_scope(user, workspace, project):
    return project and can_view(user, project) and can_edit(user, project) and core_role(user, workspace) is not None


def _project_json(project, studio):
    return {
        'outcome': studio.outcome or ('done' if project.archived else 'active'),
        'kpis': studio.kpis, 'draft_report': studio.report or None,
        'updates': studio.updates,
        'completions': studio.completions, 'revision': studio.revision,
    }


_STUDIO_PROJECT_ROLES = {'viewer': 'view', 'editor': 'edit', 'manager': 'manage'}
_STUDIO_MEMBERSHIP_ROLES = {'viewer': 'viewer', 'editor': 'editor', 'manager': 'owner'}


def _studio_access_editable(project, workspace, policy, *, allow_private=False):
    """Only explicit internal Studio membership edits; never broaden Research."""
    profile = getattr(project, 'platform_profile', None)
    studio = getattr(project, 'studio_project', None)
    return bool(
        not project.archived and studio is not None and profile is not None
        and project.workspace.organization_id == workspace.organization_id
        and (studio.process_id is None or studio.process.workspace_id == workspace.pk)
        and profile.category == ResearchProjectProfile.Category.INTERNAL
        and profile.confidentiality == ResearchProjectProfile.Confidentiality.INTERNAL
        and not profile.secure_data_room
        and profile.visibility == ResearchProjectProfile.Visibility.PRIVATE
        and policy is not None and (policy.visibility in {
            ObjectPolicy.Visibility.WORKSPACE, ObjectPolicy.Visibility.PROJECT,
            ObjectPolicy.Visibility.SPECIFIC,
        } or (allow_private and policy.visibility == ObjectPolicy.Visibility.PRIVATE))
        and not WorkspaceStudioIdea.objects.filter(project=project).exists()
    )


def _access_snapshot(membership, grant):
    return {
        'membership': membership.role if membership else None,
        'grant': grant.role if grant else None,
        'grant_updated_at': grant.updated_at.isoformat() if grant else None,
    }


def _studio_target_editable(project, actor, target, membership, grant):
    if target.pk in (project.owner_id, actor.pk) or studio_core_admin(target, project):
        return False
    if not module_access(target, ModuleGrant.Module.RESEARCH):
        return False
    # Recovery administrators and expiring or unusual grants are not ordinary
    # per-project memberships. Do not silently downgrade their separate rights.
    if WorkspaceMembership.objects.filter(
        workspace_id=project.workspace_id, user=target, role__in=('owner', 'admin'),
    ).exists():
        return False
    if grant and (
        grant.expires_at is not None or not membership
        or _STUDIO_PROJECT_ROLES.get(
            'manager' if membership.role == 'owner' else membership.role
        ) != grant.role
    ):
        return False
    return True


def _studio_change_project_access(request, workspace, project, data):
    if not project or not can_view(request.user, project):
        return error('project_not_found', 404)
    if not can_manage(request.user, project):
        return error('permission_denied', 403)
    policy = policy_for(project)
    if not _studio_access_editable(project, workspace, policy):
        return error('studio_project_access_restricted', 409)
    role = data.get('role')
    if role not in ('none', *tuple(_STUDIO_PROJECT_ROLES)) or type(data.get('user_id')) is not int:
        return error('invalid_project_access', 400)
    team = WorkspaceMembership.objects.select_for_update(of=('self',)).filter(
        workspace=workspace, user_id=data['user_id'], user__is_active=True,
    ).select_related('user').first()
    if not team or core_role(team.user, workspace) is None:
        return error('invalid_project_access', 400)
    target = team.user
    membership = ProjectMembership.objects.select_for_update().filter(
        project=project, user=target,
    ).first()
    grant = AccessGrant.objects.select_for_update().filter(
        content_type=content_type_for(project), object_id=project.pk, user=target,
    ).first()
    if not _studio_target_editable(project, request.user, target, membership, grant):
        return error('studio_project_access_restricted', 409)
    previous = _access_snapshot(membership, grant)
    if data.get('expected') != previous:
        return error('project_access_changed', 409)

    canonical = active(project)
    # Native membership mutations require the adopted project's journal and
    # verified explicit-user root ACL. Never edit a pending or legacy native
    # folder through this shortcut. Local-only development remains testable.
    if not canonical and (settings.WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS
                          or settings.NEXTCLOUD_ADMIN_USER
                          or settings.NEXTCLOUD_ADMIN_PASSWORD):
        return error('studio_project_storage_pending', 409)

    if role == 'none':
        if grant:
            grant.delete()
        if membership:
            membership.delete()
        if effective_role(target, project) is not None:
            return error('studio_project_access_restricted', 409)
        if canonical and (membership or grant):
            # Remove the user's native group membership and reconcile under the
            # existing canonical middleware journal; a failure aborts the write.
            nextcloud_bridge.remove_project_user(project, target)
    else:
        ProjectMembership.objects.update_or_create(
            project=project, user=target, defaults={'role': _STUDIO_MEMBERSHIP_ROLES[role]},
        )
        grant_role(project, target, _STUDIO_PROJECT_ROLES[role], granted_by=request.user)
        if effective_role(target, project) != _STUDIO_PROJECT_ROLES[role]:
            return error('studio_project_access_restricted', 409)
        # Permission signals reconcile root ACL and child canonical ACLs in
        # flush_pending before the enclosing canonical operation commits.
    _audit(project, request.user, 'studio_project_access_changed', project,
           user_id=target.pk, previous=previous, role=role)
    return JsonResponse({'ok': True, 'id': project.pk, 'user_id': target.pk, 'role': role})


def _studio_bulk_project_access(request, workspace, project, data):
    """Explicit, atomic grants to a reviewed snapshot of current Core users.

    This is deliberately not a permanent entitlement derived from Core roles:
    new members do not gain access to previously shared native folders. Existing
    higher roles, private projects and protected grants are never overwritten.
    """
    if not project or not can_view(request.user, project):
        return error('project_not_found', 404)
    if not can_manage(request.user, project):
        return error('permission_denied', 403)
    if not _studio_access_editable(project, workspace, policy_for(project)):
        return error('studio_project_access_restricted', 409)
    mode, entries = data.get('mode'), data.get('entries')
    if mode not in ('team', 'admins') or not isinstance(entries, list) or not 1 <= len(entries) <= 100:
        return error('invalid_project_access', 400)
    if any(not isinstance(row, dict) or type(row.get('user_id')) is not int
           or row.get('role') not in ('manager', 'viewer')
           or not isinstance(row.get('expected'), dict) for row in entries):
        return error('invalid_project_access', 400)
    user_ids = [row['user_id'] for row in entries]
    if len(set(user_ids)) != len(user_ids):
        return error('invalid_project_access', 400)
    # Lock in stable order. Do not silently include new teammates who were
    # not present in the explicit preview or promote an ordinary member as admin.
    team = {row.user_id: row for row in WorkspaceMembership.objects.select_for_update(
        of=('self',),
    ).filter(workspace=workspace, user_id__in=user_ids, user__is_active=True)
      .select_related('user').order_by('user_id')}
    if set(team) != set(user_ids):
        return error('project_access_changed', 409)
    changed = []
    for entry in sorted(entries, key=lambda row: row['user_id']):
        member = team[entry['user_id']]
        current_core_role = core_role(member.user, workspace)
        if current_core_role is None:
            return error('project_access_changed', 409)
        is_admin = current_core_role in ('owner', 'admin')
        if mode == 'admins' and not is_admin:
            return error('project_access_changed', 409)
        role = 'manager' if is_admin else 'viewer'
        if entry['role'] != role:
            return error('project_access_changed', 409)
        current = effective_role(member.user, project)
        if current == 'manage' or (role == 'viewer' and current is not None):
            return error('project_access_changed', 409)
        response = _studio_change_project_access(request, workspace, project, {
            'user_id': member.user_id, 'role': role, 'expected': entry['expected'],
        })
        if response.status_code != 200:
            return response
        changed.append(member.user_id)
    return JsonResponse({'ok': True, 'id': project.pk, 'changed_user_ids': changed})


def _studio_project_visibility(request, workspace, project, data):
    """Owner-confirmed policy change, never a hidden mass revoke or grant."""
    if not project or not can_view(request.user, project):
        return error('project_not_found', 404)
    if project.owner_id != request.user.pk:
        return error('permission_denied', 403)
    policy = policy_for(project)
    if not _studio_access_editable(project, workspace, policy, allow_private=True):
        return error('studio_project_access_restricted', 409)
    mode = data.get('visibility')
    if mode not in ('specific', 'private'):
        return error('invalid_project_access', 400)
    if data.get('expected_visibility') != policy.visibility:
        return error('project_access_changed', 409)
    if mode == policy.visibility:
        return JsonResponse({'ok': True, 'id': project.pk, 'visibility': mode})
    if not active(project) and (settings.WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS
                                or settings.NEXTCLOUD_ADMIN_USER
                                or settings.NEXTCLOUD_ADMIN_PASSWORD):
        return error('studio_project_storage_pending', 409)
    # Root policy changes do not silently revoke old links or unusual grants.
    # Require explicit cleanup before making a project private, and never
    # reactivate hidden private memberships by switching back to Specific.
    ct = content_type_for(project)
    members = list(ProjectMembership.objects.select_for_update().filter(
        project=project,
    ).exclude(user_id=project.owner_id).select_related('user').order_by('user_id'))
    grants = {row.user_id: row for row in AccessGrant.objects.select_for_update().filter(
        content_type=ct, object_id=project.pk,
    ).exclude(user_id=project.owner_id)}
    if mode == 'private' or policy.visibility == ObjectPolicy.Visibility.PRIVATE:
        # Legacy share tokens can exist on child content, so also prohibit
        # privacy changes while the project's public-link feature is enabled.
        if members or grants or project.platform_profile.allow_public_links:
            return error('project_access_cleanup_required', 409)
        # Shared project and child tokens must be cleaned up first. Resolve
        # their object relationship using the same project mapping as ACLs.
        from .platform_access import _project
        for link in ShareLink.objects.filter(active=True).select_related('content_type'):
            obj = link.content_object
            target_project = _project(obj) if obj is not None else None
            if target_project is not None and target_project.pk == project.pk:
                return error('project_access_cleanup_required', 409)
    elif mode == 'specific':
        # Specific uses explicit AccessGrant, unlike legacy membership-only
        # policies. Preserve the existing role exactly; never promote an
        # ambiguous, suspended, external or expiring grant.
        if set(grants) - {member.user_id for member in members}:
            return error('project_access_cleanup_required', 409)
        for member in members:
            if not WorkspaceMembership.objects.filter(
                workspace=workspace, user=member.user, user__is_active=True,
            ).exists() or core_role(member.user, workspace) is None:
                return error('project_access_cleanup_required', 409)
            grant = grants.get(member.user_id)
            if not _studio_target_editable(project, request.user, member.user, member, grant):
                return error('project_access_cleanup_required', 409)
            if not grant:
                role = _STUDIO_PROJECT_ROLES['manager' if member.role == 'owner' else member.role]
                if effective_role(member.user, project) != role:
                    return error('project_access_cleanup_required', 409)
                grant_role(project, member.user, role, granted_by=request.user)
    old = policy.visibility
    policy.visibility = mode
    policy.save(update_fields=['visibility', 'updated_at'])
    _audit(project, request.user, 'studio_project_visibility_changed', project,
           previous_visibility=old, visibility=mode)
    return JsonResponse({'ok': True, 'id': project.pk, 'visibility': mode})


def _studio_project_access(request, workspace, project_id):
    """Report the actual project ACL, not the user's general Core role.

    This is a read-only projection of committed permissions. An unauthorized
    caller gets no project existence, member names, or grant information.
    """
    project = _projects_for_workspace(workspace).filter(pk=project_id).first()
    if not project or not can_view(request.user, project):
        return error('project_not_found', 404)
    if not can_manage(request.user, project):
        return error('permission_denied', 403)
    policy = policy_for(project)
    memberships = {row.user_id: row for row in ProjectMembership.objects.filter(project=project)}
    grants = {row.user_id: row for row in AccessGrant.objects.filter(
        content_type=content_type_for(project), object_id=project.pk,
    )}
    editable = _studio_access_editable(project, workspace, policy)
    team = WorkspaceMembership.objects.filter(
        workspace=workspace, user__is_active=True,
    ).select_related('user').order_by('user__first_name', 'user_id')
    people = []
    for row in team:
        enabled = core_role(row.user, workspace) is not None
        with access_batch(row.user, [project]):
            role = effective_role(row.user, project) if enabled else None
            inherited_admin = enabled and studio_core_admin(row.user, project)
        membership, grant = memberships.get(row.user_id), grants.get(row.user_id)
        people.append({
            'id': row.user_id,
            'name': row.user.get_full_name() or row.user.get_username(),
            'core_role': row.role,
            'project_role': membership.role if membership else None,
            'effective_role': role,
            'is_owner': row.user_id == project.owner_id,
            'inherited_admin': inherited_admin,
            'editable': bool(editable and enabled and not inherited_admin and _studio_target_editable(
                project, request.user, row.user, membership, grant,
            )),
            'expected': _access_snapshot(membership, grant),
        })
    # Never label the historical WORKSPACE policy "Team": the canonical
    # Research project rule deliberately requires individual membership.
    visibility = policy.visibility if policy else None
    return JsonResponse({
        'ok': True, 'id': project.pk, 'visibility': visibility,
        'owner_id': project.owner_id, 'people': people,
        'can_change_visibility': request.user.pk == project.owner_id and _studio_access_editable(
            project, workspace, policy, allow_private=True,
        ),
    })


@require_http_methods(['GET', 'POST', 'PATCH'])
@studio_access
@transaction.atomic
def studio_project(request, workspace, project_id=None):
    if request.method == 'GET':
        if project_id is None:
            return error('project_not_found', 404)
        return _studio_project_access(request, workspace, project_id)
    data = _body(request) or {}
    action = data.get('action')
    user = request.user
    admin = core_role(user, workspace) in ('owner', 'admin')
    if request.method == 'POST' and project_id is None and action == 'create':
        if not admin:
            process_id = data.get('process_id')
            if type(process_id) is not int:
                return error('permission_denied', 403)
            Workspace.objects.select_for_update().get(pk=workspace.pk)
            if not OperatingProcess.objects.select_for_update().filter(
                workspace=workspace, pk=process_id, active=True, owner_id=user.pk,
            ).exists():
                return error('permission_denied', 403)
        return _create_project(request, workspace, data)
    if request.method != 'PATCH' or project_id is None:
        return error('invalid_project_action', 400)
    project = studio_scope.projects(workspace, archived=action == 'reopen').select_for_update(
        of=('self',), no_key=action in ('kpis', 'report', 'post_update', 'resolve_decision', 'move_area'),
    ).filter(pk=project_id).first()
    if action == 'access':
        return _studio_change_project_access(request, workspace, project, data)
    if action == 'access_bulk':
        return _studio_bulk_project_access(request, workspace, project, data)
    if action == 'access_policy':
        return _studio_project_visibility(request, workspace, project, data)
    own_decision = action == 'resolve_decision' and project and can_view(user, project)
    if not own_decision and not _project_scope(user, workspace, project):
        return error('project_not_found', 404)
    studio, _ = WorkspaceStudioProject.objects.get_or_create(project=project)
    if type(data.get('revision')) is not int or data['revision'] != studio.revision:
        return error('project_changed_elsewhere', 409)
    if action in ('edit', 'move_area'):
        if project.archived or not admin:
            return error('permission_denied', 403)
        if action == 'edit' and (not _text(data.get('title'), 220, True)
                                 or not _text(data.get('description', ''), 6000)):
            return error('invalid_project_fields', 400)
        if action == 'move_area' and 'process_id' not in data:
            return error('invalid_work_area', 400)
        if data.get('owner_id') != project.owner_id:
            return error('project_owner_change_requires_native_transfer', 400)
        if 'process_id' in data:
            process_id = data['process_id']
            if (type(process_id) is not int or not studio_scope.areas(workspace).filter(
                workspace=workspace, active=True, pk=process_id,
            ).exists()):
                return error('invalid_work_area', 400)
            studio.process_id = process_id
        if action == 'edit':
            project.title = data['title'].strip()
            project.description = data.get('description', '').strip()
            project.save(update_fields=('title', 'description', 'updated_at'))
    elif action == 'kpis' and not project.archived:
        if not (admin or project.owner_id == user.pk):
            return error('permission_denied', 403)
        if not _valid_kpis(data.get('kpis')):
            return error('invalid_project_kpis', 400)
        studio.kpis = data['kpis']
    elif action == 'report' and not project.archived:
        if project.owner_id != user.pk:
            return error('permission_denied', 403)
        if not _text(data.get('body'), 6000, True):
            return error('closing_report_required', 400)
        studio.report = {'author': str(user.pk), 'body': data['body'].strip(), 'updatedAt': timezone.now().isoformat()}
    elif action == 'post_update' and not project.archived:
        from uuid import uuid4

        if not (admin or project.owner_id == user.pk):
            return error('permission_denied', 403)
        body, decision, decider = data.get('body'), data.get('decision', ''), data.get('decider_id')
        if not _text(body, 500, True) or not _text(decision, 280) or len(studio.updates) >= 500:
            return error('invalid_project_update', 400)
        if decider is not None:
            member = WorkspaceMembership.objects.filter(workspace=workspace, user_id=decider, user__is_active=True).select_related('user').first() if type(decider) is int else None
            if not member or not decision.strip() or not can_view(member.user, project):
                return error('invalid_decision_owner', 400)
        studio.updates.insert(0, {
            'id': str(uuid4()), 'body': body.strip(), 'decision': decision.strip(), 'decider': str(decider or ''),
            'author': str(user.pk), 'at': timezone.now().isoformat(),
        })
    elif action == 'resolve_decision' and not project.archived:
        entry = next((row for row in studio.updates if row['id'] == data.get('update_id')), None)
        if not entry or not entry.get('decision') or entry.get('resolution'):
            return error('project_decision_unavailable', 409)
        if not (admin or user.pk == project.owner_id or entry['decider'] == str(user.pk)):
            return error('permission_denied', 403)
        outcome, body = data.get('outcome'), data.get('body')
        if outcome not in ('recorded','approved','changes','rejected') or not _text(body, 500, True):
            return error('invalid_project_decision', 400)
        entry['resolution'] = {'body': body.strip(), 'by': str(user.pk), 'outcome': outcome, 'at': timezone.now().isoformat()}
    elif action in ('done', 'failed', 'reopen'):
        if not (admin or project.owner_id == user.pk):
            return error('permission_denied', 403)
        if action == 'reopen':
            if not project.archived:
                return error('invalid_project_state', 409)
            last = studio.completions[-1] if studio.completions else {}
            for item in OperatingMilestone.objects.select_for_update().filter(
                    workspace=workspace, project=project, status=WorkStatus.DONE,
                    pk__in=last.get('automaticMilestones', {})):
                item.status = last['automaticMilestones'][str(item.pk)]
                item.save(update_fields=['status', 'updated_at'])
            studio.outcome = ''
            project.archived = False
        else:
            if project.archived:
                return error('invalid_project_state', 409)
            if action == 'done':
                if studio.report.get('author') != str(project.owner_id):
                    return error('closing_report_required', 409)
                if project.operating_tasks.filter(workflow_state='pending').exclude(status=WorkStatus.ARCHIVED).exists():
                    return error('workflow_approval_required', 409)
                report = studio.report
            else:
                if not _text(data.get('body'), 6000, True):
                    return error('closing_report_required', 400)
                report = {'author': str(user.pk), 'body': data['body'].strip(), 'updatedAt': timezone.now().isoformat()}
            tasks = project.operating_tasks.exclude(status=WorkStatus.ARCHIVED).values_list('pk', 'status')
            automatic = {}
            if action == 'done':
                for item in exclude_trashed(OperatingMilestone.objects.select_for_update().filter(
                        project=project, workspace=workspace).exclude(status__in=['done', 'archived']), workspace, 'milestone'):
                    automatic[str(item.pk)] = item.status
                    item.status = WorkStatus.DONE
                    item.save(update_fields=['status', 'updated_at'])
            studio.completions.append({
                'automaticMilestones': automatic,
                **report, 'outcome': action, 'closedBy': str(user.pk), 'closedAt': timezone.now().isoformat(),
                'kpis': studio.kpis, 'tasksAtClose': [{'id': str(pk), 'done': status == WorkStatus.DONE} for pk, status in tasks],
            })
            studio.report = {}
            studio.outcome = action
            project.archived = True
        project.save(update_fields=('archived', 'updated_at'))
    else:
        return error('invalid_project_action', 400)
    studio.revision += 1
    # Save only the Studio fields being changed. A provisioner may update
    # its lease independently while this write is in flight.
    fields = {
        'edit': ('process',), 'move_area': ('process',), 'kpis': ('kpis',), 'report': ('report',),
        'post_update': ('updates',), 'resolve_decision': ('updates',),
        'done': ('report', 'outcome', 'completions'), 'failed': ('report', 'outcome', 'completions'),
        'reopen': ('outcome',),
    }
    studio.save(update_fields=('revision', *fields[action]))
    pending = studio_audit(project, user, f'studio_project_{action}', project)
    fields = {'kpis': studio.kpis} if action == 'kpis' else {'report': studio.report} if action == 'report' else {}
    return JsonResponse({'ok': True, 'id': project.pk, 'revision': studio.revision, **fields,
                         **({'canonical_sync': 'pending'} if pending else {})})


@require_http_methods(['POST', 'PATCH'])
@studio_access
@transaction.atomic
def studio_milestone(request, workspace, project_id, milestone_id=None):
    from .models import WorkspaceStudioResultLink
    from .operating_models import KeyResult, OperatingMilestone
    from .research_task_api import _execution_initiative

    user = request.user
    project = _projects_for_workspace(workspace).select_for_update(of=('self',)).filter(pk=project_id, archived=False).first()
    if not _project_scope(user, workspace, project):
        return error('project_not_found', 404)
    if user.pk != project.owner_id and core_role(user, workspace) not in ('owner', 'admin'):
        return error('permission_denied', 403)
    data = _body(request) or {}
    item = None
    if milestone_id is not None and request.method == 'PATCH':
        item = OperatingMilestone.objects.select_for_update(of=('self',)).filter(
            workspace=workspace, project=project, pk=milestone_id,
        ).first()
        if not item or is_trashed(workspace, 'milestone', item.pk) or not can_edit(user, item):
            return error('milestone_not_found', 404)
        if data.get('expected_updated_at') != item.updated_at.isoformat():
            return error('milestone_changed_elsewhere', 409)
    elif milestone_id is not None or request.method != 'POST':
        return error('invalid_milestone_action', 400)
    if 'completed' in data:
        if not item or type(data['completed']) is not bool:
            return error('invalid_milestone_action', 400)
        item.status = WorkStatus.DONE if data['completed'] else WorkStatus.ACTIVE
        item.save(update_fields=('status', 'updated_at'))
    else:
        title = item.title if item else 'Milestone ' + str(OperatingMilestone.objects.filter(project=project).count()+1)
        owner_id = item.owner_id if item else project.owner_id
        task_ids, result_ids = data.get('task_ids', []), data.get('result_ids', [])
        if not _text(title, 220, True) or type(owner_id) is not int:
            return error('invalid_milestone_fields', 400)
        if any(not isinstance(ids, list) or len(ids) > 200 or any(type(pk) is not int or pk < 1 for pk in ids)
               for ids in (task_ids, result_ids)):
            return error('invalid_milestone_links', 400)
        try:
            canvas = getattr(getattr(project, 'studio_layout', None), 'canvas', {})
            due = date.fromisoformat(canvas['deadline']) if canvas.get('deadline') and canvas.get('deadline_mode') != 'none' else None
        except (KeyError, TypeError, ValueError):
            return error('invalid_due_date', 400)
        owner = WorkspaceMembership.objects.filter(workspace=workspace, user_id=owner_id, user__is_active=True).select_related('user').first()
        if not owner or not can_view(owner.user, project):
            return error('invalid_milestone_owner', 400)
        tasks = list(studio_scope.tasks(workspace).filter( project=project, pk__in=task_ids)
                     .exclude(status=WorkStatus.ARCHIVED).select_related('workspace', 'project'))
        with access_batch(user, tasks):
            if {task.pk for task in tasks if can_view(user, task)} != set(task_ids):
                return error('invalid_milestone_links', 400)
        results = list(KeyResult.objects.filter(objective__workspace=workspace, pk__in=result_ids))
        if {result.pk for result in results} != set(result_ids):
            return error('invalid_milestone_links', 400)
        if item is None:
            _, initiative = _execution_initiative(project, user)
            item = OperatingMilestone(workspace=workspace, project=project, initiative=initiative)
        item.title, item.due_date, item.owner_id = title.strip(), due, owner_id
        item.save()
        previous = list(item.studio_linked_tasks.select_related('project', 'workspace'))
        with access_batch(user, previous):
            keep = [task.pk for task in previous if not can_view(user, task)]
        item.studio_linked_tasks.set([*task_ids, *keep])
        WorkspaceStudioResultLink.objects.filter(project=project, milestone=item).exclude(result_id__in=result_ids).delete()
        for result in results:
            WorkspaceStudioResultLink.objects.get_or_create(project=project, milestone=item, result=result)
    pending = studio_audit(project, user, 'studio_milestone_saved', item)
    return JsonResponse({'ok': True, 'id': item.pk, **({'canonical_sync': 'pending'} if pending else {})},
                        status=201 if milestone_id is None else 200)


def _create_project(request, workspace, data, private=False, *, workflow_snapshot=None):
    user = request.user
    title, description, kpis = data.get('title'), data.get('description', ''), data.get('kpis', [])
    if not _text(title, 160 if private else 220, True) or not _text(description, 6000) or not _valid_kpis(kpis):
        return error('invalid_project_fields', 400)
    try:
        start = date.fromisoformat(data['start_date'])
    except (KeyError, TypeError, ValueError):
        return error('invalid_canvas_start_date', 400)
    owner_id, process_id = data.get('owner_id'), data.get('process_id')
    if type(owner_id) is not int or (process_id is not None and type(process_id) is not int):
        return error('invalid_project_fields', 400)
    member = WorkspaceMembership.objects.filter(workspace=workspace, user_id=owner_id, user__is_active=True).select_related('user').first()
    process = OperatingProcess.objects.filter(workspace=workspace, pk=process_id, active=True).first()
    if not member or (not process and not private) or (process and is_trashed(workspace, 'area', process.pk)):
        return error('invalid_project_fields', 400)
    target = _canonical_workspace(WorkspaceProfile.Purpose.RESEARCH, workspace.organization)
    if not target:
        return error('research_workspace_required', 409)
    Workspace.objects.select_for_update().get(pk=workspace.pk)
    if _projects_for_workspace(workspace, include_trashed=True).filter(title__iexact=title.strip()).exists():
        return error('project_name_exists', 409)
    project = ResearchProject.objects.create(workspace=target, owner=member.user, title=title.strip(), description=description.strip())
    ProjectMembership.objects.create(project=project, user=member.user, role=ProjectMembership.Role.OWNER)
    if user.pk != member.user_id:
        ProjectMembership.objects.create(project=project, user=user, role=ProjectMembership.Role.EDITOR)
    ResearchProjectProfile.objects.create(project=project, status='active', nextcloud_root=f'GRV-{project.pk:06d}', visibility='private')
    policy_for(project, create=True, created_by=user, default_visibility=ObjectPolicy.Visibility.PRIVATE if private else ObjectPolicy.Visibility.WORKSPACE)
    ensure_project_folder_structure(project, user)
    WorkspaceStudioProject.objects.create(project=project, process=process, kpis=kpis)
    WorkspaceStudioCanvas.objects.create(project=project, canvas={'start_date': start.isoformat()})
    if not private:
        from .workspace_studio_workflow_review import create_workflow_draft

        create_workflow_draft(project)
    # Build the initial graph atomically before queue_team_folder locks subsequent writes.
    if workflow_snapshot is not None:
        _apply_snapshot(workspace, project, user, workflow_snapshot, None)
    if data.get('template') and not _materialize_template(workspace, project, user, data['template'], data.get('duration')):
        transaction.set_rollback(True)
        return error('invalid_workflow_template', 400)
    _audit(project, user, 'studio_project_created', project)
    if not private:
        queue_team_folder(project.pk)
    return JsonResponse({'ok': True, 'id': project.pk}, status=201)


@require_http_methods(['PATCH'])
@studio_access
def studio_preferences(request, workspace):
    data = _body(request) or {}
    if set(data) == {'inbox'}:
        inbox = data.get('inbox')
        allowed = {'saved_ids', 'badge_categories'}
        if not isinstance(inbox, dict) or set(inbox) - allowed:
            return error('invalid_inbox_preferences', 400)
        saved = inbox.get('saved_ids', [])
        badges = inbox.get('badge_categories', [])
        if (not isinstance(saved, list) or len(saved) > 500 or any(not isinstance(v, int) or v < 1 for v in saved)
                or not isinstance(badges, list) or len(badges) > 12 or any(not isinstance(v, str) or len(v) > 40 for v in badges)):
            return error('invalid_inbox_preferences', 400)
        row, _ = WorkspaceStudioPreferences.objects.get_or_create(user=request.user)
        row.profile = {**row.profile, 'inbox': {'saved_ids': sorted(set(saved)), 'badge_categories': sorted(set(badges))}}
        row.save(update_fields=['profile'])
        return JsonResponse({'ok': True, 'inbox': row.profile['inbox']})
    if set(data) == {'showroom_view'}:
        view = data['showroom_view']
        if not isinstance(view, dict) or set(view) != {'scope', 'size', 'color'}:
            return error('invalid_showroom_preferences', 400)
        if (view['scope'] not in ('mine', 'workspace') or view['size'] not in ('priority', 'importance', 'checklist')
                or view['color'] not in ('signal', 'owner', 'area')):
            return error('invalid_showroom_preferences', 400)
        WorkspaceStudioPreferences.objects.update_or_create(user=request.user, defaults={'showroom_view': view})
        return JsonResponse({'ok': True})
    showroom = data.get('showroom')
    if not isinstance(showroom, dict) or len(showroom) > 300 or any(
        not re.fullmatch(r'(signal|owner|area):[a-zA-Z0-9-]{1,80}', key)
        or not isinstance(value, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', value)
        for key, value in showroom.items()
    ):
        return error('invalid_showroom_preferences', 400)
    WorkspaceStudioPreferences.objects.update_or_create(user=request.user, defaults={'showroom': showroom})
    return JsonResponse({'ok': True})


def _valid_blocks(blocks, task_ids, image_ids, event_ids):
    if not isinstance(blocks, list) or len(blocks) > 250:
        return False
    used = set()
    for block in blocks:
        if not isinstance(block, dict):
            return False
        key, kind = block.get('id'), block.get('type')
        if not _text(key, 80, True) or not re.fullmatch(r'[a-zA-Z0-9-]+', key) or key in used:
            return False
        used.add(key)
        if kind in ('heading', 'text', 'note'):
            valid = set(block) <= {'id', 'type', 'text'} and _text(block.get('text', ''), 120 if kind == 'heading' else 6000)
        elif kind == 'task':
            valid = set(block) == {'id', 'type', 'task'} and isinstance(block['task'], str) and block['task'] in task_ids
        elif kind == 'image':
            valid = key in image_ids and set(block) == {'id', 'type', 'filename', 'caption'} and (
                _text(block['filename'], 180, True) and _text(block['caption'], 180)
            )
        elif kind == 'activity':
            valid = set(block) == {'id', 'type', 'event'} and isinstance(block['event'], str) and block['event'] in event_ids
        elif kind == 'checklist':
            items = block.get('items')
            valid = set(block) == {'id', 'type', 'items'} and isinstance(items, list) and len(items) <= 100 and all(
                isinstance(item, dict) and set(item) == {'text', 'done'} and _text(item['text'], 180) and type(item['done']) is bool
                for item in items
            )
        else:
            valid = False
        if not valid:
            return False
    return True


@require_http_methods(['PATCH'])
@studio_access
@transaction.atomic
def studio_notebook(request, workspace):
    from .layer_models import ActivityEvent
    from .models import WorkspaceStudioNotebookImage

    data = _body(request) or {}
    blocks, revision, project_id = data.get('blocks'), data.get('revision'), data.get('project_id')
    if type(revision) is not int:
        return error('invalid_notebook_revision', 400)
    user = request.user
    if project_id is not None:
        if type(project_id) is not int:
            return error('invalid_project', 400)
        project = _projects_for_workspace(workspace).select_for_update(of=('self',)).filter(pk=project_id, archived=False).first()
        if not _project_scope(user, workspace, project) or (project.owner_id != user.pk and core_role(user, workspace) not in ('admin', 'owner')):
            return error('project_not_found', 404)
        entry, _ = WorkspaceStudioProject.objects.get_or_create(project=project)
        actual = entry.notebook.get('revision', 0)
    else:
        try:
            day = date.fromisoformat(data['date'])
        except (KeyError, TypeError, ValueError):
            return error('invalid_notebook_date', 400)
        entry, _ = WorkspaceStudioNotebook.objects.select_for_update().get_or_create(user=user, date=day)
        if is_trashed(workspace, 'notebook', entry.pk):
            return error('notebook_in_trash', 409)
        actual = entry.revision
    if revision != actual:
        return error('notebook_changed_elsewhere', 409)
    if not isinstance(blocks, list) or len(blocks) > 250 or not all(isinstance(block, dict) for block in blocks):
        return error('invalid_notebook_block', 400)
    previous = entry.notebook.get('blocks', []) if project_id else entry.blocks
    images = WorkspaceStudioNotebookImage.objects.filter(project_id=project_id)
    if not project_id:
        images = images.filter(author=user, date=day)
    image_ids = {str(pk) for pk in images.values_list('pk', flat=True)} if any(
        block.get('type') == 'image' for block in blocks
    ) else set()

    def reference_ids(rows, kind, key):
        return {value for row in rows if row.get('type') == kind and isinstance(value := row.get(key), str)
                and value.isascii() and value.isdecimal() and len(value) <= 18}

    events = ActivityEvent.objects.filter(
        layer=ActivityEvent.Layer.CORE, object_type='operating_task',
        pk__in=reference_ids(blocks, 'activity', 'event'),
    )
    if not project_id:
        events = events.filter(actor=user)
    candidates = [(str(pk), task_id) for pk, task_id in events.values_list('pk', 'object_id')]
    task_ids = reference_ids([*blocks, *previous], 'task', 'task') | {
        task_id for _, task_id in candidates if task_id.isascii() and task_id.isdecimal() and len(task_id) <= 18
    }
    tasks = exclude_trashed(studio_scope.tasks(workspace).filter( pk__in=task_ids), workspace, 'task')
    tasks = tasks.select_related('project', 'workspace')
    if project_id:
        tasks = tasks.filter(project_id=project_id)
    with access_batch(user, tasks):
        visible = {str(task.pk) for task in tasks if can_view(user, task) and (not task.project_id or can_view(user, task.project))}
    event_ids = {event_id for event_id, task_id in candidates if task_id in visible}
    if not _valid_blocks(blocks, visible, image_ids, event_ids):
        return error('invalid_notebook_block', 400)
    incoming = {block['id'] for block in blocks}
    for index, block in enumerate(previous):
        if block['type'] == 'task' and block['task'] not in visible and block['id'] not in incoming:
            blocks.insert(index, block)
    removed_images = {block['id'] for block in previous if block['type'] == 'image' and block['id'] not in incoming}
    if removed_images:
        images.filter(pk__in=removed_images).delete()
    if project_id:
        entry.notebook = {'blocks': blocks, 'revision': actual + 1, 'updatedAt': timezone.now().isoformat(),
                          'author': entry.notebook.get('author', str(user.pk)), 'lastEditor': str(user.pk)}
        entry.save(update_fields=['notebook'])
    else:
        entry.blocks = blocks
        entry.revision += 1
        entry.save()
    return JsonResponse({'ok': True, 'revision': actual + 1})


@require_http_methods(['POST', 'PATCH'])
@studio_save_timing('studio_note')
@studio_access
def studio_project_note(request, workspace, project_id, note_id=None):
    from uuid import UUID

    from .canonical_models import CanonicalStudioExport
    from .models import KnowledgeResource
    from .platform_access import INHERIT_VISIBILITY, ROLE_RANK

    user = request.user
    project = _projects_for_workspace(workspace).select_for_update(
        of=('self',), no_key=True,
    ).filter(pk=project_id, archived=False).first()
    role = effective_role(user, project) if project else None
    if role is None:
        return error('project_not_found', 404)
    if ROLE_RANK.get(role, 0) < ROLE_RANK['comment']:
        return error('permission_denied', 403)
    data = _body(request) or {}
    if request.method == 'PATCH' and note_id is not None:
        return _edit_project_note(request, workspace, project, note_id, data)
    if request.method != 'POST' or note_id is not None:
        return error('method_not_allowed', 405)
    body, parent_id, client_id = data.get('body'), data.get('parent_id'), data.get('client_id')
    if not _text(body, 1500, True) or (parent_id is not None and (type(parent_id) is not int or parent_id < 1)):
        return error('invalid_note', 400)
    if client_id is not None:
        try:
            client_id = str(UUID(client_id))
        except (AttributeError, TypeError, ValueError):
            return error('invalid_note', 400)
    body = body.strip()
    if parent_id:
        parent = project.resources.filter(pk=parent_id, kind=KnowledgeResource.Kind.NOTE, metadata__studio_note=True).first()
        if not parent or is_trashed(workspace, 'project-note', parent.pk) or not can_view(user, parent):
            return error('note_not_found', 404)
    notes = project.resources.filter(kind=KnowledgeResource.Kind.NOTE, owner=user, metadata__studio_note=True)
    note = notes.filter(metadata__studio_client_id=client_id).first() if client_id else None
    if note:
        if is_trashed(workspace, 'project-note', note.pk) or not can_view(user, note):
            return error('note_not_found', 404)
        if note.body != body or note.metadata.get('studio_parent_id') != parent_id:
            return error('note_retry_conflict', 409)
        pending = CanonicalStudioExport.objects.filter(
            project=project, object_type='KnowledgeResource', object_id=note.pk,
        ).exists()
        return _note_saved(note, parent_id, pending, status=200)
    metadata = {'studio_note': True, 'studio_parent_id': parent_id}
    if client_id:
        metadata['studio_client_id'] = client_id
    with suppress():
        note = KnowledgeResource.objects.create(
            workspace=project.workspace, project=project, owner=user, kind=KnowledgeResource.Kind.NOTE,
            title='Project discussion · ' + body.splitlines()[0][:100], body=body, metadata=metadata,
        )
        policy_for(note, create=True, created_by=user, default_visibility=INHERIT_VISIBILITY)
    pending = queue_studio_export(note)
    _update_project_note_mentions(workspace, note, user)
    studio_audit(project, user, 'studio_project_note', note)
    return _note_saved(note, parent_id, pending, status=201)


def _update_project_note_mentions(workspace, note, user):
    from .workspace_studio_mentions import notify_studio_members, studio_mentioned_users

    previous = set(note.metadata.get('studio_mentions', []))
    if not previous and '@' not in note.body:
        return
    users = studio_mentioned_users(workspace, note.body, lambda member: can_view(member, note.project) and can_view(member, note))
    identities = [member.pk for member in users]
    if previous != set(identities):
        note.metadata = {**note.metadata, 'studio_mentions': identities}
        with suppress():
            note.save(update_fields=['metadata'])
    notify_studio_members(workspace, user, [member for member in users if member.pk not in previous],
                          event_key=f'project-note:{note.pk}:{note.updated_at.isoformat()}', event_type='project-note',
                          context={'type': 'project', 'id': note.project_id}, title='Mention in a project note',
                          target=f'/workspace/core/studio#page=area&project={note.project_id}&view=project-notes')


def _edit_project_note(request, workspace, project, note_id, payload):
    row = exclude_trashed(project.resources.select_for_update().filter(
        pk=note_id, kind=KnowledgeResource.Kind.NOTE, metadata__studio_note=True,
    ), workspace, 'project-note').first()
    user = request.user
    if not row or not can_view(user, row):
        return error('note_not_found', 404)
    if row.owner_id != user.pk and not can_manage(user, project):
        return error('permission_denied', 403)
    if payload.get('expected_updated_at') != row.updated_at.isoformat():
        return error('note_revision_changed', 409)
    body = payload.get('body')
    if not _text(body, 1500, True):
        return error('invalid_note', 400)
    body = body.strip()
    pending = False
    if body != row.body:
        row.title = 'Project discussion · ' + body.splitlines()[0][:100]
        row.body = body
        with suppress():
            row.save(update_fields=['title', 'body', 'updated_at'])
        _update_project_note_mentions(workspace, row, user)
        pending = queue_studio_export(row)
        studio_audit(project, user, 'studio_project_note_updated', row)
    return _note_saved(row, row.metadata.get('studio_parent_id'), pending, status=200)


def _note_projection(note, parent_id):
    return {'id': str(note.pk), 'actor': str(note.owner_id), 'body': note.body, 'at': note.created_at.isoformat(),
            'updatedAt': note.updated_at.isoformat(), 'mentions': list(map(str, note.metadata.get('studio_mentions', []))),
            'parentId': str(parent_id) if parent_id else None}


def _note_saved(note, parent_id, pending, *, status):
    return JsonResponse({'ok': True, 'id': note.pk, 'note': _note_projection(note, parent_id),
                         **({'canonical_sync': 'pending'} if pending else {})}, status=status)


def _project_notes(user, projects, *, trashed=()):
    from collections import defaultdict
    from .models import KnowledgeResource

    notes = list(KnowledgeResource.objects.filter(
        project_id__in=projects, kind=KnowledgeResource.Kind.NOTE, metadata__studio_note=True,
    ).exclude(pk__in=trashed).select_related('project', 'owner').order_by('created_at', 'pk'))
    result = defaultdict(list)
    with access_batch(user, notes):
        visible = {note.pk for note in notes if can_view(user, note)}
        for note in notes:
            if note.pk in visible:
                parent_id = note.metadata.get('studio_parent_id')
                result[note.project_id].append(_note_projection(
                    note, parent_id if type(parent_id) is int and parent_id in visible else None,
                ))
    return result


@require_http_methods(['PATCH'])
@studio_access
@transaction.atomic
def studio_result(request, workspace, result_id):
    from decimal import Decimal, InvalidOperation
    from .models import WorkspaceStudioCheckIn, WorkspaceStudioResultLink
    from .operating_models import KeyResult

    result = KeyResult.objects.select_for_update(of=('self',)).filter(
        pk=result_id, objective__workspace=workspace,
    ).exclude(status=WorkStatus.ARCHIVED).exclude(objective__status=WorkStatus.ARCHIVED).first()
    if not result or is_trashed(workspace, 'result', result.pk) or is_trashed(workspace, 'objective', result.objective_id):
        return error('key_result_not_found', 404)
    user = request.user
    admin = core_role(user, workspace) in ('owner', 'admin')
    if not (admin or user.pk in (result.owner_id, result.objective.owner_id)):
        return error('permission_denied', 403)
    data = _body(request) or {}
    action = data.get('action')
    if action == 'check_in':
        text = data.get('note', '')
        raw_value = data.get('value')
        if not _text(text, 1600, required=raw_value is None):
            return error('invalid_check_in', 400)
        try:
            value = None if raw_value is None else Decimal(str(raw_value))
            baseline = None if data.get('baseline') is None else Decimal(str(data['baseline']))
            if any(not number.is_finite() or not -10**12 < number < 10**12 or number.as_tuple().exponent < -4
                   for number in (value, baseline) if number is not None):
                raise InvalidOperation
        except (InvalidOperation, ValueError):
            return error('invalid_check_in', 400)
        if value is not None:
            result.current_value = value
        if 'baseline' in data:
            result.baseline_value = baseline
        result.save(update_fields=('current_value', 'baseline_value', 'updated_at'))
        WorkspaceStudioCheckIn.objects.create(result=result, actor=user, value=value, note=text.strip())
    elif action in ('link', 'unlink'):
        fields, message = _okr_work_reference(request, workspace, data)
        if message:
            return message
        fields['result'] = result
        if action == 'link':
            WorkspaceStudioResultLink.objects.get_or_create(**fields)
        else:
            WorkspaceStudioResultLink.objects.filter(**fields).delete()
    else:
        return error('invalid_result_action', 400)
    return JsonResponse({'ok': True})


def _okr_work_reference(request, workspace, data):
    from .operating_models import OperatingMilestone
    from .workspace_studio_api import _task_for

    targets = {key: data.get(key) for key in ('area_id', 'task_id', 'project_id', 'milestone_id')}
    if any(type(value) is not int or not 0 < value < 2**63 for value in targets.values() if value is not None):
        return None, error('invalid_link', 400)
    area_id, task_id, project_id, milestone_id = targets.values()
    if sum(value is not None for value in (area_id, task_id, project_id)) != 1 or (milestone_id and not project_id):
        return None, error('invalid_link', 400)
    if area_id:
        if not OperatingProcess.objects.filter(pk=area_id, active=True, workspace=workspace).exists():
            return None, error('area_not_found', 404)
    elif task_id:
        _, task = _task_for(request, task_id)
        if not task or (task.project_id and not can_view(request.user, task.project)):
            return None, error('task_not_found', 404)
    else:
        project = _projects_for_workspace(workspace).filter(pk=project_id).first()
        if not project or not can_view(request.user, project):
            return None, error('project_not_found', 404)
        if milestone_id:
            milestone = OperatingMilestone.objects.filter(workspace=workspace, project=project, pk=milestone_id).exclude(
                status=WorkStatus.ARCHIVED).first()
            if not milestone or is_trashed(workspace, 'milestone', milestone_id) or not can_view(request.user, milestone):
                return None, error('milestone_not_found', 404)
    return targets, None


@require_http_methods(['POST', 'PATCH'])
@studio_access
@transaction.atomic
def studio_idea(request, workspace, idea_id=None):
    import json
    from .models import WorkspaceStudioIdea

    data = _body(request) or {}
    action = data.get('action')
    user = request.user
    admin = core_role(user, workspace) in ('owner', 'admin')
    if idea_id is None and request.method == 'POST' and action == 'create':
        response = _create_project(request, workspace, {
            'title': data.get('title'), 'description': data.get('body', ''), 'owner_id': user.pk,
            'start_date': timezone.localdate().isoformat(),
        }, private=True)
        if response.status_code != 201:
            return response
        project_id = json.loads(response.content)['id']
        entry = WorkspaceStudioIdea.objects.create(
            workspace=workspace, author=user, title=data['title'].strip(), body=data.get('body', '').strip(), project_id=project_id,
        )
        return JsonResponse({'ok': True, 'id': entry.pk, 'project_id': project_id}, status=201)
    if request.method != 'PATCH' or idea_id is None:
        return error('invalid_idea_action', 400)
    entry = WorkspaceStudioIdea.objects.select_for_update(of=('self',)).select_related('project', 'process').filter(
        workspace=workspace, pk=idea_id,
    ).first()
    if (not entry or not entry.project_id or is_trashed(workspace, 'idea', entry.pk)
            or is_trashed(workspace, 'project', entry.project_id) or not can_view(user, entry.project)):
        return error('idea_not_found', 404)
    if action != 'note':
        Workspace.objects.select_for_update().get(pk=workspace.pk)
    project = ResearchProject.objects.select_for_update(no_key=action == 'note').get(pk=entry.project_id)
    if action == 'note':
        from .platform_access import can_comment
        if not can_comment(user, project) or not _text(data.get('body'), 1600, True) or len(entry.notes) >= 300:
            return error('invalid_idea_note', 400)
        entry.notes.append({'author':str(user.pk), 'body':data['body'].strip(), 'at':timezone.now().isoformat()})
    elif action == 'edit' and not entry.promoted_at and not project.archived:
        if not (admin or entry.author_id == user.pk):
            return error('permission_denied', 403)
        if not _text(data.get('title'), 160, True) or not _text(data.get('body', ''), 6000):
            return error('invalid_idea_fields', 400)
        entry.title, entry.body = data['title'].strip(), data.get('body', '').strip()
        project.title, project.description = entry.title, entry.body
        project.save(update_fields=['title', 'description', 'updated_at'])
    elif action == 'refer' and not entry.referred_at and not project.archived:
        if not (admin or entry.author_id == user.pk):
            return error('permission_denied', 403)
        process_id = data.get('process_id')
        process = OperatingProcess.objects.filter(workspace=workspace, active=True, pk=process_id).first() if type(process_id) is int else None
        if not process or not process.owner_id or not WorkspaceMembership.objects.filter(workspace=workspace, user_id=process.owner_id).exists():
            return error('invalid_idea_destination', 400)
        ProjectMembership.objects.get_or_create(project=project, user_id=process.owner_id, defaults={'role':ProjectMembership.Role.EDITOR})
        entry.process, entry.referred_at = process, timezone.now()
    elif action == 'promote' and entry.referred_at and not entry.promoted_at and not project.archived:
        if not entry.process or not entry.process.owner_id or not (admin or user.pk == entry.process.owner_id) or not can_edit(user, project):
            return error('permission_denied', 403)
        if not _text(data.get('title'), 160, True):
            return error('invalid_project_fields', 400)
        title = data['title'].strip()
        if _projects_for_workspace(workspace).filter(title__iexact=title).exclude(pk=project.pk).exists():
            return error('project_name_exists', 409)
        lead = entry.process.owner_id
        if project.owner_id != lead:
            prior = ProjectMembership.objects.filter(project=project, user_id=project.owner_id, role=ProjectMembership.Role.OWNER).first()
            if prior:
                prior.role = ProjectMembership.Role.EDITOR
                prior.save(update_fields=['role'])
            ProjectMembership.objects.update_or_create(project=project, user_id=lead, defaults={'role':ProjectMembership.Role.OWNER})
        project.title, project.owner_id = title, lead
        project.save(update_fields=['title', 'owner', 'updated_at'])
        studio, _ = WorkspaceStudioProject.objects.get_or_create(project=project)
        studio.process = entry.process
        studio.revision += 1
        studio.save(update_fields=['process', 'revision'])
        entry.promoted_at = timezone.now()
    elif action == 'promote' and entry.promoted_at:
        return JsonResponse({'ok': True, 'id': entry.pk, 'project_id': entry.project_id})
    else:
        return error('invalid_idea_action', 400)
    entry.save()
    pending = studio_audit(project, user, 'studio_idea_note', project) if action == 'note' else False
    if action != 'note':
        _audit(project, user, f'studio_idea_{action}', project)
    if action == 'promote':
        queue_team_folder(project.pk)
    return JsonResponse({'ok': True, 'id': entry.pk, 'project_id': entry.project_id,
                         **({'canonical_sync': 'pending'} if pending else {})})


@require_http_methods(['POST'])
@studio_access
@transaction.atomic
def studio_review(request, workspace, project_id):
    from .canonical_task_outbox import queue_task_sync
    from .studio_storage import team_folder_pending
    from .workspace_studio_api import _predecessors
    from .studio_canvas import incomplete_project_handoff
    from .task_board_api import _log

    user = request.user
    data = _body(request) or {}
    if not _text(data.get('findings'), 1500, True):
        return error('review_findings_required', 400)
    project = _projects_for_workspace(workspace).filter(pk=project_id, archived=False).first()
    if not project or not can_view(user, project):
        return error('project_not_found', 404)
    rows = list(studio_scope.tasks(workspace).filter( project=project)
                .order_by('pk').select_for_update())
    Workspace.objects.select_for_update().get(pk=workspace.pk)
    layout = WorkspaceStudioCanvas.objects.select_for_update().filter(project=project).first()
    loop = next((entry for entry in layout.canvas.get('loops', []) if entry['id']==data.get('id')), None) if layout else None
    if not loop or type(data.get('revision')) is not int or data['revision'] != layout.revision:
        return error('canvas_changed_elsewhere', 409)
    by_id = {str(task.pk):task for task in rows}
    review = by_id.get(loop['from'])
    if not review or not can_edit(user, review) or review.status != WorkStatus.ACTIVE or loop['count'] >= loop['target']:
        return error('review_pass_unavailable', 409)
    parents = _predecessors(workspace, rows)
    if (any(status != WorkStatus.DONE for status in parents[review.pk].values())
            or incomplete_project_handoff(review) or review.checklist_items.filter(is_completed=False).exists()):
        return error('review_task_not_ready', 409)

    def walk(start, edges):
        pending, visited = [start], set()
        while pending:
            identity = pending.pop()
            if identity not in visited:
                visited.add(identity)
                pending.extend(edges.get(identity, []))
        return visited

    inward = {str(task_pk): [str(key) for key in parents[task_pk] if str(key) in by_id] for task_pk in parents}
    outward = {}
    for target, sources in inward.items():
        for source in sources:
            outward.setdefault(source, []).append(target)
    sequence = walk(loop['from'], inward) & walk(loop['to'], outward)
    if not sequence or any(
        not can_view(user, by_id[key]) or not can_edit(user, by_id[key])
        or by_id[key].workflow_state or by_id[key].workflow_position is not None
        or not by_id[key].studio_duration_days or by_id[key].status == WorkStatus.ARCHIVED for key in sequence
    ):
        return error('review_path_unavailable', 409)
    sync_pending = team_folder_pending(project.pk) or active(project)
    for key in sequence:
        item = by_id[key]
        item.status = WorkStatus.ACTIVE if key == loop['to'] else WorkStatus.READY
        item.completed_at = None
        with suppress():
            item.save(update_fields=['status','completed_at','updated_at'])
        if sync_pending:
            queue_task_sync(item)
        item.checklist_items.update(is_completed=False, completed_at=None, completed_by=None)
        _log(request,item,'studio_review_returned',{'review_task_id':review.pk})
    loop['count'] += 1
    layout.revision += 1
    layout.save(update_fields=['canvas','revision'])
    review.board_comments.create(author=user, body=f"Pass {loop['count']}/{loop['target']}\n{data['findings'].strip()}")
    return JsonResponse({'ok': True, 'task_id': int(loop['to']),
                         **({'canonical_sync': 'pending'} if sync_pending else {})})


@require_http_methods(['PATCH'])
@studio_access
@transaction.atomic
def studio_profile(request, workspace, user_id=None):
    from django.contrib.auth import get_user_model

    actor = request.user
    role = core_role(actor, workspace)
    data = _body(request) or {}
    if user_id is None:
        target = actor
        allowed = {'name','pronouns','gender','color','photo','timeZone','availability','handle','roleTitle'}
    else:
        if role not in ('owner', 'admin'):
            return error('permission_denied', 403)
        membership = WorkspaceMembership.objects.select_for_update().filter(workspace=workspace, user_id=user_id).select_related('user').first()
        if not membership:
            return error('member_not_found', 404)
        target = membership.user
        allowed = {'name','handle','roleTitle','color','role'}
        access = data.get('role')
        if access not in (None, 'admin', 'member'):
            return error('invalid_member_role', 400)
        displayed_role = 'admin' if membership.role == 'owner' else membership.role
        if access and displayed_role != access:
            if role != 'owner' or membership.role == 'owner' or target.pk == actor.pk:
                return error('permission_denied', 403)
            membership.role = access
            membership.save(update_fields=['role'])
    if set(data) - allowed:
        transaction.set_rollback(True)
        return error('invalid_profile', 400)
    lengths = {'name':80,'pronouns':40,'gender':60,'roleTitle':120,'handle':60,'timeZone':80}
    for key, limit in lengths.items():
        if key in data and not _text(data[key], limit, key in ('name','handle')):
            transaction.set_rollback(True)
            return error('invalid_profile', 400)
    if ('color' in data and (not isinstance(data['color'],str) or not re.fullmatch(r'#[a-fA-F0-9]{6}',data['color']))
            or ('handle' in data and not re.fullmatch(r'[a-z0-9-]+',data['handle']))):
        transaction.set_rollback(True)
        return error('invalid_profile', 400)
    if 'photo' in data and data['photo'] not in (None, ''):
        from base64 import b64decode
        from binascii import Error
        value = data['photo']
        if not _text(value, 256000) or not re.fullmatch(r'data:image/(?:png|jpeg|webp);base64,[A-Za-z0-9+/=]+',value):
            return error('invalid_profile_photo', 400)
        try:
            b64decode(value.split(',',1)[1], validate=True)
        except Error:
            return error('invalid_profile_photo', 400)
    if 'timeZone' in data:
        from zoneinfo import available_timezones
        if not isinstance(data['timeZone'], str) or data['timeZone'] not in available_timezones():
            transaction.set_rollback(True)
            return error('invalid_profile_timezone', 400)
    if 'availability' in data:
        schedule = data['availability']
        if isinstance(schedule, dict) and 'slots' in schedule:
            # Saturday through Friday, 48 half-hour cells per local day.
            if (set(schedule) != {'slots'} or not isinstance(schedule['slots'], str)
                    or not re.fullmatch(r'[AMBU]{336}', schedule['slots'])):
                return error('invalid_profile_availability', 400)
        elif (not isinstance(schedule, dict) or set(schedule) - {str(i) for i in range(7)}
                or any(not isinstance(value, dict) or set(value) - {'status','start','end'}
                       or value.get('status') not in ('available','maybe','busy','unspecified')
                       or not all(isinstance(value.get(key, ''), str) and (not value.get(key) or re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', value[key])) for key in ('start','end'))
                       for value in schedule.values())):
            transaction.set_rollback(True)
            return error('invalid_profile_availability', 400)
    get_user_model().objects.select_for_update().get(pk=target.pk)
    preferences, _ = WorkspaceStudioPreferences.objects.get_or_create(user=target)
    preferences.profile = {**preferences.profile, **{key:value for key,value in data.items() if key!='role'}}
    preferences.save(update_fields=['profile'])
    return JsonResponse({'ok': True})


def studio_template_data(template, version=None):
    snapshot = version or template
    number = version.number if version else template.revision
    return {
        **snapshot.snapshot, 'id': f'saved-{template.pk}-r{number}', 'templateId': template.pk,
        'name': template.name, 'description': snapshot.description, 'revision': number,
        'latestRevision': template.revision,
    }


@require_http_methods(['GET'])
@studio_access
def studio_template_version(request, workspace, template_id, number):
    from .models import WorkspaceStudioTemplate

    template = WorkspaceStudioTemplate.objects.filter(workspace=workspace, author=request.user, pk=template_id).first()
    if not template or is_trashed(workspace, 'template', template.pk):
        return error('template_not_found', 404)
    version = None if number == template.revision else template.past_revisions.filter(number=number).first()
    if not version and number != template.revision:
        return error('template_not_found', 404)
    return JsonResponse({'ok': True, 'template': studio_template_data(template, version)})


@require_http_methods(['POST'])
@studio_access
@transaction.atomic
def studio_template(request, workspace):
    from .models import WorkspaceStudioTemplate
    from .workspace_studio_api import _predecessors

    data = _body(request) or {}
    user = request.user
    from django.core.exceptions import ValidationError
    from .workflow_portable import SCHEMA, document_fits, validate_portable_workflow, portable_ids

    action = data.get('action')
    from .workflow_portable import v2_document, v2_snapshot
    if action in ('preview_workflow_replacement', 'replace_workflow'):
        from . import operating_api
        document = data.get('document')
        try:
            snapshot = v2_snapshot(document)
        except (ValidationError, TypeError, ValueError, KeyError, AttributeError, RecursionError):
            return error('invalid_workflow_document', 400)
        project_id = data.get('project_id')
        if type(project_id) is not int:
            return error('invalid_project', 400)
        # Keep nullable profile and canvas joins out of the PostgreSQL locking query.
        project = (_projects_for_workspace(workspace).select_related(None)
                   .select_for_update(of=('self',)).filter(pk=project_id, archived=False).first())
        if not operating_api._editable(request, workspace) or not _project_scope(user, workspace, project):
            return error('project_not_found', 404)
        layout, _ = WorkspaceStudioCanvas.objects.select_for_update().get_or_create(
            project=project, defaults={'canvas': {'start_date': timezone.localdate().isoformat()}},
        )
        plan = _replacement_plan(project, snapshot, layout, workspace, user, document)
        if plan.get('error'):
            return error(plan['error'], 409)
        if action == 'preview_workflow_replacement':
            return JsonResponse({
                'ok': True, 'project_id': project.pk, 'canvas_revision': layout.revision,
                'fingerprint': plan['fingerprint'], 'preview': plan['preview'],
            })
        if data.get('confirm') is not True:
            return error('workflow_replacement_confirmation_required', 400)
        if type(data.get('canvas_revision')) is not int or data['canvas_revision'] != layout.revision:
            return error('workflow_replacement_changed', 409)
        if not isinstance(data.get('fingerprint'), str) or data['fingerprint'] != plan['fingerprint']:
            return error('workflow_replacement_changed', 409)
        if any(row.workflow_position is not None for row in plan['removed']):
            return error('workflow_replacement_unarchivable', 409)
        try:
            if document['name'].strip() != project.title and _projects_for_workspace(workspace).filter(
                title__iexact=document['name'].strip(),
            ).exclude(pk=project.pk).exists():
                return error('project_name_exists', 409)
            title = document['name'].strip()
            description = document.get('description', '').strip()
            if (project.title, project.description) != (title, description):
                project.title, project.description = title, description
                # A changed root still uses the canonical journal. Avoid a
                # native write when replacing only the workflow graph.
                project.save(update_fields=['title', 'description', 'updated_at'])
            from .studio_storage import team_folder_pending
            # Adoption clears its marker only once canonical storage is
            # enabled. The established durable task/audit queues cover both states.
            sync_pending = team_folder_pending(project.pk) or active(project)
            with suppress() if sync_pending else nullcontext():
                result = _apply_workflow_replacement(workspace, project, user, snapshot, plan, layout,
                                                     sync_pending=sync_pending)
        except (ValidationError, ValueError, KeyError, TypeError, RecursionError):
            transaction.set_rollback(True)
            return error('workflow_replacement_failed', 409)
        return JsonResponse({'ok': True, 'project_id': project.pk, **result})
    if action == 'import_workflow':
        from . import operating_api
        process_id = data.get('process_id')
        if type(process_id) is not int or not operating_api._editable(request, workspace):
            return error('permission_denied', 403)
        Workspace.objects.select_for_update().get(pk=workspace.pk)
        area = OperatingProcess.objects.select_for_update().filter(workspace=workspace, active=True, pk=process_id).first()
        if not area or (area.owner_id != user.pk and core_role(user, workspace) not in ('owner', 'admin')):
            return error('permission_denied', 403)
        document = data.get('document')
        try:
            snapshot = v2_snapshot(document)
        except (ValidationError, TypeError, ValueError, KeyError, AttributeError, RecursionError):
            return error('invalid_workflow_document', 400)
        return _create_project(request, workspace, {
            'title': document['name'], 'description': document.get('description',''), 'owner_id': user.pk,
            'process_id': process_id, 'start_date': timezone.localdate().isoformat(),
        }, workflow_snapshot=snapshot)
    v2 = action == 'export_markdown' and 'name' not in data
    if v2:
        data['name'] = 'Workflow'
    if action == 'import_markdown':
        if core_role(user, workspace) not in ('owner','admin'):
            return error('permission_denied', 403)
        document = data.get('document')
        if (not isinstance(document, dict) or set(document) != {'schema', 'name', 'description', 'workflow'}
                or document['schema'] != SCHEMA or not document_fits(document)
                or not _text(document['name'], 120, True) or not _text(document['description'], 1600)):
            return error('invalid_workflow_document', 400)
        try:
            snapshot = portable_ids(validate_portable_workflow(document['workflow']))
        except ValidationError:
            return error('invalid_workflow_document', 400)
        template, created = WorkspaceStudioTemplate.objects.get_or_create(
            workspace=workspace, author=user, name=document['name'].strip(),
            defaults={'description': document['description'], 'snapshot': snapshot},
        )
        if not created:
            return error('template_name_exists', 409)
        return JsonResponse({'ok': True, 'id': f'saved-{template.pk}-r1'}, status=201)
    if action not in (None, 'export_markdown'):
        return error('invalid_workflow_document', 400)
    template_id = data.get('template_id')
    if action == 'export_markdown' and (template_id is not None or not _text(data.get('name'), 120, True)):
        return error('invalid_workflow_document', 400)
    if (template_id is None and not _text(data.get('name'), 120, True)) or not _text(data.get('description', ''), 1600):
        return error('invalid_workflow_template', 400)
    template = None
    if template_id is not None:
        if type(template_id) is not int or type(data.get('expected_revision')) is not int:
            return error('invalid_workflow_template', 400)
        template = WorkspaceStudioTemplate.objects.select_for_update().filter(
            workspace=workspace, author=user, pk=template_id,
        ).first()
        if not template or is_trashed(workspace, 'template', template.pk):
            return error('template_not_found', 404)
        if data['expected_revision'] != template.revision:
            return error('template_revision_conflict', 409)
    project_id = data.get('project_id')
    if type(project_id) is not int:
        return error('invalid_project', 400)
    project = _projects_for_workspace(workspace).filter(pk=project_id, archived=False).first()
    if not _project_scope(user, workspace, project):
        return error('project_not_found', 404)
    if action is None and project.owner_id != user.pk and core_role(user, workspace) not in ('owner', 'admin'):
        return error('permission_denied', 403)
    candidates = list(exclude_trashed(studio_scope.tasks(workspace).filter(project=project), workspace, 'task').exclude(
        status=WorkStatus.ARCHIVED).select_related('project','workspace').prefetch_related(
            'checklist_items',
        ).order_by('board_order','pk'))
    with access_batch(user, candidates):
        rows = [task for task in candidates if can_view(user, task)
                and getattr(policy_for(task), 'visibility', None) not in ('private', 'specific')]
    if v2 or action is None:
        rows = [r for r in rows if r.status != WorkStatus.DRAFT]
    if not v2 and action == 'export_markdown' and len(rows) != len(candidates):
        return error('workflow_export_restricted_tasks', 409)
    if not rows and action == 'export_markdown':
        return error('workflow_export_empty', 400)
    if not 1 <= len(rows) <= 120:
        return error('invalid_workflow_template_size', 400)
    ids = {str(task.pk) for task in rows}
    predecessors = _predecessors(workspace, rows)
    canvas = getattr(project, 'studio_layout', None)
    canvas = canvas.canvas if canvas else {}
    positions = canvas.get('positions', {})
    groups = [group for group in canvas.get('groups', []) if set(group['members']) <= ids]
    frames = canvas.get('frames', [])
    shapes = ids | {f"frame:{frame['id']}" for frame in frames} | {f"group:{group['id']}" for group in groups}
    trash_checklist = {int(pk) for pk in WorkspaceStudioTrash.objects.filter(workspace=workspace, kind='checklist')
                       .values_list('object_id', flat=True)}
    snapshot = {
        'tasks': [{'id':str(task.pk),'title':task.title,'description':task.description,'icon':'circle',
                   'durationDays':task.studio_duration_days,'dod':[task.definition_of_done],
                   'checklist':[item.title for item in task.checklist_items.all() if item.pk not in trash_checklist],
                   'importance':5,'idea':task.status==WorkStatus.DRAFT,
                   **positions.get(str(task.pk),{'x':100,'y':100})} for task in rows],
        'edges': [[str(source),str(target)] for target,sources in predecessors.items()
                  for source in sources if str(source) in ids],
        'groups': groups,
        'frames': frames,
        'layoutArrows': [arrow for arrow in canvas.get('arrows', []) if {arrow['from'], arrow['to']} <= shapes],
        'loops': [{**loop,'count':0} for loop in canvas.get('loops',[]) if {loop['from'],loop['to']} <= ids],
    }
    if v2:
        try:
            return JsonResponse({'ok': True, 'document': v2_document(project, rows, snapshot, canvas)})
        except (ValidationError, KeyError, TypeError, AttributeError):
            return error('invalid_workflow_document', 400)
    if action is None:
        snapshot['labels'] = [[a,b,canvas['arrow_labels'][f'dependency:{a}/{b}']] for a,b in snapshot['edges']
                              if f'dependency:{a}/{b}' in canvas.get('arrow_labels', {})]
    if action == 'export_markdown':
        # Do not silently omit linked projects or cross-project prerequisites.
        if canvas.get('nodes') or canvas.get('handoffs') or any(
            str(source) not in ids for sources in predecessors.values() for source in sources
        ):
            return error('workflow_export_external_links', 409)
        for item, task in zip(snapshot['tasks'], rows):
            item['importance'] = {'p0': 9, 'p1': 7, 'p2': 5, 'p3': 2}.get(task.priority, 5)
        document = {'schema': SCHEMA, 'name': data['name'].strip(),
                    'description': data.get('description', '').strip(), 'workflow': snapshot}
        try:
            validate_portable_workflow(snapshot)
        except ValidationError:
            return error('invalid_workflow_document', 400)
        document['workflow'] = portable_ids(snapshot)
        if not document_fits(document):
            return error('invalid_workflow_document', 400)
        return JsonResponse({'ok': True, 'document': document})
    description = data.get('description', '').strip()
    if template:
        if template.snapshot != snapshot or template.description != description:
            template.past_revisions.create(number=template.revision, description=template.description, snapshot=template.snapshot)
            template.revision += 1
            template.description = description
            template.snapshot = snapshot
            template.save(update_fields=['revision', 'description', 'snapshot'])
        return JsonResponse({'ok': True, 'id': f'saved-{template.pk}-r{template.revision}'})
    template, created = WorkspaceStudioTemplate.objects.get_or_create(
        workspace=workspace, author=user, name=data['name'].strip(),
        defaults={'description': description, 'snapshot': snapshot},
    )
    if not created:
        return error('template_name_exists', 409)
    return JsonResponse({'ok': True, 'id': f'saved-{template.pk}-r1'}, status=201)


def _materialize_template(workspace, project, author, template, duration):
    if type(duration) is not int or not 1 <= duration <= 3650:
        return False
    if not isinstance(template, str):
        return False
    saved = re.fullmatch(r'saved-(\d{1,18})(?:-r(\d{1,9}))?', template)
    if saved:
        from .models import WorkspaceStudioTemplate
        stored = WorkspaceStudioTemplate.objects.filter(pk=saved[1],workspace=workspace,author=author).first()
        if not stored or is_trashed(workspace, 'template', stored.pk):
            return False
        number = int(saved[2]) if saved[2] else stored.revision
        if number == stored.revision:
            snapshot = stored.snapshot
        else:
            version = stored.past_revisions.filter(number=number).first()
            if not version:
                return False
            snapshot = version.snapshot
    elif template in project_template_catalog():
        snapshot = project_template_catalog()[template]
    else:
        from .task_workflows import TEMPLATES
        definition = TEMPLATES.get(template)
        if not definition or not definition['steps']:
            return False
        steps = definition['steps']
        snapshot = {'tasks':[{'id':str(i),'title':step,'dod':[step]} for i,step in enumerate(steps)],
                    'edges':[[str(i),str(i+1)] for i in range(len(steps)-1)],'frames':[],'groups':[],'loops':[]}
    return _apply_snapshot(workspace, project, author, snapshot, duration)


def _apply_snapshot(workspace, project, author, snapshot, duration):
    from .operating_models import OperatingTaskPredecessor
    by_id = {}
    for item in snapshot['tasks']:
        importance = item.get('importance', 5)
        priority = 'p0' if importance >= 9 else 'p1' if importance >= 7 else 'p2' if importance >= 4 else 'p3'
        task = OperatingTask.objects.create(
            workspace=workspace, project=project, owner_id=project.owner_id, title=item['title'],
            description=item.get('description',''), priority=priority, due_date=item.get('due'),
            source_metadata={
                'studio_workflow_id': item.get('id'),
                **({'studio_schedule': {'start_date': item['start']}} if item.get('start') else {}),
            },
            definition_of_done='\n'.join(item.get('dod') or item.get('checklist') or [item['title']]),
            status=WorkStatus.DRAFT if item.get('idea') else WorkStatus.READY, studio_duration_days=item.get('durationDays') or duration,
        )
        by_id[item['id']] = task
        for position, title in enumerate(item.get('checklist',[]), start=1):
            task.checklist_items.create(title=title,position=position,created_by=author)
    for source,target in snapshot['edges']:
        OperatingTaskPredecessor.objects.create(task=by_id[target],predecessor=by_id[source])
    canvas = project.studio_layout
    def remap(shape):
        return str(by_id[shape].pk) if shape in by_id else shape

    if 'mode' in snapshot:
        canvas.canvas.update(deadline_mode=snapshot['mode'],deadline=snapshot['deadline'])
    if snapshot.get('labels') or snapshot.get('loop_labels'):
        canvas.canvas['arrow_labels'] = {**snapshot.get('loop_labels',{}), **{
            f'dependency:{remap(a)}/{remap(b)}': name for a,b,name in snapshot.get('labels', [])}}
    canvas.canvas.update({
        'positions': {str(by_id[item['id']].pk):{'x':item['x'],'y':item['y']} for item in snapshot['tasks'] if 'x' in item},
        'frames':snapshot['frames'],
        'groups':[{**group,'members':[str(by_id[member].pk) for member in group['members']]} for group in snapshot['groups']],
        'arrows': [{**arrow, 'from': remap(arrow['from']), 'to': remap(arrow['to'])} for arrow in snapshot.get('layoutArrows', [])],
        'loops':[{**loop,'from':str(by_id[loop['from']].pk),'to':str(by_id[loop['to']].pk)} for loop in snapshot['loops']],
    })
    canvas.save(update_fields=['canvas'])
    return True


def _workflow_import_key(task):
    metadata = task.source_metadata if isinstance(task.source_metadata, dict) else {}
    value = metadata.get('studio_workflow_id')
    return value if isinstance(value, str) and re.fullmatch(r'[a-z0-9][a-z0-9-]{0,63}', value) else f'step-{task.pk}'


def _replacement_rows(project, workspace):
    tasks = exclude_trashed(studio_scope.tasks(workspace).filter(project=project), workspace, 'task')
    return list(tasks.select_for_update(of=('self',)).exclude(status=WorkStatus.ARCHIVED).select_related('project').prefetch_related('checklist_items').order_by('board_order', 'pk'))


def _replacement_fingerprint(project, rows, layout, document):
    from .operating_models import OperatingTaskPredecessor
    additional = sorted(OperatingTaskPredecessor.objects.filter(
        task__project=project, predecessor__project=project,
    ).values_list('task_id', 'predecessor_id'))
    primary = sorted(OperatingTask.objects.filter(project=project, dependency__project=project)
                     .values_list('pk', 'dependency_id'))
    payload = {
        'project': project.pk,
        'document': document,
        'project_updated_at': project.updated_at.isoformat(),
        'canvas_revision': layout.revision,
        'tasks': [
            [row.pk, row.updated_at.isoformat(), _workflow_import_key(row), row.title, row.status,
             [[check.pk, check.updated_at.isoformat(), check.title, check.is_completed, check.assigned_to_id]
              for check in row.checklist_items.all()]]
            for row in rows
        ],
        'additional_edges': additional,
        'primary_edges': primary,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _replacement_plan(project, snapshot, layout, workspace, user, document):
    rows = _replacement_rows(project, workspace)
    # A portable export omits restricted work. Never treat it as removed or expose it in the diff.
    with access_batch(user, rows):
        if any(not can_view(user, row) or not can_edit(user, row)
               or getattr(policy_for(row), 'visibility', None) in ('private', 'specific') for row in rows):
            return {'error': 'workflow_review_scope_required'}
    existing = {}
    duplicate_existing = []
    for row in rows:
        key = _workflow_import_key(row)
        if key in existing:
            duplicate_existing.append(key)
        existing[key] = row
    imported = {item['id']: item for item in snapshot['tasks']}
    matched = {key: existing[key] for key in imported if key in existing}
    added = [item for key, item in imported.items() if key not in matched]
    removed = [row for key, row in existing.items() if key not in imported]
    if duplicate_existing:
        return {'error': 'workflow_replacement_duplicate_ids', 'duplicate_ids': sorted(set(duplicate_existing))}
    by_key = {key: matched[key] for key in matched}
    updates = []
    for item in snapshot['tasks']:
        row = by_key.get(item['id'])
        if not row:
            continue
        priority = 'p0' if item.get('importance', 5) >= 9 else 'p1' if item.get('importance', 5) >= 7 else 'p2' if item.get('importance', 5) >= 4 else 'p3'
        fields = {}
        if row.title != item['title']:
            fields['title'] = {'from': row.title, 'to': item['title']}
        if row.description != item.get('description', ''):
            fields['description'] = {'from': row.description, 'to': item.get('description', '')}
        if row.priority != priority:
            fields['priority'] = {'from': row.priority, 'to': priority}
        due = item.get('due')
        if row.due_date != due:
            fields['due'] = {'from': row.due_date.isoformat() if row.due_date else None, 'to': due.isoformat() if due else None}
        incoming_checks = item.get('checklist', [])
        current_checks = [check.title for check in row.checklist_items.all()]
        if current_checks != incoming_checks:
            fields['checklist'] = {'from': current_checks, 'to': incoming_checks}
        incoming_dod = '\n'.join(item.get('dod') or [item['title']])
        if row.definition_of_done != incoming_dod:
            fields['definitionOfDone'] = {'from': row.definition_of_done, 'to': incoming_dod}
        if fields:
            updates.append({'id': row.pk, 'workflow_id': item['id'], 'changes': fields})
    current_edges = set()
    from .operating_models import OperatingTaskPredecessor
    for target, predecessor in OperatingTaskPredecessor.objects.filter(
        task__project=project, predecessor__project=project,
    ).values_list('task_id', 'predecessor_id'):
        current_edges.add((target, predecessor))
    current_edges.update(
        (target, predecessor) for target, predecessor in OperatingTask.objects.filter(
            project=project, dependency__project=project,
        ).values_list('pk', 'dependency_id')
    )
    edge_changes = []
    desired_edges = set()
    for source_key, target_key in snapshot['edges']:
        source_row = by_key.get(source_key)
        target_row = by_key.get(target_key)
        if source_row and target_row:
            desired_edges.add((target_row.pk, source_row.pk))
    for target_id, predecessor_id in sorted(desired_edges - current_edges):
        edge_changes.append({'action': 'add', 'from': predecessor_id, 'to': target_id})
    for target_id, predecessor_id in sorted(current_edges - desired_edges):
        edge_changes.append({'action': 'remove', 'from': predecessor_id, 'to': target_id})
    external = []
    for row in removed:
        primary_external = row.dependency_id and OperatingTask.objects.filter(pk=row.dependency_id).exclude(project=project).exists()
        incoming_external = OperatingTaskPredecessor.objects.filter(task=row).exclude(predecessor__project=project).exists()
        outgoing_external = OperatingTaskPredecessor.objects.filter(predecessor=row).exclude(task__project=project).exists()
        if primary_external or incoming_external or outgoing_external:
            external.append({'id': row.pk, 'title': row.title, 'relationships': {
                'primary': bool(primary_external), 'incoming': bool(incoming_external), 'outgoing': bool(outgoing_external),
            }})
    preview = {
        'added': [{'workflow_id': item['id'], 'title': item['title']} for item in added],
        'updated': updates,
        'removed': [{'id': row.pk, 'title': row.title, 'archive': row.workflow_position is None} for row in removed],
        'dependencies': edge_changes,
        'sections': {'from': len((layout.canvas or {}).get('frames', [])), 'to': len(snapshot.get('frames', []))},
        'parallel': {'from': len((layout.canvas or {}).get('groups', [])), 'to': len(snapshot.get('groups', []))},
        'checklists': sum(1 for entry in updates if 'checklist' in entry['changes']),
        'externalRelationships': external,
        'reviewLoops': {'from': len((layout.canvas or {}).get('loops', [])), 'to': len(snapshot.get('loops', []))},
    }
    return {
        'rows': rows, 'existing': existing, 'matched': matched, 'added': added, 'removed': removed,
        'preview': preview, 'fingerprint': _replacement_fingerprint(project, rows, layout, document),
    }


def _apply_workflow_replacement(workspace, project, author, snapshot, plan, layout, *, sync_pending=False):
    from .operating_models import OperatingTaskPredecessor, OperatingTaskChecklistItem
    by_key = dict(plan['matched'])
    new_tasks = []
    for item in snapshot['tasks']:
        priority = 'p0' if item.get('importance', 5) >= 9 else 'p1' if item.get('importance', 5) >= 7 else 'p2' if item.get('importance', 5) >= 4 else 'p3'
        task = by_key.get(item['id'])
        if task is None:
            task = OperatingTask.objects.create(
                workspace=workspace, project=project, owner_id=project.owner_id, title=item['title'],
                description=item.get('description', ''), priority=priority, due_date=item.get('due'),
                source_metadata={'studio_workflow_id': item['id'],
                                 **({'studio_schedule': {'start_date': item['start']}} if item.get('start') else {})},
                definition_of_done='\n'.join(item.get('dod') or [item['title']]),
                status=WorkStatus.DRAFT if item.get('idea') else WorkStatus.READY,
                studio_duration_days=item.get('durationDays'),
            )
            by_key[item['id']] = task
            new_tasks.append(task)
        else:
            metadata = dict(task.source_metadata or {})
            metadata['studio_workflow_id'] = item['id']
            if item.get('start'):
                metadata['studio_schedule'] = {'start_date': item['start']}
            else:
                metadata.pop('studio_schedule', None)
            task.title = item['title']
            task.description = item.get('description', '')
            task.priority = priority
            task.due_date = item.get('due')
            task.definition_of_done = '\n'.join(item.get('dod') or [item['title']])
            task.studio_duration_days = item.get('durationDays')
            task.source_metadata = metadata
            task.save(update_fields=['title', 'description', 'priority', 'due_date', 'definition_of_done', 'studio_duration_days', 'source_metadata'])
        checks = list(task.checklist_items.all().order_by('position', 'pk'))
        incoming = item.get('checklist', [])
        for index, title in enumerate(incoming):
            if index < len(checks):
                if checks[index].title != title:
                    checks[index].title = title
                    checks[index].save(update_fields=['title'])
            else:
                OperatingTaskChecklistItem.objects.create(task=task, title=title, position=index + 1, created_by=author)
        if len(checks) > len(incoming):
            OperatingTaskChecklistItem.objects.filter(pk__in=[check.pk for check in checks[len(incoming):]]).delete()
    for row in plan['removed']:
        if row.workflow_position is not None:
            raise ValueError('workflow_replacement_unarchivable')
        row.status = WorkStatus.ARCHIVED
        row.save(update_fields=['status'])
    all_project_tasks = [*by_key.values()]
    project_ids = {task.pk for task in all_project_tasks}
    OperatingTaskPredecessor.objects.filter(task_id__in=project_ids, predecessor_id__in=project_ids).delete()
    OperatingTask.objects.filter(pk__in=project_ids, dependency__project=project).update(dependency=None)
    for source_key, target_key in snapshot['edges']:
        OperatingTaskPredecessor.objects.create(task=by_key[target_key], predecessor=by_key[source_key])
    current = dict(layout.canvas or {})
    mapped = {key: str(task.pk) for key, task in by_key.items()}
    current['positions'] = {mapped[item['id']]: {'x': item['x'], 'y': item['y']} for item in snapshot['tasks'] if 'x' in item}
    current['frames'] = snapshot.get('frames', [])
    current['groups'] = [{**group, 'members': [mapped[key] for key in group['members']]} for group in snapshot.get('groups', [])]
    current['arrows'] = [{**arrow, 'from': mapped.get(arrow['from'], arrow['from']), 'to': mapped.get(arrow['to'], arrow['to'])} for arrow in snapshot.get('layoutArrows', [])]
    current['loops'] = [{**loop, 'from': mapped[loop['from']], 'to': mapped[loop['to']]} for loop in snapshot.get('loops', [])]
    current['arrow_labels'] = {
        **{f'dependency:{mapped[a]}/{mapped[b]}': name for a, b, name in snapshot.get('labels', [])},
        **snapshot.get('loop_labels', {}),
    }
    layout.canvas = current
    layout.revision += 1
    layout.save(update_fields=['canvas', 'revision'])
    event = _audit(project, author, 'studio_workflow_replaced', project,
                   added=[task.pk for task in new_tasks], updated=[entry['id'] for entry in plan['preview']['updated']],
                   archived=[row.pk for row in plan['removed']], fingerprint=plan['fingerprint'])
    if sync_pending:
        from .canonical_task_outbox import queue_task_sync
        # The task records, dependency graph, canvas, activity and durable
        # synchronization witnesses commit together. Never perform a project-
        # wide series of native file writes in the HTTP request.
        for task in (*by_key.values(), *plan['removed']):
            queue_task_sync(task)
        queue_studio_export(event)
    return {'revision': layout.revision, 'added': [task.pk for task in new_tasks],
            'archived': [row.pk for row in plan['removed']],
            **({'canonical_sync': 'pending'} if sync_pending else {})}


def visible_agenda(entries, allowed):
    # Keep indices stable for check/edit actions even when a link is restricted.
    return [{k: v for k, v in entry.items() if k != 'ref' or allowed(v)} for entry in entries]


def meeting_records(workspace, project_ids, task_ids, idea_ids):
    from .models import WorkspaceStudioMeetingSeries
    from .operating_models import OperatingMeeting

    def references(refs):
        allowed = {'task':task_ids, 'workflow':project_ids, 'idea':idea_ids}
        return [ref for ref in refs if int(ref.split(':')[1]) in allowed.get(ref.split(':')[0], ())]

    live_series = list(exclude_trashed(
        WorkspaceStudioMeetingSeries.objects.filter(first__workspace=workspace), workspace, 'series',
    ))
    series_ids = {row.pk for row in live_series}
    meetings = (exclude_trashed(OperatingMeeting.objects.filter(workspace=workspace), workspace, 'meeting')
                .exclude(studio_google_event__sync_error='google_event_not_shared')
                .select_related('studio_details', 'studio_google_event'))
    from .studio_scope import areas
    active = set(areas(workspace).values_list('pk', flat=True))
    result = []
    for meeting in meetings:
        if meeting.process_id and meeting.process_id not in active:
            continue
        details = getattr(meeting, 'studio_details', None)
        external = getattr(meeting, 'studio_google_event', None)
        series_id = details.series_id if details and details.series_id in series_ids else None
        studio_key = (f'weekly:{series_id}:{details.slot.isoformat()}'
                      if series_id and details.slot else str(meeting.pk))
        result.append({
            'id':studio_key, 'real_id':meeting.pk, 'title':meeting.title, 'scheduled_for':meeting.scheduled_for,
            'duration_minutes':meeting.duration_minutes, 'owner':{'id':meeting.owner_id},
            'participant_ids':details.participant_ids if details else [],
            'google': {'meet_url':external.meet_url, 'cancelled':external.cancelled,
                       'all_day':external.all_day, 'recurring':external.recurring,
                       'sync_error':external.sync_error} if external else None,
            'notes':meeting.notes, 'decisions':meeting.decisions, 'process_id':meeting.process_id,
            'status':meeting.status, 'seriesId':str(series_id) if series_id else '',
            'agenda': visible_agenda(details.agenda, lambda ref: references([ref])) if details else [],
            'refs':references(details.references) if details else [],
            'followups':references(details.followups) if details else [], 'pinnedNote':bool(details and details.pinned),
        })
    excluded_slots = {}
    if series_ids:
        from .models import WorkspaceStudioMeetingDetails
        from django.db.models import CharField, Exists, OuterRef
        from django.db.models.functions import Cast

        removed = WorkspaceStudioTrash.objects.filter(
            workspace=workspace, kind='meeting', object_id=Cast(OuterRef('meeting_id'), output_field=CharField()),
        )
        for series_id, slot in WorkspaceStudioMeetingDetails.objects.filter(
                series_id__in=series_ids, slot__isnull=False).filter(Exists(removed)).values_list('series_id', 'slot'):
            excluded_slots.setdefault(series_id, []).append(slot.isoformat())
    series = [
        {'id':str(row.pk),'firstId':f'weekly:{row.pk}:{row.start.isoformat()}','start':row.start.isoformat(),
         'endDate':row.end.isoformat() if row.end else '', **row.defaults,
         'refs':references(row.defaults.get('refs', [])), 'excluded_dates':excluded_slots.get(row.pk, [])}
        for row in live_series
    ]
    return result, series


@require_http_methods(['PATCH'])
@studio_access
@transaction.atomic
def studio_meeting_series(request, workspace, series_id):
    from .models import WorkspaceStudioMeetingSeries

    series = WorkspaceStudioMeetingSeries.objects.select_for_update().filter(pk=series_id,first__workspace=workspace).first()
    if not series or is_trashed(workspace, 'series', series.pk):
        return error('series_not_found', 404)
    if int(series.defaults['owner']) != request.user.pk and core_role(request.user, workspace) not in ('admin','owner'):
        return error('permission_denied',403)
    payload = _body(request) or {}
    raw = payload.get('end_date')
    try:
        end = date.fromisoformat(raw) if raw else None
        original = payload.get('original_end_date')
        original_end = date.fromisoformat(original) if original else None
    except (ValueError, TypeError):
        return error('invalid_series_end',400)
    if end and end < series.start:
        return error('invalid_series_end',400)
    if 'original_end_date' in payload and series.end != original_end:
        if end == original_end or end == series.end:
            return JsonResponse({'ok': True})
        return error('meeting_series_changed', 409)
    series.end=end
    series.save(update_fields=['end'])
    return JsonResponse({'ok':True})


def studio_meeting_record(workspace, key):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from .models import WorkspaceStudioMeetingDetails, WorkspaceStudioMeetingSeries
    from .operating_models import OperatingMeeting

    if str(key).isdecimal():
        return exclude_trashed(OperatingMeeting.objects.select_for_update().filter(workspace=workspace,pk=key),
                               workspace, 'meeting').first()
    match = re.fullmatch(r'weekly:(\d+):(\d{4}-\d{2}-\d{2})',str(key))
    if not match:
        return None
    try:
        slot = date.fromisoformat(match[2])
    except ValueError:
        return None
    series = WorkspaceStudioMeetingSeries.objects.select_for_update().filter(pk=match[1],first__workspace=workspace).first()
    if not series or is_trashed(workspace, 'series', series.pk):
        return None
    entry = WorkspaceStudioMeetingDetails.objects.filter(series=series,slot=slot).first()
    if entry:
        return exclude_trashed(OperatingMeeting.objects.select_for_update().filter(workspace=workspace, pk=entry.meeting_id),
                               workspace, 'meeting').first()
    if (slot < series.start or (slot-series.start).days % 7 or (series.end and slot > series.end)
            or (series.defaults.get('retired_from') and match[2] >= series.defaults['retired_from'])):
        return None
    defaults = series.defaults
    moment = datetime.fromisoformat(f"{slot.isoformat()}T{defaults['time']}").replace(tzinfo=ZoneInfo('Asia/Tehran'))
    meeting = OperatingMeeting.objects.create(
        workspace=workspace, owner_id=int(defaults['owner']), title=defaults['title'],
        scheduled_for=moment, duration_minutes=defaults['duration'], kind=OperatingMeeting.Kind.WEEKLY,
    )
    agenda_authors = defaults.get('agenda_authors', {})
    WorkspaceStudioMeetingDetails.objects.create(
        meeting=meeting, series=series, slot=slot,
        agenda=[{'text':text,'done':False, **agenda_authors.get(text, {})} for text in defaults['agenda']],
        references=defaults['refs'], participant_ids=defaults.get('participant_ids', []),
    )
    return meeting


def meeting_visible_reference(workspace, user, ref):
    from .models import WorkspaceStudioIdea

    match = re.fullmatch(r'(task|workflow|idea):(\d+)',ref) if isinstance(ref,str) else None
    if not match:
        return False
    kind, identity = match.groups()
    if kind == 'task':
        item = exclude_trashed(studio_scope.tasks(workspace).filter(pk=identity), workspace, 'task').first()
        return bool(item and can_view(user,item) and (not item.project_id or can_view(user,item.project)))
    if kind == 'idea':
        idea = exclude_trashed(WorkspaceStudioIdea.objects.filter(workspace=workspace,pk=identity),
                               workspace, 'idea').select_related('project').first()
        return bool(idea and idea.project and can_view(user,idea.project))
    project = _projects_for_workspace(workspace).filter(pk=identity).first()
    return bool(project and can_view(user,project))
