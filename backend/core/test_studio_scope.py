from django.test import TestCase, override_settings
from django.contrib.auth import get_user_model
from django.test import RequestFactory
from .models import ResearchProject, WorkspaceStudioProject, WorkspaceMembership
from .operating_models import OperatingProcess, OperatingTask, TaskInAppNotification
from .platform_runtime_v3 import ensure_platform_workspaces
from .task_notifications import task_in_app_notifications
import json


@override_settings(WORKSPACE_STUDIO_ENABLED=True)
class ScopeTests(TestCase):
    def test_scope_and_read(self):
        admin, member = [get_user_model().objects.create_user(i) for i in ('admin','member')]
        spaces = ensure_platform_workspaces(admin)
        w = spaces['core']
        WorkspaceMembership.objects.create(workspace=w, user=member)
        a = OperatingProcess.objects.create(name='A', workspace=w, key='content')
        p, old = [ResearchProject.objects.create(title=i, owner=admin, workspace=w) for i in ('new','old')]
        WorkspaceStudioProject.objects.create(project=p, process=a)
        t, legacy, orphan, closed = [OperatingTask.objects.create(owner=admin, project=i, workspace=w, title=str(n))
                                    for n,i in enumerate((p,old,None,p))]
        closed.status='archived'
        closed.save()
        for u in (admin,member):
            self.client.force_login(u)
            for i,task in enumerate((t,legacy,orphan,closed,None)):
                TaskInAppNotification.objects.create(recipient=u, task=task, title=str(i), event_key=str(i))
            TaskInAppNotification.objects.create(recipient=u, title='legacy', event_key='legacy',
                                                  payload={'project_id':old.pk})
            self.assertEqual(self.client.get(f'/api/workspace-v2/tasks/{legacy.pk}/details/').status_code,404)
            response=self.client.get('/api/workspace-v2/state/')
            self.assertEqual(response.status_code,200)
            state=response.json()
            ids=[x['id'] for x in state['tasks']]
            self.assertFalse(set(ids)&{legacy.pk,orphan.pk,closed.pk})
            if u==admin:
                self.assertEqual(ids,[t.pk])
                self.assertEqual(self.client.get('/api/workspace-v2/state/?view=archive').json()['archive'][0]['tasks'][0]['id'],closed.pk)
            req=RequestFactory().patch('/',{'all':True},content_type='application/json')
            req.user=u
            result=json.loads(task_in_app_notifications(req).content)
            self.assertEqual(result['unread_count'],0)
            self.assertEqual(TaskInAppNotification.objects.filter(recipient=u,read_at=None).count(),5-len(ids))
        a.active=False
        a.save()
        self.assertFalse(self.client.get('/api/workspace-v2/state/').json()['tasks'])

    def test_round_trip(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from django.core.management import call_command, CommandError
        from .management.commands.studio_core_archive import digest
        from .models import Workspace
        u=get_user_model().objects.create_user('owner')
        w=Workspace.objects.create(pk=75,owner=u)
        a=OperatingProcess.objects.create(name='Gravitas Core', workspace=w, key='content')
        p=ResearchProject.objects.create(title='Project',workspace=w,owner=u)
        WorkspaceStudioProject.objects.create(project=p,process=a)
        t=OperatingTask.objects.create(owner=u,workspace=w,project=p,status='ready')
        child=OperatingTask.objects.create(owner=u,workspace=w,project=p,parent=t,status='archived')
        other=OperatingTask.objects.create(owner=u,workspace=w,dependency=t,status='active')
        sha=digest([a.pk,True,[[p.pk,False]],[[t.pk,p.pk,None,'ready'],[child.pk,p.pk,t.pk,'archived']]])
        with TemporaryDirectory() as folder:
            def run(action):
                call_command('studio_core_archive',action,str(a.pk),sha,str(Path(folder)/'snapshot'))
            run('snapshot')
            run('archive')
            run('archive')
            t.refresh_from_db()
            self.assertEqual(t.status,'archived')
            OperatingTask.objects.filter(pk=t.pk).update(status='done')
            with self.assertRaises(CommandError):
                run('restore')
            OperatingTask.objects.filter(pk=t.pk).update(status='archived')
            run('restore')
            run('restore')
            for task,status in [(t,'ready'),(child,'archived'),(other,'active')]:
                task.refresh_from_db()
                self.assertEqual(task.status,status)
