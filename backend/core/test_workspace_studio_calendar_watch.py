from datetime import timedelta
from hashlib import sha256
from unittest.mock import Mock, patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from .models import Workspace, WorkspaceStudioGoogleCalendar, WorkspaceStudioGoogleEvent
from .operating_models import GoogleCalendarConnection, OperatingMeeting
from .workspace_studio_calendar_watch import WEBHOOK_PATH, maintain_watch, wake_calendar
from .workspace_studio_google_calendar import (
    SyncTokenExpired,
    _events_feed,
    _reconcile_feed_event,
    _sync_calendar,
    queue_meeting_edit,
    sync_due_calendars,
)


@override_settings(GRAVIQUEST_STAGING=True, PUBLIC_BASE_URL='https://staging.graviquest.com')
class WorkspaceCalendarWatchTests(TestCase):
    def setUp(self):
        self.now = timezone.now()
        self.owner = get_user_model().objects.create_user(username='owner', email='owner@example.net')
        self.workspace = Workspace.objects.create(name='Calendar testing', owner=self.owner)
        self.token = 'random-channel-secret-token-for-testing'
        self.calendar = WorkspaceStudioGoogleCalendar.objects.create(
            workspace=self.workspace,
            connection=GoogleCalendarConnection.objects.create(user=self.owner),
            calendar_id='team-calendar@example.net',
            watch_channel=uuid4(), watch_token_digest=sha256(self.token.encode()).hexdigest(),
            watch_resource='google-resource', watch_expires_at=self.now + timedelta(days=2),
            next_sync_at=self.now + timedelta(minutes=10),
        )

    def notification(self, **headers):
        values = {
            'X-Goog-Channel-Id': str(self.calendar.watch_channel),
            'X-Goog-Channel-Token': self.token,
            'X-Goog-Resource-Id': 'google-resource',
            'X-Goog-Resource-State': 'exists',
            'X-Goog-Message-Number': '8',
            **headers,
        }
        return Client(enforce_csrf_checks=True).post(WEBHOOK_PATH, headers=values)

    def test_only_authentic_fresh_messages_wake_the_calendar(self):
        for bad in (
            {'X-Goog-Channel-Token': 'incorrect-calendar-token-with-enough-length'},
            {'X-Goog-Resource-Id': 'different-calendar'},
            {'X-Goog-Channel-Id': str(uuid4())},
            {'X-Goog-Message-Number': str(2**63)},
        ):
            self.assertEqual(self.notification(**bad).status_code, 404)
        self.calendar.refresh_from_db()
        self.assertEqual(self.calendar.requested_revision, 0)
        self.assertEqual(self.notification().status_code, 204)
        self.assertEqual(self.notification().status_code, 204)
        self.assertEqual(self.notification(**{'X-Goog-Message-Number': '7'}).status_code, 204)
        self.calendar.refresh_from_db()
        self.assertEqual(self.calendar.requested_revision, 1)
        self.assertLess(self.calendar.next_sync_at, self.now + timedelta(seconds=5))

    def test_expired_channel_cannot_wake_the_calendar(self):
        self.calendar.watch_expires_at = self.now - timedelta(seconds=1)
        self.calendar.save(update_fields=['watch_expires_at'])
        self.assertEqual(self.notification().status_code, 404)

    @patch('core.workspace_studio_calendar_watch.requests.post')
    def test_renewal_uses_replacement_details_and_stops_previous_channel(self, post):
        self.calendar.watch_expires_at = self.now + timedelta(minutes=5)
        previous = self.calendar.watch_channel

        def response(url, *, json, **kwargs):
            if url.endswith('/watch'):
                return Mock(json=Mock(return_value={'id': json['id'], 'resourceId': 'new-resource',
                                                    'expiration': str(int((self.now+timedelta(days=6)).timestamp()*1000))}))
            return Mock()

        post.side_effect = response
        maintain_watch(self.calendar, {}, 'https://www.googleapis.com/calendar/v3/calendars/conference/events', self.now)
        initial = post.call_args_list[0].kwargs['json']
        self.assertEqual(initial['address'], f'https://staging.graviquest.com{WEBHOOK_PATH}')
        self.calendar.refresh_from_db()
        self.assertNotEqual(self.calendar.watch_channel, previous)
        self.assertEqual(self.calendar.watch_token_digest, sha256(initial['token'].encode()).hexdigest())
        self.assertEqual(post.call_args.kwargs['json'], {'id': str(previous), 'resourceId': 'google-resource'})

    def test_change_during_a_worker_run_stays_queued(self):
        self.calendar.next_sync_at = self.now
        self.calendar.save(update_fields=['next_sync_at'])
        with patch('core.workspace_studio_google_calendar.enabled', return_value=True), patch(
            'core.workspace_studio_google_calendar._sync_calendar',
            side_effect=lambda calendar, _: wake_calendar(WorkspaceStudioGoogleCalendar.objects.filter(pk=calendar.pk)),
        ):
            sync_due_calendars()
        self.calendar.refresh_from_db()
        self.assertEqual(self.calendar.requested_revision, 1)
        self.assertIsNone(self.calendar.lease_until)
        self.assertLess(self.calendar.next_sync_at, self.now + timedelta(seconds=5))

    def test_successful_watch_run_reduces_the_fallback_frequency(self):
        self.calendar.next_sync_at = self.now
        self.calendar.save(update_fields=['next_sync_at'])
        with patch('core.workspace_studio_google_calendar.enabled', return_value=True), patch(
            'core.workspace_studio_google_calendar._sync_calendar',
        ) as sync:
            sync_due_calendars()
        sync.assert_called_once()
        self.calendar.refresh_from_db()
        self.assertGreater(self.calendar.next_sync_at, self.now + timedelta(minutes=14))

    @patch('core.workspace_studio_google_calendar.requests.get')
    def test_incremental_cursor_uses_unchanged_query_through_all_pages(self, get):
        pages = iter([
            {'items': [{'id': 'first'}], 'nextPageToken': 'p2'},
            {'items': [{'id': 'second'}], 'nextSyncToken': 't2'},
        ])
        queries = []

        def page(*_, params, **kwargs):
            queries.append(params.copy())
            return Mock(ok=True, status_code=200, json=Mock(return_value=next(pages)))

        get.side_effect = page
        received = []
        self.assertEqual(_events_feed(self.calendar, {}, 't1', received.append), 't2')
        self.assertEqual(received, [{'id': 'first'}, {'id': 'second'}])
        first = {'singleEvents': 'false', 'showDeleted': 'true', 'maxResults': 250, 'syncToken': 't1'}
        self.assertEqual(queries, [first, {**first, 'pageToken': 'p2'}])
        get.side_effect = None
        get.return_value = Mock(status_code=410)
        with self.assertRaises(SyncTokenExpired):
            _events_feed(self.calendar, {}, 'old')

    @patch('core.workspace_studio_google_calendar._publish_pending')
    @patch('core.workspace_studio_google_calendar._recover_calendar', return_value='fresh-cursor')
    @patch('core.workspace_studio_google_calendar._events_feed', side_effect=SyncTokenExpired)
    @patch('core.workspace_studio_google_calendar._calendar_entry', return_value={'accessRole': 'writer'})
    @patch('core.workspace_studio_google_calendar._headers', return_value={})
    @patch('core.workspace_studio_google_calendar.core_role', return_value='admin')
    def test_expired_incremental_cursor_recovers_without_deleting_workspace_records(self, *mocks):
        meeting = OperatingMeeting.objects.create(
            workspace=self.workspace, owner=self.owner, kind=OperatingMeeting.Kind.WEEKLY,
            title='Internal history', scheduled_for=self.now, notes='Must survive resync',
        )
        self.calendar.full_sync_at = self.now + timedelta(days=1)
        self.calendar.sync_token = 'expired-cursor'
        _sync_calendar(self.calendar, self.now)
        meeting.refresh_from_db()
        self.assertEqual(meeting.notes, 'Must survive resync')
        self.assertEqual(self.calendar.sync_token, 'fresh-cursor')

    def test_linked_edit_wakes_sync_and_deleted_series_keeps_workspace_history(self):
        meeting = OperatingMeeting.objects.create(
            workspace=self.workspace, owner=self.owner, kind=OperatingMeeting.Kind.WEEKLY,
            title='Recurring meeting', scheduled_for=self.now,
        )
        link = WorkspaceStudioGoogleEvent.objects.create(
            calendar=self.calendar, meeting=meeting, event_id='instance', recurring_parent='series',
        )
        with patch('core.workspace_studio_google_calendar.enabled', return_value=True):
            queue_meeting_edit(meeting.pk)
        link.refresh_from_db()
        self.assertTrue(link.pending_push)
        _reconcile_feed_event(self.calendar, {'id': 'series', 'status': 'cancelled'}, {}, {})
        link.refresh_from_db()
        self.assertTrue(link.cancelled)
        self.assertFalse(link.pending_push)
        self.assertTrue(OperatingMeeting.objects.filter(pk=meeting.pk).exists())
