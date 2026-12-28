from unittest.mock import patch
from django.test import TestCase, override_settings
from . import test_workspace_studio as base
from .operating_models import TaskInAppNotification, TaskNotificationOutbox, TaskNotificationPreference
from .task_notifications import enqueue_task_event, enqueue_studio_task_notice, deliver_pending


@override_settings(WORKSPACE_STUDIO_ENABLED=True, PUBLIC_BASE_URL='https://staging.graviquest.com')
class StudioNoticeTests(TestCase):
    state = base.WorkspaceStudioTests.state

    def setUp(self):
        base.WorkspaceStudioTests.setUp(self)
        base.share_fixture(self)
        self.task = base.WorkspaceStudioTests.task(self, 'Review draft')
        TaskNotificationPreference.objects.update_or_create(user=self.admin, defaults={
            'email_enabled': False, 'telegram_enabled': True, 'telegram_chat_id': 123,
        })

    @patch('core.task_notifications._telegram_api')
    def test_change_deduplication_delivery_and_both_feeds(self, send):
        for changes in ({'title': {'from':'Same','to':'Same'}}, {'started_at': {'from':None,'to':'today'}}):
            self.assertEqual(enqueue_task_event(self.task,'task.updated',self.member,{'changes':changes}), 0)
        data = {'changes': {'priority': {'from':'p2','to':'p0'}, 'status': {'from':'ready','to':'active'}}}
        for expected in [2, 0]:
            self.assertEqual(enqueue_task_event(self.task, 'task.updated', self.member, data), expected)
        a = self.state()['notifications']
        b = self.client.get(base.STUDIO+'reminders/').json()['notifications']
        self.assertEqual(a, b)
        self.assertEqual(len(a), 1)
        self.assertIn('Priority: p2 → p0', a[0]['body'])
        self.assertIn('Status: ready → active', a[0]['body'])
        self.assertEqual(a[0]['actor']['id'], self.member.pk)
        self.assertEqual(deliver_pending()['sent'], 1)
        self.assertEqual(deliver_pending()['sent'], 0)
        send.assert_called_once()
        text = send.call_args.args[1]['text']
        self.assertIn('https://staging.graviquest.com/api/workspace-v2/studio/#page=mine&task=',text)
        self.assertNotIn('/workspace/core/tasks',text)
        self.assertIn('Review draft', text)
        self.assertEqual(TaskInAppNotification.objects.count(), 1)

    @patch('core.task_notifications._telegram_api')
    def test_qa_links_and_revocation_before_delivery(self, send):
        enqueue_studio_task_notice(self.task,self.member,'task.qa_submit',7,
                                   [self.member.pk, self.admin.pk, self.external.pk], 'QA review requested')
        queued = TaskNotificationOutbox.objects.get()
        self.assertEqual(queued.recipient_id, self.admin.pk)
        self.assertIn('&detail=workflow', queued.body)
        self.task.status = 'archived'
        self.task.save()
        self.assertEqual(deliver_pending()['skipped'], 1)
        send.assert_not_called()
        self.assertEqual(self.state()['notifications'], [])

    def test_early_reply_does_not_notify_every_past_participant(self):
        other = self.task.board_comments.create(author=self.external, body='Old')
        reply = self.task.board_comments.create(author=self.member, body='Next')
        from .task_notifications import _recipient_ids
        recipients = _recipient_ids(self.task, 'task.comment_added', self.member, {'comment_id':reply.pk})
        self.assertEqual(recipients, {self.admin.pk})
        reply.parent = other
        reply.save()
        enqueue_task_event(self.task,'task.comment_added',self.member,{'comment_id':reply.pk})
        self.assertEqual(list(TaskInAppNotification.objects.values_list('recipient_id',flat=True)), [self.admin.pk])
