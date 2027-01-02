"""Authenticated wake-ups for the shared Google Calendar worker."""
from datetime import datetime, timedelta, timezone as utc
from hashlib import sha256
from secrets import compare_digest, token_urlsafe
from uuid import UUID, uuid4

import requests
from django.conf import settings
from django.db.models import F
from django.http import HttpResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .google_calendar_api import CALENDAR_API_ROOT
from .models import WorkspaceStudioGoogleCalendar

WEBHOOK_PATH = '/api/workspace-v2/calendar/google/notifications/'
RENEW_BEFORE = timedelta(hours=12)
WATCH_RETRY = timedelta(hours=1)


def calendar_allowed():
    return getattr(settings, 'GRAVIQUEST_STAGING', False) or (
        getattr(settings, 'WORKSPACE_STUDIO_CALENDAR_ENABLED', False)
        and settings.PUBLIC_BASE_URL == 'https://graviquest.com'
        and bool(getattr(settings, 'GOOGLE_MEETINGS_CALENDAR_ID', ''))
        and settings.GOOGLE_MEETINGS_CALENDAR_ID != 'primary'
    )


def wake_calendar(query):
    return query.update(next_sync_at=timezone.now(), requested_revision=F('requested_revision') + 1)


def watch_active(calendar, now):
    return bool(calendar.watch_expires_at and calendar.watch_expires_at > now)


def maintain_watch(calendar, headers, events_url, now):
    if calendar.watch_expires_at and calendar.watch_expires_at > now + RENEW_BEFORE:
        return
    if calendar.watch_retry_at and calendar.watch_retry_at > now:
        return
    channel = uuid4()
    token = token_urlsafe(32)
    previous = (calendar.watch_channel, calendar.watch_resource)
    try:
        response = requests.post(
            f'{events_url}/watch', headers=headers, timeout=(3, 10),
            json={'id': str(channel), 'type': 'web_hook', 'token': token,
                  'address': f'{settings.PUBLIC_BASE_URL}{WEBHOOK_PATH}',
                  'params': {'ttl': '604800'}},
        )
        response.raise_for_status()
        data = response.json()
        expires = datetime.fromtimestamp(int(data['expiration']) / 1000, tz=utc.utc)
        resource = data['resourceId']
        if data['id'] != str(channel) or not isinstance(resource, str) or not 1 <= len(resource) <= 255 or expires <= now:
            raise ValueError('invalid_calendar_watch_response')
    except (requests.RequestException, KeyError, TypeError, ValueError, OverflowError, OSError):
        calendar.watch_retry_at = now + WATCH_RETRY
        calendar.save(update_fields=['watch_retry_at'])
        return
    calendar.watch_channel = channel
    calendar.watch_token_digest = sha256(token.encode()).hexdigest()
    calendar.watch_resource = resource
    calendar.watch_expires_at = expires
    calendar.watch_retry_at = None
    calendar.watch_message_number = 0
    calendar.save(update_fields=[
        'watch_channel', 'watch_token_digest', 'watch_resource', 'watch_expires_at',
        'watch_retry_at', 'watch_message_number',
    ])
    if all(previous):
        try:
            requests.post(f'{CALENDAR_API_ROOT}/channels/stop', headers=headers, timeout=(3, 5),
                          json={'id': str(previous[0]), 'resourceId': previous[1]})
        except requests.RequestException:
            pass  # The replaced channel will expire on its own.


@csrf_exempt
@require_POST
def google_calendar_notification(request):
    if not calendar_allowed():
        return HttpResponse(status=404)
    token = request.headers.get('X-Goog-Channel-Token', '')
    resource = request.headers.get('X-Goog-Resource-Id', '')
    state = request.headers.get('X-Goog-Resource-State', '')
    if not 32 <= len(token) <= 128 or not 1 <= len(resource) <= 255 or state not in {'sync', 'exists', 'not_exists'}:
        return HttpResponse(status=404)
    try:
        channel = UUID(request.headers.get('X-Goog-Channel-Id', ''))
        number = int(request.headers.get('X-Goog-Message-Number', ''))
        if not 0 < number < 2**63:
            return HttpResponse(status=404)
    except ValueError:
        return HttpResponse(status=404)
    now = timezone.now()
    calendar = WorkspaceStudioGoogleCalendar.objects.filter(
        watch_channel=channel, watch_expires_at__gt=now, watch_resource=resource,
    ).only('pk', 'watch_token_digest').first()
    digest = sha256(token.encode()).hexdigest()
    if not calendar or not compare_digest(calendar.watch_token_digest, digest):
        return HttpResponse(status=404)
    # A newer message already asks the worker to fetch changes for this calendar.
    WorkspaceStudioGoogleCalendar.objects.filter(
        pk=calendar.pk, watch_channel=channel, watch_message_number__lt=number,
    ).update(watch_message_number=number, next_sync_at=now, requested_revision=F('requested_revision') + 1)
    return HttpResponse(status=204)
