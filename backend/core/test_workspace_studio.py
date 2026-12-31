import uuid
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from .models import ResearchProject, WorkspaceMembership, WorkspaceStudioMeetingDetails
from .operating_models import OperatingTask, OperatingTaskPredecessor, WorkStatus
from .platform_access import policy_for
from .platform_models import ObjectPolicy
from .platform_runtime_v3 import ensure_platform_workspaces


STUDIO = '/api/workspace-v2/'
BOARD = '/api/operating/task-board/'


@override_settings(WORKSPACE_STUDIO_ENABLED=True)
class WorkspaceStudioTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.admin = users.create_user('studio-admin@example.test')
        self.member = users.create_user('studio-member@example.test')
        self.external = users.create_user('studio-external@example.test')
        spaces = ensure_platform_workspaces(self.admin)
        self.workspace = spaces['core']
        WorkspaceMembership.objects.create(workspace=self.workspace, user=self.member)
        self.project = ResearchProject.objects.create(workspace=spaces['research'], owner=self.admin, title='Integration')
        from .operating_models import OperatingProcess
        self.area = OperatingProcess.objects.create(workspace=self.workspace, key='qa', name='QA')
        bind_project(self.project, self.area)
        self.client.force_login(self.admin)

    def task(self, title, **kwargs):
        kwargs.setdefault('project', self.project)
        return OperatingTask.objects.create(
            workspace=self.workspace, title=title, owner=self.admin, status=WorkStatus.READY,
            definition_of_done='Reviewed', **kwargs,
        )

    def state(self):
        response = self.client.get(STUDIO + 'state/')
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def post(self, suffix, payload):
        if suffix == 'projects/':
            payload = {'process_id': self.area.pk, **payload}
        if suffix == 'tasks/':
            payload = {'project_id': self.project.pk, **payload}
        return self.client.post(STUDIO + suffix, payload, content_type='application/json')

    def patch(self, task, payload):
        return self.client.patch(STUDIO + f'tasks/{task.pk}/', {
            **payload, 'expected_updated_at': task.updated_at.isoformat(),
        }, content_type='application/json')

    def test_project_access_inventory_distinguishes_core_admin_and_project_permissions(self):
        from .models import ProjectMembership
        from .platform_access import grant_role
        admin = get_user_model().objects.create_user('studio-other-admin@example.test')
        WorkspaceMembership.objects.create(workspace=self.workspace, user=admin, role='admin')
        policy_for(self.project, create=True, created_by=self.admin,
                   default_visibility=ObjectPolicy.Visibility.WORKSPACE)
        url = STUDIO + f'projects/{self.project.pk}/'
        result = self.client.get(url)
        self.assertEqual(result.status_code, 200, result.content)
        people = {row['id']: row for row in result.json()['people']}
        self.assertEqual(people[self.admin.pk]['effective_role'], 'manage')
        self.assertEqual(people[admin.pk]['core_role'], 'admin')
        self.assertIsNone(people[admin.pk]['effective_role'])
        self.assertNotIn(self.external.pk, people)
        self.assertTrue(next(row for row in self.state()['projects'] if row['id'] == self.project.pk)['can_manage_access'])
        self.client.force_login(admin)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertNotIn(self.project.pk, [row['id'] for row in self.state()['projects']])
        ProjectMembership.objects.create(project=self.project, user=admin, role='viewer')
        self.assertEqual(self.client.get(url).status_code, 403)
        row = next(row for row in self.state()['projects'] if row['id'] == self.project.pk)
        self.assertFalse(row['can_manage_access'])
        grant_role(self.project, admin, 'manage', granted_by=self.admin)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.force_login(self.external)
        self.assertEqual(self.client.get(url).status_code, 403)

    @override_settings(WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS=False,
                       NEXTCLOUD_ADMIN_USER='', NEXTCLOUD_ADMIN_PASSWORD='')
    def test_internal_project_access_grant_edit_revoke_and_protected_boundaries(self):
        from .models import ProjectMembership, WorkspaceStudioProject
        from .platform_models import AccessGrant, ResearchProjectProfile, ProjectAuditEvent
        from .platform_access import content_type_for
        ResearchProjectProfile.objects.create(project=self.project)
        policy = policy_for(self.project, create=True, created_by=self.admin,
                            default_visibility=ObjectPolicy.Visibility.WORKSPACE)
        url = STUDIO + f'projects/{self.project.pk}/'
        def snapshot(user):
            people = self.client.get(url).json()['people']
            return next(row['expected'] for row in people if row['id'] == user.pk)
        def change(user, role, expected):
            return self.client.patch(url, {
                'action': 'access', 'user_id': user.pk, 'role': role, 'expected': expected,
            }, content_type='application/json')
        initial = snapshot(self.member)
        self.assertEqual(change(self.admin, 'none', snapshot(self.admin)).status_code, 409)
        self.assertEqual(change(self.external, 'editor', initial).status_code, 400)
        policy.visibility = ObjectPolicy.Visibility.PRIVATE
        policy.save()
        self.assertEqual(change(self.member, 'viewer', initial).status_code, 409)
        policy.visibility = ObjectPolicy.Visibility.WORKSPACE
        policy.save()
        result = change(self.member, 'viewer', initial)
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(change(self.member, 'editor', initial).status_code, 409)
        self.client.force_login(self.member)
        row = next(row for row in self.state()['projects'] if row['id'] == self.project.pk)
        self.assertFalse(row['can_edit'])
        self.assertEqual(change(self.member, 'manager', initial).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(change(self.member, 'editor', snapshot(self.member)).status_code, 200)
        self.client.force_login(self.member)
        self.assertTrue(next(row for row in self.state()['projects'] if row['id'] == self.project.pk)['can_edit'])
        self.client.force_login(self.admin)
        self.assertEqual(change(self.member, 'manager', snapshot(self.member)).status_code, 200)
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.force_login(self.admin)
        self.assertEqual(change(self.member, 'none', snapshot(self.member)).status_code, 200)
        self.assertFalse(ProjectMembership.objects.filter(project=self.project, user=self.member).exists())
        self.assertFalse(AccessGrant.objects.filter(content_type=content_type_for(self.project),
                                                    object_id=self.project.pk, user=self.member).exists())
        self.assertEqual(ProjectAuditEvent.objects.filter(project=self.project,
            action='studio_project_access_changed').count(), 4)
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertNotIn(self.project.pk, [row['id'] for row in self.state()['projects']])

    @override_settings(WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS=True)
    def test_project_access_waits_for_native_storage_and_rolls_back_on_acl_failure(self):
        from .canonical_models import CanonicalProject
        from .cloud import CloudError
        from .models import ProjectMembership, WorkspaceStudioProject
        from .platform_models import AccessGrant, ResearchProjectProfile, ProjectAuditEvent
        from .platform_access import content_type_for

        ResearchProjectProfile.objects.create(project=self.project)
        policy_for(self.project, create=True, created_by=self.admin,
                   default_visibility=ObjectPolicy.Visibility.WORKSPACE)
        url = STUDIO + f'projects/{self.project.pk}/'
        def change(role, expected):
            return self.client.patch(url, {
                'action': 'access', 'user_id': self.member.pk,
                'role': role, 'expected': expected,
            }, content_type='application/json')
        empty = {'membership': None, 'grant': None, 'grant_updated_at': None}
        response = change('editor', empty)
        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(response.json()['error'], 'studio_project_storage_pending')
        self.assertFalse(ProjectMembership.objects.filter(project=self.project, user=self.member).exists())

        CanonicalProject.objects.create(project=self.project, enabled=True)
        with patch('core.canonical_middleware.refresh_task_scope'), \
             patch('core.canonical_signals.flush_pending', side_effect=CloudError('native ACL unavailable')) as flush:
            response = change('editor', empty)
            self.assertEqual(response.status_code, 503, response.content)
            flush.assert_called_once()
            self.assertIn(('permissions', self.project.pk), flush.call_args.args[0])
        self.assertFalse(ProjectMembership.objects.filter(project=self.project, user=self.member).exists())
        self.assertFalse(AccessGrant.objects.filter(content_type=content_type_for(self.project),
                                                    object_id=self.project.pk, user=self.member).exists())
        self.assertFalse(ProjectAuditEvent.objects.filter(project=self.project,
            action='studio_project_access_changed').exists())

    @override_settings(WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS=False,
                       NEXTCLOUD_ADMIN_USER='', NEXTCLOUD_ADMIN_PASSWORD='')
    def test_share_with_current_team_is_explicit_atomic_and_project_scoped(self):
        from .models import ProjectMembership, WorkspaceStudioProject
        from .platform_models import ResearchProjectProfile, ProjectAuditEvent
        from .platform_access import effective_role
        admin = get_user_model().objects.create_user('studio-bulk-member@example.test')
        WorkspaceMembership.objects.create(workspace=self.workspace, user=admin, role='member')
        ResearchProjectProfile.objects.create(project=self.project)
        policy = policy_for(self.project, create=True, created_by=self.admin,
                            default_visibility=ObjectPolicy.Visibility.WORKSPACE)
        unrelated = ResearchProject.objects.create(
            workspace=self.project.workspace, owner=self.admin, title='Unrelated private Research')
        policy_for(unrelated, create=True, default_visibility=ObjectPolicy.Visibility.PRIVATE)
        url = STUDIO + f'projects/{self.project.pk}/'
        people = {row['id']: row for row in self.client.get(url).json()['people']}
        entries = [{'user_id': user.pk, 'expected': people[user.pk]['expected'],
                    'role': 'viewer'}
                   for user in (admin, self.member)]
        def share(mode, selected):
            return self.client.patch(url, {
                'action': 'access_bulk', 'mode': mode, 'entries': selected,
            }, content_type='application/json')
        # An admin-only request cannot silently elevate a normal Core member.
        self.assertEqual(share('admins', entries).status_code, 409)
        self.assertFalse(ProjectMembership.objects.filter(project=self.project, user=admin).exists())
        self.assertFalse(ProjectAuditEvent.objects.filter(project=self.project,
            action='studio_project_access_changed').exists())
        # A stale second recipient rolls back the entire reviewed batch.
        stale = [dict(row) for row in entries]
        stale[0]['expected'] = {'membership': 'owner', 'grant': None, 'grant_updated_at': None}
        self.assertEqual(share('team', stale).status_code, 409)
        self.assertIsNone(effective_role(admin, self.project))
        self.assertIsNone(effective_role(self.member, self.project))
        self.assertFalse(ProjectAuditEvent.objects.filter(project=self.project,
            action='studio_project_access_changed').exists())
        # A change in Core role since review must not silently elevate a viewer.
        WorkspaceMembership.objects.filter(workspace=self.workspace, user=self.member).update(role='admin')
        self.assertEqual(share('team', entries).status_code, 409)
        self.assertEqual(effective_role(self.member, self.project), 'manage')
        self.assertFalse(ProjectMembership.objects.filter(project=self.project,user=self.member).exists())
        WorkspaceMembership.objects.filter(workspace=self.workspace, user=self.member).update(role='member')
        policy.visibility = ObjectPolicy.Visibility.PRIVATE
        policy.save()
        self.assertEqual(share('team', entries).status_code, 409)
        policy.visibility = ObjectPolicy.Visibility.WORKSPACE
        policy.save()
        response = share('team', entries)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(set(response.json()['changed_user_ids']), {admin.pk, self.member.pk})
        self.assertEqual(effective_role(admin, self.project), 'view')
        self.assertEqual(effective_role(self.member, self.project), 'view')
        self.assertIsNone(effective_role(admin, unrelated))
        self.assertIsNone(effective_role(self.member, unrelated))
        self.assertEqual(share('team', entries).status_code, 409)
        later = get_user_model().objects.create_user('studio-later-admin@example.test')
        WorkspaceMembership.objects.create(workspace=self.workspace, user=later, role='admin')
        self.assertEqual(effective_role(later, self.project), 'manage')
        self.assertIsNone(effective_role(later, unrelated))
        self.assertFalse(ProjectMembership.objects.filter(project=self.project,user=later).exists())
        self.client.force_login(later)
        self.assertIn(self.project.pk, [row['id'] for row in self.state()['projects']])
        self.assertNotIn(unrelated.pk, [row['id'] for row in self.state()['projects']])

    def test_project_note_and_audit_commit_during_dav_failure_and_export_later(self):
        from .canonical_models import CanonicalProject, CanonicalStudioExport
        from .canonical_studio_exports import process_studio_exports
        from .cloud import CloudError
        from .models import KnowledgeResource

        CanonicalProject.objects.create(project=self.project, enabled=True)
        route = f'projects/{self.project.pk}/notes/'
        payload = {'body': 'Synthetic durable note', 'client_id': str(uuid.uuid4())}
        with patch('core.canonical_middleware.refresh_project', side_effect=CloudError('DAV unavailable')) as refresh:
            saved = self.post(route, payload)
            self.assertEqual(saved.status_code, 201, saved.content)
            self.assertRegex(saved['Server-Timing'], r'^studio_note;dur=\d+\.\d$')
            body = saved.json()
            self.assertEqual(body['note']['body'], payload['body'])
            self.assertEqual(body['canonical_sync'], 'pending')
            replay = self.post(route, payload)
            self.assertEqual(replay.status_code, 200)
            self.assertEqual(replay.json()['id'], body['id'])
            self.assertEqual(self.post(route, {**payload, 'body': 'Different body'}).status_code, 409)
            refresh.assert_not_called()
        self.assertEqual(KnowledgeResource.objects.filter(project=self.project, kind='note').count(), 1)
        self.assertEqual(set(CanonicalStudioExport.objects.values_list('object_type', flat=True)),
                         {'KnowledgeResource', 'ProjectAuditEvent'})
        with patch('core.canonical_studio_exports.recover_project', side_effect=CloudError('offline')):
            self.assertEqual(process_studio_exports(limit=2)['deferred'], 2)
        self.assertEqual(CanonicalStudioExport.objects.filter(attempts=1, state='pending').count(), 2)
        CanonicalStudioExport.objects.update(next_attempt_at=timezone.now())
        with patch('core.canonical_studio_exports.recover_project'), \
                patch('core.canonical_studio_exports.export_object') as export:
            self.assertEqual(process_studio_exports(limit=2)['synced'], 2)
            self.assertTrue(all(call.kwargs.get('reject_external_changes') for call in export.call_args_list))
        self.assertFalse(CanonicalStudioExport.objects.exists())

    def test_project_kpis_reports_updates_and_milestones_defer_audit_exports(self):
        from .canonical_models import CanonicalProject, CanonicalStudioExport
        from .operating_models import OperatingProcess

        area = OperatingProcess.objects.create(workspace=self.workspace, key='qa-move', name='QA move area')
        CanonicalProject.objects.create(project=self.project, enabled=True)
        route = f'projects/{self.project.pk}/'
        changes = [
            {'action': 'move_area', 'owner_id': self.admin.pk, 'process_id': area.pk},
            {'action': 'kpis', 'kpis': [{'id': 'qa-metric', 'label': 'QA', 'target': '100%'}]},
            {'action': 'report', 'body': 'Synthetic closing report'},
            {'action': 'post_update', 'body': 'Synthetic update'},
        ]
        with patch('core.canonical_middleware.refresh_project', side_effect=AssertionError('DAV crawl')) as refresh:
            for revision, change in enumerate(changes):
                result = self.patch_studio(route, {**change, 'revision': revision})
                self.assertEqual(result.status_code, 200, result.content)
                self.assertEqual(result.json()['canonical_sync'], 'pending')
            milestone = self.post(route + 'milestones/', {
                'title': 'Synthetic milestone', 'owner_id': self.admin.pk, 'due_date': '2026-12-30',
            })
            self.assertEqual(milestone.status_code, 201, milestone.content)
            self.assertEqual(milestone.json()['canonical_sync'], 'pending')
            refresh.assert_not_called()
        self.project.refresh_from_db()
        self.assertEqual(self.project.studio_project.process_id, area.pk)
        self.assertEqual(CanonicalStudioExport.objects.filter(object_type='ProjectAuditEvent').count(), 5)

    def test_plain_notebook_save_does_not_read_operating_tasks(self):
        with CaptureQueriesContext(connection) as queries:
            response = self.patch_studio('notebook/', {
                'date': '2026-12-08', 'revision': 0, 'blocks': [{'id': 'plain', 'type': 'note', 'text': 'Synthetic'}],
            })
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(any('core_operatingtask' in query['sql'].lower() for query in queries.captured_queries))

    def test_internal_studio_project_role_caps_direct_task_and_note_permissions(self):
        from .models import KnowledgeResource, ProjectMembership, WorkspaceStudioProject
        from .platform_models import ResearchProjectProfile
        from .platform_access import access_batch, can_edit, can_view, grant_role, INHERIT_VISIBILITY

        core_admin = get_user_model().objects.create_user('studio-scope-admin@example.test')
        WorkspaceMembership.objects.create(workspace=self.workspace, user=core_admin, role='member')
        ResearchProjectProfile.objects.create(project=self.project)
        policy_for(self.project, create=True, default_visibility=ObjectPolicy.Visibility.WORKSPACE)
        task = self.task('Restricted project task', project=self.project)
        note = KnowledgeResource.objects.create(
            workspace=self.project.workspace, project=self.project, owner=self.admin,
            kind='note', title='Restricted project note',
        )
        policy_for(task, create=True, default_visibility=INHERIT_VISIBILITY)
        policy_for(note, create=True, default_visibility=INHERIT_VISIBILITY)
        grant_role(task, core_admin, 'edit', granted_by=self.admin)
        self.assertFalse(can_view(core_admin, task))
        self.assertFalse(can_view(core_admin, note))
        self.client.force_login(core_admin)
        self.assertEqual(self.client.get(BOARD + f'{task.pk}/').status_code, 404)
        ProjectMembership.objects.create(project=self.project, user=core_admin, role='viewer')
        with access_batch(core_admin, [task, note]):
            self.assertTrue(can_view(core_admin, task))
            self.assertTrue(can_view(core_admin, note))
            self.assertFalse(can_edit(core_admin, task))
            self.assertFalse(can_edit(core_admin, note))
        self.assertEqual(self.client.get(BOARD + f'{task.pk}/').status_code, 200)
        self.assertEqual(self.client.patch(BOARD + f'{task.pk}/', {'title': 'Forbidden edit'},
            content_type='application/json').status_code, 403)
        ProjectMembership.objects.filter(project=self.project, user=core_admin).update(role='editor')
        self.assertTrue(can_edit(core_admin, task))
        private_task = self.task('Owner-only task', project=self.project)
        policy_for(private_task, create=True, default_visibility=ObjectPolicy.Visibility.PRIVATE)
        self.assertFalse(can_view(core_admin, private_task))
        ProjectMembership.objects.filter(project=self.project, user=core_admin).delete()
        self.assertFalse(can_view(core_admin, task))
        self.assertEqual(self.client.get(BOARD + f'{task.pk}/').status_code, 404)
        self.assertNotIn(task.pk, [row['id'] for row in self.state()['tasks']])
        WorkspaceMembership.objects.filter(workspace=self.workspace,user=core_admin).update(role='admin')
        self.assertTrue(can_edit(core_admin, task))
        self.assertFalse(can_view(core_admin, private_task))
        self.assertTrue(can_edit(core_admin, note))
        self.assertIn(self.project.pk, [row['id'] for row in self.state()['projects']])
        self.assertEqual(self.client.get(STUDIO + f'projects/{self.project.pk}/').status_code, 200)
        WorkspaceMembership.objects.filter(workspace=self.workspace,user=core_admin).update(role='member')
        self.assertFalse(can_view(core_admin, task))

    @override_settings(WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS=False,
                       NEXTCLOUD_ADMIN_USER='', NEXTCLOUD_ADMIN_PASSWORD='')
    def test_internal_project_visibility_preserves_members_and_requires_private_cleanup(self):
        from .models import ProjectMembership, WorkspaceStudioProject
        from .platform_models import AccessGrant, ResearchProjectProfile, ShareLink
        from .platform_access import can_view, effective_role, content_type_for
        ResearchProjectProfile.objects.create(project=self.project)
        policy = policy_for(self.project, create=True, default_visibility=ObjectPolicy.Visibility.WORKSPACE)
        ProjectMembership.objects.create(project=self.project, user=self.member, role='editor')
        url = STUDIO + f'projects/{self.project.pk}/'
        def visibility(mode, expected):
            return self.client.patch(url, {'action':'access_policy', 'visibility':mode,
                'expected_visibility':expected}, content_type='application/json')
        self.assertEqual(visibility('private', 'workspace').status_code, 409)
        self.client.force_login(self.member)
        self.assertEqual(visibility('specific', 'workspace').status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(visibility('specific', 'private').status_code, 409)
        response = visibility('specific', 'workspace')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(effective_role(self.member, self.project), 'edit')
        self.assertEqual(policy_for(self.project).visibility, 'specific')
        self.assertEqual(visibility('private', 'specific').status_code, 409)
        ProjectMembership.objects.filter(project=self.project, user=self.member).delete()
        AccessGrant.objects.filter(content_type=content_type_for(self.project),
                                   object_id=self.project.pk, user=self.member).delete()
        link = ShareLink.objects.create(content_type=content_type_for(self.project),
                                       object_id=self.project.pk, created_by=self.admin)
        self.assertEqual(visibility('private', 'specific').status_code, 409)
        link.active = False
        link.save(update_fields=['active'])
        response = visibility('private', 'specific')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(policy_for(self.project).visibility, 'private')
        self.assertFalse(can_view(self.member, self.project))
        self.assertEqual(visibility('specific', 'private').status_code, 200)
        self.assertFalse(can_view(self.member, self.project))

    def test_project_access_read_does_not_create_or_change_policy(self):
        self.assertIsNone(policy_for(self.project))
        response = self.client.get(STUDIO + f'projects/{self.project.pk}/')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIsNone(policy_for(self.project))

    def test_workspace_state_does_not_fetch_task_workspaces_one_at_a_time(self):
        self.task('Initial task', project=self.project)
        self.state()
        with CaptureQueriesContext(connection) as initial:
            self.assertEqual(len(self.state()['tasks']), 1)

        OperatingTask.objects.bulk_create([
            OperatingTask(workspace=self.workspace, project=self.project, owner=self.admin,
                          status=WorkStatus.READY, title=f'Fixture {index}', definition_of_done='Reviewed')
            for index in range(20)
        ])
        with CaptureQueriesContext(connection) as expanded:
            self.assertEqual(len(self.state()['tasks']), 21)
        self.assertLessEqual(len(expanded), len(initial) + 2)

    def test_workspace_state_batches_milestone_visibility(self):
        from .operating_models import OperatingMilestone

        payload = {'title': 'Initial milestone', 'due_date': '2026-12-11', 'owner_id': self.admin.pk}
        created = self.post(f'projects/{self.project.pk}/milestones/', payload)
        self.assertEqual(created.status_code, 201, created.content)
        milestone = OperatingMilestone.objects.get(pk=created.json()['id'])
        self.state()
        with CaptureQueriesContext(connection) as initial:
            self.assertEqual(len(self.state()['milestones']), 1)

        OperatingMilestone.objects.bulk_create([
            OperatingMilestone(workspace=self.workspace, project=self.project, initiative=milestone.initiative,
                               owner=self.admin, title=f'Fixture milestone {index}', due_date=milestone.due_date)
            for index in range(10)
        ])
        with CaptureQueriesContext(connection) as expanded:
            self.assertEqual(len(self.state()['milestones']), 11)
        self.assertLessEqual(len(expanded), len(initial) + 2)

    def test_shell_gate_and_core_authorization(self):
        self.assertContains(self.client.get('/workspace-v2'), '/assets/workspace-v2/workspace.js')
        self.assertEqual(self.client.get('/workspace/core/?view=a%20b&x=1&x=2')['Location'],
                         '/workspace/core/studio?view=a%20b&x=1&x=2')
        canonical = self.client.get('/workspace/core/studio')
        self.assertContains(canonical, '/assets/workspace-v2/workspace.js')
        self.assertEqual(self.client.get('/workspace/core', follow=False).status_code, 302)
        self.assertEqual(self.client.get('/workspace/core', follow=False)['Location'], '/workspace/core/studio')
        self.assertContains(self.client.get('/api/workspace-v2/studio/'), '/assets/workspace-v2/workspace.js')
        with self.settings(WORKSPACE_STUDIO_ENABLED=False):
            self.assertEqual(self.client.get('/workspace-v2').status_code, 404)
            self.assertEqual(self.client.get(STUDIO + 'state/').status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(STUDIO + 'state/').status_code, 401)
        self.client.force_login(self.external)
        self.assertEqual(self.client.get(STUDIO + 'state/').status_code, 403)
        self.client.force_login(self.member)
        self.assertEqual(self.state()['actor']['id'], self.member.pk)
        self.assertEqual(self.client.get(STUDIO + 'state/?workspace_id=9989999').status_code, 403)

    @override_settings(PUBLIC_BASE_URL='https://staging.graviquest.com')
    def test_create_staging_account_uses_core_membership_and_refuses_duplicate(self):
        password = 'Synthetic-QA-Account-46!abc'
        payload = {
            'create_account': True, 'email': 'studio-qa-owner@example.test',
            'name': 'Studio QA User', 'role': 'member', 'password': password,
        }
        self.client.force_login(self.member)
        self.assertEqual(self.post('members/', payload).status_code, 403)
        self.client.force_login(self.admin)
        response = self.post('members/', payload)
        self.assertEqual(response.status_code, 201, response.content)
        user = get_user_model().objects.get(email=payload['email'])
        self.assertTrue(user.check_password(password))
        self.assertIn(user.pk, [member['id'] for member in self.state()['members']])
        self.assertTrue(WorkspaceMembership.objects.filter(
            workspace=self.workspace, user=user, role='member',
        ).exists())
        duplicate = self.post('members/', {**payload, 'name': 'Changed name'})
        self.assertEqual(duplicate.status_code, 409, duplicate.content)
        user.refresh_from_db()
        self.assertEqual(user.first_name, payload['name'])
        self.assertTrue(user.check_password(password))
        self.assertTrue(self.client.login(username=payload['email'], password=password))

    @override_settings(PUBLIC_BASE_URL='https://graviquest.com')
    def test_create_account_mode_is_unavailable_on_production_origin(self):
        payload = {'create_account': True, 'email': 'new-qa@example.test', 'role': 'member'}
        response = self.post('members/', payload)
        self.assertEqual(response.status_code, 403, response.content)
        self.assertFalse(get_user_model().objects.filter(email=payload['email']).exists())

    def test_bidirectional_canonical_task_edits_and_stale_revision(self):
        created = self.post('tasks/', {
            'title':'V2 created', 'definition_of_done':'Reviewed', 'owner_id':self.admin.pk,
            'project_id':self.project.pk, 'status':'ready', 'duration_days':3,
            'client_create_id': str(uuid.uuid4()), 'checklist':['Verify'],
        })
        self.assertEqual(created.status_code, 201, created.content)
        task = OperatingTask.objects.get(pk=created.json()['id'])
        self.assertEqual(task.project_id, self.project.pk)
        self.assertEqual(task.studio_duration_days, 3)
        self.assertEqual(task.checklist_items.get().title, 'Verify')
        self.assertEqual(self.client.get(BOARD + f'{task.pk}/').json()['task']['title'], 'V2 created')
        response = self.client.patch(BOARD + f'{task.pk}/', {'title':'V1 edited'}, content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(next(row['title'] for row in self.state()['tasks'] if row['id']==task.pk), 'V1 edited')
        self.assertEqual(self.patch(task, {'title':'Outdated overwrite'}).status_code, 409)
        task.refresh_from_db()
        response = self.patch(task, {'title':'V2 edited'})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.client.get(BOARD + f'{task.pk}/').json()['task']['title'], 'V2 edited')

    @override_settings(WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS=True)
    def test_linked_owner_changes_commit_without_native_io_and_preserve_dependencies(self):
        from .canonical_models import CanonicalProject, CanonicalTaskSyncOutbox
        from .cloud import CloudError
        from .models import WorkspaceStudioProject

        previous = self.task('Predecessor', project=self.project)
        task = self.task('Linked assignment', project=self.project, dependency=previous, studio_duration_days=3)
        studio = bind_project(self.project, self.area, nextcloud_provision_at=timezone.now())
        with patch('core.cloud._request', side_effect=CloudError('Nextcloud unavailable')) as remote:
            for index in range(30):
                if index == 15:
                    CanonicalProject.objects.create(project=self.project, enabled=True)
                    studio.nextcloud_provision_at = None
                    studio.save(update_fields=['nextcloud_provision_at'])
                owner = self.member if index % 2 == 0 else self.admin
                old_revision = task.updated_at
                response = self.patch(task, {'owner_id': owner.pk})
                self.assertEqual(response.status_code, 200, response.content)
                receipt = response.json()
                self.assertEqual(receipt['canonical_sync'], 'pending')
                self.assertEqual(receipt['task_projection'], 'metadata')
                self.assertEqual(receipt['task']['owner_id'], owner.pk)
                self.assertNotIn('predecessor_ids', receipt['task'])
                if index == 0:
                    duplicate = self.patch(task, {'owner_id': owner.pk})
                    self.assertEqual(duplicate.status_code, 409)
                task.refresh_from_db()
                self.assertNotEqual(task.updated_at, old_revision)
                self.assertEqual(task.owner_id, owner.pk)
                self.assertEqual(task.dependency_id, previous.pk)
                self.assertEqual(task.studio_duration_days, 3)
            for change in ({'title': 'Renamed'}, {'duration_days': 4},
                           {'contributor_ids': [self.member.pk]}, {'checklist': ['Verify outcome']}):
                response = self.patch(task, change)
                self.assertEqual(response.status_code, 200, response.content)
                self.assertEqual(response.json()['canonical_sync'], 'pending')
                task.refresh_from_db()
            remote.assert_not_called()
        self.assertEqual(task.title, 'Renamed')
        self.assertEqual(task.studio_duration_days, 4)
        self.assertEqual(list(task.studio_contributors.values_list('pk', flat=True)), [self.member.pk])
        self.assertEqual(list(task.checklist_items.values_list('title', flat=True)), ['Verify outcome'])
        job = CanonicalTaskSyncOutbox.objects.get(project=self.project, task_id=task.pk)
        self.assertEqual(job.generation, 34)
        self.assertEqual(job.state, 'pending')

    @override_settings(WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS=True)
    def test_restricted_owner_change_cannot_acknowledge_unverified_acl_revocation(self):
        from .canonical_models import CanonicalProject, CanonicalTaskSyncOutbox
        from .cloud import CloudError

        task = self.task('Restricted assignment', project=self.project)
        policy_for(task, create=True, created_by=self.admin,
                   default_visibility=ObjectPolicy.Visibility.PRIVATE)
        CanonicalProject.objects.create(project=self.project, enabled=True)
        with patch('core.canonical_middleware.refresh_project') as project_refresh, \
             patch('core.canonical_middleware.refresh_task_scope', side_effect=CloudError('native unavailable')) as scope:
            response = self.patch(task, {'owner_id': self.member.pk})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()['error'], 'canonical_storage_unavailable')
        self.assertEqual(scope.call_args.args[2], task.pk)
        project_refresh.assert_not_called()
        task.refresh_from_db()
        self.assertEqual(task.owner_id, self.admin.pk)
        self.assertFalse(CanonicalTaskSyncOutbox.objects.filter(task_id=task.pk).exists())

    def test_workspace_marks_reserved_assignment_fixtures_without_removing_members(self):
        users = get_user_model().objects
        fixture = users.create_user('workspace-staging-qa-owner@example.test',
                                    email='workspace-staging-qa-owner@example.test')
        ordinary = users.create_user('workspace-staging-qa@example.org',
                                     email='workspace-staging-qa@example.org')
        WorkspaceMembership.objects.bulk_create([
            WorkspaceMembership(workspace=self.workspace, user=user) for user in (fixture, ordinary)
        ])
        people = {row['id']: row for row in self.state()['members']}
        self.assertTrue(people[fixture.pk]['qa_assignment_identity'])
        self.assertFalse(people[ordinary.pk]['qa_assignment_identity'])
        self.assertFalse(people[self.admin.pk]['qa_assignment_identity'])

    @override_settings(WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS=True)
    def test_provisioning_recovery_conflict_does_not_hold_other_projects(self):
        from .canonical_journal import RecoveryRequired
        from .canonical_models import CanonicalProject
        from .models import WorkspaceStudioProject
        from .studio_storage import provision_next_team_folder, queue_team_folder

        queue_team_folder(self.project.pk)
        next_project = ResearchProject.objects.create(
            workspace=self.project.workspace, owner=self.admin, title='Second queued project',
        )
        bind_project(next_project, self.area)
        queue_team_folder(next_project.pk)

        def adopt(project, owner):
            CanonicalProject.objects.create(project=project, enabled=True)
            if project == self.project:
                raise RecoveryRequired('canonical_acl_recovery_review_required:private-path')

        with patch('core.studio_storage.adopt_project', side_effect=adopt), \
             self.assertLogs('core.studio_storage', level='WARNING') as logs:
            self.assertEqual(provision_next_team_folder(), 'deferred')
            self.assertEqual(provision_next_team_folder(), 'ready')
        self.assertIn('canonical_acl_recovery_review_required', logs.output[0])
        self.assertNotIn('private-path', logs.output[0])
        self.assertFalse(CanonicalProject.objects.filter(project=self.project, enabled=True).exists())
        self.assertTrue(CanonicalProject.objects.filter(project=next_project, enabled=True).exists())
        self.assertIsNotNone(WorkspaceStudioProject.objects.get(project=self.project).nextcloud_provision_at)
        self.assertIsNone(WorkspaceStudioProject.objects.get(project=next_project).nextcloud_provision_at)

    @override_settings(WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS=True)
    def test_task_work_continues_during_provisioning_and_sync_waits_for_adoption(self):
        from .canonical_models import CanonicalProject, CanonicalTaskSyncOutbox
        from .canonical_task_outbox import process_task_sync_outbox
        from .models import WorkspaceStudioProject
        from .studio_storage import provision_next_team_folder

        task = self.task('QA task', project=self.project, studio_duration_days=1)
        dependent = self.task('Dependent QA task', project=self.project, studio_duration_days=1)
        OperatingTaskPredecessor.objects.create(task=dependent, predecessor=task)
        studio = bind_project(self.project, self.area, nextcloud_provision_at=timezone.now())
        structure = f'/api/platform/projects/{self.project.pk}/structure/'
        job = CanonicalTaskSyncOutbox.objects.filter(project=self.project, task_id=task.pk)

        with patch('core.canonical_middleware.refresh_project', side_effect=AssertionError('No DAV refresh')), \
             patch('core.canonical_signals.export_object', side_effect=AssertionError('No inline export')):
            self.client.force_login(self.external)
            self.assertEqual(self.patch(task, {'status': 'active'}).status_code, 403)
            self.assertFalse(job.exists())
            self.client.force_login(self.admin)
            response = self.patch(task, {'status': 'active'})
            self.assertEqual(response.status_code, 200, response.content)
            self.assertEqual(response['X-Canonical-Sync'], 'pending')
            task.refresh_from_db()
            self.assertEqual(task.status, WorkStatus.ACTIVE)
            self.assertEqual(self.patch(task, {'title': 'QA edited task'}).status_code, 200)
            self.assertEqual(self.post(f'tasks/{task.pk}/comments/', {'body': 'QA note'}).status_code, 201)
            response = self.post(f'tasks/{task.pk}/checklist/', {'title': 'Verify'})
            self.assertEqual(response.status_code, 201, response.content)
            item_id = response.json()['item']['id']
            task.refresh_from_db()
            self.assertEqual(self.patch(task, {'status': 'done'}).json()['error'], 'task_checklist_incomplete')
            self.assertEqual(self.patch(dependent, {'status': 'active'}).json()['error'], 'task_prerequisites_incomplete')
            self.assertEqual(job.get().generation, 2)
            response = self.client.patch(STUDIO + f'tasks/{task.pk}/checklist/{item_id}/',
                {'is_completed': True}, content_type='application/json')
            self.assertEqual(response.status_code, 200, response.content)
            self.assertEqual(self.patch(task, {'status': 'done'}).status_code, 200)
            self.assertEqual(self.patch(dependent, {'status': 'active'}).status_code, 200)
            task.refresh_from_db()
            self.assertEqual(self.patch(task, {'visibility': 'private'}).json()['error'], 'studio_project_storage_pending')

        self.assertEqual(self.client.get(structure).json()['error'], 'studio_project_storage_pending')
        self.assertEqual(process_task_sync_outbox()['synced'], 0)
        self.assertTrue(job.exists())
        with patch('core.studio_storage.adopt_project', side_effect=lambda project, owner:
                   CanonicalProject.objects.create(project=project, enabled=True)):
            self.assertEqual(provision_next_team_folder(), 'ready')
        studio.refresh_from_db()
        self.assertIsNone(studio.nextcloud_provision_at)
        with patch('core.canonical_journal.recover_project'), patch('core.canonical_task_outbox.export_object') as export:
            self.assertEqual(process_task_sync_outbox()['synced'], 2)
            self.assertFalse(job.exists())
            self.assertEqual(export.call_args_list[0].args[0].title, 'QA edited task')
            self.assertEqual(export.call_args_list[0].args[0].status, WorkStatus.DONE)

    def test_retried_create_and_csrf(self):
        payload = {
            'title':'One task', 'definition_of_done':'Reviewed', 'status':'ready',
            'client_create_id':str(uuid.uuid4()),
        }
        first = self.post('tasks/', payload)
        self.assertEqual(first.status_code, 201, first.content)
        summary = first.json()['task']
        canonical = next(row for row in self.state()['tasks'] if row['id'] == first.json()['id'])
        self.assertEqual(summary, canonical)
        self.assertNotIn('source_metadata', summary)
        replay = self.post('tasks/', payload)
        self.assertEqual(replay.json()['id'], first.json()['id'])
        self.assertTrue(replay.json()['replayed'])
        self.assertEqual(self.post('tasks/', {**payload, 'title':'Different content'}).status_code, 409)
        self.assertEqual(OperatingTask.objects.filter(title='One task').count(), 1)
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(self.admin)
        self.assertEqual(csrf.post(STUDIO+'tasks/', {**payload,'project_id':self.project.pk}, content_type='application/json').status_code, 403)
        token = csrf.get(STUDIO+'csrf/').json()['csrf_token']
        self.assertEqual(csrf.post(STUDIO+'tasks/', {**payload,'project_id':self.project.pk}, content_type='application/json', HTTP_X_CSRFTOKEN=token).status_code, 200)

    def test_confirmed_task_edit_projection_and_stale_revision(self):
        created = self.post('tasks/', {
            'title': 'Task to edit', 'definition_of_done': 'Reviewed', 'status': 'ready',
            'project_id': self.project.pk, 'client_create_id': str(uuid.uuid4()),
        }).json()
        task = OperatingTask.objects.get(pk=created['id'])
        response = self.patch(task, {'title': 'Edited title', 'duration_days': 4, 'checklist': ['Verify']})
        self.assertEqual(response.status_code, 200, response.content)
        summary = response.json()['task']
        self.assertEqual(summary, next(row for row in self.state()['tasks'] if row['id'] == task.pk))
        self.assertEqual(summary['duration_days'], 4)
        self.assertEqual(summary['checklist_count'], 1)
        self.assertNotIn('source_metadata', summary)
        self.assertEqual(self.patch(task, {'title': 'Stale title'}).status_code, 409)

    def test_builder_creation_saves_position_and_dependency_atomically_and_can_retry(self):
        from .models import WorkspaceStudioCanvas

        predecessor = self.task('Predecessor', project=self.project)
        outside = self.task('Outside this workflow', project=None)
        position = {'x': 176, 'y': 240}
        payload = {
            'title': 'Following task', 'definition_of_done': 'Reviewed', 'status': 'ready',
            'project_id': self.project.pk, 'client_create_id': str(uuid.uuid4()),
            'canvas_position': position, 'canvas_predecessor_id': outside.pk,
        }
        self.assertEqual(self.post('tasks/', payload).status_code, 404)
        self.assertFalse(WorkspaceStudioCanvas.objects.filter(project=self.project).exists())
        self.assertFalse(OperatingTask.objects.filter(title=payload['title']).exists())
        payload['canvas_predecessor_id'] = predecessor.pk
        response = self.post('tasks/', payload)
        self.assertEqual(response.status_code, 201, response.content)
        receipt = response.json()
        self.assertEqual(receipt['canvas_position'], position)
        self.assertEqual(receipt['task']['predecessor_ids'], [predecessor.pk])
        self.assertTrue(receipt['task']['blocked_by_dependency'])
        replay = self.post('tasks/', payload).json()
        self.assertTrue(replay['replayed'])
        self.assertEqual(replay['id'], receipt['id'])
        layout = WorkspaceStudioCanvas.objects.get(project=self.project)
        self.assertEqual(layout.revision, receipt['canvas_revision'])
        self.assertEqual(layout.canvas['positions'][str(receipt['id'])], position)
        self.assertEqual(OperatingTaskPredecessor.objects.get(task_id=receipt['id']).predecessor_id, predecessor.pk)
        self.assertEqual(OperatingTask.objects.filter(title=payload['title']).count(), 1)

    @override_settings(WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS=True)
    def test_sequential_task_creation_during_and_after_team_folder_adoption(self):
        from .canonical_models import CanonicalProject, CanonicalTaskSyncOutbox
        from .models import WorkspaceStudioProject
        from .studio_storage import provision_next_team_folder

        bind_project(self.project, self.area, nextcloud_provision_at=timezone.now())
        ids = []
        # Assert even an unavailable Nextcloud cannot enter the POST path,
        # whether a project's Team Folder is pending or already canonical.
        with patch('core.canonical_middleware.refresh_project', side_effect=AssertionError('No DAV refresh')), \
             patch('core.canonical_signals.export_object', side_effect=AssertionError('No inline export')), \
             patch('core.canonical_signals.flush_pending', side_effect=AssertionError('No project-wide ACL flush')):
            for index in range(10):
                if index == 5:
                    with patch('core.studio_storage.adopt_project', side_effect=lambda project, owner:
                               CanonicalProject.objects.create(project=project, enabled=True)):
                        self.assertEqual(provision_next_team_folder(), 'ready')
                payload = {
                    'title': f'Isolated QA task {index}', 'description': f'Description {index}',
                    'project_id': self.project.pk, 'status': 'ready', 'duration_days': index + 1,
                    'owner_id': self.admin.pk if index % 2 else self.member.pk,
                    'definition_of_done': f'Criterion {index}\nIndependent verification',
                    'checklist': [f'Prepare {index}', 'Verify', 'Record evidence'],
                    'visibility': 'workspace', 'client_create_id': str(uuid.uuid4()),
                }
                response = self.post('tasks/', payload)
                self.assertEqual(response.status_code, 201, response.content)
                self.assertEqual(response['X-Canonical-Sync'], 'pending')
                task = OperatingTask.objects.get(pk=response.json()['id'])
                summary = response.json()['task']
                self.assertEqual(summary['id'], task.pk)
                self.assertEqual(summary['title'], task.title)
                self.assertEqual(summary['duration_days'], index + 1)
                self.assertEqual(summary['checklist_count'], len(payload['checklist']))
                self.assertNotIn('source_metadata', summary)
                self.assertEqual(task.project_id, self.project.pk)
                self.assertEqual(task.owner_id, payload['owner_id'])
                self.assertEqual(task.description, payload['description'])
                self.assertEqual(task.definition_of_done, payload['definition_of_done'])
                self.assertEqual(task.studio_duration_days, index + 1)
                self.assertEqual(list(task.checklist_items.order_by('position').values_list('title', flat=True)), payload['checklist'])
                self.assertTrue(CanonicalTaskSyncOutbox.objects.filter(project=self.project, task_id=task.pk).exists())
                replay = self.post('tasks/', payload)
                self.assertEqual(replay.status_code, 200, replay.content)
                self.assertEqual(replay.json()['id'], task.pk)
                self.assertTrue(replay.json()['replayed'])
                self.assertEqual(self.post('tasks/', {**payload, 'description': 'Changed retry'}).status_code, 409)
                ids.append(task.pk)
        self.assertEqual(OperatingTask.objects.filter(project=self.project).count(), 10)
        # Dependencies are a separate Studio operation. Exercise sequential
        # writes after all creates and verify their persisted graph.
        for index in range(1, len(ids)):
            response = self.post('dependencies/', {'action': 'add', 'task_id': ids[index], 'predecessor_id': ids[index-1]})
            self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(OperatingTaskPredecessor.objects.filter(task_id__in=ids).count(), 9)
        state = self.state()
        self.assertEqual({row['id'] for row in state['tasks'] if row['id'] in ids}, set(ids))

    @override_settings(WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS=True)
    def test_private_new_task_defers_only_initial_acl_and_rolls_back_if_queue_fails(self):
        from .canonical_models import CanonicalProject, CanonicalTaskSyncOutbox
        from .canonical_task_outbox import process_task_sync_outbox
        CanonicalProject.objects.create(project=self.project, enabled=True)
        payload = {
            'title': 'Private QA task', 'definition_of_done': 'Reviewed\nRecorded',
            'status': 'ready', 'project_id': self.project.pk, 'visibility': 'private',
            'client_create_id': str(uuid.uuid4()), 'checklist': ['One', 'Two'],
        }
        with patch('core.canonical_task_outbox.queue_task_sync', side_effect=RuntimeError('outbox unavailable')):
            with self.assertRaises(RuntimeError):
                self.post('tasks/', payload)
        self.assertFalse(OperatingTask.objects.filter(title=payload['title']).exists())
        self.assertFalse(CanonicalTaskSyncOutbox.objects.filter(project=self.project).exists())
        response = self.post('tasks/', payload)
        self.assertEqual(response.status_code, 201, response.content)
        task = OperatingTask.objects.get(pk=response.json()['id'])
        self.assertEqual(policy_for(task).visibility, ObjectPolicy.Visibility.PRIVATE)
        with patch('core.canonical_journal.recover_project'), patch('core.canonical_task_outbox.export_object') as export:
            self.assertEqual(process_task_sync_outbox()['synced'], 1)
            self.assertEqual(export.call_args_list[0].args[0].pk, task.pk)
        self.assertFalse(CanonicalTaskSyncOutbox.objects.filter(project=self.project).exists())

    def test_parallel_connection_ignores_a_retired_reverse_dependency(self):
        from .workspace_studio_trash_models import WorkspaceStudioTrash

        research = ensure_platform_workspaces(self.admin)['research']
        project = ResearchProject.objects.create(workspace=research, owner=self.admin, title='Parallel workflow')
        bind_project(project, self.area)
        first = self.task('Preprocess A', project=project)
        second = self.task('Preprocess B', project=project)
        writing = self.task('UX Writing', project=project)
        retired = OperatingTaskPredecessor.objects.create(task=second, predecessor=writing)
        marker = WorkspaceStudioTrash.objects.create(workspace=self.workspace, kind='dependency',
                                                     object_id=str(retired.pk), actor=self.admin)
        edges = [{'action': 'add', 'predecessor_id': task.pk, 'task_id': writing.pk} for task in (first, second)]
        response = self.post('dependencies/', {'changes': edges})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(set(OperatingTaskPredecessor.objects.filter(task=writing)
                             .values_list('predecessor_id', flat=True)), {first.pk, second.pk})
        self.assertTrue(WorkspaceStudioTrash.objects.filter(pk=marker.pk).exists())
        reverse = self.post('dependencies/', {'action': 'add', 'predecessor_id': writing.pk, 'task_id': first.pk})
        self.assertEqual(reverse.status_code, 409, reverse.content)
        self.assertEqual(reverse.json()['error'], 'dependency_cycle')

    def test_retired_reverse_link_does_not_block_board_or_task_start(self):
        from django.core.exceptions import ValidationError
        from .task_dependencies import validate_dependency_graph
        from .workspace_studio_trash_models import WorkspaceStudioTrash

        first, second = self.task('Features'), self.task('Writing')
        OperatingTaskPredecessor.objects.create(task=second, predecessor=first)
        retired = OperatingTaskPredecessor.objects.create(task=first, predecessor=second)
        with self.assertRaises(ValidationError):
            validate_dependency_graph(self.workspace.pk, {})
        marker = WorkspaceStudioTrash.objects.create(workspace=self.workspace, kind='dependency',
                                                     object_id=str(retired.pk), actor=self.admin)
        validate_dependency_graph(self.workspace.pk, {})
        self.task('Board', dependency=self.task('Previous'))
        first.dependency = self.task('Other')
        first.clean()
        first.dependency = second
        with self.assertRaises(ValidationError):
            first.clean()
        first.dependency = None
        first.status = WorkStatus.ACTIVE
        first.save()
        self.assertTrue(WorkspaceStudioTrash.objects.filter(pk=marker.pk).exists())
        self.assertTrue(OperatingTaskPredecessor.objects.filter(pk=retired.pk).exists())

    def test_multiple_dependencies_merge_with_legacy_and_reject_cycles(self):
        first, second = self.task('First'), self.task('Second')
        target = self.task('Target', dependency=first)
        change = {'action':'add', 'task_id':target.pk, 'predecessor_id':second.pk}
        self.assertEqual(self.post('dependencies/', change).status_code, 200)
        self.assertEqual(self.post('dependencies/', change).status_code, 200)
        self.assertEqual(OperatingTaskPredecessor.objects.filter(task=target).count(), 1)
        actual = next(row for row in self.state()['tasks'] if row['id']==target.pk)
        self.assertEqual(set(actual['predecessor_ids']), {first.pk, second.pk})
        self.assertTrue(actual['blocked_by_dependency'])
        self.assertEqual(self.patch(target, {'status':'active'}).json()['error'], 'task_prerequisites_incomplete')
        v1_status = self.client.patch(BOARD + f'{target.pk}/', {'status':'active'}, content_type='application/json')
        self.assertEqual(v1_status.json()['error'], 'task_prerequisites_incomplete')
        third = self.task('Third')
        result = self.post('dependencies/', {'changes':[
            {'action':'add','task_id':third.pk,'predecessor_id':first.pk},
            {'action':'add','task_id':first.pk,'predecessor_id':target.pk},
        ]})
        self.assertEqual(result.json()['error'], 'dependency_cycle')
        self.assertFalse(OperatingTaskPredecessor.objects.filter(task=third).exists())
        v1_cycle = self.client.patch(BOARD + f'{second.pk}/', {'dependency_id':target.pk}, content_type='application/json')
        self.assertEqual(v1_cycle.status_code, 409)
        for predecessor in (first, second):
            predecessor.status = WorkStatus.DONE
            predecessor.save()
        self.assertEqual(self.patch(target, {'status':'active'}).status_code, 200)

    def test_private_predecessor_is_redacted_without_disabling_gate(self):
        share_fixture(self)
        hidden = self.task('Private prerequisite')
        policy_for(hidden, create=True, created_by=self.admin, default_visibility=ObjectPolicy.Visibility.PRIVATE)
        public = self.task('Visible follower', dependency=hidden)
        policy_for(public, create=True, created_by=self.admin, default_visibility=ObjectPolicy.Visibility.WORKSPACE)
        self.client.force_login(self.member)
        state = self.state()
        self.assertNotIn(hidden.pk, {row['id'] for row in state['tasks']})
        public_row = next(row for row in state['tasks'] if row['id']==public.pk)
        self.assertEqual(public_row['predecessor_ids'], [])
        self.assertTrue(public_row['blocked_by_dependency'])
        self.assertEqual(self.client.get(STUDIO+f'tasks/{hidden.pk}/details/').status_code, 404)

    def test_studio_workflow_and_comments_share_existing_rows(self):
        task = self.task('Needs QA')
        suffix = f'tasks/{task.pk}/'
        root = self.post(suffix+'comments/', {'body':'A note'})
        self.assertEqual(root.status_code, 201, root.content)
        reply = self.post(suffix+'comments/', {'body':'Reply', 'parent_id':root.json()['comment']['id']})
        self.assertEqual(reply.status_code, 201, reply.content)
        comments = self.client.get(f'/api/operating/tasks/{task.pk}/comments/').json()['comments']
        self.assertEqual(comments[1]['parent_id'], comments[0]['id'])
        attached = self.post(suffix+'workflow/', {'action':'install','workflow':{'template':'development'}})
        self.assertEqual(attached.status_code, 200, attached.content)
        self.assertEqual(attached.json()['workflow']['parts'][0]['iterations'][0]['number'], 1)
        canonical = self.client.get(f'/api/operating/tasks/{task.pk}/workflow/').json()['workflow']
        self.assertEqual({key: attached.json()['workflow'][key] for key in canonical}, canonical)
        task.refresh_from_db()
        completed = self.patch(task, {'status':'done'})
        self.assertEqual(completed.status_code, 409, completed.content)
        self.assertEqual(completed.json()['error'], 'workflow_approval_required')

    def test_canvas_round_trip_and_revision_protect_existing_project(self):
        task = self.task('Canvas task', project=self.project)
        url = STUDIO + f'projects/{self.project.pk}/canvas/'
        layout = {
            'positions':{str(task.pk):{'x':180,'y':210}}, 'groups':[], 'arrows':[],
            'frames':[{'id':'one','title':'Research','x':30,'y':60,'width':240,'height':190}],
            'start_date':'2026-11-25',
        }
        def save(revision, canvas):
            return self.client.patch(url, {'revision':revision, 'canvas':canvas}, content_type='application/json')
        response = save(0, layout)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(save(0, layout).status_code, 409)
        current = next(row for row in self.state()['projects'] if row['id']==self.project.pk)
        self.assertEqual(current['canvas'], layout)
        self.assertEqual(current['canvas_revision'], 1)
        invalid = {**layout,'positions':{'99999':{'x':1,'y':1}}}
        self.assertEqual(save(1, invalid).status_code, 400)
        self.project.title = 'Renamed from the existing model'
        self.project.save()
        self.assertEqual(self.project.studio_layout.revision, 1)

    def test_only_assigned_reviewer_can_approve_through_either_workspace(self):
        share_fixture(self)
        task = self.task('Assigned QA reviewer')
        suffix = f'tasks/{task.pk}/workflow/'
        initial = self.post(suffix, {'action':'install','workflow':{'template':'development'}}).json()['workflow']
        invalid = self.post(suffix, {'action':'assign_reviewers','revision':initial['revision'],'reviewers':{'1':self.external.pk}})
        self.assertEqual(invalid.status_code, 400, invalid.content)
        assignments = {'1':self.member.pk,'final':self.member.pk}
        changed = self.post(suffix, {'action':'assign_reviewers','revision':initial['revision'],'reviewers':assignments})
        self.assertEqual(changed.status_code, 200, changed.content)
        workflow = changed.json()['workflow']
        for step in workflow['steps']:
            response = self.post(suffix, {'action':'complete_step','revision':workflow['revision'],'step':step['id']})
            self.assertEqual(response.status_code, 200, response.content)
            workflow = response.json()['workflow']
        for part in workflow['parts']:
            draft = part['iterations'][0]
            response = self.post(suffix, {
                'action':'submit','revision':workflow['revision'],'part':part['id'],'iteration':1,
                'items':[{**row,'done':True} for row in draft['items']], 'preview':'https://example.test/preview',
            })
            self.assertEqual(response.status_code, 200, response.content)
            workflow = response.json()['workflow']
        self.client.force_login(self.member)
        self.assertIn('task.qa_submit', [row['event_type'] for row in self.state()['notifications']])
        self.client.force_login(self.admin)
        approve = {'action':'approve','revision':workflow['revision'],'part':1,'iteration':1}
        canonical = '/api/operating/' + suffix
        self.assertEqual(self.client.post(canonical, approve, content_type='application/json').json()['error'],
                         'workflow_assigned_reviewer_required')
        self.client.force_login(self.member)
        response = self.post(suffix, {**approve, 'action':'request_changes', 'feedback':'Attach the corrected evidence.'})
        self.assertEqual(response.status_code, 200, response.content)
        workflow = response.json()['workflow']
        original, correction = workflow['parts'][0]['iterations']
        self.assertEqual(original['status'], 'changes_requested')
        self.assertEqual(correction['number'], 2)
        self.assertFalse(correction['items'][-1]['done'])
        self.client.force_login(self.admin)
        self.assertIn('task.qa_request_changes', [row['event_type'] for row in self.state()['notifications']])
        response = self.post(suffix, {
            'action':'submit', 'revision':workflow['revision'], 'part':1, 'iteration':2,
            'items':[{**row,'done':True} for row in correction['items']], 'preview':'https://example.test/corrected',
        })
        self.assertEqual(response.status_code, 200, response.content)
        workflow = response.json()['workflow']
        self.client.force_login(self.member)
        for part in workflow['parts']:
            approved = self.post(suffix, {**approve,'revision':workflow['revision'],'part':part['id'],
                                          'iteration':part['iterations'][-1]['number']})
            self.assertEqual(approved.status_code, 200, approved.content)
            workflow = approved.json()['workflow']
        self.assertEqual(workflow['assigned_reviewers'], assignments)
        final = {'action':'finalize','revision':workflow['revision']}
        self.client.force_login(self.admin)
        self.assertEqual(self.post(suffix, final).json()['error'], 'workflow_assigned_reviewer_required')
        self.client.force_login(self.member)
        self.assertEqual(self.post(suffix, final).status_code, 200)
        task.refresh_from_db()
        self.assertEqual(task.status, WorkStatus.DONE)
        canonical_state = self.client.get(canonical).json()['workflow']
        self.assertEqual(canonical_state['parts'][0]['iterations'][-1]['preview'], 'https://example.test/corrected')
        self.assertEqual(canonical_state['final_approval']['by']['id'], self.member.pk)

    def test_contributor_notification_requires_a_visible_task_and_is_not_repeated(self):
        from .operating_models import TaskInAppNotification

        from .platform_access import can_view
        share_fixture(self)
        visible = self.task('Visible assignment')
        hidden = self.task('Hidden assignment')
        policy_for(hidden, create=True, created_by=self.admin, default_visibility=ObjectPolicy.Visibility.PRIVATE)
        for task in (visible, hidden):
            response = self.patch(task, {'contributor_ids':[self.member.pk]})
            self.assertEqual(response.status_code, 200, response.content)
            task.refresh_from_db()
            self.assertEqual(self.patch(task, {'contributor_ids':[self.member.pk]}).status_code, 200)
        notices = TaskInAppNotification.objects.filter(recipient=self.member, event_type='task.contributor_assigned')
        self.assertCountEqual(notices.values_list('task_id', flat=True), [visible.pk, hidden.pk])
        self.client.force_login(self.member)
        self.assertTrue(can_view(self.member,hidden))
        self.assertTrue(set(notices.values_list('pk',flat=True)) <= {row['id'] for row in self.state()['notifications']})
        hidden.studio_contributors.clear()
        self.assertFalse(can_view(self.member,hidden))
        self.assertNotIn(notices.get(task=hidden).pk, [row['id'] for row in self.state()['notifications']])

    def test_portable_workflow_roundtrip_and_invalid_dependency(self):
        first = self.task('Prepare', project=self.project, studio_duration_days=2)
        second = self.task('Review', project=self.project, studio_duration_days=3)
        third = self.task('Publish', project=self.project, studio_duration_days=1)
        OperatingTaskPredecessor.objects.create(task=second, predecessor=first)
        OperatingTaskPredecessor.objects.create(task=third, predecessor=first)
        exported = self.post('templates/', {'action':'export_markdown', 'project_id':self.project.pk,
                                           'name':'Portable QA', 'description':'Workflow'})
        self.assertEqual(exported.status_code, 200, exported.content)
        document = exported.json()['document']
        workflow = document['workflow']
        ids = {row['title']: row['id'] for row in workflow['tasks']}
        workflow['groups'] = [{'id':'parallel-qa','title':'Parallel work','members':[ids['Review'],ids['Publish']]}]
        from copy import deepcopy
        invalid = deepcopy(document)
        invalid['workflow']['edges'].append([ids['Review'], ids['Prepare']])
        response = self.post('templates/', {'action':'import_markdown','document':invalid})
        self.assertEqual(response.status_code, 400, response.content)
        imported = self.post('templates/', {'action':'import_markdown','document':document})
        self.assertEqual(imported.status_code, 201, imported.content)
        self.assertEqual(self.post('templates/', {'action':'import_markdown','document':document}).status_code, 409)
        result = self.post('projects/', {'action':'create','title':'Imported workflow project',
            'owner_id':self.admin.pk,'start_date':'2026-11-30','template':imported.json()['id'],'duration':2})
        self.assertEqual(result.status_code, 201, result.content)
        rows = {row.title:row for row in OperatingTask.objects.filter(project_id=result.json()['id'])}
        self.assertEqual(set(rows), {'Prepare','Review','Publish'})
        self.assertEqual(rows['Review'].studio_duration_days, 3)
        self.assertTrue(OperatingTaskPredecessor.objects.filter(task=rows['Review'], predecessor=rows['Prepare']).exists())
        self.assertTrue(OperatingTaskPredecessor.objects.filter(task=rows['Publish'], predecessor=rows['Prepare']).exists())
        self.assertEqual(set(rows['Review'].project.studio_layout.canvas['groups'][0]['members']),
                         {str(rows['Review'].pk), str(rows['Publish'].pk)})
        self.client.force_login(self.external)
        self.assertEqual(self.post('templates/', {'action':'import_markdown','document':document}).status_code, 403)

    def test_report_refreshes_root_without_crawling_project_files(self):
        from .canonical_models import CanonicalProject

        CanonicalProject.objects.create(project=self.project, enabled=True)
        path = STUDIO + f'projects/{self.project.pk}/report-data/'
        with patch('core.canonical_middleware.refresh_project', side_effect=AssertionError('DAV crawl')), \
             patch('core.canonical_middleware.refresh_task_scope') as scope:
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, response.content)
            scope.assert_called_once_with(self.project, self.admin)
            self.client.force_login(self.member)
            self.assertEqual(self.client.get(path).status_code, 403)

    @override_settings(WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS=True)
    def test_import_before_team_folder_provisioning(self):
        from .studio_storage import team_folder_pending
        from .operating_models import OperatingProcess
        area = OperatingProcess.objects.create(workspace=self.workspace,key='v9',name='Area',owner=self.member)
        self.client.force_login(self.member)
        doc = {'schema':'graviquest.workflow/v2','name':'New flow','workflow':{'tasks':[
            {'id':'a','title':'Design'}, {'id':'b','title':'Publish','after':['a']}],
            'arrowNames':[{'from':'a','to':'b','name':'Approved'}]}}
        payload = dict(action='import_workflow', document=doc, process_id=area.pk)
        result = self.post('templates/', payload)
        self.assertEqual(result.status_code, 201, result.content)
        self.assertTrue(team_folder_pending(result.json()['id']))
        exported = self.post('templates/', dict(action='export_markdown', project_id=result.json()['id']))
        self.assertEqual(exported.json()['document']['workflow']['arrowNames'][0]['name'], 'Approved')
        doc['workflow']['tasks'][0]['after']=['b']
        self.assertEqual(self.post('templates/', payload).status_code, 400)

    def test_workflow_replace_preserves_project_task_ids_history_and_is_idempotent(self):
        from .operating_models import OperatingTaskChecklistItem, OperatingTaskComment
        doc = {'schema': 'graviquest.workflow/v2', 'name': 'Replace QA', 'description': 'Initial', 'workflow': {
            'tasks': [
                {'id': 'plan', 'title': 'Plan', 'checklist': ['Outline'], 'definitionOfDone': ['Plan approved']},
                {'id': 'build', 'title': 'Build', 'after': ['plan'], 'checklist': ['Implement'], 'definitionOfDone': ['Build ready']},
                {'id': 'ship', 'title': 'Ship', 'after': ['build']},
            ],
            'sections': [{'title': 'Delivery', 'tasks': ['build', 'ship']}],
            'parallel': [],
            'arrowNames': [{'from': 'plan', 'to': 'build', 'name': 'Approved'}],
        }}
        created = self.post('templates/', {'action': 'import_workflow', 'document': doc, 'process_id': self.area.pk})
        self.assertEqual(created.status_code, 201, created.content)
        project_id = created.json()['id']
        project = ResearchProject.objects.get(pk=project_id)
        rows = {task.source_metadata['studio_workflow_id']: task for task in OperatingTask.objects.filter(project=project)}
        rows['plan'].status = WorkStatus.DONE
        rows['plan'].completed_at = timezone.now()
        rows['plan'].save(update_fields=['status', 'completed_at'])
        rows['build'].status = WorkStatus.ACTIVE
        rows['build'].save(update_fields=['status'])
        rows['build'].studio_contributors.add(self.member)
        OperatingTaskComment.objects.create(task=rows['build'], author=self.admin, body='Keep this history')
        check = rows['build'].checklist_items.first()
        check.is_completed = True
        check.completed_by = self.admin
        check.save(update_fields=['is_completed', 'completed_by'])
        original_ids = {key: task.pk for key, task in rows.items()}
        modified = {'schema': 'graviquest.workflow/v2', 'name': 'Replace QA', 'description': 'Updated', 'workflow': {
            'tasks': [
                {'id': 'plan', 'title': 'Plan updated', 'checklist': ['Outline', 'Review'], 'definitionOfDone': ['Plan approved']},
                {'id': 'build', 'title': 'Build updated', 'after': ['plan'], 'checklist': ['Implement', 'Test'], 'definitionOfDone': ['Build ready']},
                {'id': 'launch', 'title': 'Launch', 'after': ['build'], 'checklist': ['Publish']},
            ],
            'sections': [{'title': 'Launch', 'tasks': ['build', 'launch']}],
            'parallel': [],
            'arrowNames': [{'from': 'plan', 'to': 'build', 'name': 'Approved'}],
        }}
        preview = self.post('templates/', {'action': 'preview_workflow_replacement', 'document': modified, 'project_id': project_id})
        self.assertEqual(preview.status_code, 200, preview.content)
        self.assertEqual(len(preview.json()['preview']['added']), 1)
        self.assertEqual(len(preview.json()['preview']['removed']), 1)
        result = self.post('templates/', {
            'action': 'replace_workflow', 'document': modified, 'project_id': project_id,
            'confirm': True, 'canvas_revision': preview.json()['canvas_revision'], 'fingerprint': preview.json()['fingerprint'],
        })
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(result.json()['project_id'], project_id)
        current = {task.source_metadata.get('studio_workflow_id'): task for task in OperatingTask.objects.filter(project=project).exclude(status=WorkStatus.ARCHIVED)}
        self.assertEqual(current['plan'].pk, original_ids['plan'])
        self.assertEqual(current['build'].pk, original_ids['build'])
        self.assertEqual(current['build'].status, WorkStatus.ACTIVE)
        self.assertEqual(current['build'].studio_contributors.get().pk, self.member.pk)
        self.assertTrue(OperatingTaskComment.objects.filter(task_id=original_ids['build'], body='Keep this history').exists())
        self.assertEqual(current['build'].checklist_items.filter(is_completed=True).count(), 1)
        self.assertTrue(OperatingTask.objects.filter(project=project, pk=original_ids['ship'], status=WorkStatus.ARCHIVED).exists())
        self.assertEqual(OperatingTask.objects.filter(project=project, source_metadata__studio_workflow_id='launch').count(), 1)
        repeat_preview = self.post('templates/', {'action': 'preview_workflow_replacement', 'document': modified, 'project_id': project_id})
        self.assertEqual(repeat_preview.status_code, 200, repeat_preview.content)
        repeat = self.post('templates/', {
            'action': 'replace_workflow', 'document': modified, 'project_id': project_id,
            'confirm': True, 'canvas_revision': repeat_preview.json()['canvas_revision'], 'fingerprint': repeat_preview.json()['fingerprint'],
        })
        self.assertEqual(repeat.status_code, 200, repeat.content)
        self.assertEqual(OperatingTask.objects.filter(project=project, source_metadata__studio_workflow_id='launch').count(), 1)
        self.assertNotEqual(result.json()['revision'], repeat.json()['revision'])

    @override_settings(WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS=True)
    def test_workflow_replace_canonical_project_journal_and_rollback(self):
        from .canonical_models import CanonicalFile, CanonicalProject, CanonicalStudioExport, CanonicalTaskSyncOutbox
        from .cloud import CloudError
        from .models import WorkspaceStudioProject
        from .operating_models import OperatingTaskComment
        from .platform_models import ProjectAuditEvent

        doc = {'schema': 'graviquest.workflow/v2', 'name': 'Canonical replace QA', 'workflow': {
            'tasks': [
                {'id': 'plan', 'title': 'Plan', 'definitionOfDone': ['Keep history']},
                {'id': 'old', 'title': 'Archive', 'after': ['plan']},
            ],
        }}
        created = self.post('templates/', {'action': 'import_workflow', 'document': doc, 'process_id': self.area.pk})
        self.assertEqual(created.status_code, 201, created.content)
        project = ResearchProject.objects.get(pk=created.json()['id'])
        plan = OperatingTask.objects.get(project=project, source_metadata__studio_workflow_id='plan')
        old = OperatingTask.objects.get(project=project, source_metadata__studio_workflow_id='old')
        comment = OperatingTaskComment.objects.create(task=plan, author=self.admin, body='Keep this history')
        WorkspaceStudioProject.objects.filter(project=project).update(nextcloud_provision_at=None)
        CanonicalProject.objects.create(project=project, enabled=True)
        for object_type, object_id, path in (
            ('ResearchProject', project.pk, 'project.md'),
            ('OperatingTask', plan.pk, 'tasks/plan.json'),
            ('OperatingTask', old.pk, 'tasks/old.json'),
            ('KnowledgeResource', 12345, 'notes/unrelated.md'),
        ):
            CanonicalFile.objects.create(project=project, object_type=object_type, object_id=object_id, path=path)
        replacement = {'schema': 'graviquest.workflow/v2', 'name': project.title, 'workflow': {
            'tasks': [
                {'id': 'plan', 'title': 'Plan revised', 'definitionOfDone': ['Keep history']},
                {'id': 'new', 'title': 'New task', 'after': ['plan']},
            ],
        }}
        with patch('core.canonical_journal.recover_project'), \
             patch('core.canonical_projects.refresh_file') as refresh, \
             patch('core.canonical_signals.export_object') as export:
            preview = self.post('templates/', {'action': 'preview_workflow_replacement',
                'document': replacement, 'project_id': project.pk})
            self.assertEqual(preview.status_code, 200, preview.content)
            self.assertEqual({call.args[0].object_type for call in refresh.call_args_list},
                             {'ResearchProject', 'OperatingTask'})
            self.assertEqual(refresh.call_count, 3)
            export.assert_not_called()
            payload = {'action': 'replace_workflow', 'document': replacement, 'project_id': project.pk,
                       'confirm': True, 'canvas_revision': preview.json()['canvas_revision'],
                       'fingerprint': preview.json()['fingerprint']}
            with patch('core.canonical_task_outbox.queue_task_sync', side_effect=ValueError('Queue unavailable')):
                failed = self.post('templates/', payload)
            self.assertEqual(failed.status_code, 409, failed.content)
            self.assertEqual(failed.json()['error'], 'workflow_replacement_failed')
            plan.refresh_from_db()
            old.refresh_from_db()
            self.assertEqual(plan.title, 'Plan')
            self.assertNotEqual(old.status, WorkStatus.ARCHIVED)
            self.assertEqual(OperatingTask.objects.filter(project=project).count(), 2)
            self.assertFalse(ProjectAuditEvent.objects.filter(project=project, action='studio_workflow_replaced').exists())

            self.assertFalse(CanonicalTaskSyncOutbox.objects.filter(project=project).exists())
            self.assertFalse(CanonicalStudioExport.objects.filter(project=project).exists())
            export.reset_mock()
            export.side_effect = CloudError('Native write unavailable')
            result = self.post('templates/', payload)
            self.assertEqual(result.status_code, 200, result.content)
            self.assertEqual(result.json()['canonical_sync'], 'pending')
            export.assert_not_called()
            plan.refresh_from_db()
            old.refresh_from_db()
            self.assertEqual(plan.title, 'Plan revised')
            self.assertEqual(old.status, WorkStatus.ARCHIVED)
            new = OperatingTask.objects.get(project=project, source_metadata__studio_workflow_id='new')
            self.assertTrue(OperatingTaskPredecessor.objects.filter(task=new, predecessor=plan).exists())
            self.assertTrue(OperatingTaskComment.objects.filter(pk=comment.pk, task=plan).exists())
            self.assertTrue(ProjectAuditEvent.objects.filter(project=project, action='studio_workflow_replaced').exists())
            self.assertEqual(set(CanonicalTaskSyncOutbox.objects.filter(project=project).values_list('task_id', flat=True)),
                             {plan.pk, old.pk, new.pk})
            event = ProjectAuditEvent.objects.get(project=project, action='studio_workflow_replaced')
            self.assertTrue(CanonicalStudioExport.objects.filter(
                project=project, object_type='ProjectAuditEvent', object_id=event.pk).exists())

            # A root metadata change remains behind the native journal. If
            # Nextcloud rejects it, the full replacement transaction rolls back.
            renamed = {**replacement, 'name': 'Canonical replace QA renamed'}
            preview = self.post('templates/', {'action': 'preview_workflow_replacement',
                'document': renamed, 'project_id': project.pk})
            self.assertEqual(preview.status_code, 200, preview.content)
            rename_payload = {**payload, 'document': renamed,
                'canvas_revision': preview.json()['canvas_revision'], 'fingerprint': preview.json()['fingerprint']}
            failed = self.post('templates/', rename_payload)
            self.assertEqual(failed.status_code, 503, failed.content)
            project.refresh_from_db()
            self.assertEqual(project.title, replacement['name'])
            export.reset_mock()
            export.side_effect = None
            result = self.post('templates/', rename_payload)
            self.assertEqual(result.status_code, 200, result.content)
            project.refresh_from_db()
            self.assertEqual(project.title, renamed['name'])
            self.assertEqual([(call.args[0].__class__.__name__, call.args[0].pk) for call in export.call_args_list],
                             [('ResearchProject', project.pk)])

    def test_workflow_replace_requires_confirmation_and_rejects_stale_or_unauthorized_requests(self):
        doc = {'schema': 'graviquest.workflow/v2', 'name': 'Safe replace', 'workflow': {
            'tasks': [{'id': 'one', 'title': 'One'}], 'sections': [], 'parallel': [], 'arrowNames': [],
        }}
        created = self.post('templates/', {'action': 'import_workflow', 'document': doc, 'process_id': self.area.pk})
        self.assertEqual(created.status_code, 201, created.content)
        project_id = created.json()['id']
        replacement = {'schema': 'graviquest.workflow/v2', 'name': 'Safe replace', 'workflow': {
            'tasks': [{'id': 'one', 'title': 'One changed'}], 'sections': [], 'parallel': [], 'arrowNames': [],
        }}
        preview = self.post('templates/', {'action': 'preview_workflow_replacement', 'document': replacement, 'project_id': project_id})
        self.assertEqual(preview.status_code, 200, preview.content)
        payload = {'action': 'replace_workflow', 'document': replacement, 'project_id': project_id,
                   'canvas_revision': preview.json()['canvas_revision'], 'fingerprint': preview.json()['fingerprint']}
        self.assertEqual(self.post('templates/', payload).status_code, 400)
        self.assertEqual(self.post('templates/', {**payload, 'confirm': True, 'fingerprint': 'stale'}).status_code, 409)
        self.assertEqual(self.post('templates/', {**payload, 'confirm': True, 'document': doc}).status_code, 409)
        private = self.task('Private follow-up', project=ResearchProject.objects.get(pk=project_id))
        policy_for(private, create=True, default_visibility=ObjectPolicy.Visibility.PRIVATE)
        denied = self.post('templates/', {**payload, 'action': 'preview_workflow_replacement'})
        self.assertEqual(denied.status_code, 409)
        self.assertNotIn(private.title.encode(), denied.content)
        self.assertEqual(self.post('templates/', {**payload, 'confirm': True}).status_code, 409)
        private.refresh_from_db()
        self.assertEqual(private.status, WorkStatus.READY)
        self.client.force_login(self.external)
        self.assertEqual(self.post('templates/', {'action': 'preview_workflow_replacement', 'document': replacement,
                                                  'project_id': project_id}).status_code, 403)

    def test_template_revision_preserves_private_history_and_pinned_instantiation(self):
        source = self.task('Original step', project=self.project)
        draft = {'project_id':self.project.pk, 'name':'QA checklist', 'description':'First draft'}
        original = self.post('templates/', draft)
        self.assertEqual(original.status_code, 201, original.content)
        entry = self.state()['saved_templates'][0]
        self.assertEqual(entry['revision'], 1)

        source.title = 'Updated step'
        source.save(update_fields=['title'])
        change = {**draft, 'template_id':entry['templateId'], 'expected_revision':1, 'description':'Updated draft'}
        revised = self.post('templates/', change)
        self.assertEqual(revised.status_code, 200, revised.content)
        latest = self.state()['saved_templates'][0]
        self.assertEqual(latest['revision'], 2)
        self.assertEqual(self.post('templates/', change).status_code, 409)
        self.assertEqual(self.post('templates/', {**change, 'expected_revision':2}).json()['id'], latest['id'])

        version_url = STUDIO + f"templates/{latest['templateId']}/revisions/1/"
        old_entry = self.client.get(version_url).json()['template']
        self.assertEqual(old_entry['id'], original.json()['id'])
        self.assertEqual(old_entry['tasks'][0]['title'], 'Original step')
        self.assertEqual(old_entry['latestRevision'], 2)
        result = self.post('projects/', {
            'action':'create', 'title':'Pinned template project', 'owner_id':self.admin.pk, 'start_date':'2026-11-28',
            'template':old_entry['id'], 'duration':2,
        })
        self.assertEqual(result.status_code, 201, result.content)
        self.assertEqual(OperatingTask.objects.get(project_id=result.json()['id']).title, 'Original step')

        self.client.force_login(self.member)
        self.assertEqual(self.client.get(version_url).status_code, 404)
        self.assertEqual(self.post('templates/', change).status_code, 404)

    def test_studio_attachment_bytes_and_read_permission(self):
        task = self.task('Attachment verification')
        suffix = f'tasks/{task.pk}/attachments/'
        blob = b'Workspace Studio attachment verification'
        with TemporaryDirectory() as uploads, self.settings(CORE_UPLOAD_ROOT=uploads):
            uploaded = self.client.post(STUDIO + suffix, {'file':SimpleUploadedFile('evidence.txt', blob)})
            self.assertEqual(uploaded.status_code, 201, uploaded.content)
            attachments = self.client.get(STUDIO + f'tasks/{task.pk}/details/').json()['attachments']
            download_url = attachments[0]['download_url']
            downloaded = self.client.get(download_url)
            self.assertEqual(downloaded.status_code, 200)
            self.assertEqual(b''.join(downloaded.streaming_content), blob)
            policy = policy_for(task, create=True, created_by=self.admin)
            policy.allow_download = False
            policy.save(update_fields=['allow_download'])
            self.assertEqual(self.client.get(download_url).status_code, 403)
            self.client.force_login(self.external)
            self.assertEqual(self.client.get(download_url).status_code, 403)

    def test_milestone_records_and_project_decisions_persist(self):
        task = self.task('Milestone evidence', project=self.project)
        milestone_path = f'projects/{self.project.pk}/milestones/'
        created = self.post(milestone_path, {
            'title':'QA evidence','owner_id':self.admin.pk,'due_date':'2026-12-02','task_ids':[task.pk],
        })
        self.assertEqual(created.status_code, 201, created.content)
        milestone_id = created.json()['id']
        row = next(item for item in self.state()['milestones'] if item['id'] == milestone_id)
        self.assertEqual(row['task_ids'], [task.pk])
        reached = self.client.patch(STUDIO + milestone_path + f'{milestone_id}/', {
            'completed':True,'expected_updated_at':row['updated_at'],
        }, content_type='application/json')
        self.assertEqual(reached.status_code, 200, reached.content)
        self.assertEqual(next(item for item in self.state()['milestones'] if item['id'] == milestone_id)['status'], 'done')
        project_path = STUDIO + f'projects/{self.project.pk}/'
        update = self.client.patch(project_path, {'action':'post_update','revision':0,'body':'Passed',
            'decision':'Accept evidence?','decider_id':self.admin.pk}, content_type='application/json')
        self.assertEqual(update.status_code, 200, update.content)
        project = next(row for row in self.state()['projects'] if row['id'] == self.project.pk)
        entry = project['updates'][0]
        resolved = self.client.patch(project_path, {'action':'resolve_decision','revision':project['revision'],
            'update_id':entry['id'],'body':'Accepted','outcome':'approved'}, content_type='application/json')
        self.assertEqual(resolved.status_code, 200, resolved.content)
        project = next(row for row in self.state()['projects'] if row['id'] == self.project.pk)
        self.assertEqual(project['updates'][0]['resolution']['outcome'], 'approved')

    def test_area_lead_can_create_projects_only_in_owned_active_areas(self):
        from .operating_models import OperatingProcess
        owned = self.post('areas/', {'action':'area','title':'Owned area','owner_id':self.member.pk}).json()['id']
        other = self.post('areas/', {'action':'area','title':'Other area','owner_id':self.admin.pk}).json()['id']
        payload = {'action':'create','title':'Lead project','owner_id':self.member.pk,
                   'start_date':'2026-11-29','kpis':[]}
        self.client.force_login(self.member)
        for process_id in (None, other, 99999999, str(owned), True):
            response = self.post('projects/', {**payload,'process_id':process_id})
            self.assertEqual(response.status_code, 403, response.content)
        self.assertFalse(ResearchProject.objects.filter(title=payload['title']).exists())
        created = self.post('projects/', {**payload,'process_id':owned})
        self.assertEqual(created.status_code, 201, created.content)
        project = next(row for row in self.state()['projects'] if row['id']==created.json()['id'])
        self.assertEqual(project['process_id'], owned)
        OperatingProcess.objects.filter(pk=owned).update(active=False)
        self.assertEqual(self.post('projects/', {**payload,'title':'Inactive area project','process_id':owned}).status_code, 403)
        self.client.force_login(self.external)
        self.assertEqual(self.post('projects/', {**payload,'process_id':other}).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.post('projects/', {**payload,'title':'Admin project','process_id':other}).status_code, 201)

    def test_logout_invalidates_workspace_session(self):
        self.assertEqual(self.client.post('/api/auth/logout/', {}, content_type='application/json').status_code, 200)
        self.assertEqual(self.client.get(STUDIO + 'state/').status_code, 401)

    @override_settings(WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS=True)
    def test_twenty_work_area_saves_during_nextcloud_outage_and_stale_retry(self):
        from .cloud import CloudError
        from .models import WorkspaceStudioProject
        from .operating_models import OperatingProcess

        bind_project(self.project, self.area, nextcloud_provision_at=timezone.now())
        created = self.post('areas/', {'action': 'area', 'title': 'Synthetic area', 'owner_id': None})
        self.assertEqual(created.status_code, 201, created.content)
        area_id = created.json()['id']
        route = f'areas/{area_id}/'
        previous = next(row for row in self.state()['areas'] if row['id'] == area_id)
        with patch('core.cloud._request', side_effect=CloudError('Nextcloud offline')) as dav:
            for index in range(20):
                payload = {'action': 'area', 'title': f'Synthetic area {index}', 'owner_id': self.member.pk,
                           'expected_updated_at': previous['updated_at']}
                response = self.patch_studio(route, payload)
                self.assertEqual(response.status_code, 200, response.content)
                self.assertRegex(response['Server-Timing'], r'^studio_area;dur=\d+\.\d$')
                previous = response.json()['area']
                self.assertEqual(previous['name'], payload['title'])
                self.assertEqual(previous['owner_id'], self.member.pk)
            self.assertEqual(self.patch_studio(route, payload).json()['area'], previous)
            stale = self.patch_studio(route, {**payload, 'title': 'Conflicting edit'})
            self.assertEqual(stale.json()['error'], 'work_area_changed_elsewhere')
            duplicate = self.post('areas/', {**payload, 'title': payload['title'].upper()})
            self.assertEqual(duplicate.json()['error'], 'area_name_exists')
            self.client.logout()
            self.client.force_login(self.admin)
            after = next(row for row in self.state()['areas'] if row['id'] == area_id)
            self.assertEqual({key: after[key] for key in previous}, previous)
            dav.assert_not_called()
        self.assertEqual(OperatingProcess.objects.filter(workspace=self.workspace, name__startswith='Synthetic area').count(), 1)
        self.client.force_login(self.member)
        self.assertEqual(self.patch_studio(route, {**payload, 'owner_id': None}).status_code, 403)

    def test_workflow_export_empty_single_linear_and_large_disconnected(self):
        data = {'action': 'export_markdown', 'project_id': self.project.pk, 'name': 'Portable export'}
        empty = self.post('templates/', data)
        self.assertEqual(empty.status_code, 400)
        self.assertEqual(empty.json()['error'], 'workflow_export_empty')
        first = self.task('Single', project=self.project)
        single = self.post('templates/', data)
        self.assertEqual(single.status_code, 200, single.content)
        self.assertEqual(len(single.json()['document']['workflow']['tasks']), 1)
        second = self.task('Next', project=self.project)
        OperatingTaskPredecessor.objects.create(task=second, predecessor=first)
        linear = self.post('templates/', data).json()['document']['workflow']
        self.assertEqual(len(linear['edges']), 1)
        OperatingTask.objects.bulk_create([
            OperatingTask(workspace=self.workspace, project=self.project, title=f'Disconnected {index}',
                          owner=self.admin, status=WorkStatus.READY, definition_of_done='Checked')
            for index in range(118)
        ])
        result = self.post('templates/', data)
        self.assertEqual(result.status_code, 200, result.content)
        document = result.json()['document']
        self.assertEqual(len(document['workflow']['tasks']), 120)
        self.assertEqual(document['workflow']['edges'], linear['edges'])
        self.assertEqual(self.post('templates/', {'action': 'import_markdown', 'document': document}).status_code, 201)
        self.task('Above limit', project=self.project)
        self.assertEqual(self.post('templates/', data).json()['error'], 'invalid_workflow_template_size')

    def test_canvas_and_review_avoid_native_io_and_queue_review_task(self):
        from .canonical_models import CanonicalProject, CanonicalTaskSyncOutbox
        from .cloud import CloudError

        task = self.task('Review work', project=self.project, studio_duration_days=1)
        task.status = WorkStatus.ACTIVE
        task.save(update_fields=['status'])
        CanonicalProject.objects.create(project=self.project, enabled=True)
        layout = {'positions': {}, 'frames': [], 'groups': [], 'arrows': [], 'start_date': '',
                  'loops': [{'id': 'qa-pass', 'from': str(task.pk), 'to': str(task.pk),
                             'target': 1, 'count': 0, 'optional': False}]}
        with patch('core.cloud._request', side_effect=CloudError('Nextcloud timeout')) as dav:
            canvas = self.patch_studio(f'projects/{self.project.pk}/canvas/', {'revision': 0, 'canvas': layout})
            self.assertEqual(canvas.status_code, 200, canvas.content)
            route = f'projects/{self.project.pk}/review/'
            reviewed = self.post(route, {'revision': 1, 'id': 'qa-pass', 'findings': 'Verified'})
            self.assertEqual(reviewed.status_code, 200, reviewed.content)
            self.assertEqual(reviewed.json()['canonical_sync'], 'pending')
            self.assertEqual(self.post(route, {'revision': 1, 'id': 'qa-pass', 'findings': 'Retry'}).status_code, 409)
            dav.assert_not_called()
        self.assertEqual(CanonicalTaskSyncOutbox.objects.filter(project=self.project, task_id=task.pk).count(), 1)
        self.assertEqual(task.board_comments.count(), 1)

    def test_worker_retry_does_not_replace_a_newer_queue_generation(self):
        from .canonical_models import CanonicalProject, CanonicalTaskSyncOutbox
        from .canonical_task_outbox import process_task_sync_outbox, queue_task_sync
        from .cloud import CloudError

        task = self.task('Durable task', project=self.project)
        CanonicalProject.objects.create(project=self.project, enabled=True)
        queue_task_sync(task)
        with patch('core.canonical_journal.recover_project'), patch('core.canonical_task_outbox.export_object', side_effect=CloudError('DAV unavailable')):
            self.assertEqual(process_task_sync_outbox()['deferred'], 1)
        job = CanonicalTaskSyncOutbox.objects.get(task_id=task.pk)
        self.assertEqual(job.attempts, 1)
        self.assertGreater(job.next_attempt_at, timezone.now())
        queue_task_sync(task)

        def newer_save(_task, **kwargs):
            queue_task_sync(task)

        with patch('core.canonical_journal.recover_project'), patch('core.canonical_task_outbox.export_object', side_effect=newer_save):
            self.assertEqual(process_task_sync_outbox()['synced'], 1)
        job.refresh_from_db()
        self.assertEqual(job.generation, 3)
        self.assertEqual(job.attempts, 0)
        with patch('core.canonical_journal.recover_project'), patch('core.canonical_task_outbox.export_object'):
            self.assertEqual(process_task_sync_outbox()['synced'], 1)
        self.assertFalse(CanonicalTaskSyncOutbox.objects.filter(task_id=task.pk).exists())

    def test_work_area_presets_and_team_members_use_canonical_records(self):
        created = self.post('areas/', {'action':'area','title':'Studio QA','owner_id':self.member.pk})
        self.assertEqual(created.status_code, 201, created.content)
        area_id = created.json()['id']
        self.client.force_login(self.member)
        saved = self.client.patch(STUDIO + f'areas/{area_id}/', {
            'action':'preset','name':'Browser pass','title':'Check desktop','checklist':['Open page'],'dod':['Record evidence'],
        }, content_type='application/json')
        self.assertEqual(saved.status_code, 200, saved.content)
        area = next(row for row in self.state()['areas'] if row['id'] == area_id)
        self.assertEqual(area['studio_task_presets'][0]['dod'], ['Record evidence'])
        self.assertEqual(self.post('members/', {'email':self.external.username,'role':'member'}).status_code, 403)
        self.client.force_login(self.admin)
        added = self.post('members/', {'email':self.external.username,'role':'member'})
        self.assertEqual(added.status_code, 201, added.content)
        self.assertEqual(self.post('members/', {'email':self.external.username,'role':'member'}).status_code, 409)
        self.client.force_login(self.external)
        self.assertEqual(self.state()['actor']['id'], self.external.pk)

    def test_source_template_materializes_a_real_workflow_and_okr_links(self):
        from .operating_models import KeyResult, StrategicObjective

        state = self.state()
        template = next(row for row in state['project_templates'] if row['id'] == 'gravitas-video')
        self.assertEqual(len(template['tasks']), 28)
        created = self.post('projects/', {'action':'create','title':'Video source template','owner_id':self.admin.pk,
            'start_date':'2026-11-28','template':template['id'],'duration':2})
        self.assertEqual(created.status_code, 201, created.content)
        project_id = created.json()['id']
        state = self.state()
        project = next(item for item in state['projects'] if item['id'] == project_id)
        self.assertEqual(OperatingTask.objects.filter(project_id=project_id).count(), 28)
        self.assertEqual(len(project['canvas']['loops']), 5)
        self.assertEqual(len(project['canvas']['frames']), 3)
        objective = StrategicObjective.objects.create(workspace=self.workspace, title='Quality', owner=self.admin)
        key_result = KeyResult.objects.create(objective=objective, title='Test coverage', owner=self.admin, target_value=10)
        result_path = STUDIO + f'results/{key_result.pk}/'
        for fields in ({'action':'check_in','value':5,'baseline':2,'note':'Five checks passed'},
                       {'action':'link','project_id':project_id}):
            response = self.client.patch(result_path, fields, content_type='application/json')
            self.assertEqual(response.status_code, 200, response.content)
        row = next(item for item in self.state()['objectives'] if item['id'] == objective.pk)['results'][0]
        self.assertEqual(row['checkins'][0]['value'], '5.0000')
        self.assertEqual(row['links'][0]['projectId'], str(project_id))

    def test_studio_private_task_shares_with_only_selected_members(self):
        from .operating_models import TaskInAppNotification

        share_fixture(self)
        third = get_user_model().objects.create_user('studio-third@example.test')
        WorkspaceMembership.objects.create(workspace=self.workspace, user=third)
        from .models import ProjectMembership
        ProjectMembership.objects.create(project=self.project, user=third, role='viewer')
        created = self.post('tasks/', {
            'title':'Private QA','definition_of_done':'Reviewed','status':'ready',
            'visibility':'private','allowed_members':[self.member.pk], 'client_create_id':str(uuid.uuid4()),
        })
        self.assertEqual(created.status_code, 201, created.content)
        task = OperatingTask.objects.get(pk=created.json()['id'])
        TaskInAppNotification.objects.create(recipient=third, task=task, event_key='prior-private-task',
                                             event_type='task.updated', title='Private QA notification')
        self.client.force_login(third)
        state = self.state()
        self.assertNotIn(task.pk, {row['id'] for row in state['tasks']})
        self.assertEqual(state['notifications'], [])
        self.assertEqual(self.client.get(STUDIO + f'tasks/{task.pk}/details/').status_code, 404)
        self.client.force_login(self.member)
        row = next(row for row in self.state()['tasks'] if row['id'] == task.pk)
        self.assertTrue(row['private'])
        self.assertFalse(row['can_edit'])
        self.client.force_login(self.admin)
        self.assertEqual(self.patch(task, {'visibility':'workspace'}).status_code, 200)
        self.client.force_login(third)
        self.assertIn(task.pk, {row['id'] for row in self.state()['tasks']})

    def test_calendar_notes_and_notebook_images_respect_ownership(self):
        day = '2026-11-25'
        note = self.post('calendar/notes/', {'date':day,'text':'Private note','visibility':'personal'})
        self.assertEqual(note.status_code, 201, note.content)
        image = b'\x89PNG\r\n\x1a\n'
        uploaded = self.client.post(STUDIO+'notebook/images/', {'date':day,'file':SimpleUploadedFile('evidence.png',image)})
        self.assertEqual(uploaded.status_code, 201, uploaded.content)
        image_id = uploaded.json()['id']
        saved = self.client.patch(STUDIO+'notebook/', {'date':day,'revision':0,
            'blocks':[{'id':image_id,'type':'image','filename':'evidence.png','caption':'Evidence'}]},
            content_type='application/json')
        self.assertEqual(saved.status_code, 200, saved.content)
        image_url = STUDIO+f'notebook/images/{image_id}/'
        self.assertEqual(self.client.get(image_url).content, image)
        self.client.force_login(self.member)
        self.assertEqual(self.state()['calendar_notes'], [])
        self.assertEqual(self.client.get(image_url).status_code, 404)
        pinned = self.post('calendar/notes/', {'date':day,'text':'Pin','visibility':'team','pinned':True})
        self.assertEqual(pinned.status_code, 403)

    def test_staff_only_scope_and_meeting_archive_use_the_same_record(self):
        from .operating_models import OperatingMeeting

        created = self.post('meetings/', {
            'title':'Review', 'date':'2026-11-25', 'time':'09:30', 'end':'10:30',
            'notes':'Finalize acceptance criteria', 'owner_id':self.admin.pk,
        })
        self.assertEqual(created.status_code, 201, created.content)
        ident = created.json()['meeting']['id']
        archived = self.client.patch(STUDIO + f'meetings/{ident}/', {'status':'done'}, content_type='application/json')
        self.assertEqual(archived.status_code, 200, archived.content)
        self.assertEqual(OperatingMeeting.objects.get(pk=ident).status, WorkStatus.DONE)
        self.assertEqual(self.client.get('/api/operating/meetings/').json()['meetings'][0]['id'], ident)

    def patch_studio(self, suffix, payload):
        return self.client.patch(STUDIO + suffix, payload, content_type='application/json')

    @override_settings(WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS=True)
    def test_project_kpi_lifecycle_as_non_owner_admin_with_pending_team_folder(self):
        from django.utils import timezone

        from .models import ProjectMembership, WorkspaceStudioProject
        from .platform_models import ProjectAuditEvent

        WorkspaceMembership.objects.filter(workspace=self.workspace, user=self.member).update(role='admin')
        ProjectMembership.objects.create(project=self.project, user=self.member, role=ProjectMembership.Role.EDITOR)
        self.client.force_login(self.member)
        legacy = {'id': 'existing', 'label': 'Coverage', 'target': '100%'}
        queued_at = timezone.now()
        studio = bind_project(self.project, self.area, kpis=[legacy], nextcloud_provision_at=queued_at,
        )
        kpi = {'id': 'video-design', 'label': 'video design manners', 'target': '80',
               'result': '20', 'direction': '', 'measuredAt': '2026-12-01T11:00:00.000Z'}
        route = f'projects/{self.project.pk}/'
        row = next(row for row in self.state()['projects'] if row['id'] == self.project.pk)
        self.assertTrue(row['can_edit'])

        def verify(revision, kpis):
            studio.refresh_from_db()
            self.assertEqual((studio.revision, studio.kpis), (revision, kpis))
            self.assertEqual(studio.nextcloud_provision_at, queued_at)
            self.assertEqual(ProjectAuditEvent.objects.filter(
                project=self.project, actor=self.member, action='studio_project_kpis',
            ).count(), revision)
            row = next(row for row in self.state()['projects'] if row['id'] == self.project.pk)
            self.assertEqual((row['revision'], row['kpis']), (revision, kpis))

        added = self.patch_studio(route, {'action': 'kpis', 'revision': 0, 'kpis': [legacy, kpi]})
        self.assertEqual(added.status_code, 200, added.content)
        verify(1, [legacy, kpi])

        stale = self.patch_studio(route, {'action': 'kpis', 'revision': 0, 'kpis': [legacy]})
        self.assertEqual(stale.status_code, 409, stale.content)
        self.assertEqual(stale.json()['error'], 'project_changed_elsewhere')
        verify(1, [legacy, kpi])

        updated = {**kpi, 'result': '25'}
        edited = self.patch_studio(route, {'action': 'kpis', 'revision': 1, 'kpis': [legacy, updated]})
        self.assertEqual(edited.status_code, 200, edited.content)
        verify(2, [legacy, updated])

        deleted = self.patch_studio(route, {'action': 'kpis', 'revision': 2, 'kpis': [legacy]})
        self.assertEqual(deleted.status_code, 200, deleted.content)
        verify(3, [legacy])

    def test_project_lifecycle_requires_owner_report_and_preserves_project_identity(self):
        result = self.post('projects/', {
            'action':'create','title':'Studio lifecycle','owner_id':self.admin.pk,
            'start_date':'2026-11-30','kpis':[{'id':'one','label':'Coverage','target':'100%'}],
        })
        self.assertEqual(result.status_code, 201, result.content)
        project_id = result.json()['id']
        route = f'projects/{project_id}/'
        self.assertEqual(self.patch_studio(route, {'action':'done','revision':0}).status_code, 409)
        self.assertEqual(self.patch_studio(route, {'action':'report','revision':0,'body':'Accepted'}).status_code, 200)
        self.assertEqual(self.patch_studio(route, {'action':'done','revision':1}).status_code, 200)
        archived = next(row for row in self.client.get(STUDIO+'state/?view=archive').json()['archive'] if row['id']==project_id)
        self.assertTrue(archived['archived'])
        self.assertEqual(archived['completions'][0]['body'],'Accepted')
        self.assertEqual(self.patch_studio(route, {'action':'reopen','revision':2}).status_code, 200)
        self.assertFalse(ResearchProject.objects.get(pk=project_id).archived)

    @override_settings(WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS=True)
    def test_new_project_team_folder_is_queued_and_retried_before_native_access(self):
        from datetime import timedelta
        from unittest.mock import patch

        from django.utils import timezone

        from .canonical_models import CanonicalProject
        from .cloud import CloudError
        from .models import WorkspaceStudioProject
        from .studio_storage import provision_next_team_folder

        with patch('core.studio_storage.adopt_project') as adopt:
            response = self.post('projects/', {
                'action': 'create', 'title': 'With native files', 'owner_id': self.admin.pk,
                'start_date': '2026-11-30',
            })
            self.assertEqual(response.status_code, 201, response.content)
            adopt.assert_not_called()
            project_id = response.json()['id']
            studio = WorkspaceStudioProject.objects.get(project_id=project_id)
            folder = f'/api/platform/projects/{project_id}/structure/'
            pending = self.client.get(folder)
            self.assertEqual((pending.status_code, pending.json()['error']), (409, 'studio_project_storage_pending'))
            pending_write = self.patch_studio(f'projects/{project_id}/', {
                'action': 'report', 'revision': 0, 'body': 'Saved while the folder is pending',
            })
            self.assertEqual(pending_write.status_code, 200, pending_write.content)
            self.assertEqual(pending_write.json()['canonical_sync'], 'pending')

            adopt.side_effect = CloudError('temporary')
            self.assertEqual(provision_next_team_folder(), 'deferred')
            self.assertEqual(provision_next_team_folder(), 'idle')
            WorkspaceStudioProject.objects.filter(pk=studio.pk).update(
                nextcloud_provision_at=timezone.now() - timedelta(seconds=1),
            )

            def enable(project, owner):
                self.assertEqual((project.pk, owner.pk), (project_id, self.admin.pk))
                CanonicalProject.objects.create(project=project, enabled=True)

            adopt.side_effect = enable
            self.assertEqual(provision_next_team_folder(), 'ready')
            studio.refresh_from_db()
            self.assertIsNone(studio.nextcloud_provision_at)
            self.assertEqual(provision_next_team_folder(), 'idle')
            with patch('core.canonical_api.listing', return_value=[]):
                self.assertEqual(self.client.get(folder).status_code, 200)

    @override_settings(WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS=True)
    def test_idea_promotion_reuses_the_draft_project_and_work_area(self):
        from .operating_models import OperatingProcess
        from .models import WorkspaceStudioProject

        process = OperatingProcess.objects.filter(workspace=self.workspace).first()
        if process is None:
            process = OperatingProcess.objects.create(workspace=self.workspace,key='technology',name='Technology',owner=self.admin)
        else:
            process.owner = self.admin
            process.save(update_fields=['owner'])
        response = self.post('ideas/', {'action':'create','title':'Idea draft','body':'An experiment'})
        self.assertEqual(response.status_code, 201, response.content)
        ids = response.json()
        self.assertIsNone(WorkspaceStudioProject.objects.get(project_id=ids['project_id']).nextcloud_provision_at)
        route = f"ideas/{ids['id']}/"
        self.assertEqual(self.patch_studio(route, {'action':'refer','process_id':process.pk}).status_code, 200)
        response = self.patch_studio(route, {'action':'promote','title':'Experiment'})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['project_id'], ids['project_id'])
        self.assertIsNotNone(WorkspaceStudioProject.objects.get(project_id=ids['project_id']).nextcloud_provision_at)
        data = self.state()
        self.assertEqual(data['ideas'][0]['state'],'brought')
        self.assertEqual(next(p['process_id'] for p in data['projects'] if p['id']==ids['project_id']), process.pk)

    def test_notebook_preferences_project_notes_and_contributors_persist(self):
        body = {'date':'2026-11-30','revision':0,'blocks':[{'id':'entry','type':'text','text':'Private text'}]}
        self.assertEqual(self.patch_studio('notebook/',body).status_code, 200)
        self.assertEqual(self.patch_studio('notebook/',body).status_code, 409)
        preferences = {'showroom':{'signal:focus':'#987654'}}
        self.assertEqual(self.patch_studio('preferences/',preferences).status_code, 200)
        note = self.post(f'projects/{self.project.pk}/notes/', {'body':'Canonically attached note'})
        self.assertEqual(note.status_code, 201, note.content)
        task = self.task('Contributed')
        self.assertEqual(self.patch(task,{'contributor_ids':[self.member.pk]}).status_code, 200)
        state = self.state()
        self.assertEqual(state['notebooks'][0]['blocks'],body['blocks'])
        self.assertEqual(state['projects'][0]['notes'][0]['body'],'Canonically attached note')
        self.assertEqual(state['tasks'][0]['contributor_ids'],[self.member.pk])
        self.assertEqual(state['showroom_colors'],preferences['showroom'])
        self.client.force_login(self.member)
        self.assertFalse(self.state()['notebooks'])

    def test_named_canvas_restore_saves_backup_and_checks_revision(self):
        route = f'projects/{self.project.pk}/canvas/'
        geometry = {'positions':{},'frames':[],'groups':[],'arrows':[],'start_date':''}
        self.assertEqual(self.patch_studio(route,{'revision':0,'canvas':geometry}).status_code,200)
        snapshot = self.patch_studio(route,{'revision':1,'action':'version','name':'Baseline'}).json()
        moved = {**geometry,'frames':[{'id':'frame','title':'Plan','x':0,'y':0,'width':30,'height':50}]}
        self.assertEqual(self.patch_studio(route,{'revision':1,'canvas':moved}).status_code,200)
        restore = {'revision':2,'action':'restore','version_id':snapshot['id']}
        self.assertEqual(self.patch_studio(route,restore).status_code,200)
        self.assertEqual(self.patch_studio(route,restore).status_code,409)
        data = self.state()['projects'][0]
        self.assertFalse(data['canvas']['frames'])
        self.assertEqual(len(data['canvas_versions']),2)

    def test_nested_project_and_review_loop_gate_real_task_status(self):
        child = ResearchProject.objects.create(workspace=self.project.workspace, owner=self.admin, title='Child project')
        bind_project(child, self.area)
        review = self.task('Review delivery', project=self.project, studio_duration_days=2)
        node_id = 'project-link-review'
        canvas = {'positions':{},'frames':[],'groups':[],'arrows':[],'start_date':'',
                  'nodes':[{'id':node_id,'targetProjectId':str(child.pk),'milestoneId':'','x':190,'y':160}],
                  'handoffs':[[node_id,str(review.pk)]],
                  'loops':[{'id':'round','from':str(review.pk),'to':str(review.pk),'target':1,'count':0,'optional':False}]}
        saved = self.patch_studio(f'projects/{self.project.pk}/canvas/', {'revision':0,'canvas':canvas})
        self.assertEqual(saved.status_code, 200, saved.content)
        blocked = self.patch(review, {'status':'active'})
        self.assertEqual(blocked.json()['error'], 'project_handoff_incomplete')
        child.archived = True
        child.save(update_fields=['archived'])
        self.assertEqual(self.patch(review, {'status':'active'}).status_code, 200)
        review.refresh_from_db()
        blocked = self.patch(review, {'status':'done'})
        self.assertEqual(blocked.json()['error'], 'review_pass_required')
        result = self.post(f'projects/{self.project.pk}/review/', {'revision':1,'id':'round','findings':'Resolved.'})
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(self.project.studio_layout.canvas['loops'][0]['count'], 1)

    def test_weekly_meeting_creates_one_canonical_session_when_edited(self):
        response = self.post('meetings/',{
            'title':'Weekly planning','date':'2026-11-30','time':'09:00','end':'10:00',
            'owner_id':self.admin.pk,'repeat':'weekly','agenda':['Review open work'],
        })
        self.assertEqual(response.status_code,201,response.content)
        series = self.state()['meeting_series'][0]
        key = f"weekly:{series['id']}:2026-12-07"
        route = f'meetings/{key}/'
        response = self.patch_studio(route,{'agenda_action':'check','agenda_index':0,'agenda_text':'Review open work'})
        self.assertEqual(response.status_code,200,response.content)
        self.assertEqual(self.patch_studio(route,{'agenda_action':'add','agenda_text':'Next'}).status_code,200)
        matching = [row for row in self.state()['meetings'] if row['id']==key]
        self.assertEqual(len(matching),1)
        self.assertTrue(matching[0]['agenda'][0]['done'])
        self.assertEqual(series['agenda_authors']['Review open work']['author_id'], self.admin.pk)
        self.assertEqual(matching[0]['agenda'][0]['author_id'], self.admin.pk)

    def test_meeting_agenda_records_writers_and_preserves_legacy_items(self):
        payload = {'title':'Planning','date':'2026-12-03','time':'09:00',
                   'owner_id':self.admin.pk,'participant_ids':[self.member.pk],'agenda':[{'text':'Written by admin'}]}
        created = self.post('meetings/', payload)
        self.assertEqual(created.status_code, 201, created.content)
        meeting_id = created.json()['meeting']['id']
        route = f'meetings/{meeting_id}/'
        details = WorkspaceStudioMeetingDetails.objects.get(meeting_id=meeting_id)
        details.agenda.append({'text':'Imported agenda','done':True})
        details.save(update_fields=['agenda'])
        self.client.force_login(self.member)
        self.assertEqual(self.patch_studio(route, {'agenda_action':'add','agenda_text':'Written by member'}).status_code, 200)
        self.client.force_login(self.admin)
        before = ['Written by admin', 'Imported agenda', 'Written by member']
        agenda = [{'text':'Member wording revised','previous':'Written by member'},
                  {'text':'Imported agenda','previous':'Imported agenda'},
                  {'text':'Written by admin','previous':'Written by admin'},
                  {'text':'Added in edit'}]
        stale = self.patch_studio(route, {**payload,'agenda':agenda,'agenda_original':before[:2]})
        self.assertEqual(stale.status_code, 409, stale.content)
        updated = self.patch_studio(route, {**payload,'agenda':agenda,'agenda_original':before})
        self.assertEqual(updated.status_code, 200, updated.content)
        meeting = next(row for row in self.state()['meetings'] if row['real_id'] == meeting_id)
        first, legacy, third, fourth = meeting['agenda']
        self.assertEqual(first['author_id'], self.member.pk)
        self.assertEqual(first['author_name'], self.member.get_username())
        self.assertEqual(first['text'], 'Member wording revised')
        self.assertEqual(legacy, {'text':'Imported agenda','done':True})
        self.assertEqual(third['author_id'], self.admin.pk)
        self.assertEqual(fourth['author_id'], self.admin.pk)
        rejected = self.patch_studio(route, {**payload,'agenda':[{'text':'Fake', 'author_id':self.member.pk}]})
        self.assertEqual(rejected.status_code, 400, rejected.content)

    def test_rejecting_meeting_task_preserves_current_agenda_report_and_references(self):
        created = self.post('meetings/', {
            'title': 'Planning', 'date': '2026-12-03', 'time': '09:00',
            'owner_id': self.admin.pk, 'participant_ids': [self.member.pk],
            'notes': 'Current report', 'agenda': ['Current agenda'],
        })
        self.assertEqual(created.status_code, 201, created.content)
        meeting_id = created.json()['meeting']['id']
        route = f'meetings/{meeting_id}/'
        first = self.task('Earlier discussion')
        second = self.task('Follow-up')
        discussion = {'append_task_reference': {'section': 'refs', 'task_id': first.pk}}
        followup = {'append_task_reference': {'section': 'followups', 'task_id': second.pk}}
        self.assertEqual(self.patch_studio(route, discussion).status_code, 400)
        self.client.force_login(self.member)
        self.assertEqual(self.patch_studio(route, {'agenda_action': 'add', 'agenda_text': 'New agenda item'}).status_code, 200)
        self.assertEqual(self.patch_studio(route, followup).status_code, 400)
        self.client.force_login(self.admin)
        self.assertEqual(self.patch_studio(route, followup).status_code, 400)
        self.assertEqual(self.patch_studio(route, followup).status_code, 400)
        meeting = next(row for row in self.state()['meetings'] if row['real_id'] == meeting_id)
        self.assertEqual([item['text'] for item in meeting['agenda']], ['Current agenda', 'New agenda item'])
        self.assertEqual(meeting['notes'], 'Current report')
        self.assertEqual(meeting['participant_ids'], [self.member.pk])
        self.assertEqual(meeting['refs'], [])
        self.assertEqual(meeting['followups'], [])

    def test_meeting_editor_preserves_links_appended_after_opening(self):
        def project(title):
            item = ResearchProject.objects.create(title=title, owner=self.admin, workspace=self.project.workspace)
            bind_project(item, self.area)
            return item
        previous = project('Remove from discussion')
        concurrent = project('Added in another session')
        selected = project('Added in this editor')
        previous_ref = f'workflow:{previous.pk}'
        concurrent_ref = f'workflow:{concurrent.pk}'
        selected_ref = f'workflow:{selected.pk}'
        fields = {
            'title': 'Planning', 'date': '2026-12-03', 'time': '09:00',
            'owner_id': self.admin.pk, 'refs': [previous_ref],
        }
        created = self.post('meetings/', fields)
        self.assertEqual(created.status_code, 201, created.content)
        meeting_id = created.json()['meeting']['id']
        route = f'meetings/{meeting_id}/'
        linked = self.patch_studio(route, {
            **fields, 'refs': [previous_ref, concurrent_ref], 'followups': [concurrent_ref],
        })
        self.assertEqual(linked.status_code, 200, linked.content)

        edited = self.patch_studio(route, {
            **fields, 'notes': 'Revised report',
            'refs_original': [previous_ref], 'refs': [selected_ref],
            'followups_original': [], 'followups': [],
        })
        self.assertEqual(edited.status_code, 200, edited.content)
        meeting = next(row for row in self.state()['meetings'] if row['real_id'] == meeting_id)
        self.assertEqual(meeting['notes'], 'Revised report')
        self.assertEqual(meeting['refs'], [concurrent_ref, selected_ref])
        self.assertEqual(meeting['followups'], [concurrent_ref])

    def test_meeting_editors_merge_independent_fields_and_reject_report_conflicts(self):
        original = {'title': 'Planning', 'notes': 'Original report', 'date': '2026-12-03',
                    'time': '09:00', 'end': '10:00', 'participant_ids': []}
        fields = {**original, 'owner_id': self.admin.pk, 'agenda': ['Original item']}
        created = self.post('meetings/', fields)
        self.assertEqual(created.status_code, 201, created.content)
        meeting_id = created.json()['meeting']['id']
        route = f'meetings/{meeting_id}/'
        editor = {**fields, 'fields_original': original, 'agenda_original': ['Original item'],
                  'agenda': [{'text': 'Original item', 'previous': 'Original item'}]}
        report = self.patch_studio(route, {**editor, 'notes': 'New report', 'participant_ids': [self.member.pk]})
        self.assertEqual(report.status_code, 200, report.content)
        self.assertEqual(self.patch_studio(route, {
            'agenda_action': 'add', 'agenda_text': 'Added elsewhere',
        }).status_code, 200)
        schedule = self.patch_studio(route, {**editor, 'time': '09:30'})
        self.assertEqual(schedule.status_code, 200, schedule.content)
        rejected = self.patch_studio(route, {**editor, 'notes': 'Conflicting report'})
        self.assertEqual(rejected.status_code, 409, rejected.content)
        self.assertEqual(rejected.json()['error'], 'meeting_fields_changed')
        meeting = next(row for row in self.state()['meetings'] if row['real_id'] == meeting_id)
        self.assertEqual(meeting['notes'], 'New report')
        self.assertEqual(meeting['participant_ids'], [self.member.pk])
        self.assertEqual(meeting['duration_minutes'], 30)
        self.assertEqual([entry['text'] for entry in meeting['agenda']], ['Original item', 'Added elsewhere'])

    def test_stale_repeat_editor_preserves_changed_end_and_rejects_conflict(self):
        created = self.post('meetings/', {
            'title': 'Weekly', 'date': '2026-12-03', 'time': '09:00', 'owner_id': self.admin.pk,
            'repeat': 'weekly', 'repeat_end': '2026-12-31',
        })
        self.assertEqual(created.status_code, 201, created.content)
        series_id = created.json()['studio_id'].split(':')[1]
        route = f'meeting-series/{series_id}/'
        baseline = {'original_end_date': '2026-12-31'}
        changed = self.patch_studio(route, {**baseline, 'end_date': '2027-01-07'})
        self.assertEqual(changed.status_code, 200, changed.content)
        same = self.patch_studio(route, {**baseline, 'end_date': '2026-12-31'})
        self.assertEqual(same.status_code, 200, same.content)
        rejected = self.patch_studio(route, {**baseline, 'end_date': '2027-01-14'})
        self.assertEqual(rejected.status_code, 409, rejected.content)
        series = next(row for row in self.state()['meeting_series'] if row['id'] == series_id)
        self.assertEqual(series['endDate'], '2027-01-07')

    def test_meeting_participants_persist_validate_and_inherit(self):
        payload = {'title':'Participant planning','date':'2026-12-03','time':'09:00',
                   'owner_id':self.admin.pk,'participant_ids':[self.member.pk, self.member.pk, self.admin.pk],
                   'repeat':'weekly','agenda':['Review']}
        rejected = self.post('meetings/', {**payload, 'participant_ids':[self.external.pk]})
        self.assertEqual(rejected.status_code, 400, rejected.content)
        created = self.post('meetings/', payload)
        self.assertEqual(created.status_code, 201, created.content)
        first = created.json()['studio_id']
        row = next(row for row in self.state()['meetings'] if row['id'] == first)
        self.assertEqual(row['participant_ids'], [self.member.pk])
        series = self.state()['meeting_series'][0]
        self.assertEqual(series['participant_ids'], [self.member.pk])
        key = f"weekly:{series['id']}:2026-12-10"
        self.assertEqual(self.patch_studio(f'meetings/{key}/', {'agenda_action':'check',
                         'agenda_index':0,'agenda_text':'Review'}).status_code, 200)
        session = next(row for row in self.state()['meetings'] if row['id'] == key)
        self.assertEqual(session['participant_ids'], [self.member.pk])
        self.client.force_login(self.member)
        self.assertEqual(next(row for row in self.state()['meetings'] if row['id'] == first)['participant_ids'], [self.member.pk])
        denied = self.patch_studio(f'meetings/{first}/', {**payload, 'participant_ids':[]})
        self.assertEqual(denied.status_code, 403, denied.content)
        self.client.force_login(self.admin)
        updated = self.patch_studio(f'meetings/{first}/', {**payload, 'participant_ids':[]})
        self.assertEqual(updated.status_code, 200, updated.content)
        self.assertEqual(next(row for row in self.state()['meetings'] if row['id'] == first)['participant_ids'], [])

    def test_core_dashboard_accepts_tasks_without_initiative(self):
        task = self.task('Independent dashboard task')
        self.assertIsNone(task.initiative_id)
        response = self.client.get('/api/platform/dashboard/?workspace=core')
        self.assertEqual(response.status_code, 200, response.content)
        item = next(row for row in response.json()['tasks'] if row['id'] == task.pk)
        self.assertIsNone(item['initiative'])


def bind_project(project, area, **fields):
    from .models import WorkspaceStudioProject
    return WorkspaceStudioProject.objects.update_or_create(project=project, defaults={'process':area, **fields})[0]


def share_fixture(case):
    from .models import ProjectMembership
    ProjectMembership.objects.create(project=case.project, user=case.member, role='editor')
