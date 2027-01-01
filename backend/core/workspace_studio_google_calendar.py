"""Synchronize the connected Core workspace with one Google Calendar."""
import hashlib
import logging
from datetime import datetime, time, timedelta, timezone as utc
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo

import requests
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from . import google_calendar_api as google
from .models import (
    WorkspaceMembership,
    WorkspaceStudioGoogleCalendar,
    WorkspaceStudioGoogleEvent,
    WorkspaceStudioMeetingDetails,
)
from .operating_models import GoogleCalendarConnection, OperatingMeeting, WorkStatus
from .platform_runtime_v3 import core_role
from .workspace_studio_calendar_watch import calendar_allowed, maintain_watch, wake_calendar, watch_active

logger = logging.getLogger(__name__)
TEHRAN = ZoneInfo('Asia/Tehran')
CALENDAR_NAME = 'GraviQuest'
PUSH_RECOVERY_INTERVAL = timedelta(minutes=15)
POLL_RECOVERY_INTERVAL = timedelta(minutes=2)
FULL_RECOVERY_INTERVAL = timedelta(days=1)
LEASE_INTERVAL = timedelta(minutes=6)
REQUEST_ERRORS = (requests.RequestException, google.GoogleCalendarError, ValueError)


class SyncTokenExpired(Exception):
    pass


def enabled():
    return calendar_allowed() and all(google.calendar_oauth_credentials())


def _event_url(calendar, event_id=''):
    base = f'{google.CALENDAR_API_ROOT}/calendars/{quote(calendar.calendar_id, safe="")}/events'
    return f'{base}/{quote(event_id, safe="")}' if event_id else base


def _provider(response):
    if not response.ok:
        raise google.GoogleCalendarError(f'workspace_calendar_http_{response.status_code}')
    return response.json()


def _calendar_entry(headers, calendar_id):
    return _provider(requests.get(
        f'{google.CALENDAR_API_ROOT}/users/me/calendarList/{quote(calendar_id, safe="")}',
        headers=headers, timeout=(3, 10),
    ))


def _choose_calendar(headers):
    url = f'{google.CALENDAR_API_ROOT}/users/me/calendarList'
    params = {'minAccessRole': 'writer', 'showHidden': 'true', 'maxResults': 250}
    exact = getattr(settings, 'GOOGLE_MEETINGS_CALENDAR_ID', '')
    matches = []
    while True:
        page = _provider(requests.get(url, headers=headers, params=params, timeout=(3, 10)))
        matches.extend(
            item['id'] for item in page.get('items', []) if item.get('id')
            and item.get('accessRole') in {'writer', 'owner'}
            and (item['id'] == exact if exact else item.get('summary') == CALENDAR_NAME)
        )
        if not page.get('nextPageToken'):
            break
        params['pageToken'] = page['nextPageToken']
    if len(matches) != 1:
        raise google.GoogleCalendarError('shared_calendar_not_unique')
    return matches[0]


def _headers(connection):
    return {'Authorization': f'Bearer {google._access_token(connection)}'}


def calendar_status(request, workspace):
    if not enabled() or core_role(request.user, workspace) not in {'owner', 'admin'}:
        return {}
    binding = WorkspaceStudioGoogleCalendar.objects.filter(workspace=workspace).first()
    return {'available': True, 'active': binding is not None,
            'last_sync': binding.last_sync_at if binding else None,
            'push_active': bool(binding and watch_active(binding, timezone.now())),
            'error': binding.sync_error if binding else '',
            'authorized': GoogleCalendarConnection.objects.filter(user=request.user).exists()}


def calendar_view(request, workspace):
    if not enabled() or core_role(request.user, workspace) not in {'owner', 'admin'}:
        return JsonResponse({'ok': False, 'error': 'permission_denied'}, status=403)
    if request.method == 'GET':
        return JsonResponse({'ok': True, **calendar_status(request, workspace)})
    if WorkspaceStudioGoogleCalendar.objects.filter(workspace=workspace).exists():
        return JsonResponse({'ok': True, 'active': True})
    connection = GoogleCalendarConnection.objects.filter(user=request.user).first()
    if not connection:
        return JsonResponse({'ok': False, 'error': 'google_authorization_required'}, status=409)
    try:
        calendar_id = _choose_calendar(_headers(connection))
    except (requests.RequestException, google.GoogleCalendarError, ValueError):
        return JsonResponse({'ok': False, 'error': 'shared_calendar_unavailable'}, status=502)
    WorkspaceStudioGoogleCalendar.objects.get_or_create(
        workspace=workspace, defaults={'connection': connection, 'calendar_id': calendar_id},
    )
    return JsonResponse({'ok': True, 'active': True})


def queue_new_meeting(details):
    """Bind new meetings only after the workspace explicitly enables sync."""
    if not enabled() or details.series_id:
        return
    meeting = details.meeting
    calendar = WorkspaceStudioGoogleCalendar.objects.filter(workspace_id=meeting.workspace_id).first()
    if calendar:
        namespace = 'gq-staging' if getattr(settings, 'GRAVIQUEST_STAGING', False) else 'gq-production'
        stable_id = hashlib.sha256(f'{namespace}:{calendar.calendar_id}:{meeting.pk}'.encode()).hexdigest()
        WorkspaceStudioGoogleEvent.objects.get_or_create(
            meeting=meeting, defaults={'calendar': calendar, 'event_id': stable_id},
        )
        wake_calendar(WorkspaceStudioGoogleCalendar.objects.filter(pk=calendar.pk))


def queue_meeting_edit(meeting_id):
    if not enabled():
        return
    links = WorkspaceStudioGoogleEvent.objects.filter(meeting_id=meeting_id, cancelled=False, all_day=False)
    if links.update(pending_push=True):
        wake_calendar(WorkspaceStudioGoogleCalendar.objects.filter(workspacestudiogoogleevent__in=links))


def _member_emails(workspace_id):
    return {
        user_id: email.strip().lower()
        for user_id, email in WorkspaceMembership.objects.filter(
            workspace_id=workspace_id, user__is_active=True,
        ).exclude(user__email='').values_list('user_id', 'user__email')
        if not email.lower().endswith('@example.test') and email.lower() != 'info@graviquest.com'
    }


def _utc(value):
    return value.astimezone(utc.utc).isoformat()


def _google_time(value):
    if value.get('dateTime'):
        moment = parse_datetime(value['dateTime'])
        return moment if moment and timezone.is_aware(moment) else None
    day = parse_date(value.get('date', ''))
    return datetime.combine(day, time.min, tzinfo=TEHRAN) if day else None


def _remote_fields(event, emails):
    start, end = [_google_time(event.get(field) or {}) for field in ('start', 'end')]
    if not start or not end or end <= start:
        return None
    valid = set(emails.values())
    attendees = sorted({
        email for attendee in event.get('attendees', [])
        if (email := str(attendee.get('email') or '').strip().lower()) in valid
    })
    return {
        'title': str(event.get('summary') or 'Google Calendar event')[:220],
        'start': _utc(start),
        'duration': max(1, int((end-start).total_seconds() // 60)),
        'attendees': attendees,
    }


def _local_fields(meeting, details, emails):
    return {
        'title': meeting.title, 'start': _utc(meeting.scheduled_for), 'duration': meeting.duration_minutes,
        'attendees': sorted({emails[pk] for pk in [meeting.owner_id, *details.participant_ids] if pk in emails}),
    }


def _meet_url(event):
    candidates = [event.get('hangoutLink')] + [
        entry.get('uri') for entry in (event.get('conferenceData') or {}).get('entryPoints', [])
        if entry.get('entryPointType') == 'video'
    ]
    for candidate in candidates:
        try:
            url = urlsplit(candidate or '')
        except ValueError:
            continue
        if url.scheme == 'https' and url.netloc == 'meet.google.com' and url.path.strip('/'):
            return f'https://meet.google.com{url.path}'
    return ''


def _provider_fields(values, event=None, emails=None):
    start = parse_datetime(values['start'])
    result = {
        'summary': values['title'],
        'start': {'dateTime': start.isoformat(), 'timeZone': 'Asia/Tehran'},
        'end': {'dateTime': (start + timedelta(minutes=values['duration'])).isoformat(), 'timeZone': 'Asia/Tehran'},
    }
    selected = set(values['attendees'])
    known = set((emails or {}).values())
    attendees = []
    for guest in (event or {}).get('attendees', []):
        email = str(guest.get('email') or '').strip().lower()
        if email and (email not in known or email in selected or guest.get('organizer')):
            attendees.append(guest)
        selected.discard(email)
    result['attendees'] = attendees + [{'email': email} for email in sorted(selected)]
    return result


def _save_remote(meeting, details, values, emails):
    meeting.title = values['title']
    meeting.scheduled_for = parse_datetime(values['start'])
    meeting.duration_minutes = values['duration']
    meeting.save(update_fields=['title', 'scheduled_for', 'duration_minutes', 'updated_at'])
    details.participant_ids = sorted(pk for pk, email in emails.items()
                                     if pk != meeting.owner_id and email in values['attendees'])
    details.save(update_fields=['participant_ids'])


def _merge(local, remote, base):
    merged = dict(remote)
    for field in ('title', 'attendees'):
        if local[field] != base[field]:
            if remote[field] != base[field] and remote[field] != local[field]:
                return None
            merged[field] = local[field]
    time_fields = ('start', 'duration')
    origin = tuple(base[field] for field in time_fields)
    internal = tuple(local[field] for field in time_fields)
    external = tuple(remote[field] for field in time_fields)
    if internal != origin:
        if external != origin and external != internal:
            return None
        merged.update(zip(time_fields, internal, strict=True))
    return merged


def _import_event(calendar, event, values, emails):
    candidates = list(OperatingMeeting.objects.filter(
        workspace_id=calendar.workspace_id, title=values['title'],
        scheduled_for=values['start'], duration_minutes=values['duration'],
        studio_google_event__isnull=True, studio_details__series__isnull=True,
    )[:2])
    if len(candidates) > 1:
        return None
    organizer = str((event.get('organizer') or {}).get('email') or '').lower()
    owner = next((pk for pk, email in emails.items() if email == organizer), calendar.connection.user_id)
    meeting = candidates[0] if candidates else OperatingMeeting.objects.create(
        workspace_id=calendar.workspace_id, owner_id=owner, kind=OperatingMeeting.Kind.WEEKLY,
        title=values['title'], scheduled_for=values['start'], duration_minutes=values['duration'],
    )
    return WorkspaceStudioGoogleEvent.objects.create(calendar=calendar, meeting=meeting, event_id=event['id'])


@transaction.atomic
def _reconcile_event(calendar, event, headers, emails):
    event_id = event.get('id')
    if not event_id:
        return
    entry = WorkspaceStudioGoogleEvent.objects.filter(calendar=calendar, event_id=event_id).first()
    if event.get('status') == 'cancelled':
        if entry:
            entry.cancelled = True
            entry.meet_url = ''
            entry.sync_error = ''
            entry.pending_push = False
            entry.save(update_fields=['cancelled', 'meet_url', 'sync_error', 'pending_push'])
        return
    if event.get('visibility') in {'private', 'confidential'} or event.get('eventType', 'default') != 'default':
        if entry:
            entry.cancelled = True
            entry.meet_url = ''
            entry.sync_error = 'google_event_not_shared'
            entry.pending_push = False
            entry.save(update_fields=['cancelled', 'meet_url', 'sync_error', 'pending_push'])
        return
    remote = _remote_fields(event, emails)
    if not remote:
        return
    entry = entry or _import_event(calendar, event, remote, emails)
    if not entry:
        return
    meeting = OperatingMeeting.objects.select_for_update().get(pk=entry.meeting_id)
    details, _ = WorkspaceStudioMeetingDetails.objects.get_or_create(meeting=meeting)
    local = _local_fields(meeting, details, emails)
    entry.all_day = 'date' in (event.get('start') or {})
    entry.recurring_parent = str(event.get('recurringEventId') or '')[:255]
    entry.recurring = bool(entry.recurring_parent)
    # The owner is implicit in Workspace. Keep the comparison in that same representation.
    implicit_owner = emails.get(meeting.owner_id)
    if implicit_owner and implicit_owner not in remote['attendees']:
        remote['attendees'] = sorted([*remote['attendees'], implicit_owner])
    merged = _merge(local, remote, entry.snapshot) if entry.snapshot and not entry.all_day else remote
    if merged is None:
        entry.sync_error = 'calendar_edit_conflict'
        entry.pending_push = False
        entry.save(update_fields=['sync_error', 'pending_push'])
        return
    if merged != remote:
        etag = event.get('etag')
        if not etag:
            raise google.GoogleCalendarError('calendar_etag_missing')
        changes = _provider_fields(merged, event, emails)
        fields = {'title': ('summary',), 'start': ('start','end'), 'duration': ('start','end'), 'attendees': ('attendees',)}
        changed = {key for field, names in fields.items() if merged[field] != remote[field] for key in names}
        _provider(requests.patch(
            _event_url(calendar, event_id), headers={**headers, 'If-Match': etag},
            json={key: changes[key] for key in changed}, params={'conferenceDataVersion': 1, 'sendUpdates': 'all'},
            timeout=(3, 10),
        ))
    if merged != local:
        _save_remote(meeting, details, merged, emails)
    entry.snapshot = merged
    entry.meet_url = _meet_url(event)
    entry.cancelled = False
    entry.sync_error = ''
    entry.pending_push = False
    entry.save(update_fields=['snapshot', 'meet_url', 'cancelled', 'all_day', 'recurring',
                              'recurring_parent', 'sync_error', 'pending_push'])


def _list_events(calendar, headers):
    params = {'singleEvents': 'true', 'showDeleted': 'true', 'maxResults': 250,
              'timeMax': (timezone.now() + timedelta(days=366)).isoformat()}
    while True:
        page = _provider(requests.get(_event_url(calendar), headers=headers, params=params, timeout=(3, 15)))
        yield from page.get('items', [])
        if not page.get('nextPageToken'):
            return
        params['pageToken'] = page['nextPageToken']


def _publish_pending(calendar, headers, emails, seen=()):
    for entry in WorkspaceStudioGoogleEvent.objects.filter(calendar=calendar, snapshot={}, cancelled=False).select_related(
        'meeting', 'meeting__studio_details',
    ):
        if entry.event_id in seen:
            continue
        meeting = entry.meeting
        values = _local_fields(meeting, meeting.studio_details, emails)
        payload = _provider_fields(values)
        payload['id'] = entry.event_id
        payload['conferenceData'] = {'createRequest': {
            'requestId': entry.event_id, 'conferenceSolutionKey': {'type': 'hangoutsMeet'},
        }}
        response = requests.post(
            _event_url(calendar), headers=headers, json=payload,
            params={'conferenceDataVersion': 1, 'sendUpdates': 'all'}, timeout=(3, 10),
        )
        if response.status_code == 409:
            response = requests.get(_event_url(calendar, entry.event_id), headers=headers, timeout=(3, 10))
        event = _provider(response)
        _reconcile_event(calendar, event, headers, emails)


def _revisit_event(calendar, event_id, headers, emails):
    response = requests.get(_event_url(calendar, event_id), headers=headers, timeout=(3, 10))
    event = ({'id': event_id, 'status': 'cancelled'} if response.status_code in {404, 410}
             else _provider(response))
    _reconcile_event(calendar, event, headers, emails)


def _events_feed(calendar, headers, token='', reconcile=None):
    """Use one unexpanded feed for the cursor so recurring changes are finite."""
    params = {'singleEvents': 'false', 'showDeleted': 'true', 'maxResults': 250}
    if token:
        params['syncToken'] = token
    while True:
        response = requests.get(_event_url(calendar), headers=headers, params=params, timeout=(3, 15))
        if token and response.status_code == 410:
            raise SyncTokenExpired
        page = _provider(response)
        if reconcile:
            for event in page.get('items', []):
                reconcile(event)
        next_page = page.get('nextPageToken')
        if not next_page:
            if not page.get('nextSyncToken'):
                raise google.GoogleCalendarError('calendar_sync_token_missing')
            return page['nextSyncToken']
        params['pageToken'] = next_page


def _reconcile_feed_event(calendar, event, headers, emails):
    event_id = event.get('id')
    if not event_id:
        return
    occurrences = WorkspaceStudioGoogleEvent.objects.filter(calendar=calendar, recurring_parent=event_id)
    if event.get('status') == 'cancelled':
        occurrences.exclude(sync_error='google_event_not_shared').update(cancelled=True, meet_url='', pending_push=False)
        _reconcile_event(calendar, event, headers, emails)
        return
    if not event.get('recurrence'):
        _reconcile_event(calendar, event, headers, emails)
        for instance_id in occurrences.filter(cancelled=False).values_list('event_id', flat=True):
            _revisit_event(calendar, instance_id, headers, emails)
        return
    if event.get('visibility') in {'private', 'confidential'} or event.get('eventType', 'default') != 'default':
        occurrences.update(cancelled=True, meet_url='', pending_push=False, sync_error='google_event_not_shared')
        return
    params = {'showDeleted': 'true', 'maxResults': 250,
              'timeMax': (timezone.now() + timedelta(days=366)).isoformat()}
    seen = set()
    while True:
        data = _provider(requests.get(f'{_event_url(calendar, event_id)}/instances', headers=headers,
                                     params=params, timeout=(3, 15)))
        for instance in data.get('items', []):
            seen.add(instance.get('id'))
            _reconcile_event(calendar, instance, headers, emails)
        if not data.get('nextPageToken'):
            break
        params['pageToken'] = data['nextPageToken']
    for instance_id in occurrences.filter(cancelled=False).exclude(event_id__in=seen).values_list('event_id', flat=True):
        _revisit_event(calendar, instance_id, headers, emails)


def _recover_calendar(calendar, headers, emails):
    # Capture the cursor before the expanded read so changes during recovery are replayed.
    token = _events_feed(calendar, headers)
    seen = set()
    for event in _list_events(calendar, headers):
        seen.add(event.get('id'))
        _reconcile_event(calendar, event, headers, emails)
    linked = WorkspaceStudioGoogleEvent.objects.filter(calendar=calendar, cancelled=False)
    for event_id in linked.exclude(Q(event_id__in=seen) | Q(snapshot={})).values_list('event_id', flat=True):
        _revisit_event(calendar, event_id, headers, emails)
    return token


def _sync_calendar(calendar, now):
    if core_role(calendar.connection.user, calendar.workspace) not in {'owner', 'admin'}:
        raise google.GoogleCalendarError('calendar_admin_access_revoked')
    headers = _headers(calendar.connection)
    if _calendar_entry(headers, calendar.calendar_id).get('accessRole') not in {'owner', 'writer'}:
        raise google.GoogleCalendarError('calendar_write_access_revoked')
    maintain_watch(calendar, headers, _event_url(calendar), now)
    emails = _member_emails(calendar.workspace_id)
    token = calendar.sync_token
    if token and calendar.full_sync_at and calendar.full_sync_at > now:
        try:
            token = _events_feed(calendar, headers, token, reconcile=lambda event: _reconcile_feed_event(
                calendar, event, headers, emails,
            ))
        except SyncTokenExpired:
            token = ''
    else:
        token = ''
    if not token:
        token = _recover_calendar(calendar, headers, emails)
        calendar.full_sync_at = timezone.now() + FULL_RECOVERY_INTERVAL
    pending = WorkspaceStudioGoogleEvent.objects.filter(calendar=calendar, pending_push=True, cancelled=False)
    for event_id in pending.exclude(snapshot={}).values_list('event_id', flat=True):
        _revisit_event(calendar, event_id, headers, emails)
    _publish_pending(calendar, headers, emails)
    calendar.sync_token = token
    calendar.last_sync_at = timezone.now()


def sync_due_calendars():
    if not enabled():
        return
    now = timezone.now()
    due = (WorkspaceStudioGoogleCalendar.objects.filter(Q(next_sync_at__isnull=True) | Q(next_sync_at__lte=now))
           .filter(Q(lease_until__isnull=True) | Q(lease_until__lte=now)))
    if not getattr(settings, 'GRAVIQUEST_STAGING', False):
        due = due.filter(calendar_id=settings.GOOGLE_MEETINGS_CALENDAR_ID,
                         workspace__platform_profile__purpose='core', workspace__platform_profile__is_default=True,
                         connection__user__is_active=True)
    for calendar in due.select_related('connection__user'):
        if not getattr(settings, 'GRAVIQUEST_STAGING', False) and core_role(
                calendar.connection.user, calendar.workspace) not in {'owner', 'admin'}:
            continue
        started = timezone.now()
        lease = started + LEASE_INTERVAL
        claimed = due.filter(pk=calendar.pk)
        if not claimed.update(lease_until=lease):
            continue
        error = 'google_calendar_sync_deferred'
        try:
            _sync_calendar(calendar, started)
            error = ''
        except REQUEST_ERRORS:
            logger.warning('Workspace Google Calendar sync deferred for workspace %s', calendar.workspace_id)
        finally:
            updated = WorkspaceStudioGoogleCalendar.objects.filter(pk=calendar.pk, lease_until=lease)
            # Only the claimed run may move the next scheduled check past a queued change.
            interval = (PUSH_RECOVERY_INTERVAL if not error and watch_active(calendar, timezone.now())
                        else POLL_RECOVERY_INTERVAL)
            updated.filter(requested_revision=calendar.requested_revision).update(next_sync_at=timezone.now()+interval)
            updated.update(lease_until=None, sync_error=error, last_sync_at=calendar.last_sync_at,
                           sync_token=calendar.sync_token, full_sync_at=calendar.full_sync_at)
