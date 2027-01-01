"""Studio membership narrows, but never grants, access."""
from .operating_models import OperatingProcess, OperatingTask, OperatingTaskConsolidation, WorkStatus
from .workspace_studio_trash_models import exclude_trashed


def areas(workspace):
    return exclude_trashed(OperatingProcess.objects.filter(workspace=workspace, active=True), workspace, 'area')


def candidates(workspace):
    from .models import ResearchProject
    from .platform_models import WorkspaceProfile
    from .platform_runtime_v3 import _canonical_workspace
    research = _canonical_workspace(WorkspaceProfile.Purpose.RESEARCH, workspace.organization)
    projects = ResearchProject.objects.filter(
        workspace_id__in=[workspace.pk, research.pk] if research else [workspace.pk],
    ).select_related('workspace', 'platform_profile', 'owner', 'studio_layout', 'studio_project')
    return projects


def projects(workspace, *, archived=False):
    rows = exclude_trashed(candidates(workspace), workspace, 'project')
    return rows.filter(archived=archived, studio_project__process__in=areas(workspace))


def tasks(workspace):
    rows = OperatingTask.objects.filter(workspace=workspace, project__in=projects(workspace))
    return exclude_trashed(rows, workspace, 'task').exclude(status=WorkStatus.ARCHIVED).exclude(
        pk__in=OperatingTaskConsolidation.objects.values('source_id'))


def eligible_notice(task):
    from .platform_models import WorkspaceProfile
    if not WorkspaceProfile.objects.filter(workspace_id=task.workspace_id, purpose=WorkspaceProfile.Purpose.CORE).exists():
        return True
    return tasks(task.workspace).filter(pk=task.pk).exists()


def archive(workspace, user):
    """Separate ACL-checked projection. Never mix archive IDs into active selectors."""
    from .platform_access import access_batch, can_edit, can_view
    from .platform_runtime_v3 import core_role

    admin = core_role(user, workspace) in ('owner', 'admin')
    all_areas = exclude_trashed(OperatingProcess.objects.filter(workspace=workspace), workspace, 'area')
    rows = list(exclude_trashed(candidates(workspace), workspace, 'project')
                .filter(studio_project__process__in=all_areas).select_related('studio_project__process'))
    with access_batch(user, rows):
        allowed = {p.pk:p for p in rows if can_view(user, p)}

    def project_summary(p):
        studio = p.studio_project
        return dict(id=p.pk, title=p.title, archived=p.archived, description=p.description,
                    revision=studio.revision, kpis=studio.kpis,
                    can_reopen=(p.archived and studio.process.active and (admin or p.owner_id == user.pk)
                                and can_edit(user, p)),
                    outcome=studio.outcome or ('done' if p.archived else 'active'),
                    area=studio.process.name, area_id=studio.process_id, tasks=[],
                    completions=[{'body': c.get('body', ''), 'closedAt': c.get('closedAt', '')}
                                 for c in studio.completions])

    result = {}
    for p in allowed.values():
        if p.archived:
            result[p.pk] = project_summary(p)
    rows = list(exclude_trashed(OperatingTask.objects.filter(workspace=workspace, project_id__in=allowed),
                                workspace, 'task').select_related('project__workspace', 'workspace'))
    with access_batch(user, rows):
        visible = {t.pk:t for t in rows if (t.project_id in result or t.status == WorkStatus.ARCHIVED)
                   and can_view(user, t)}
    for t in visible.values():
        p = allowed[t.project_id]
        if p.pk not in result:
            result[p.pk] = project_summary(p)
        records = t.source_metadata.get('studio_effort', {})
        result[p.pk]['tasks'].append(dict(
            id=t.pk, title=t.title, parent=t.parent_id if t.parent_id in visible else None,
            completed=bool(t.completed_at or t.status == WorkStatus.DONE),
            actual=sum(sum(record.get('days', {}).values()) for record in records.values()),
        ))
    return list(result.values())


def reminders(workspace, user, rows):
    from .workspace_studio_context import resolve_context
    for row in rows:
        kind = row.get('type', 'custom')
        if kind == 'custom':
            yield row
        else:
            context = resolve_context(workspace, kind, row.get('target'))
            if context and context.can_read(user):
                yield row
