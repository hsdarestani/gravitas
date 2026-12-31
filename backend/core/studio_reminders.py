"""Recompute due events from current records. Inbox uniqueness is the delivery ledger."""
import json
import re
from datetime import datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_http_methods, require_POST

from .models import WorkspaceStudioPreferences, WorkspaceStudioCanvas
from .operating_models import OperatingTask, TaskInAppNotification
from .platform_access import can_view
from .platform_runtime_v3 import core_role
from .task_notifications import task_in_app_notifications
from .workspace_studio_api import studio_access, _body, error, _person
from .workspace_studio_context import resolve_context
from .workspace_studio_projects import meeting_records
from .workspace_studio_trash_models import exclude_trashed

TEHRAN = ZoneInfo('Asia/Tehran')


def send(workspace, recipient, actor, key, event, title, body, kind, target, url=''):
    context = resolve_context(workspace, kind, str(target))
    if not context or not context.can_read(recipient):
        return False
    scope = {'workspace': workspace.pk, 'type': kind, 'id': str(target), 'anchor': 0, 'target': url}
    _, created = TaskInAppNotification.objects.get_or_create(
        recipient=recipient, event_key=f'v9:{workspace.pk}:{key}', defaults={
            'task': context.task, 'actor': actor, 'title': title[:300], 'body': body, 'event_type': event,
            'payload': {'studio_scope': scope, 'reminder_type': 'custom' if kind == 'personal' else kind,
                        'reminder_target': key.split(':')[-1] if event == 'daily-report' else str(target)},
        })
    return created


def inbox(request):
    rows = json.loads(task_in_app_notifications(request).content)['notifications']
    return [{**{k: row[k] for k in ('id', 'title', 'event_type', 'actor', 'task_id', 'read', 'created_at')},
             **({'body': row['body'], **row['payload']} if row['payload'].get('studio') else {})}
            for row in rows if not row['task_id'] or row['task_id'] in visible_tasks(request)]


def visible_tasks(request):
    from .workspace_studio_api import _board_read_tasks, _readonly_task_workspace
    if not hasattr(request, '_studio_visible'):
        request._studio_visible = {t.pk for t in _board_read_tasks(request.user, _readonly_task_workspace(request), studio=True)}
    return request._studio_visible


@require_http_methods(['GET', 'POST'])
@studio_access
def reminders(request, workspace):
    if request.method == 'GET':
        from . import studio_scope
        prefs = WorkspaceStudioPreferences.objects.filter(user=request.user).first()
        return JsonResponse({'ok': True, 'my_reminders': list(studio_scope.reminders(workspace, request.user, prefs.reminders)) if prefs else [], 'notifications': inbox(request)})
    prefs, _ = WorkspaceStudioPreferences.objects.select_for_update().get_or_create(user=request.user)
    data = _body(request) or {}
    action = data.get('action')
    row = next((r for r in prefs.reminders if r['id'] == data.get('id')), None)
    if action == 'settings':
        clock, lead = data.get('reportTime'), data.get('meetingLeadHours')
        if (not isinstance(clock, str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', clock)
                or type(lead) not in (int, float) or not .25 <= lead <= 168 or lead % .25):
            return error('invalid_reminder_settings', 400)
        prefs.reminder_settings = {'reportTime': clock, 'meetingLeadHours': lead}
    elif data.get('id') and not row:
        return error('reminder_not_found', 404)
    elif action == 'remove' and row:
        prefs.reminders.remove(row)
    elif action == 'pause' and row and type(data.get('paused')) is bool:
        row['paused'] = data['paused']
    elif action == 'save':
        kind, target = data.get('type'), str(data.get('target', ''))
        title, note = data.get('title'), data.get('note', '')
        try:
            at = parse_datetime(data.get('at'))
        except (ValueError, TypeError, OverflowError):
            at = None
        if (not at or timezone.is_naive(at) or not 1970 <= at.year <= 9998 or not isinstance(title, str)
                or not 1 <= len(title.strip()) <= 100 or not isinstance(note, str) or len(note) > 800
                or data.get('repeat') not in ('daily', 'weekly', 'once') or not row and len(prefs.reminders) >= 100
                or kind not in ('custom', 'task', 'meeting', 'project')):
            return error('invalid_reminder', 400)
        if kind != 'custom':
            context = resolve_context(workspace, kind, target)
            if not context or not context.can_read(request.user):
                return error('permission_denied', 403)
        if not row:
            row = {'id': str(uuid4()), 'paused': False}
            prefs.reminders.append(row)
        if row.get('at') != at.isoformat() or row.get('repeat') != data['repeat']:
            row.pop('deliveredAt', None)
        row.update(title=title.strip(), note=note, type=kind, target=target if kind != 'custom' else '',
                   at=at.isoformat(), repeat=data['repeat'])
    else:
        return error('invalid_reminder', 400)
    prefs.save(update_fields=['reminders', 'reminder_settings'])
    return JsonResponse({'ok': True, 'id': row and row['id']})


@require_POST
@studio_access
def remind_task(request, workspace, task_id):
    note = (_body(request) or {}).get('note', '')
    from . import studio_scope
    task = exclude_trashed(studio_scope.tasks(workspace).select_for_update().filter(
        workspace=workspace, pk=task_id, project__archived=False
    ).exclude(status__in=['done', 'draft', 'archived']), workspace, 'task').first()
    if (not task or not task.owner_id or task.owner_id == request.user.pk or not can_view(request.user, task)
            or not can_view(request.user, task.project) or not can_view(task.owner, task)
            or not isinstance(note, str) or len(note) > 800
            or task.project.owner_id != request.user.pk and core_role(request.user, workspace) not in ('admin','owner')):
        return error('task_reminder_unavailable', 403)
    if TaskInAppNotification.objects.filter(task=task, recipient=task.owner, event_type='task-nudge',
                                             created_at__gt=timezone.now()-timedelta(hours=1)).exists():
        return error('task_reminder_recent', 409)
    layout = WorkspaceStudioCanvas.objects.filter(project=task.project).first()
    canvas = layout.canvas if layout else {}
    due = (task.due_date or canvas.get('deadline')) if canvas.get('deadline_mode') != 'none' else None
    body = f'Deadline: {due}' if due else 'Please confirm when you expect to finish.'
    if not send(workspace, task.owner, request.user, uuid4(), 'task-nudge', task.title,
                (note.strip()+'\n'+body).strip(), 'task', task.pk):
        return error('task_reminder_unavailable', 403)
    return JsonResponse({'ok': True, 'recipient': _person(task.owner)['name']})


def agenda_matches(row, context, user):
    # Retain historical dispatch keys, but never offer an obsolete agenda link.
    meeting = context.subject
    details = getattr(meeting, 'studio_details', None)
    if context.identity.startswith('weekly:') and details and str(details.slot) != context.identity.split(':')[-1]:
        defaults = details.series.defaults
        start = datetime.fromisoformat(context.identity.split(':')[-1]+'T'+defaults['time']).replace(tzinfo=TEHRAN)
        participants = defaults.get('participant_ids', [])
        owner = int(defaults['owner'])
    else:
        start = meeting.scheduled_for
        owner = meeting.owner_id
        participants = details.participant_ids if details else []
        if meeting.status in ('archived', 'done') or getattr(getattr(meeting,'studio_google_event',None),'cancelled',False):
            return False
    return (user.pk == owner or user.pk in participants) and row.event_key.endswith(f':{int(start.timestamp())}')


def upcoming(workspace, now):
    meetings, series = meeting_records(workspace, set(), set(), set())
    known = {row['id'] for row in meetings}
    for group in series:
        start = datetime.fromisoformat(group['start']+'T'+group['time']).replace(tzinfo=TEHRAN)
        slot = start + max(0, (now-start)//timedelta(days=7)+1)*timedelta(days=7)
        day = slot.date().isoformat()
        key = f"weekly:{group['id']}:{day}"
        if (key in known or day in group['excluded_dates'] or group.get('endDate') and day > group['endDate']
                or group.get('retired_from') and day >= group['retired_from']):
            continue
        meetings.append({**group, 'scheduled_for': slot, 'id': key, 'owner': {'id': int(group['owner'])}})
    for row in meetings:
        if (now < row['scheduled_for'] <= now + timedelta(days=7) and row.get('status') not in ('done','archived')
                and not (row.get('google') or {}).get('cancelled')):
            yield row


@transaction.atomic
def deliver(workspace, now=None):
    from .operating_models import OperatingMeeting
    from .models import WorkspaceStudioMeetingSeries
    now = (now or timezone.now()).astimezone(TEHRAN)
    members = list(workspace.memberships.filter(user__is_active=True).select_related('user').order_by('pk'))
    admin = next((m.user for m in members if m.role in ('owner', 'admin')), None)
    # Lock the same sessions as meeting edits before resolving attendance and exceptions.
    list(WorkspaceStudioMeetingSeries.objects.select_for_update().filter(first__workspace=workspace).values_list('pk', flat=True))
    list(OperatingMeeting.objects.select_for_update().filter(workspace=workspace, scheduled_for__gt=now,
         scheduled_for__lte=now+timedelta(days=7)).values_list('pk', flat=True))
    sessions = list(upcoming(workspace, now))
    count = 0
    for membership in members:
        user = membership.user
        prefs = WorkspaceStudioPreferences.objects.select_for_update().filter(user=user).first()
        settings = prefs.reminder_settings if prefs else {}
        day = now.date().isoformat()
        if admin and now.strftime('%H:%M') >= settings.get('reportTime', '18:00'):
            count += send(workspace, user, admin, 'daily-report:'+day, 'daily-report', 'Daily work report',
                          'Write your report for '+day, 'personal', user.pk, '/workspace/core/studio#page=daily&date='+day)
        for meeting in sessions:
            start = meeting['scheduled_for']
            if (not admin or user.pk not in [meeting['owner']['id'], *meeting.get('participant_ids', [])]
                    or start-now > timedelta(hours=settings.get('meetingLeadHours', 5))):
                continue
            key = f"meeting-agenda:{meeting['id']}:{int(start.timestamp())}"
            count += send(workspace, user, admin, key, 'meeting-agenda', meeting['title'],
                          'Review the meeting agenda.', 'meeting', meeting['id'])
        changed = False
        for row in prefs.reminders if prefs else []:
            at = parse_datetime(row['at']).astimezone(TEHRAN)
            if row['paused'] or at > now:
                continue
            days = {'weekly': 7, 'daily': 1}.get(row['repeat'])
            if days:
                interval = timedelta(days=days)
                at += ((now-at)//interval)*interval
            if row.get('deliveredAt') == at.isoformat():
                continue
            custom = row['type'] == 'custom'
            count += send(workspace, user, user, f"{row['id']}:{int(at.timestamp())}", 'personal-reminder',
                          row['title'], row['note'], 'personal' if custom else row['type'], user.pk if custom else row['target'])
            row['deliveredAt'] = at.isoformat()
            changed = True
        if changed:
            prefs.save(update_fields=['reminders'])
    return count
