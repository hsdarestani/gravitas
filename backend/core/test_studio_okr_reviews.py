from django.test import TestCase, override_settings
from . import test_workspace_studio as base
from .operating_models import StrategicObjective, KeyResult, KeyResultMilestone


@override_settings(WORKSPACE_STUDIO_ENABLED=True)
class ReviewTests(TestCase):
    post = base.WorkspaceStudioTests.post
    state = base.WorkspaceStudioTests.state

    def setUp(self):
        base.WorkspaceStudioTests.setUp(self)
        self.obj = StrategicObjective.objects.create(workspace=self.workspace, title='Goal', quarter='Q1')
        self.kr = KeyResult.objects.create(objective=self.obj, owner=self.member, title='Result')
        self.m = KeyResultMilestone.objects.create(result=self.kr, month=4, title='Publish')
        self.payload = dict(action='milestone_review', month=4, id=self.m.pk, quarter='Q1',
                            objective_id=self.obj.pk, parent_id=self.kr.pk, expected_review=0,
                            progress_percent=45, priority='P1', blocked=True, note='Awaiting review')

    def milestone(self):
        obj = next(o for o in self.state()['objectives'] if o['id'] == self.obj.pk)
        return obj['results'][0]['monthly_milestones'][0]

    def test_owner_report_admin_review_and_existing_card_share_one_milestone(self):
        self.client.force_login(self.member)
        report = self.post('okrs/', self.payload)
        self.assertEqual(report.status_code, 200, report.content)
        self.assertFalse(report.json()['applied'])
        self.assertIsNone(self.milestone()['progress_percent'])
        self.client.force_login(self.admin)
        self.assertEqual(self.post('okrs/', self.payload).status_code, 409)
        review = self.post('okrs/', dict(self.payload, expected_review=report.json()['review_id']))
        self.assertTrue(review.json()['applied'])
        row = self.milestone()
        self.assertEqual(row['progress_percent'], 45)
        self.assertEqual([e['actor'] for e in row['reviews']], [self.admin.pk, self.member.pk])
        edit = dict(self.payload, action='milestone_progress', kind='milestone',
                    expected_progress=45, progress_percent=100)
        self.assertEqual(self.post('okrs/', edit).status_code, 200)
        row = self.milestone()
        self.assertTrue(row['completed'])
        self.assertFalse(row['reviews'][0]['blocked'])
        self.assertEqual(row['reviews'][0]['priority'], 'P1')
        self.assertEqual(row['reviews'][0]['progress'], 100)
        self.assertEqual(self.post('okrs/', dict(self.payload,expected_review=review.json()['review_id'])).status_code, 409)
        self.assertEqual(self.kr.monthly_milestones.count(), 1)

    def test_forbidden_stale_invalid_and_archived(self):
        self.client.force_login(self.external)
        self.assertEqual(self.post('okrs/', self.payload).status_code, 403)
        self.kr.owner = self.admin
        self.kr.save()
        self.client.force_login(self.member)
        self.assertEqual(self.post('okrs/', self.payload).status_code, 403)
        self.client.force_login(self.admin)
        for changes in (dict(progress_percent=True), dict(progress_percent=100), dict(note=' '), dict(priority='P9')):
            self.assertEqual(self.post('okrs/', {**self.payload, **changes}).status_code, 400)
        self.assertEqual(self.post('okrs/', dict(self.payload, month=5)).status_code, 409)
        self.assertEqual(self.post('okrs/', dict(self.payload, parent_id=self.kr.pk+1)).status_code, 404)
        self.assertEqual(self.milestone()['reviews'], [])
        self.obj.status = 'archived'
        self.obj.save()
        self.assertEqual(self.post('okrs/', self.payload).status_code, 404)
        self.assertNotIn(self.obj.pk, [o['id'] for o in self.state()['objectives']])

    def test_duplicate_milestone_save(self):
        new = dict(action='save', kind='milestone', month=4, title=' publish ',
                   objective_id=self.obj.pk, parent_id=self.kr.pk)
        self.assertEqual(self.post('okrs/', new).status_code, 409)
        self.assertEqual(self.kr.monthly_milestones.count(), 1)

    def test_return_resubmit_and_approve_exact_report(self):
        self.m.progress_percent = 12
        self.m.save()
        self.client.force_login(self.member)
        report = self.post('okrs/', dict(self.payload, decision='submit')).json()['review_id']
        latest = dict(self.payload, expected_review=report)
        self.assertEqual(self.post('okrs/', latest).status_code, 409)
        self.assertEqual(self.post('okrs/', dict(latest, decision='approve')).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.post('okrs/', dict(latest, decision='approve', progress_percent=80)).status_code, 409)
        for action in ('save', 'remove', 'milestone_progress'):
            edit = dict(latest, action=action, kind='milestone', expected_progress=12)
            self.assertEqual(self.post('okrs/', edit).status_code, 409)
        self.assertEqual(self.post('okrs/', dict(latest, decision='request_changes', note=' ')).status_code, 400)
        returned = self.post('okrs/', dict(latest, decision='request_changes', note='Please attach evidence')).json()
        self.assertFalse(returned['applied'])
        self.assertEqual(self.milestone()['progress_percent'], 12)
        self.assertEqual(self.post('okrs/', dict(latest, decision='approve')).status_code, 409)
        self.client.force_login(self.member)
        revised = dict(self.payload, decision='submit', progress_percent=60, expected_review=returned['review_id'],
                       blocked=False, note='Updated with evidence')
        pending = self.post('okrs/', revised).json()
        self.assertEqual(self.milestone()['progress_percent'], 12)
        self.assertEqual(self.post('okrs/', revised).status_code, 409)
        self.client.force_login(self.admin)
        decision = {key: self.payload[key] for key in ('action', 'id', 'parent_id', 'objective_id', 'month', 'quarter')}
        decision.update(decision='approve', expected_review=pending['review_id'])
        self.assertTrue(self.post('okrs/', decision).json()['applied'])
        self.assertEqual(self.post('okrs/', decision).status_code, 409)
        row = self.milestone()
        self.assertEqual(row['progress_percent'], 60)
        history = row['reviews']
        self.assertEqual([e['kind'] for e in history], ['review', 'report', 'changes_requested', 'report'])
        self.assertEqual([e['actor'] for e in history], [self.admin.pk, self.member.pk] * 2)
        self.assertTrue(all(e['at'] for e in history))
        self.assertEqual(history[0]['report_id'], pending['review_id'])
        self.assertEqual(history[2]['report_id'], report)
        self.assertEqual(history[2]['note'], 'Please attach evidence')

    def test_admin_who_owns_milestone_cannot_approve_own_submission(self):
        self.kr.owner = self.admin
        self.kr.save()
        response = self.post('okrs/', dict(self.payload, decision='submit')).json()
        self.assertFalse(response['applied'])
        review = dict(self.payload, decision='approve', expected_review=response['review_id'])
        self.assertEqual(self.post('okrs/', review).status_code, 403)
        self.assertIsNone(self.milestone()['progress_percent'])

    def test_unassigned_admin_reports_as_self_and_requires_another_reviewer(self):
        self.client.force_login(self.admin)
        original = (self.obj.owner_id, self.kr.owner_id)
        self.assertNotIn(self.admin.pk, original)
        submitted = self.post('okrs/', dict(self.payload, decision='submit', progress_percent=25))
        self.assertEqual(submitted.status_code, 200, submitted.content)
        self.assertFalse(submitted.json()['applied'])
        report = submitted.json()['review_id']
        latest = dict(self.payload, expected_review=report, progress_percent=25)
        for action in ('approve', 'request_changes'):
            denied = self.post('okrs/', dict(latest, decision=action))
            self.assertEqual(denied.status_code, 403, denied.content)
            self.assertEqual(denied.json()['error'], 'okr_own_report')
        self.assertEqual(self.post('okrs/', dict(latest, decision='submit')).status_code, 409)
        self.assertIsNone(self.milestone()['progress_percent'])
        self.assertEqual(self.milestone()['reviews'][0]['actor'], self.admin.pk)
        self.client.force_login(self.member)
        self.assertEqual(self.post('okrs/', dict(latest, decision='approve')).status_code, 403)
        # Reuse a separate test principal in the isolated Django test database.
        base.WorkspaceMembership.objects.create(workspace=self.workspace, user=self.external, role='admin')
        self.client.force_login(self.external)
        returned = self.post('okrs/', dict(latest, decision='request_changes', note='Add evidence'))
        self.assertEqual(returned.status_code, 200, returned.content)
        self.client.force_login(self.admin)
        revised = dict(self.payload, decision='submit', progress_percent=60, blocked=False,
                       expected_review=returned.json()['review_id'], note='Evidence attached')
        updated = self.post('okrs/', revised).json()
        self.assertIsNone(self.milestone()['progress_percent'])
        decision = dict(revised, decision='approve', expected_review=updated['review_id'])
        self.assertEqual(self.post('okrs/', decision).status_code, 403)
        self.client.force_login(self.external)
        self.assertTrue(self.post('okrs/', decision).json()['applied'])
        row = self.milestone()
        self.assertEqual(row['progress_percent'], 60)
        self.assertEqual([e['actor'] for e in row['reviews']], [self.external.pk, self.admin.pk] * 2)
        self.assertEqual([e['kind'] for e in row['reviews']], ['review', 'report', 'changes_requested', 'report'])
        self.obj.refresh_from_db()
        self.kr.refresh_from_db()
        self.assertEqual((self.obj.owner_id, self.kr.owner_id), original)
