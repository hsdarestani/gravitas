import hmac
import html
import json
import logging
import secrets
import uuid
from datetime import timedelta

import requests
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from .operating_models import (
    OperatingTask,
    TaskInAppNotification,
    TaskNotificationOutbox,
    TaskNotificationPreference,
    WorkStatus,
)

logger = logging.getLogger(__name__)
User = get_user_model()

FIELD_LABELS = {
    'title': 'Title',
    'description': 'Description',
    'owner': 'Owner',
    'priority': 'Priority',
    'status': 'Status',
    'due_date': 'Due date',
    'definition_of_done': 'Definition of done',
    'blocked_reason': 'Blocked reason',
    'milestone_id': 'Milestone',
    'work_package_id': 'Work package',
    'project_id': 'Project',
    'meeting_id': 'Meeting',
    'dependency_id': 'Dependency',
}


def _user_name(user):
    return user.get_full_name() or user.first_name or user.email or user.get_username()


def _task_url(task_id=None):
    base = settings.PUBLIC_BASE_URL.rstrip('/')
    return f'{base}/workspace/core/tasks' + (f'?task={task_id}' if task_id else '')


def _display(value):
    if isinstance(value, dict):
        return value.get('name') or value.get('email') or value.get('title') or str(value.get('id') or '')
    if value is None or value == '':
        return 'None'
    if isinstance(value, bool):
        return 'Yes' if value else 'No'
    text = str(value)
    return text if len(text) <= 160 else text[:157] + '...'


def _change_lines(detail):
    changes = detail.get('changes') if isinstance(detail, dict) else {}
    if not isinstance(changes, dict):
        return []
    lines = []
    for field, change in changes.items():
        if not isinstance(change, dict):
            continue
        label = FIELD_LABELS.get(field, field.replace('_', ' ').title())
        before, after = change.get('from'), change.get('to')
        if field in {'description', 'definition_of_done', 'blocked_reason'}:
            lines.append(f'{label} updated')
        else:
            lines.append(f'{label}: {_display(before)} → {_display(after)}')
    return lines


def _event_copy(task, action, actor, detail):
    actor_name = _user_name(actor) if actor else 'GraviQuest'
    title = task.title
    link = _task_url(task.pk)

    if action == 'task.created':
        subject = f'New task assigned: {title}'
        intro = f'{actor_name} created a task assigned to you.'
        lines = []
    elif action == 'task.deleted':
        subject = f'Task deleted: {title}'
        intro = f'{actor_name} deleted this task.'
        lines = []
        link = _task_url()
    elif action == 'task.updated':
        lines = _change_lines(detail or {})
        if not lines:
            return None
        subject = f'Task updated: {title}'
        intro = f'{actor_name} updated your task.'
    elif action == 'task.moved':
        old = (detail or {}).get('from_status')
        new = (detail or {}).get('to_status')
        if old == new:
            return None
        subject = f'Task status changed: {title}'
        intro = f'{actor_name} changed the task status.'
        lines = [f'Status: {_display(old)} → {_display(new)}']
    elif action.startswith('task.checklist_item_'):
        subject = f'Checklist changed: {title}'
        item = (detail or {}).get('checklist_item_title') or ''
        changes = (detail or {}).get('changes') or {}
        if action == 'task.checklist_item_added':
            intro = f'{actor_name} added a checklist item.'
        elif action == 'task.checklist_item_deleted':
            intro = f'{actor_name} removed a checklist item.'
        elif action == 'task.checklist_item_completed':
            intro = f'{actor_name} completed a checklist item.'
        elif action == 'task.checklist_item_reopened':
            intro = f'{actor_name} reopened a checklist item.'
        else:
            intro = f'{actor_name} updated a checklist item.'
        lines = [item] if item else []
        if not item and isinstance(changes, dict) and 'title' in changes:
            lines.append(_display(changes['title'].get('to')))
    elif action == 'task.comment_added':
        subject = f'New comment on task: {title}'
        intro = f'{actor_name} added a comment.'
        snippet = str((detail or {}).get('comment_preview') or '').strip()
        lines = [snippet] if snippet else []
    elif action == 'task.attachment_added':
        subject = f'New attachment on task: {title}'
        intro = f'{actor_name} attached a file.'
        name = str((detail or {}).get('name') or '').strip()
        lines = [name] if name else []
    else:
        subject = f'Task changed: {title}'
        intro = f'{actor_name} changed your task.'
        lines = []

    due = task.due_date.isoformat() if task.due_date else None
    body_lines = [intro, '', f'Task: {title}']
    body_lines.extend(lines)
    if due:
        body_lines.append(f'Due: {due}')
    body_lines.extend(['', f'Open task: {link}'])
    return subject, '\n'.join(body_lines), {'url': link, 'changes': detail or {}}


def _recipient_ids(task, action, actor, detail):
    ids = {task.owner_id}
    if action == 'task.updated':
        changes = (detail or {}).get('changes') or {}
        owner_change = changes.get('owner') if isinstance(changes, dict) else None
        if isinstance(owner_change, dict):
            old = owner_change.get('from')
            if isinstance(old, dict) and old.get('id'):
                ids.add(int(old['id']))
    elif action == 'task.comment_added':
        # A comment is a reply to everyone who already spoke on the task, not
        # only to its owner.
        ids.update(task.board_comments.order_by().values_list('author_id', flat=True).distinct())
    excluded = set()
    for value in (detail or {}).get('exclude_user_ids') or []:
        try:
            excluded.add(int(value))
        except (TypeError, ValueError):
            continue
    ids -= excluded
    if actor and actor.pk in ids:
        ids.remove(actor.pk)
    return {pk for pk in ids if pk}


def _preference(user):
    pref, _ = TaskNotificationPreference.objects.get_or_create(user=user)
    return pref


def _enqueue_for_user(user, task, event_key, event_type, subject, body, payload, *, reminder=False, actor=None):
    from .studio_scope import eligible_notice
    if not user or not user.is_active or (task and not eligible_notice(task)):
        return 0
    pref = _preference(user)
    if reminder:
        if not pref.due_reminders_enabled:
            return 0
    elif not pref.task_changes_enabled:
        return 0

    created = 0
    _, made = TaskInAppNotification.objects.get_or_create(
        recipient=user,
        event_key=event_key,
        defaults={
            'actor': actor,
            'task': task,
            'event_type': event_type,
            'title': subject[:300],
            'body': body,
            'payload': payload,
        },
    )
    created += int(made)

    if pref.email_enabled and (user.email or '').strip():
        _, made = TaskNotificationOutbox.objects.get_or_create(
            recipient=user,
            channel=TaskNotificationOutbox.Channel.EMAIL,
            event_key=event_key,
            defaults={
                'task': task,
                'event_type': event_type,
                'subject': subject[:300],
                'body': body,
                'payload': payload,
            },
        )
        created += int(made)

    if pref.telegram_enabled and pref.telegram_chat_id:
        _, made = TaskNotificationOutbox.objects.get_or_create(
            recipient=user,
            channel=TaskNotificationOutbox.Channel.TELEGRAM,
            event_key=event_key,
            defaults={
                'task': task,
                'event_type': event_type,
                'subject': subject[:300],
                'body': body,
                'payload': payload,
            },
        )
        created += int(made)
    return created


def enqueue_pulsar_reminder(run):
    """Queue a scheduled Pulsar reminder through the existing delivery outbox."""
    user = run.user
    state = run.state if isinstance(run.state, dict) else {}
    reminder = state.get('reminder') if isinstance(state.get('reminder'), dict) else {}
    title = str(reminder.get('title') or 'Pulsar reminder').strip()[:300]
    message = str(reminder.get('message') or run.input_text or '').strip()[:12000]
    if not message:
        return 0

    thread_key = run.thread.thread_key if run.thread_id else 'primary'
    url = settings.PUBLIC_BASE_URL.rstrip('/') + '/workspace'
    payload = {
        'url': url,
        'pulsar_run_id': run.run_id,
        'thread_key': thread_key,
        'surface': run.surface,
        'skill': run.skill,
        'scheduled_for': run.wait_until.isoformat() if run.wait_until else None,
    }
    event_key = f'pulsar-reminder:{run.run_id}'
    body = f'{message}\n\nOpen GraviQuest: {url}'
    return _enqueue_for_user(
        user,
        None,
        event_key,
        'pulsar.reminder',
        title,
        body,
        payload,
        reminder=True,
    )


def enqueue_task_event(task, action, actor=None, detail=None):
    copy = _event_copy(task, action, actor, detail or {})
    if not copy:
        return 0
    subject, body, payload = copy
    event_key = f'event:{uuid.uuid4().hex}'
    recipient_ids = _recipient_ids(task, action, actor, detail or {})
    users = User.objects.filter(pk__in=recipient_ids, is_active=True)
    return sum(
        _enqueue_for_user(user, task, event_key, action, subject, body, payload, actor=actor)
        for user in users
    )


def enqueue_studio_task_notice(task, actor, event_type, event_id, recipients, label):
    """Use the canonical inbox and delivery preferences for Studio task events."""
    from .platform_access import can_view
    from .platform_runtime_v3 import core_access

    link = _task_url(task.pk)
    title = f'{label}: {task.title}'
    users = User.objects.filter(pk__in=set(recipients) - {actor.pk}, is_active=True)
    return sum(
        _enqueue_for_user(
            user, task, f'studio:{task.pk}:{event_type}:{event_id}', event_type,
            title, f'{title}\n\nOpen task: {link}', {'url': link}, actor=actor,
        )
        for user in users
        if core_access(user, task.workspace) and can_view(user, task)
        and (not task.project_id or can_view(user, task.project))
    )


def enqueue_task_mentions(task, actor, mentioned_users, *, comment_id, comment_preview=''):
    users = [user for user in mentioned_users if user and user.is_active and (not actor or user.pk != actor.pk)]
    if not users:
        return 0
    actor_name = _user_name(actor) if actor else 'GraviQuest'
    subject = f'You were mentioned: {task.title}'
    link = _task_url(task.pk)
    preview = str(comment_preview or '').strip()
    body = (
        f'{actor_name} mentioned you in a task comment.\n\n'
        f'Task: {task.title}\n'
        + (f'Comment: {preview}\n' if preview else '')
        + f'\nOpen task: {link}'
    )
    payload = {
        'url': link,
        'task_id': task.pk,
        'comment_id': comment_id,
        'mentioned': True,
    }
    event_key = f'mention:{comment_id}:{task.pk}'
    return sum(
        _enqueue_for_user(
            user,
            task,
            event_key,
            'task.mentioned',
            subject,
            body,
            payload,
            actor=actor,
        )
        for user in users
    )


def enqueue_due_reminders(today=None):
    now = timezone.localtime()
    if today is None and now.hour < 8:
        return 0
    today = today or timezone.localdate()
    tomorrow = today + timedelta(days=1)
    tasks = (
        OperatingTask.objects
        .filter(due_date__in=[today, tomorrow], owner__is_active=True)
        .exclude(status__in=[WorkStatus.DONE, WorkStatus.ARCHIVED])
        .select_related('owner')
    )
    created = 0
    for task in tasks:
        kind = 'today' if task.due_date == today else 'tomorrow'
        when = 'today' if kind == 'today' else 'tomorrow'
        subject = f'Task due {when}: {task.title}'
        body = (
            f'Reminder: this task is due {when}.\n\n'
            f'Task: {task.title}\n'
            f'Due: {task.due_date.isoformat()}\n\n'
            f'Open task: {_task_url(task.pk)}'
        )
        event_key = f'due:{task.pk}:{task.due_date.isoformat()}:{kind}'
        created += _enqueue_for_user(
            task.owner,
            task,
            event_key,
            f'task.due_{kind}',
            subject,
            body,
            {'url': _task_url(task.pk), 'due_date': task.due_date.isoformat(), 'kind': kind},
            reminder=True,
        )
    return created


def _email_html(row):
    escaped = html.escape(row.body).replace('\n', '<br>')
    url = html.escape(str((row.payload or {}).get('url') or _task_url(row.task_id)))
    return (
        '<div style="margin:0;padding:32px 16px;background:#eef2f4;font-family:Arial,sans-serif;color:#15303d">'
        '<div style="max-width:620px;margin:0 auto;background:#fff;border-radius:18px;padding:30px;border:1px solid #d9e1e5">'
        '<div style="font-size:22px;font-weight:800;margin-bottom:18px">GraviQuest</div>'
        f'<h2 style="margin:0 0 16px;font-size:22px">{html.escape(row.subject)}</h2>'
        f'<div style="line-height:1.65;color:#435761">{escaped}</div>'
        f'<p style="margin:24px 0 0"><a href="{url}" style="display:inline-block;padding:11px 16px;border-radius:10px;background:#003049;color:#fff;text-decoration:none;font-weight:700">Open task</a></p>'
        '</div></div>'
    )


def _send_email(row):
    pref = _preference(row.recipient)
    if not pref.email_enabled or not row.recipient.email:
        return 'skipped'
    message = EmailMultiAlternatives(
        subject=row.subject,
        body=row.body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[row.recipient.email],
    )
    message.attach_alternative(_email_html(row), 'text/html')
    message.send(fail_silently=False)
    return 'sent'


def _telegram_api(method, payload):
    token = getattr(settings, 'GRAVITAS_TELEGRAM_BOT_TOKEN', '')
    if not token:
        raise RuntimeError('telegram_bot_not_configured')
    try:
        response = requests.post(
            f'https://api.telegram.org/bot{token}/{method}',
            json=payload,
            timeout=10,
        )
    except requests.RequestException:
        raise RuntimeError('telegram_transport_error') from None
    if not response.ok:
        raise RuntimeError(f'telegram_http_{response.status_code}')
    try:
        data = response.json()
    except ValueError:
        raise RuntimeError('telegram_invalid_response') from None
    if not data.get('ok'):
        raise RuntimeError(str(data.get('description') or 'telegram_api_error')[:300])
    return data


def _send_telegram(row):
    pref = _preference(row.recipient)
    if not pref.telegram_enabled or not pref.telegram_chat_id:
        return 'skipped'
    if row.event_type == 'daily.checkin':
        from .work_reports import my_tasks, report_day
        from .work_report_models import DailyWorkReport
        if not row.recipient.is_active or row.payload.get('report_date') != str(report_day()):
            return 'skipped'
        try:
            eligible = any(t.status not in {'done', 'archived'} for t in my_tasks(row.recipient))
        except PermissionError:
            eligible = False
        if not eligible or DailyWorkReport.objects.filter(user=row.recipient, report_date=report_day(), status='confirmed').exists():
            return 'skipped'
    text = f'{row.subject}\n\n{row.body}'
    payload = {
        'chat_id': pref.telegram_chat_id,
        'text': text[:4096],
        'disable_web_page_preview': False,
    }
    if row.event_type == 'daily.checkin':
        payload['reply_markup'] = {'inline_keyboard': [[{'text': 'Write daily report · گزارش روزانه', 'callback_data': 'wr:start'}]]}
    _telegram_api('sendMessage', payload)
    # Merely delivering an automatic reminder MUST NOT arm daily-report mode.
    # Previously an idle notification silently turned the user's next
    # unrelated Telegram question into an activity report. Only tapping
    # the explicit Write daily report button or /report starts that workflow.
    return 'sent'


def deliver_pending(limit=100):
    now = timezone.now()
    ids = list(
        TaskNotificationOutbox.objects
        .filter(
            status__in=[TaskNotificationOutbox.Status.PENDING, TaskNotificationOutbox.Status.FAILED],
            available_at__lte=now,
            attempts__lt=5,
        )
        .order_by('created_at', 'id')
        .values_list('id', flat=True)[:limit]
    )
    sent = failed = skipped = 0
    for row_id in ids:
        row = TaskNotificationOutbox.objects.select_related('recipient', 'task').filter(pk=row_id).first()
        if not row:
            continue
        try:
            from .studio_scope import eligible_notice
            if row.task_id and not eligible_notice(row.task):
                result = 'excluded'
            else:
                result = _send_email(row) if row.channel == TaskNotificationOutbox.Channel.EMAIL else _send_telegram(row)
            row.status = TaskNotificationOutbox.Status.SENT
            row.sent_at = timezone.now()
            row.last_error = '' if result == 'sent' else 'skipped_by_current_preference'
            row.attempts += 1
            row.save(update_fields=['status', 'sent_at', 'last_error', 'attempts', 'updated_at'])
            if result == 'sent':
                sent += 1
            else:
                skipped += 1
        except Exception as exc:
            logger.exception('Task notification delivery failed outbox_id=%s', row.pk)
            row.status = TaskNotificationOutbox.Status.FAILED
            row.attempts += 1
            delay = min(2 ** row.attempts, 60)
            row.available_at = timezone.now() + timedelta(minutes=delay)
            row.last_error = str(exc)[:2000]
            row.save(update_fields=['status', 'attempts', 'available_at', 'last_error', 'updated_at'])
            failed += 1
    return {'sent': sent, 'failed': failed, 'skipped': skipped}


def _settings_json(pref):
    username = getattr(settings, 'GRAVITAS_TELEGRAM_BOT_USERNAME', '').lstrip('@')
    connected = bool(pref.telegram_chat_id)
    link = ''
    now = timezone.now()
    bot_configured = bool(username and getattr(settings, 'GRAVITAS_TELEGRAM_BOT_TOKEN', ''))
    if bot_configured and not connected:
        if not pref.telegram_link_code or not pref.telegram_link_expires_at or pref.telegram_link_expires_at <= now:
            pref.telegram_link_code = secrets.token_urlsafe(24)
            pref.telegram_link_expires_at = now + timedelta(minutes=30)
            pref.save(update_fields=['telegram_link_code', 'telegram_link_expires_at', 'updated_at'])
        link = f'https://t.me/{username}?start={pref.telegram_link_code}'
    return {
        'email_enabled': pref.email_enabled,
        'telegram_enabled': pref.telegram_enabled,
        'task_changes_enabled': pref.task_changes_enabled,
        'due_reminders_enabled': pref.due_reminders_enabled,
        'telegram_connected': connected,
        'telegram_username': pref.telegram_username,
        'telegram_bot_configured': bot_configured,
        'telegram_connect_url': link,
    }


def _in_app_json(row):
    return {
        'id': row.pk,
        'event_type': row.event_type,
        'title': row.title,
        'body': row.body,
        'task_id': row.task_id,
        'actor': {
            'id': row.actor_id,
            'name': _user_name(row.actor),
        } if row.actor_id else None,
        'payload': row.payload if isinstance(row.payload, dict) else {},
        'read': bool(row.read_at),
        'read_at': row.read_at.isoformat() if row.read_at else None,
        'created_at': row.created_at.isoformat(),
    }


@require_http_methods(['GET', 'PATCH'])
def task_in_app_notifications(request):
    from .workspace_studio_mentions import studio_notification_access

    if not request.user.is_authenticated:
        return JsonResponse({'ok': False, 'error': 'authentication_required'}, status=401)

    qs = TaskInAppNotification.objects.filter(recipient=request.user).select_related(
        'actor', 'task__workspace', 'task__project__workspace')
    scope_access = studio_notification_access(request.user)
    if request.method == 'PATCH':
        try:
            payload = json.loads(request.body or '{}')
        except (json.JSONDecodeError, UnicodeDecodeError):
            payload = {}
        target = qs.filter(read_at__isnull=True)
        ids = payload.get('ids')
        if isinstance(ids, list) and not payload.get('all'):
            clean = []
            for value in ids:
                try:
                    clean.append(int(value))
                except (TypeError, ValueError):
                    continue
            target = target.filter(pk__in=clean)
        elif not payload.get('all'):
            return JsonResponse({'ok': False, 'error': 'ids_or_all_required'}, status=400)
        visible = [row.pk for row in target.iterator() if scope_access(row) is not None]
        target.filter(pk__in=visible).update(read_at=timezone.now())
    notifications = []
    unread_count = 0
    for row in qs.iterator(chunk_size=50):
        scope = scope_access(row)
        if scope is None:
            continue
        unread_count += int(row.read_at is None)
        if len(notifications) >= 50 and row.read_at is not None:
            continue
        item = _in_app_json(row)
        if scope:
            item['body'] = scope['body']
            item['payload'] = {'url': scope['url'], 'project_id': scope['project_id'], 'studio': True}
            item['payload'].update({k: row.payload[k] for k in ('reminder_target', 'reminder_type') if k in row.payload})
        notifications.append(item)
    return JsonResponse({
        'ok': True,
        'unread_count': unread_count,
        'notifications': notifications,
    })


@require_http_methods(['GET', 'PATCH'])
def task_notification_settings(request):
    if not request.user.is_authenticated:
        return JsonResponse({'ok': False, 'error': 'authentication_required'}, status=401)
    pref = _preference(request.user)
    if request.method == 'PATCH':
        try:
            payload = json.loads(request.body or '{}')
        except (json.JSONDecodeError, UnicodeDecodeError):
            payload = {}
        fields = []
        for key in ['email_enabled', 'telegram_enabled', 'task_changes_enabled', 'due_reminders_enabled']:
            if key in payload:
                if not isinstance(payload[key], bool):
                    return JsonResponse({'ok': False, 'error': f'invalid_{key}'}, status=400)
                setattr(pref, key, payload[key])
                fields.append(key)
        if payload.get('disconnect_telegram') is True:
            pref.telegram_chat_id = None
            pref.telegram_username = ''
            pref.telegram_connected_at = None
            pref.telegram_link_code = None
            pref.telegram_link_expires_at = None
            fields.extend([
                'telegram_chat_id', 'telegram_username', 'telegram_connected_at',
                'telegram_link_code', 'telegram_link_expires_at',
            ])
        if fields:
            pref.save(update_fields=list(dict.fromkeys(fields + ['updated_at'])))
    return JsonResponse({'ok': True, 'settings': _settings_json(pref)})


def _send_telegram_pulsar_messages(chat_id, messages):
    for message in messages or []:
        if not isinstance(message, dict):
            continue
        text = str(message.get('text') or '').strip()
        if not text:
            continue
        payload = {
            'chat_id': chat_id,
            'text': text[:4096],
            'disable_web_page_preview': False,
        }
        if isinstance(message.get('reply_markup'), dict):
            payload['reply_markup'] = message['reply_markup']
        _telegram_api('sendMessage', payload)


def _telegram_connected_preference(chat_id):
    if not chat_id:
        return None
    return (
        TaskNotificationPreference.objects
        .select_related('user')
        .filter(telegram_chat_id=chat_id)
        .first()
    )


def _bind_telegram_start(chat_id, chat, code):
    pref = (
        TaskNotificationPreference.objects
        .select_related('user')
        .filter(telegram_link_code=code, telegram_link_expires_at__gte=timezone.now())
        .first()
    ) if code else None

    if not pref:
        existing = _telegram_connected_preference(chat_id)
        if existing:
            from .telegram_pulsar import welcome_message
            _send_telegram_pulsar_messages(chat_id, [welcome_message(existing.user, 'fa')])
            return existing
        _telegram_api('sendMessage', {
            'chat_id': chat_id,
            'text': 'This GraviQuest connection link is invalid or expired. Please create a new link in Settings.',
        })
        return None

    conflict = TaskNotificationPreference.objects.filter(
        telegram_chat_id=chat_id,
    ).exclude(pk=pref.pk).exists()
    if conflict:
        _telegram_api('sendMessage', {
            'chat_id': chat_id,
            'text': 'This Telegram account is already connected to another GraviQuest account.',
        })
        return None

    pref.telegram_chat_id = int(chat_id)
    pref.telegram_username = str(chat.get('username') or '')[:64]
    pref.telegram_enabled = True
    pref.telegram_connected_at = timezone.now()
    pref.telegram_link_code = None
    pref.telegram_link_expires_at = None
    pref.save(update_fields=[
        'telegram_chat_id', 'telegram_username', 'telegram_enabled',
        'telegram_connected_at', 'telegram_link_code', 'telegram_link_expires_at', 'updated_at',
    ])
    from .telegram_pulsar import welcome_message
    _send_telegram_pulsar_messages(chat_id, [welcome_message(pref.user, 'fa')])
    return pref


@csrf_exempt
@require_http_methods(['POST'])
def telegram_notification_webhook(request):
    configured = getattr(settings, 'GRAVITAS_TELEGRAM_WEBHOOK_SECRET', '')
    supplied = request.headers.get('X-Telegram-Bot-Api-Secret-Token', '')
    if not configured or not supplied or not hmac.compare_digest(configured, supplied):
        return JsonResponse({'ok': False, 'error': 'forbidden'}, status=403)
    try:
        update = json.loads(request.body or '{}')
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({'ok': True})

    callback = update.get('callback_query') or {}
    if callback:
        callback_id = callback.get('id')
        message = callback.get('message') or {}
        chat = message.get('chat') or {}
        chat_id = chat.get('id')
        action = str(callback.get('data') or '')

        # Telegram may reject acknowledgements for expired callback IDs or during
        # transient API failures. A failed ACK must never block the actual action.
        # In particular, a pending work-report confirmation must remain usable.
        if callback_id:
            try:
                _telegram_api('answerCallbackQuery', {'callback_query_id': callback_id})
            except Exception:
                logger.warning('Telegram callback acknowledgement failed, continuing action=%s', action, exc_info=True)

        try:
            pref = _telegram_connected_preference(chat_id)
            if pref and chat.get('type') == 'private':
                from .telegram_pulsar import handle_callback
                from .telegram_work_reports import handle_report_callback
                messages = (handle_report_callback(pref.user, action)
                            if action.startswith('wr:') else handle_callback(pref.user, action))
            else:
                messages = []
        except Exception:
            logger.exception('Telegram Pulsar callback handler failed chat_id=%s action=%s', chat_id, action)
            if chat_id:
                try:
                    _telegram_api('sendMessage', {
                        'chat_id': chat_id,
                        'text': (
                            'Pulsar could not finish the task action. Check /tasks '
                            'for an existing task before retrying.'
                            if action.startswith('pulsar:') else
                            'Pulsar could not finish this report action. '
                            'Please check /reports before trying again.'
                        ),
                    })
                except Exception:
                    logger.exception('Could not send Telegram Pulsar callback error')
        else:
            # Sending a reply is separate from applying the action. If it fails,
            # do not tell the user the action failed and invite duplicate clicks.
            try:
                _send_telegram_pulsar_messages(chat_id, messages)
            except Exception:
                logger.exception('Telegram Pulsar callback reply delivery failed chat_id=%s action=%s', chat_id, action)
        return JsonResponse({'ok': True})

    message = update.get('message') or {}
    chat = message.get('chat') or {}
    if chat.get('type') != 'private':
        return JsonResponse({'ok': True})
    chat_id = chat.get('id')
    text = str(message.get('text') or '').strip()
    document = message.get('document') if isinstance(message.get('document'), dict) else None
    photos = message.get('photo') if isinstance(message.get('photo'), list) else []
    if not document and photos:
        biggest = photos[-1]
        if isinstance(biggest, dict):
            document = {**biggest, 'file_name': 'telegram-image.jpg', 'mime_type': 'image/jpeg'}
    if not chat_id or (not text and not document):
        return JsonResponse({'ok': True})

    if text.startswith('/start'):
        parts = text.split(maxsplit=1)
        code = parts[1].strip() if len(parts) > 1 else ''
        try:
            _bind_telegram_start(chat_id, chat, code)
        except Exception:
            logger.exception('Could not bind or welcome Telegram Pulsar chat_id=%s', chat_id)
        return JsonResponse({'ok': True})

    pref = _telegram_connected_preference(chat_id)
    if not pref:
        try:
            _telegram_api('sendMessage', {
                'chat_id': chat_id,
                'text': 'Connect this Telegram account from GraviQuest Settings first, then talk to Pulsar here.',
            })
        except Exception:
            logger.exception('Could not send unconnected Telegram Pulsar response')
        return JsonResponse({'ok': True})

    # The Telegram typing indicator is best-effort. An expired chat action,
    # temporary Telegram API failure or rate limit must not drop a real message.
    try:
        _telegram_api('sendChatAction', {'chat_id': chat_id, 'action': 'typing'})
    except Exception:
        logger.warning('Telegram typing indicator failed; continuing message', exc_info=True)
    try:
        from .telegram_pulsar import handle_document, handle_message
        from .telegram_work_reports import handle_report_message
        if document and not text:
            _send_telegram_pulsar_messages(
                chat_id, handle_document(pref.user, document, source_key=f"{chat_id}:{message.get('message_id')}"),
            )
            return JsonResponse({'ok': True})
        report_messages = handle_report_message(pref.user, text, source_key=f"{chat_id}:{message.get('message_id')}")
        _send_telegram_pulsar_messages(
            chat_id,
            report_messages if report_messages is not None else handle_message(
                pref.user, text, source_key=f"{chat_id}:{message.get('message_id')}"
            ),
        )
    except Exception:
        logger.exception('Telegram Pulsar message failed chat_id=%s user_id=%s', chat_id, pref.user_id)
        try:
            _telegram_api('sendMessage', {
                'chat_id': chat_id,
                'text': 'Pulsar hit an error while processing that message. Nothing was created. Please try again.',
            })
        except Exception:
            logger.exception('Could not send Telegram Pulsar error response')
    return JsonResponse({'ok': True})

