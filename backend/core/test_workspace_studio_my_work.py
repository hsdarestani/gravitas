import uuid
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from .canonical_models import CanonicalProject, CanonicalTaskSyncOutbox
from .models import ResearchProject, WorkspaceMembership, WorkspaceStudioPreferences
from .operating_models import OperatingTask, OperatingTaskChecklistItem, WorkStatus
from .platform_access import policy_for
from .platform_models import ObjectPolicy
from .platform_runtime_v3 import ensure_platform_workspaces
from .workspace_studio_trash_models import WorkspaceStudioTrash


@override_settings(WORKSPACE_STUDIO_ENABLED=True, WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS=False)
class StudioMyWorkTests(TestCase):
    endpoint = '/api/workspace-v2/my-work/'

    def setUp(self):
        users = get_user_model().objects
        self.owner = users.create_user('my-work-owner@example.test')
        self.member = users.create_user('my-work-member@example.test')
        self.spaces = ensure_platform_workspaces(self.owner)
        WorkspaceMembership.objects.create(workspace=self.spaces['core'], user=self.member)
        from .operating_models import OperatingProcess
        self.area = OperatingProcess.objects.create(workspace=self.spaces['core'], key='qa', name='QA')
        self.client.force_login(self.owner)

    def task(self, title, *, owner=None):
        return OperatingTask.objects.create(
            workspace=self.spaces['core'], owner=owner or self.owner, title=title,
            status=WorkStatus.DRAFT, definition_of_done='Reviewed',
        )

    def my_work(self, action, **data):
        return self.client.post(self.endpoint, {'action': action, **data}, content_type='application/json')

    def revise(self, task, **fields):
        return self.client.patch(f'/api/workspace-v2/tasks/{task.pk}/', {
            'expected_updated_at': task.updated_at.isoformat(), **fields,
        }, content_type='application/json')

    def state(self):
        response = self.client.get('/api/workspace-v2/state/')
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def selection(self, *tasks):
        return [{'id': task.pk, 'expected_updated_at': task.updated_at.isoformat()} for task in tasks]

    def test_quick_create_private_task_preserves_record_across_column_moves(self):
        self.client.force_login(self.member)
        from .test_workspace_studio import bind_project
        project = ResearchProject.objects.create(workspace=self.spaces['research'], owner=self.member, title='Test')
        bind_project(project, self.area)
        create = self.client.post('/api/workspace-v2/tasks/', {
            'project_id':project.pk, 'title': 'Validate labels', 'definition_of_done': 'Reviewed', 'visibility': 'private',
            'client_create_id': str(uuid.uuid4()), 'status': 'draft', 'duration_days': 2,
            'due_date': '2027-01-15', 'labels': [' Research ', 'research', 'Urgent'],
        }, content_type='application/json')
        self.assertEqual(create.status_code, 201, create.content)
        created = create.json()['task']
        self.assertEqual(created['project_id'],project.pk)
        self.assertEqual(created['labels'], ['Research', 'Urgent'])
        self.assertEqual(created['due_date'], '2027-01-15')
        self.assertTrue(created['private'])
        task = OperatingTask.objects.get(pk=created['id'])
        waiting = self.revise(task, status='waiting')
        self.assertEqual(waiting.status_code, 200, waiting.content)
        self.assertEqual(self.state()['tasks'][0]['status'], 'waiting')
        task.refresh_from_db()
        item = task.checklist_items.create(created_by=self.member, title='Confirm final evidence')
        self.assertEqual(self.revise(task, status='done').json()['error'], 'task_checklist_incomplete')
        item.is_completed = True
        item.save(update_fields=['is_completed'])
        done = self.revise(task, status='done')
        self.assertEqual(done.status_code, 200, done.content)
        self.assertEqual(done.json()['id'], task.pk)
        self.assertIsNotNone(self.state()['tasks'][0]['completed_at'])
        self.assertEqual(self.state()['tasks'][0]['labels'], ['Research', 'Urgent'])

        unrelated = get_user_model().objects.create_user('my-work-unrelated@example.test')
        WorkspaceMembership.objects.create(workspace=self.spaces['core'], user=unrelated)
        self.client.force_login(unrelated)
        self.assertNotIn(task.pk, [entry['id'] for entry in self.state()['tasks']])

    def test_link_first_project_without_duplicate_or_inline_native_write(self):
        task = self.task('Add to existing workflow')
        policy_for(task, create=True, created_by=self.owner, default_visibility=ObjectPolicy.Visibility.PRIVATE)
        project = ResearchProject.objects.create(workspace=self.spaces['research'], owner=self.owner, title='Existing')
        from .test_workspace_studio import bind_project
        bind_project(project, self.area)
        CanonicalProject.objects.create(project=project, enabled=True)
        with patch('core.canonical_signals.export_object', side_effect=AssertionError('No inline export')):
            result = self.my_work('attach', tasks=self.selection(task), project_id=project.pk, confirm_access=True)
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(result.json()['task_ids'], [task.pk])
        self.assertEqual(result.json()['canonical_sync'], 'pending')
        self.assertTrue(CanonicalTaskSyncOutbox.objects.filter(project=project, task_id=task.pk).exists())
        task.refresh_from_db()
        self.assertEqual(task.project_id, project.pk)
        self.assertEqual(task.status, WorkStatus.READY)
        self.assertEqual(task.source_metadata, {})
        self.assertEqual(policy_for(task).visibility, ObjectPolicy.Visibility.PRIVATE)
        self.assertEqual(OperatingTask.objects.filter(title=task.title).count(), 1)

    def test_link_rejects_restricted_projects_and_trashed_tasks(self):
        task = self.task('Standalone', owner=self.member)
        project = ResearchProject.objects.create(workspace=self.spaces['research'], owner=self.owner, title='Restricted')
        self.client.force_login(self.member)
        result = self.my_work('attach', tasks=self.selection(task), project_id=project.pk, confirm_access=True)
        self.assertEqual(result.status_code, 403, result.content)
        WorkspaceStudioTrash.objects.create(workspace=self.spaces['core'], kind='task', object_id=task.pk, actor=self.member)
        result = self.my_work('attach', tasks=self.selection(task), project_id=project.pk, confirm_access=True)
        self.assertEqual(result.status_code, 404, result.content)
        task.refresh_from_db()
        self.assertIsNone(task.project_id)

    def test_workflow_creation_rolls_back_if_selection_contains_a_foreign_task(self):
        first = self.task('Review intake notes')
        second = self.task('Review intake decisions')
        foreign = self.task('Review intake tasks', owner=self.member)
        workflow = {'title': 'Intake reviews', 'start_date': '2027-01-10', 'process_id': self.area.pk, 'confirm_access': True}
        refused = self.my_work('create_workflow', tasks=self.selection(first, foreign), **workflow)
        self.assertEqual(refused.status_code, 404, refused.content)
        self.assertFalse(ResearchProject.objects.filter(title=workflow['title']).exists())
        original_item = OperatingTaskChecklistItem.objects.create(task=first, title='Check the summary', created_by=self.owner)

        created = self.my_work('create_workflow', tasks=self.selection(first, second), **workflow)
        self.assertEqual(created.status_code, 201, created.content)
        project = ResearchProject.objects.get(pk=created.json()['project_id'])
        self.assertCountEqual(project.operating_tasks.values_list('pk', flat=True), [first.pk, second.pk])
        self.assertFalse(project.operating_tasks.exclude(status=WorkStatus.READY).exists())
        self.assertTrue(first.checklist_items.filter(pk=original_item.pk).exists())

    def test_column_settings_are_private_and_guard_against_stale_edits(self):
        columns = [{'status': status, 'label': label} for status, label in [
            ('draft', 'Intake'), ('active', 'Working'), ('ready', 'Queued'), ('blocked', 'Blocked'), ('waiting', 'Paused'), ('done', 'Finished'),
        ]]
        saved = self.my_work('columns', columns=columns, expected=[])
        self.assertEqual(saved.status_code, 200, saved.content)
        self.assertEqual(self.state()['my_work_columns'], columns)
        self.assertEqual(self.my_work('columns', columns=[], expected=[]).status_code, 409)
        self.client.force_login(self.member)
        self.assertEqual(self.state()['my_work_columns'], [])
        self.assertEqual(WorkspaceStudioPreferences.objects.get(user=self.owner).my_work_columns, columns)
