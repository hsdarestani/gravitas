from datetime import date
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from .canonical_models import CanonicalProject, CanonicalTaskSyncOutbox
from .layer_models import ActivityEvent
from .models import ResearchProject, WorkspaceStudioCanvas
from .operating_models import OperatingTask, WorkStatus
from .platform_models import ProjectAuditEvent
from .platform_runtime_v3 import ensure_platform_workspaces
from .workspace_studio_trash_models import WorkspaceStudioTrash


@override_settings(WORKSPACE_STUDIO_ENABLED=True)
class WorkspaceStudioSchedulingTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user('workflow-schedule@example.test')
        spaces = ensure_platform_workspaces(self.owner)
        self.workspace = spaces['core']
        self.project = ResearchProject.objects.create(workspace=spaces['research'], owner=self.owner, title='Schedule')
        from .test_workspace_studio import bind_project
        from .operating_models import OperatingProcess
        bind_project(self.project, OperatingProcess.objects.create(workspace=self.workspace, key='qa', name='QA'))
        self.client.force_login(self.owner)

    def make_task(self, title):
        return OperatingTask.objects.create(workspace=self.workspace, project=self.project, title=title,
                                            owner=self.owner, definition_of_done='Reviewed', status=WorkStatus.READY)

    def update_payload(self, task, **fields):
        return {'id': task.pk, 'start_date': '2026-12-15', 'due_date': '2026-12-16',
                'duration_days': 2, 'expected_updated_at': task.updated_at.isoformat(), **fields}

    def task_batch(self, *rows):
        return self.client.post('/api/workspace-v2/schedule/', {'tasks': rows}, content_type='application/json')

    def test_creation_and_state_preserve_date_only_values(self):
        response = self.client.post('/api/workspace-v2/tasks/', {
            'project_id': self.project.pk, 'title': 'Schedule during creation', 'definition_of_done': 'Reviewed',
            'status': 'ready', 'client_create_id': str(uuid4()), 'start_date': '2026-12-15',
            'due_date': '2026-12-18', 'duration_days': 3,
        }, content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        task = OperatingTask.objects.get(pk=response.json()['id'])
        self.assertEqual(task.due_date, date(2026, 12, 18))
        state = self.client.get('/api/workspace-v2/state/').json()
        row = next(item for item in state['tasks'] if item['id'] == task.pk)
        self.assertEqual(row['schedule_override'], {'start_date': '2026-12-15', 'use_canonical_due': True})
        self.assertEqual(row['duration_days'], 3)

    def test_batch_is_atomic_for_stale_and_trashed_tasks(self):
        main, dependent = self.make_task('First'), self.make_task('Second')
        response = self.task_batch(self.update_payload(main), self.update_payload(dependent, expected_updated_at='stale'))
        self.assertEqual(response.status_code, 409, response.content)
        main.refresh_from_db()
        self.assertIsNone(main.due_date)
        WorkspaceStudioTrash.objects.create(workspace=self.workspace, kind='task', object_id=dependent.pk, actor=self.owner)
        response = self.task_batch(self.update_payload(main), self.update_payload(dependent))
        self.assertEqual(response.status_code, 404, response.content)
        main.refresh_from_db()
        self.assertIsNone(main.due_date)

    def test_batch_commits_and_audits_without_native_request(self):
        task = self.make_task('Canonical task')
        CanonicalProject.objects.create(project=self.project, enabled=True)
        payload = self.update_payload(task)
        with patch('core.canonical_projects.dav_read', side_effect=AssertionError('unexpected synchronous DAV')):
            response = self.task_batch(payload)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['canonical_sync'], 'pending')
        result = response.json()['tasks'][0]
        self.assertEqual(result['due_date'], '2026-12-16')
        self.assertTrue(CanonicalTaskSyncOutbox.objects.filter(project=self.project, task_id=task.pk).exists())
        self.assertEqual(ProjectAuditEvent.objects.filter(project=self.project, object_id=str(task.pk),
                                                         action='task_updated').count(), 1)
        audit = ActivityEvent.objects.get(action='task.schedule_changed', object_id=str(task.pk))
        self.assertEqual(audit.actor_id, self.owner.pk)
        self.assertEqual(audit.detail['changes']['due_date']['to'], '2026-12-16')
        replay = self.task_batch(payload)
        self.assertEqual(replay.status_code, 200, replay.content)
        self.assertEqual(replay.json()['tasks'][0]['updated_at'], result['updated_at'])
        self.assertEqual(ActivityEvent.objects.filter(action='task.schedule_changed', object_id=str(task.pk)).count(), 1)

    def test_workflow_settings_survive_layout_writes(self):
        task = self.make_task('Positioned task')
        graph = {'start_date': '2026-12-01', 'positions': {str(task.pk): {'x': 21, 'y': 33}},
                 'arrows': [], 'groups': [], 'frames': []}
        layout = WorkspaceStudioCanvas.objects.create(project=self.project, canvas=graph, revision=2)
        url = f'/api/workspace-v2/projects/{self.project.pk}/canvas/'
        schedule = {'start_date': '2026-12-14', 'deadline': '2026-12-25', 'duration_days': 10, 'end_time': '17:00'}
        response = self.client.patch(url, {'action': 'schedule', 'revision': 2, 'schedule': schedule},
                                     content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['revision'], 3)
        layout.refresh_from_db()
        self.assertEqual(layout.canvas['positions'], graph['positions'])
        response = self.client.patch(url, {'revision': 3, 'canvas': {**graph, 'start_date': '2026-12-14'}},
                                     content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        layout.refresh_from_db()
        self.assertEqual(layout.canvas['duration_days'], 10)
        self.assertEqual(layout.canvas['deadline'], '2026-12-25')
