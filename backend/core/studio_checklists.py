"""Attribution, assignment and ordering shared by canonical task checklists."""

from django.utils import timezone

from .models import WorkspaceMembership
from .platform_access import can_view


RELATIONS = ('created_by', 'assigned_to', 'completed_by', 'edited_by')


def checklist_assignee(workspace, task, value):
    if value is None:
        return None
    if type(value) is not int or not 1 <= value < 2**63:
        raise ValueError('invalid_checklist_assignee')
    membership = (WorkspaceMembership.objects.filter(workspace=workspace, user__is_active=True, user_id=value)
                  .select_related('user').first())
    if not membership or not can_view(membership.user, task) or task.project_id and not can_view(membership.user, task.project):
        raise ValueError('invalid_checklist_assignee')
    return membership.user


def checklist_notice(workspace, task, row, actor, old_title='', assignee=None):
    from .workspace_studio_context import resolve_context
    from .workspace_studio_mentions import notify_studio_members, studio_mentioned_users

    scope = resolve_context(workspace, 'checklist', str(row.pk))
    if not scope:
        return
    users = []
    if row.title != old_title:
        prior = {user.pk for user in studio_mentioned_users(workspace, old_title)} if old_title else set()
        users = [user for user in studio_mentioned_users(workspace, row.title) if user.pk not in prior]
    if assignee:
        users.append(assignee)
    if users:
        notify_studio_members(workspace, actor, users, event_key=f'checklist:{row.pk}:{row.updated_at.isoformat()}',
                              event_type='studio.checklist', context=scope, body=row.title, title='Checklist update')


def reorder_item(task, item, direction):
    from .workspace_studio_trash_models import exclude_trashed

    rows = list(exclude_trashed(task.checklist_items.only('pk', 'position'), task.workspace, 'checklist'))
    index = next(index for index, row in enumerate(rows) if row.pk == item.pk)
    target = index + (-1 if direction == 'up' else 1)
    if not 0 <= target < len(rows):
        return []
    rows[index], rows[target] = rows[target], rows[index]
    changed = []
    for position, row in enumerate(rows, start=1):
        if row.position != position * 100:
            row.position = position * 100
            changed.append(row)
    task.checklist_items.bulk_update(changed, ['position'])
    item.position = rows[target].position
    return [row.pk for row in rows]


def edited(row, user):
    row.edited_by = user
    row.edited_at = timezone.now()
    return ['edited_by', 'edited_at']
