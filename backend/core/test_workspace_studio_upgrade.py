import uuid
from datetime import date, datetime, timezone

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from .models import ResearchProject, WorkspaceMembership, WorkspaceStudioMeetingDetails, WorkspaceStudioMeetingSeries
from .operating_models import (
    OperatingMeeting, OperatingTask, OperatingTaskPredecessor, StrategicObjective, TaskInAppNotification, WorkStatus,
)
from .platform_access import policy_for
from .platform_models import ObjectPolicy
from .platform_runtime_v3 import ensure_platform_workspaces
from .workspace_studio_projects import meeting_records, studio_meeting_record
from .workspace_studio_trash_models import is_trashed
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

    def data_action(self, action, kind, object_id, **plan):
        response = self.post('data-management/', {'action': action, 'items': [{'kind': kind, 'id': object_id, **plan}]})
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()['results'][0]

    def test_hotfix_task_unlinks_edges_without_trashing_related_tasks_and_restores_details(self):
        target = self.task('Target with two checklist items')
        upstream = self.task('Upstream prerequisite')
        downstream = self.task('Downstream task', dependency=target)
        edge = OperatingTaskPredecessor.objects.create(task=target, predecessor=upstream)
        for label in ('Check access', 'Check export'):
            target.checklist_items.create(title=label, created_by=self.owner)
        preview = self.data_action('preview', 'task', target.pk)
        self.assertEqual(preview['choices'], ['unlink'])
        self.assertEqual(preview['dependency_records']['additional dependency edges'][0]['title'], upstream.title)
        self.assertEqual(preview['dependencies']['checklist items'], 2)
        self.client.force_login(self.member)
        self.assertFalse(self.data_action('trash', 'task', target.pk, mode='unlink')['ok'])
        self.client.force_login(self.owner)
        result = self.data_action('trash', 'task', target.pk, mode='unlink')
        self.assertTrue(result['ok'], result)
        self.assertFalse(OperatingTaskPredecessor.objects.filter(pk=edge.pk).exists())
        downstream.refresh_from_db()
        self.assertIsNone(downstream.dependency_id)
        self.assertTrue(is_trashed(self.workspace, 'task', target.pk))
        self.assertFalse(is_trashed(self.workspace, 'task', downstream.pk))
        self.assertFalse(is_trashed(self.workspace, 'task', upstream.pk))
        trash = self.client.get(self.root+'data-management/?trash=1&kind=task').json()['items'][0]['trash_id']
        self.assertEqual(self.post('data-management/', {'action':'restore', 'items':[{'trash_id':trash}]}).json()['changed'], 1)
        self.assertEqual(target.checklist_items.count(), 2)

    def test_hotfix_objective_moves_key_results_to_trash(self):
        objective = StrategicObjective.objects.create(workspace=self.workspace, owner=self.owner, title='Synthetic objective')
        result = objective.key_results.create(owner=self.owner, title='Preserve history')
        preview = self.data_action('preview', 'objective', objective.pk)
        self.assertIn('retire-results', preview['choices'])
        self.assertEqual(preview['dependency_records']['key results'][0]['title'], result.title)
        self.assertTrue(self.data_action('trash', 'objective', objective.pk, mode='retire-results')['ok'])
        self.assertTrue(is_trashed(self.workspace, 'result', result.pk))

    def test_hotfix_recurrence_trash_excludes_deleted_slots_and_allows_orphan_deletion(self):
        first = OperatingMeeting.objects.create(
            workspace=self.workspace, owner=self.owner, title='QA series',
            scheduled_for=datetime(2026, 12, 4, 9, tzinfo=timezone.utc), duration_minutes=30,
        )
        series = WorkspaceStudioMeetingSeries.objects.create(first=first, start=date(2026, 12, 4), defaults={
            'title': first.title, 'time': '09:00', 'owner': str(self.owner.pk), 'duration': 30, 'agenda': [], 'refs': [],
        })
        WorkspaceStudioMeetingDetails.objects.create(meeting=first, series=series, slot=series.start)
        key = f'weekly:{series.pk}:2026-12-11'
        self.assertIn('occurrence', self.data_action('preview', 'meeting', key)['choices'])
        result = self.data_action('trash', 'meeting', key, mode='occurrence')
        self.assertTrue(result['ok'], result)
        meetings, schedules = meeting_records(self.workspace, (), (), ())
        self.assertNotIn(key, {item['id'] for item in meetings})
        self.assertEqual(schedules[0]['excluded_dates'], ['2026-12-11'])
        self.assertIsNone(studio_meeting_record(self.workspace, key))
        future = f'weekly:{series.pk}:2026-12-18'
        self.assertTrue(self.data_action('trash', 'meeting', future, mode='future')['ok'])
        self.assertIsNone(studio_meeting_record(self.workspace, f'weekly:{series.pk}:2026-12-25'))
        self.assertTrue(self.data_action('trash', 'series', series.pk, mode='retain')['ok'])
        self.assertEqual(self.data_action('preview', 'meeting', first.pk)['choices'], ['retain'])
        self.assertTrue(self.data_action('trash', 'meeting', first.pk)['ok'])
