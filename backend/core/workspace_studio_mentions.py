"""One Studio handle directory and an ACL-aware projection for the existing Inbox."""

from urllib.parse import urlsplit

from django.db.models import Q

from .models import Workspace, WorkspaceMembership, WorkspaceStudioPreferences
from .notifications import MENTION_RE, _preview, notify
from .platform_runtime_v3 import core_access
from .workspace_studio_context import resolve_context


def _directory(workspace):
    from .workspace_studio_api import _person

    members = list(WorkspaceMembership.objects.filter(workspace=workspace, user__is_active=True)
                   .select_related('user').order_by('user__first_name', 'user_id'))
    preferences = dict(WorkspaceStudioPreferences.objects.filter(user_id__in=[member.user_id for member in members])
                       .values_list('user_id', 'profile'))
    for member in members:
        identity = _person(member.user, member.role)
        profile = preferences.get(member.user_id, {})
        identity.update({name: profile[name] for name in ('name', 'photo', 'handle', 'color', 'roleTitle') if name in profile})
        yield member.user, identity


def studio_mention_directory(workspace, context, actor):
    # Workspace membership is required even if a separate project share exists.
    project_members = set(context.project.memberships.values_list('user_id', flat=True)) if context.project else set()
    for user, identity in _directory(workspace):
        if not context.can_read(user, member=user.pk == actor.pk):
            continue
        if context.project and user.pk in project_members:
            identity['membership'] = 'Project member'
        elif context.project:
            identity['membership'] = 'Project access'
        else:
            identity['membership'] = 'Core workspace'
        yield identity


def studio_mentioned_users(workspace, text, can_read=None):
    """Resolve the same exact, unique handles that the Studio picker inserts."""
    tokens = {word.rstrip('.-').casefold() for word in MENTION_RE.findall(text or '')}
    if not tokens:
        return []
    matches = {}
    for user, identity in _directory(workspace):
        handle = identity['handle'].casefold()
        if handle in tokens:
            matches.setdefault(handle, []).append(user)
    return [
        users[0] for users in matches.values()
        if len(users) == 1 and (can_read(users[0]) if can_read else core_access(users[0], workspace))
    ]


def _local_studio_url(raw):
    if not isinstance(raw, str) or not raw or len(raw) > 400:
        return ''
    try:
        split = urlsplit(raw)
    except ValueError:
        return ''
    if split.scheme or split.netloc or split.path not in ('/workspace/core/studio', '/workspace/core/studio/', '/workspace-v2', '/workspace-v2/'):
        return ''
    return split.geturl()


def notify_studio_members(workspace, actor, users, *, event_key, event_type, context, body='', title='Workspace update',
                          target=None, note_id=None):
    """Write deduplicated notices, only for members who can currently open the target."""
    if isinstance(context, dict):
        context = resolve_context(workspace, context.get('type'), context.get('id', ''), context.get('anchor', 0))
    if not context:
        return 0
    scope = {'workspace': workspace.pk, 'type': context.kind, 'id': context.identity, 'anchor': context.anchor}
    if note_id:
        scope['note'] = str(note_id)
    if target := _local_studio_url(target):
        scope['target'] = target
    return sum(
        notify(user, event_key=event_key, event_type=event_type, title=title, body=_preview(body), actor=actor,
               task=context.task, extra={'studio_scope': scope})
        for user in {user.pk: user for user in users if user and user.pk != actor.pk}.values()
        if context.can_read(user)
    )


def studio_notification_access(user):
    """Resolve each target once per feed read, including the unread count."""
    workspaces = {}
    contexts = {}
    notes = {}
    allowed_tasks = {}

    def scope_data(row):
        scope = row.payload.get('studio_scope') if isinstance(row.payload, dict) else None
        if row.task_id:
            from .platform_access import can_view
            from .studio_scope import eligible_notice
            if row.task_id not in allowed_tasks:
                allowed_tasks[row.task_id] = (eligible_notice(row.task) and can_view(user, row.task)
                                              and (not row.task.project_id or can_view(user, row.task.project)))
            if not allowed_tasks[row.task_id]:
                return None
        if scope is None:
            payload = row.payload if isinstance(row.payload, dict) else {}
            if payload.get('project_id') and not row.task_id:
                from .studio_scope import projects
                from .platform_access import can_view
                from .workspace_studio_context import studio_id
                from .platform_models import WorkspaceProfile
                from .platform_runtime_v3 import _canonical_workspace
                project_id = studio_id(payload['project_id'])
                core = _canonical_workspace(WorkspaceProfile.Purpose.CORE)
                project = projects(core).filter(pk=project_id).first() if core and project_id else None
                if not project or not can_view(user, project):
                    return None
            return {}
        if not isinstance(scope, dict):
            return None
        workspace_id = scope['workspace']
        if workspace_id not in workspaces:
            workspaces[workspace_id] = Workspace.objects.filter(pk=workspace_id).select_related('organization').first()
        workspace = workspaces[workspace_id]
        if not workspace:
            return None
        key = (workspace_id, scope['type'], scope['id'], scope['anchor'])
        if key not in contexts:
            context = resolve_context(workspace, *key[1:])
            contexts[key] = context if context and context.can_read(user) else None
        context = contexts[key]
        if not context:
            return None
        if row.event_type == 'meeting-agenda':
            from .studio_reminders import agenda_matches
            if not agenda_matches(row, context, user):
                return None
        target = _local_studio_url(scope.get('target'))
        preview = row.body
        if note_id := scope.get('note'):
            from .workspace_studio_context_notes import readable_context_note

            if note_id not in notes:
                notes[note_id] = readable_context_note(workspace, user, note_id, context=context)
            note = notes[note_id]
            if not note:
                return None
            target = context.data(page=note.page, view=note.view, note_id=note.pk)['url']
            preview = _preview(note.body)
        data = context.data()
        result = {'body': preview, 'url': target or data['url'], 'project_id': data['project_id']}
        if row.event_type == 'meeting-agenda':
            result['meeting_title'] = context.title
        return result

    return scope_data


def studio_scoped_filter():
    return Q(payload__has_key='studio_scope')
