"""Date-only planning fields and durable task scheduling writes."""

import re
from contextlib import nullcontext
from datetime import date

from django.core.exceptions import ValidationError
from django.http import JsonResponse


MAX_DURATION = 3650
WORKFLOW_FIELDS = ('start_date', 'deadline', 'duration_days', 'end_time')


def schedule_date(value):
    if value in ('', None):
        return None
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() == value:
            return parsed
    except (TypeError, ValueError):
        pass
    raise ValidationError('invalid_schedule_date')


def task_schedule(task):
    override = task.source_metadata.get('studio_schedule')
    if not isinstance(override, dict):
        return {}
    projected = {}
    if 'start_date' in override:
        try:
            projected['start_date'] = date_value(schedule_date(override['start_date']))
        except ValidationError:
            pass
    if override.get('use_canonical_due') is True:
        projected['use_canonical_due'] = True
    return projected


def validate_task_dates(task, start, deadline):
    if start and deadline and deadline < start:
        raise ValidationError('invalid_schedule_interval')
    if task and deadline is None:
        if task.meeting_id:
            raise ValidationError('meeting_action_requires_deadline')
        if task.initiative_id and not any((task.parent_id, task.cycle_id, task.source_key)):
            raise ValidationError('task_requires_due_date')


def validate_workflow_schedule(values):
    if not isinstance(values, dict) or set(values) != set(WORKFLOW_FIELDS):
        raise ValidationError('invalid_workflow_schedule')
    start = schedule_date(values['start_date'])
    deadline = schedule_date(values['deadline'])
    if not start or (deadline and deadline < start):
        raise ValidationError('invalid_schedule_interval')
    duration = values['duration_days']
    if duration is not None and (type(duration) is not int or not 1 <= duration <= MAX_DURATION):
        raise ValidationError('invalid_duration')
    if duration and start.toordinal() + duration - 1 > date.max.toordinal():
        raise ValidationError('invalid_schedule_interval')
    cutoff = values['end_time']
    if not isinstance(cutoff, str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', cutoff):
        raise ValidationError('invalid_workflow_schedule')
    return {
        'start_date': start.isoformat(),
        'deadline': deadline.isoformat() if deadline else '',
        'duration_days': duration,
        'end_time': cutoff,
    }


def date_value(value):
    return value.isoformat() if value else None


def changes_between(before, after):
    return {key: {'from': before.get(key), 'to': value}
            for key, value in after.items() if before.get(key) != value}


def save_task_date_batch(request, workspace, updates):
    """Validate the entire authorized set before persisting any date change."""
    from . import operating_api
    from .canonical_models import CanonicalProject
    from .canonical_projects import suppress
    from .canonical_task_outbox import queue_task_sync
    from .operating_models import OperatingTask, OperatingTaskConsolidation, WorkStatus
    from .platform_access import access_batch, can_edit, can_view
    from .platform_models import ProjectAuditEvent
    from .studio_storage import team_folder_pending
    from .task_board_api import _log
    from .workspace_studio_api import error
    from .workspace_studio_trash_models import exclude_trashed, is_trashed

    if not operating_api._editable(request, workspace):
        return error('permission_denied', 403)
    if not isinstance(updates, list) or not 1 <= len(updates) <= 150:
        return error('invalid_schedule_batch', 400)
    changes = {}
    try:
        for value in updates:
            if (not isinstance(value, dict) or set(value) !=
                    {'id', 'start_date', 'due_date', 'duration_days', 'expected_updated_at'}
                    or not isinstance(value['expected_updated_at'], str)):
                raise ValidationError('invalid_schedule_batch')
            pk, duration = value['id'], value['duration_days']
            if type(pk) is not int or not 1 <= pk <= 9223372036854775807 or pk in changes:
                raise ValidationError('invalid_schedule_batch')
            if duration is not None and (type(duration) is not int or not 1 <= duration <= MAX_DURATION):
                raise ValidationError('invalid_duration')
            start = schedule_date(value['start_date'])
            due = schedule_date(value['due_date'])
            changes[pk] = (start, due, duration, value['expected_updated_at'])
    except ValidationError as exc:
        return error(exc.messages[0], 400)

    from . import studio_scope
    candidates = studio_scope.tasks(workspace).filter(pk__in=changes)
    rows = list(exclude_trashed(candidates, workspace, 'task')
                .exclude(status=WorkStatus.ARCHIVED)
                .exclude(pk__in=OperatingTaskConsolidation.objects.values('source_id'))
                .select_related('workspace', 'project__workspace')
                .order_by('pk').select_for_update(of=('self',)))
    if len(rows) != len(changes):
        return error('task_not_found', 404)
    project = rows[0].project
    if any(row.project_id != rows[0].project_id for row in rows):
        return error('invalid_schedule_batch', 400)
    if project and (project.archived or is_trashed(workspace, 'project', project.pk) or not can_view(request.user, project)):
        return error('task_not_found', 404)
    with access_batch(request.user, rows):
        if any(not can_view(request.user, row) for row in rows):
            return error('task_not_found', 404)
        if any(not can_edit(request.user, row) for row in rows):
            return error('permission_denied', 403)

    pending = bool(project and (team_folder_pending(project.pk) or
                   CanonicalProject.objects.filter(project=project, enabled=True).exists()))
    tasks = []
    for row in rows:
        start, deadline, duration, expected = changes[row.pk]
        try:
            validate_task_dates(row, start, deadline)
        except ValidationError as exc:
            return error(exc.messages[0], 400)
        old_schedule = task_schedule(row)
        before = {
            'start_date': old_schedule.get('start_date'),
            'due_date': date_value(row.due_date),
            'duration_days': row.studio_duration_days,
        }
        after = {'start_date': date_value(start), 'due_date': date_value(deadline), 'duration_days': duration}
        needs_save = before != after or 'start_date' not in old_schedule or not old_schedule.get('use_canonical_due')
        if needs_save and expected != row.updated_at.isoformat():
            return error('task_changed_elsewhere', 409)
        tasks.append((row, before, after, deadline, needs_save))

    result = []
    for row, before, after, deadline, needs_save in tasks:
        if needs_save:
            detail = {'changes': changes_between(before, after)}
            row.source_metadata = {
                **row.source_metadata,
                'studio_schedule': {'start_date': after['start_date'], 'use_canonical_due': True},
            }
            row.due_date = deadline
            row.studio_duration_days = after['duration_days']
            with suppress() if pending else nullcontext():
                try:
                    row.save(update_fields=['source_metadata', 'due_date', 'studio_duration_days', 'updated_at'])
                except ValidationError:
                    return error('invalid_task_hierarchy', 409)
                if project:
                    ProjectAuditEvent.objects.create(project=project, actor=request.user, action='task_updated',
                        object_type='OperatingTask', object_id=str(row.pk), detail=detail)
            if pending:
                queue_task_sync(row)
            _log(request, row, 'task.schedule_changed', detail)
        result.append({'id': row.pk, **after, 'updated_at': row.updated_at.isoformat()})
    return JsonResponse({'ok': True, 'tasks': result, **({'canonical_sync': 'pending'} if pending else {})})
