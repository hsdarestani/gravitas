import uuid

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from .models import ResearchProject, WorkspaceMembership
from .operating_models import OperatingProcess, OperatingTask, TaskInAppNotification, WorkStatus
from .platform_access import policy_for
from .platform_models import ObjectPolicy
from .platform_runtime_v3 import ensure_platform_workspaces
from .workspace_studio_workflow_review import create_workflow_draft


@override_settings(WORKSPACE_STUDIO_ENABLED=True, WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS=False)
class WorkspaceUpgradeTests(TestCase):
    root = '/api/workspace-v2/'

    def setUp(self):
        users = get_user_model().objects
        self.owner = users.create_user('upgrade-owner', email='upgrade-owner@example.test')
        self.member = users.create_user('upgrade-member', email='upgrade-member@example.test')
        self.spaces = ensure_platform_workspaces(self.owner)
        self.workspace = self.spaces['core']
        WorkspaceMembership.objects.get_or_create(workspace=self.workspace, user=self.member)
        self.client.force_login(self.owner)

    def post(self, url, fields):
        return self.client.post(self.root+url, fields, content_type='application/json')

    def patch(self, url, fields):
        return self.client.patch(self.root+url, fields, content_type='application/json')

    def task(self, title, **fields):
        return OperatingTask.objects.create(workspace=self.workspace, title=title, owner=self.owner,
                                            definition_of_done='Confirmed', **fields)

    def test_checklist_assignment_attribution_and_single_notice(self):
        task = self.task('Checklist task')
        url = f'tasks/{task.pk}/checklist/'
        item = self.post(url, {'title': 'First item'}).json()['item']
        other = self.post(url, {'title': 'Second item'}).json()['item']
        edit = self.patch(url+f"{item['id']}/", {
            'title': f'First item @upgrade-member-{self.member.pk}', 'assigned_to_id': self.member.pk,
            'expected_updated_at': item['updated_at'], 'direction': 'down',
        })
        self.assertEqual(edit.status_code, 200, edit.content)
        self.assertEqual(edit.json()['ordered_ids'], [other['id'], item['id']])
        self.assertEqual(edit.json()['item']['edited_by']['id'], self.owner.pk)
        self.assertEqual(TaskInAppNotification.objects.filter(recipient=self.member, event_type='studio.checklist').count(), 1)
        completed = self.patch(url+f"{item['id']}/", {'is_completed': True}).json()['item']
        self.assertEqual(completed['completed_by']['id'], self.owner.pk)
        self.assertTrue(completed['completed_at'])
        reopened = self.patch(url+f"{item['id']}/", {'is_completed': False}).json()['item']
        self.assertIsNone(reopened['completed_by'])
        self.assertIsNone(reopened['completed_at'])

    def test_checklist_trash_restore_and_purge_preserve_sibling(self):
        task = self.task('Trash fixture')
        row = task.checklist_items.create(title='Remove this', created_by=self.owner)
        sibling = task.checklist_items.create(title='Leave this', created_by=self.owner)
        payload = {'items': [{'kind':'checklist','id':row.pk}]}
        detail_url = self.root+f'tasks/{task.pk}/details/'
        data = 'data-management/'
        self.assertTrue(self.post(data, {'action':'preview', **payload}).json()['results'][0]['ok'])
        self.assertEqual(self.post(data, {'action':'trash', **payload}).json()['changed'], 1)
        self.assertEqual([item['id'] for item in self.client.get(detail_url).json()['checklist']], [sibling.pk])
        trash_id = self.client.get(self.root+data+'?trash=1').json()['items'][0]['trash_id']
        self.assertEqual(self.post(data, {'action':'restore', 'items':[{'trash_id':trash_id}]}).json()['changed'], 1)
        self.assertEqual(len(self.client.get(detail_url).json()['checklist']), 2)
        self.post(data, {'action':'trash', **payload})
        self.assertEqual(self.post(data, {'action':'empty', 'confirm':'EMPTY'}).json()['changed'], 1)
        self.assertEqual(list(task.checklist_items.values_list('pk',flat=True)), [sibling.pk])

    def test_workflow_approval_lifecycle_and_activity_authorization(self):
        project = ResearchProject.objects.create(workspace=self.spaces['research'], owner=self.owner, title='Workflow under review')
        create_workflow_draft(project)
        task = self.task('Confirm terms', project=project, status=WorkStatus.READY, studio_duration_days=1)
        start = {'status':'active', 'expected_updated_at':task.updated_at.isoformat()}
        self.assertEqual(self.patch(f'tasks/{task.pk}/', start).json()['error'], 'workflow_activation_required')
        url = f'projects/{project.pk}/workflow-review/'
        for action,revision,state,extra in [
            ('submit',0,'pending_review',{}), ('request_changes',1,'changes_requested',{'comment':'Clarify review'}),
            ('submit',1,'pending_review',{}), ('approve',2,'approved',{}), ('activate',2,'active',{}),
        ]:
            response = self.post(url, {'action':action,'revision':revision, **extra})
            self.assertEqual(response.status_code, 200, response.content)
            self.assertEqual(response.json()['summary']['state'], state)
        started = self.patch(f'tasks/{task.pk}/', start)
        self.assertEqual(started.status_code, 200, started.content)
        report = self.client.get(self.root+f'projects/{project.pk}/report-data/')
        self.assertEqual(report.status_code, 200, report.content)
        self.assertEqual(report.json()['review'][0]['state'], 'active')
        audit = self.client.get(self.root+f'admin/activity/?period=week&project={project.pk}')
        self.assertEqual(audit.status_code, 200, audit.content)
        self.assertIn('studio_workflow_approve', [item['action'] for item in audit.json()['events']])
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(self.root+'admin/activity/').status_code, 403)
        self.assertEqual(self.client.get(self.root+f'projects/{project.pk}/report-data/').status_code, 404)

    def test_context_note_retry_and_access_rechecked(self):
        task = self.task('Shared task')
        payload = {'body':f'Review @upgrade-member-{self.member.pk}', 'client_id':str(uuid.uuid4()),
                   'context':{'type':'task','id':str(task.pk)}}
        first = self.post('context-notes/', payload)
        self.assertEqual(first.status_code, 201, first.content)
        note = first.json()['note']
        self.assertEqual(self.post('context-notes/', payload).status_code, 200)
        self.assertEqual(TaskInAppNotification.objects.filter(recipient=self.member, event_type='context-note').count(), 1)
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(self.root+f"context-notes/{note['id']}/").status_code, 200)
        policy = policy_for(task, create=True, created_by=self.owner)
        policy.visibility = ObjectPolicy.Visibility.PRIVATE
        policy.save(update_fields=['visibility'])
        self.assertEqual(self.client.get(self.root+f"context-notes/{note['id']}/").status_code, 404)
