from datetime import timedelta
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from .models import WorkspaceMembership, WorkspaceStudioGoogleCalendar, WorkspaceStudioGoogleEvent
from .operating_models import GoogleCalendarConnection, OperatingMeeting
from .platform_runtime_v3 import ensure_platform_workspaces
from .workspace_studio_google_calendar import _publish_pending, _reconcile_event


class WorkspaceStudioGoogleCalendarTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.owner = user_model.objects.create_user(username='owner', email='owner@example.net')
        self.member = user_model.objects.create_user(username='member', email='member@example.net')
        self.workspace = ensure_platform_workspaces(self.owner)['core']
        WorkspaceMembership.objects.get_or_create(workspace=self.workspace, user=self.member)
        self.binding = WorkspaceStudioGoogleCalendar.objects.create(
            workspace=self.workspace,
            connection=GoogleCalendarConnection.objects.create(user=self.owner),
            calendar_id='team-calendar@example.net',
        )
        self.emails = {self.owner.pk: self.owner.email, self.member.pk: self.member.email}
        self.start = timezone.now().replace(microsecond=0)
        self.event = {
            'id': 'existing-event', 'etag': '"v1"', 'summary': 'Planning',
            'start': {'dateTime': self.start.isoformat()},
            'end': {'dateTime': (self.start + timedelta(hours=1)).isoformat()},
            'attendees': [{'email': self.member.email}, {'email': 'external@example.net'}],
            'visibility': 'default', 'recurringEventId': 'original-series',
            'hangoutLink': 'https://meet.google.com/abc-defg-hij',
            'description': 'Provider notes are private to the calendar.',
        }

    def apply(self, event):
        return _reconcile_event(self.binding, event, {}, self.emails)

    def test_import_and_google_updates_are_idempotent_and_preserve_local_content(self):
        self.apply(self.event)
        self.apply(self.event)
        entry = WorkspaceStudioGoogleEvent.objects.get(calendar=self.binding)
        self.assertTrue(entry.recurring)
        self.assertEqual(entry.meet_url, self.event['hangoutLink'])
        self.assertEqual(entry.meeting.notes, '')
        self.assertEqual(entry.meeting.studio_details.participant_ids, [self.member.pk])
        entry.meeting.notes = 'Internal agenda notes'
        entry.meeting.save(update_fields=['notes'])
        self.apply({**self.event, 'summary': 'Renamed in Google'})
        entry.meeting.refresh_from_db()
        self.assertEqual(entry.meeting.title, 'Renamed in Google')
        self.assertEqual(entry.meeting.notes, 'Internal agenda notes')
        self.apply({'id': self.event['id'], 'status': 'cancelled'})
        entry.refresh_from_db()
        self.assertTrue(entry.cancelled)
        self.assertEqual(entry.meet_url, '')
        self.assertEqual(OperatingMeeting.objects.filter(workspace=self.workspace).count(), 1)

    @patch('core.workspace_studio_google_calendar.requests.patch')
    def test_workspace_updates_use_event_revision_and_preserve_external_guests(self, update):
        update.return_value = Mock(ok=True)
        self.apply(self.event)
        meeting = WorkspaceStudioGoogleEvent.objects.get(calendar=self.binding).meeting
        meeting.title = 'Renamed in Workspace'
        meeting.save(update_fields=['title'])
        meeting.studio_details.participant_ids = []
        meeting.studio_details.save(update_fields=['participant_ids'])
        self.apply(self.event)
        kwargs = update.call_args.kwargs
        self.assertEqual(kwargs['headers']['If-Match'], '"v1"')
        self.assertEqual(kwargs['json']['summary'], 'Renamed in Workspace')
        self.assertIn({'email': 'external@example.net'}, kwargs['json']['attendees'])
        self.assertNotIn('description', kwargs['json'])

    @patch('core.workspace_studio_google_calendar.requests.patch')
    def test_conflicting_title_does_not_overwrite_either_edit(self, update):
        self.apply(self.event)
        entry = WorkspaceStudioGoogleEvent.objects.get(calendar=self.binding)
        entry.meeting.title = 'Workspace edit'
        entry.meeting.save(update_fields=['title'])
        self.apply({**self.event, 'summary': 'Google edit'})
        entry.refresh_from_db()
        self.assertEqual(entry.sync_error, 'calendar_edit_conflict')
        self.assertEqual(entry.meeting.title, 'Workspace edit')
        update.assert_not_called()

    def test_private_events_are_not_imported(self):
        self.apply({**self.event, 'visibility': 'private'})
        self.assertFalse(WorkspaceStudioGoogleEvent.objects.filter(calendar=self.binding).exists())

    @patch('core.workspace_studio_google_calendar.requests.post')
    def test_publish_requests_meet_and_keeps_internal_details_out_of_google(self, create):
        self.apply(self.event)
        entry = WorkspaceStudioGoogleEvent.objects.get(calendar=self.binding)
        entry.snapshot = {}
        entry.save(update_fields=['snapshot'])
        create.return_value = Mock(ok=True, status_code=200)
        create.return_value.json.return_value = self.event
        _publish_pending(self.binding, {}, self.emails, set())
        payload = create.call_args.kwargs['json']
        self.assertEqual(payload['id'], entry.event_id)
        self.assertEqual(payload['conferenceData']['createRequest']['conferenceSolutionKey']['type'], 'hangoutsMeet')
        self.assertNotIn('description', payload)
