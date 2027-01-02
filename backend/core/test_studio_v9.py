from datetime import datetime, timedelta
from uuid import uuid4

from django.test import TestCase, override_settings
from . import test_workspace_studio as base
from .models import WorkspaceStudioMeetingDetails
from .operating_models import (OperatingTaskPredecessor, StrategicObjective, KeyResult, KeyResultMilestone, OperatingMeeting,
                               OperatingTask, OperatingProcess, TaskInAppNotification)
from .studio_reminders import TEHRAN, deliver


@override_settings(WORKSPACE_STUDIO_ENABLED=True)
class StudioVersionNine(TestCase):
    setUp = base.WorkspaceStudioTests.setUp
    state = base.WorkspaceStudioTests.state
    post = base.WorkspaceStudioTests.post
    patch = base.WorkspaceStudioTests.patch_studio
    task = base.WorkspaceStudioTests.task

    def test_effort_daily_replacement_and_stale_edit(self):
        task = self.task('Record time')
        endpoint = f'tasks/{task.pk}/effort/'
        fields = dict(day='2025-02-01', estimate=400, actual=125, revision=0)
        first = self.post(endpoint, fields)
        self.assertEqual(first.status_code, 200, first.content)
        self.assertEqual(self.post(endpoint, fields).status_code, 409)
        fields.update(revision=1, actual=50)
        second = self.post(endpoint, fields).json()['effort']
        self.assertEqual(second['totals'][str(self.admin.pk)], {'estimate': 400, 'actual': 50})
        self.assertEqual(self.post(endpoint, dict(fields, revision=2, actual=2401)).status_code, 400)
        task.refresh_from_db()
        self.assertEqual(task.source_metadata['studio_effort'][str(self.admin.pk)]['days'], {'2025-02-01': 50})

    def test_studio_links_use_board_validation(self):
        task = self.task('References')
        endpoint = f'tasks/{task.pk}/links/'
        self.assertEqual(self.post(endpoint, {'url': 'file:///local'}).status_code, 400)
        response = self.post(endpoint, {'url': 'https://example.org/source', 'title': 'Source'})
        self.assertIn(response.status_code, (200, 201), response.content)
        self.assertEqual(task.external_links.get().title, 'Source')

    def test_copy_selection_remaps_edges_and_replays_once(self):
        first = self.task('Source')
        second = self.task('Target')
        OperatingTaskPredecessor.objects.create(task=second, predecessor=first)
        rows = [dict(id=t.pk, revision=t.updated_at.isoformat(), position=dict(x=x, y=100))
                for t, x in [(first, 100), (second, 500)]]
        payload = dict(action='copy', destination=self.project.pk, nonce=str(uuid4()), tasks=rows)
        response = self.post('transfer/', payload)
        self.assertEqual(response.status_code, 200, response.content)
        ids = response.json()['ids']
        self.assertTrue(set(ids).isdisjoint({first.pk, second.pk}))
        self.assertTrue(OperatingTaskPredecessor.objects.filter(task_id=ids[1], predecessor_id=ids[0]).exists())
        self.assertEqual(self.post('transfer/', payload).json()['ids'], ids)
        self.assertEqual(OperatingTask.objects.filter(project=self.project, title__in=['Source', 'Target']).count(), 4)

    def test_selection_rejected_transition_rolls_back_first_task(self):
        first = self.task('Independent')
        second = self.task('Waiting')
        second.status = 'waiting'
        second.save()
        rows = [dict(id=t.pk, revision=t.updated_at.isoformat()) for t in (first, second)]
        response = self.post('transfer/', dict(action='finish', tasks=rows))
        self.assertEqual(response.status_code, 409, response.content)
        first.refresh_from_db()
        self.assertEqual(first.status, 'ready')
        self.assertIsNone(first.completed_at)

    def test_role_boundaries(self):
        self.project.owner = self.member
        self.project.save()
        self.client.force_login(self.member)
        for path in (f'projects/{self.project.pk}/report-data/', f'my-work/{self.admin.pk}/',
                     f'context-notes/?report_project={self.project.pk}'):
            self.assertEqual(self.client.get(base.STUDIO+path).status_code, 403)

    def test_board(self):
        base.share_fixture(self)
        self.client.force_login(self.member)
        lane = 'custom-'+str(uuid4())
        columns = [{'status': 'blocked', 'label': 'Blocked'}, {'status': lane, 'label': 'Later'}]
        self.assertEqual(self.post('my-work/', dict(action='columns', columns=columns, expected=[])).status_code, 200)
        task = OperatingTask.objects.create(workspace=self.workspace, owner=self.member, project=self.project, title='Work', status='ready')
        move = dict(action='move', id=task.pk, target=lane, expected_updated_at=task.updated_at.isoformat())
        response = self.post('my-work/', move)
        self.assertEqual(response.status_code, 200, response.content)
        self.post('my-work/', dict(action='check-add', text='Private'))
        self.assertEqual(len(self.state()['personal_checklist']), 1)
        self.client.force_login(self.admin)
        board = self.client.get(base.STUDIO+f'my-work/{self.member.pk}/').json()
        self.assertEqual(board['placements'], {str(task.pk): lane})
        self.assertNotIn('Private', str(board))
        self.client.force_login(self.member)
        task.dependency = self.task('Predecessor')
        task.save()
        self.post('my-work/', dict(action='columns', columns=columns[:1], expected=columns))
        self.assertEqual(self.state()['my_work_placements'], {})
        self.assertTrue(next(t for t in self.state()['tasks'] if t['id']==task.pk)['blocked_by_dependency'])

    def test_inbox(self):
        now = datetime(2026, 12, 19, 18, 30, tzinfo=TEHRAN)
        meeting = OperatingMeeting.objects.create(workspace=self.workspace, title='Review', owner=self.admin,
                                                   scheduled_for=now+timedelta(hours=1))
        details = WorkspaceStudioMeetingDetails.objects.create(meeting=meeting, participant_ids=[self.member.pk])
        self.post('reminders/', dict(action='settings', reportTime='17:30', meetingLeadHours=2))
        self.post('reminders/', dict(action='save', title='One', at=now.isoformat(), type='custom', repeat='once'))
        deliver(self.workspace, now)
        self.assertEqual(deliver(self.workspace, now), 0)
        self.assertEqual(TaskInAppNotification.objects.filter(event_type='meeting-agenda').count(), 2)
        meeting.title = 'Renamed review'
        meeting.save(update_fields=['title'])
        self.assertEqual(deliver(self.workspace, now), 0)
        for endpoint in (base.STUDIO+'reminders/', '/api/task-notifications/in-app/'):
            notices = self.client.get(endpoint).json()['notifications']
            agenda, = [item for item in notices if item['event_type'] == 'meeting-agenda']
            self.assertEqual(agenda['title'], meeting.title)
        details.participant_ids = []
        details.save()
        meeting.scheduled_for += timedelta(minutes=10)
        meeting.save()
        self.assertEqual(deliver(self.workspace, now), 1)
        feed = self.client.get(base.STUDIO+'reminders/').json()['notifications']
        self.assertEqual({i['event_type'] for i in feed}, {'daily-report','personal-reminder','meeting-agenda'})
        self.assertEqual(next(i['reminder_target'] for i in feed if i['event_type']=='daily-report'), '2026-12-19')

        self.assertEqual(sum(i['event_type']=='meeting-agenda' for i in feed), 1)
        self.client.force_login(self.member)
        removed_feed = self.client.get(base.STUDIO+'reminders/').json()['notifications']
        self.assertNotIn('meeting-agenda', [i['event_type'] for i in removed_feed])

    def test_meeting_and_notes(self):
        ref = 'workflow:'+str(self.project.pk)
        values = dict(title='Review', date='2027-01-02', time='11:00', owner_id=self.member.pk,
                      refs=[ref,ref], followups=[ref], notes='Decision')
        self.assertEqual(self.post('meetings/', dict(values, refs=['task:1'])).status_code, 400)
        response = self.post('meetings/', values)
        self.assertEqual(response.status_code, 201, response.content)
        pk = response.json()['meeting']['id']
        self.assertEqual(self.patch(f'meetings/{pk}/', {'pinned':True}).status_code, 200)
        self.client.force_login(self.member)
        self.assertEqual(self.patch(f'meetings/{pk}/', {'pinned':False}).status_code, 403)
        self.assertTrue(WorkspaceStudioMeetingDetails.objects.get(meeting_id=pk).pinned)
        pin = dict(kind='pin', target=dict(kind='id',key='deadline',value=''), point=[.1,.2],
                   surface='project', label='Deadline', route='#page=area')
        result = self.post('context-notes/', dict(context={'type':'personal'}, client_id=str(uuid4()), body='Note',annotation=pin))
        self.assertEqual(result.status_code, 201, result.content)
        self.assertEqual(result.json()['note']['annotation'], pin)

    def test_private_checklist_periods_and_links(self):
        self.client.force_login(self.admin)
        ref = f'project:{self.project.pk}'
        entry = dict(action='check-add', text='Read brief', ref16=ref, scope16='week', date16='2027-01-01')
        self.assertEqual(self.post('my-work/', entry).status_code, 200)
        row = self.state()['personal_checklist'][-1]
        self.assertEqual(row['date16'], '2026-12-28')
        change = dict(action='check-date16', id=row['id'], scope16='month', date16='2027-01-15')
        self.assertEqual(self.post('my-work/', change).status_code, 200)
        updated = self.state()['personal_checklist'][-1]
        self.assertEqual((updated['date16'], updated['ref16']), ('2027-01-01', ref))
        self.assertEqual(self.post('my-work/', dict(entry, date16='bad')).status_code, 400)
        self.assertEqual(self.post('my-work/', dict(entry, ref16='project:9223372036854775807')).status_code, 404)
        self.client.force_login(self.member)
        self.assertNotIn(row['id'], str(self.state()['personal_checklist']))

    def test_reuse(self):
        def bank(action, **fields):
            response = self.post('content-bank/', dict(action=action, scope='workspace', **fields))
            self.assertLess(response.status_code, 300, response.content)
            return response.json()['id']
        self.client.force_login(self.member)
        thread = bank('add-thread', title='Research', icon='book', tone='blue')
        sub = bank('add-thread', title='Notes', icon='book', tone='rose', parent=thread)
        card = bank('save-card', thread=sub, title='Source', body='Material', kind='markdown')
        self.client.force_login(self.admin)
        target = dict(id=card, project=str(self.project.pk))
        pk = bank('add-to-project', **target)
        self.assertEqual(bank('add-to-project', **target), pk)
        self.assertEqual(OperatingTask.objects.get(pk=pk).status, 'draft')
        self.assertEqual(self.state()['content_bank']['workspace']['cards'][0]['id'], card)

        workflow = dict(project=str(self.project.pk), owner=str(self.admin.pk))
        summary = bank('thread-to-workflow', id=thread, **workflow)
        self.assertNotEqual(summary, pk)
        self.assertEqual(bank('thread-to-workflow', id=thread, **workflow), summary)
        self.assertIn('Material', OperatingTask.objects.get(pk=summary).description)
        self.assertEqual(bank('card-to-workflow', id=card, after=str(summary), **workflow), pk)
        self.assertEqual(OperatingTask.objects.get(pk=pk).status, 'ready')
        self.assertTrue(OperatingTaskPredecessor.objects.filter(task_id=pk, predecessor_id=summary).exists())
        self.assertEqual(bank('card-to-workflow', id=card, **workflow), pk)
        self.client.force_login(self.member)
        denied = self.post('content-bank/', dict(action='thread-to-workflow', scope='workspace', id=sub, **workflow))
        self.assertEqual(denied.status_code, 403)

    def test_workflow_import(self):
        base.WorkspaceStudioTests.test_import_before_team_folder_provisioning(self)

    def test_dates_and_reminders(self):
        self.project.memberships.create(user=self.member)
        task = OperatingTask.objects.create(workspace=self.workspace, owner=self.member, project=self.project,
                                            title='Work', status='ready')
        path = f'projects/{self.project.pk}/canvas/'
        for i, mode in enumerate(('optional','none')):
            result = self.patch(path, dict(action='schedule', revision=i, schedule={
                'deadline_mode':mode, 'deadline':'2027-02-02' if not i else ''}))
            self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(self.project.studio_layout.canvas['deadline'], '2027-02-02')
        for status in (200,409):
            result = self.post(f'tasks/{task.pk}/reminder/', {'note':'Check'})
            self.assertEqual(result.status_code, status, result.content)

    def test_milestones(self):
        objective = StrategicObjective.objects.create(workspace=self.workspace, title='Goal')
        kr = KeyResult.objects.create(objective=objective, title='Result', owner=self.member)
        for index,value in enumerate((100,50,25),1):
            month = KeyResultMilestone.objects.create(result=kr,title='Progress',month=index)
            payload = dict(kind='milestone',action='milestone_progress',id=month.pk,parent_id=kr.pk,
                           progress_percent=value, expected_progress=0)
            response = self.post('okrs/',payload)
            self.assertEqual(response.status_code,200,response.content)
        self.assertEqual(self.post('okrs/',dict(payload,progress_percent=40)).status_code,409)
        self.client.force_login(self.member)
        self.assertEqual(self.post('okrs/',payload).status_code,403)
        self.assertEqual(round(sum(kr.monthly_milestones.values_list('progress_percent',flat=True))/3),58)

    def test_report_scope(self):
        for status in ('ready','draft','archived'):
            row = OperatingTask.objects.create(workspace=self.workspace, owner=self.admin, project=self.project,
                                               title=status, status=status)
            row.checklist_items.create(title=status, created_by=self.admin)
        result = self.client.get(base.STUDIO+f'projects/{self.project.pk}/report-data/').json()
        self.assertEqual([x['title'] for x in result['tasks']],['ready'])
        self.assertEqual([x['title'] for x in result['checklist']],['ready'])

    def test_project_milestones_restore_only_automatic_changes(self):
        path = f'projects/{self.project.pk}/'
        for _ in range(2):
            response = self.post(path+'milestones/', {})
            self.assertEqual(response.status_code, 201, response.content)
        first, second = self.state()['milestones']
        self.patch(path+f"milestones/{first['id']}/", dict(completed=True, expected_updated_at=first['updated_at']))
        for rev,action in enumerate(('report','done','reopen')):
            response = self.patch(path, dict(action=action, revision=rev, body='Finished'))
            self.assertEqual(response.status_code,200,response.content)
            if action=='done':
                from .operating_models import OperatingMilestone
                self.assertFalse(self.state()['milestones'])
                self.assertEqual(set(OperatingMilestone.objects.filter(project=self.project).values_list('status', flat=True)), {'done'})
        rows = {r['id']:r['status'] for r in self.state()['milestones']}
        self.assertEqual(rows[first['id']], 'done')
        self.assertEqual(rows[second['id']], 'active')

    def test_private_excluded_from_admin_and_peer(self):
        base.share_fixture(self)
        self.client.force_login(self.member)
        result = self.post('tasks/', dict(title='Only member',visibility='private',status='ready',
                                          client_create_id=str(uuid4())))
        self.assertEqual(result.status_code,201,result.content)
        pk = result.json()['id']
        self.client.force_login(self.admin)
        self.assertNotIn(pk, [row['id'] for row in self.state()['tasks']])
        self.assertEqual(self.client.get(base.STUDIO+f'tasks/{pk}/details/').status_code,404)

    def test_image_and_author_permissions(self):
        import json
        from django.core.files.uploadedfile import SimpleUploadedFile
        thread = self.post('content-bank/',dict(scope='workspace',action='add-thread',title='Images',
                                                 icon='image',tone='mint')).json()['id']
        data = dict(scope='workspace',action='save-card',title='Asset',thread=thread,kind='image')
        content = b'\x89PNG\r\n\x1a\n'
        result = self.client.post(base.STUDIO+'content-bank/', {
            'payload':json.dumps(data), 'image':SimpleUploadedFile('source.png',content,'image/png')})
        self.assertEqual(result.status_code,200,result.content)
        pk = result.json()['id']
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(base.STUDIO+f'content-bank/images/{pk}/').content, content)
        self.assertEqual(self.post('content-bank/',dict(scope='workspace',action='remove-card',id=pk)).status_code,403)

    def test_shared_calendar_scope_and_concurrent_edit(self):
        endpoint = 'calendar/shared/'
        task = self.task('Team deadline')
        fields = dict(name='Release', refs=[f'a:area-{self.area.pk}', f'p:{self.project.pk}', f't:{task.pk}'],
                      notes=[dict(date='2026-02-01', title='Handoff')])
        private = self.post('calendar/notes/', dict(date='2026-02-01', text='Private', visibility='personal'))
        self.assertEqual(private.status_code, 201)
        hidden = dict(fields, refs=[f"n:{private.json()['id']}"])
        self.assertEqual(self.post(endpoint, hidden).status_code, 400)
        self.assertEqual(self.post(endpoint, fields).status_code, 200)
        saved, = self.state()['shared_calendars']
        self.assertEqual(saved['refs'], fields['refs'])
        self.client.force_login(self.member)
        self.assertEqual(self.post(endpoint, saved).status_code, 403)
        self.assertEqual(self.state()['shared_calendars'][0]['notes'], fields['notes'])
        self.client.force_login(self.admin)
        self.assertEqual(self.post(endpoint, dict(saved, name='Ship')).status_code, 200)
        self.assertEqual(self.post(endpoint, dict(saved, remove=True)).status_code, 409)
        updated, = self.state()['shared_calendars']
        self.assertEqual(self.post(endpoint, dict(updated, remove=True)).status_code, 200)
        self.assertFalse(self.state().get('shared_calendars'))

    def test_discussion_links_and_decisions_preserve_meeting_records(self):
        original = dict(title='Planning', date='2026-12-03', time='09:00', end='10:00',
                        notes='Minutes', decisions='Review by Friday', participant_ids=[])
        fields = dict(original, owner_id=self.admin.pk)
        created = self.post('meetings/', fields)
        self.assertEqual(created.status_code, 201, created.content)
        pk = created.json()['meeting']['id']
        route = f'meetings/{pk}/'
        edit = dict(fields, fields_original=original)
        self.assertEqual(self.patch(route, dict(edit, decisions='Sam to review')).status_code, 200)
        self.assertEqual(self.patch(route, dict(edit, decisions='Conflicting decision')).status_code, 409)
        task = self.task('Do not copy this title')
        refs = [f'task:{task.pk}', f'workflow:{self.project.pk}']
        for ref in [*refs, refs[0]]:
            result = self.patch(route, dict(agenda_action='add', workref=ref))
            self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(self.patch(route, dict(agenda_action='add', workref='idea:1')).status_code, 400)
        row = next(m for m in self.state()['meetings'] if m['real_id'] == pk)
        self.assertEqual([entry['ref'] for entry in row['agenda']], refs)
        self.assertNotIn(task.title, str(row['agenda']))
        self.assertEqual(row['followups'], [])
        self.assertEqual(row['notes'], 'Minutes')
        self.assertEqual(row['decisions'], 'Sam to review')
        self.client.force_login(self.member)
        self.assertEqual(self.patch(route, dict(agenda_action='add', workref=refs[0])).status_code, 403)
