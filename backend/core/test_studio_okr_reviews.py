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
