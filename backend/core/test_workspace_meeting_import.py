import io
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from openpyxl import Workbook

from .models import WorkspaceMembership
from .operating_models import OperatingMeeting, OperatingProcess, OperatingTask
from .platform_runtime_v3 import ensure_platform_workspaces


@override_settings(WORKSPACE_STUDIO_ENABLED=True)
class WorkspaceMeetingImportTests(TestCase):
    url = '/api/workspace-v2/meetings/import/'

    def setUp(self):
        users = get_user_model().objects
        self.owner = users.create_user('owner', email='import-owner@example.test')
        self.member = users.create_user('member', email='import-member@example.test')
        self.workspace = ensure_platform_workspaces(self.owner)['core']
        WorkspaceMembership.objects.get_or_create(workspace=self.workspace, user=self.member)
        self.client.force_login(self.owner)

    def upload(self, mode, text=None, filename=None, mapping=None):
        payload = {'mode': mode}
        if filename:
            payload['source'] = SimpleUploadedFile(filename, text)
        else:
            payload['pasted'] = text
        if mapping is not None:
            payload['mapping'] = json.dumps({key: value for key, value in mapping.items() if value})
        return self.client.post(self.url, payload)

    def test_preview_commit_retry_and_decisions(self):
        from .models import ResearchProject
        from .test_workspace_studio import bind_project
        project = ResearchProject.objects.create(workspace=self.workspace, owner=self.owner, title='Follow up')
        task = OperatingTask.objects.create(workspace=self.workspace, project=project, title='Follow up', owner=self.owner)
        area = OperatingProcess.objects.create(workspace=self.workspace, name='Import area', key='import-test')
        bind_project(project, area)
        row = {'Subject': 'Imported meeting', 'start': '2026-03-20T08:30:00Z', 'duration': 45,
               'participants': [self.member.email, 'unknown@example.test'], 'area': area.pk,
               'agenda': ['Discuss results'], 'decisions': 'Publish review', 'actions': [str(task.pk), 'Draft summary'],
               'recurrence': 'weekly', 'repeat_end': '2026-04-03'}
        source = json.dumps([row, row, {**row, 'Subject': ''}])
        mapping = self.upload('columns', source).json()['mapping']
        preview = self.upload('preview', source, mapping=mapping).json()['rows']
        self.assertEqual([item['status'] for item in preview], ['ready', 'duplicate', 'invalid'])
        self.assertTrue(preview[0]['warnings'])
        self.assertEqual(OperatingMeeting.objects.count(), 0)
        with patch('core.workspace_studio_google_calendar.queue_new_meeting') as external:
            created = self.upload('import', source, mapping=mapping)
            self.assertEqual(created.status_code, 201, created.content)
            external.assert_not_called()
        meeting = OperatingMeeting.objects.get(workspace=self.workspace)
        self.assertEqual(meeting.process, area)
        self.assertEqual(meeting.decisions, 'Publish review')
        self.assertIn('Draft summary', meeting.notes)
        self.assertEqual(meeting.studio_details.participant_ids, [self.member.pk])
        self.assertEqual(meeting.studio_details.followups, [f'task:{task.pk}'])
        self.assertEqual(meeting.studio_details.series.end.isoformat(), '2026-04-03')
        self.assertEqual(self.upload('import', source, mapping=mapping).json()['created'], [])

    def test_table_and_icalendar_use_the_same_mapping_preview(self):
        workbook = Workbook()
        workbook.active.append(['title', 'date', 'start'])
        workbook.active.append(['Spreadsheet session', '2026-12-10', '13:00'])
        data = io.BytesIO()
        workbook.save(data)
        for name, payload in [('meetings.xlsx', data.getvalue()),
                              ('meetings.csv', b'title,date,start\nPlanning,2026-12-10,13:00'),
                              ('meetings.ics', b'BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\n'
                               b'UID:import-test\r\nSUMMARY:Weekly review\r\nDTSTART:20261210T093000Z\r\n'
                               b'DTEND:20261210T103000Z\r\nRRULE:FREQ=WEEKLY;COUNT=3\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n')]:
            with self.subTest(name=name):
                columns = self.upload('columns', payload, name)
                self.assertEqual(columns.status_code, 200, columns.content)
                preview = self.upload('preview', payload, name, columns.json()['mapping'])
                self.assertEqual(preview.status_code, 200, preview.content)
                row = preview.json()['rows'][0]
                self.assertEqual(row['status'], 'ready', row)
                self.assertEqual(row['time'], '13:00')

    def test_anonymous_cannot_preview_or_import(self):
        self.client.logout()
        response = self.upload('columns', 'title,date,start\nPrivate,2026-12-10,13:00')
        self.assertEqual(response.status_code, 401)
