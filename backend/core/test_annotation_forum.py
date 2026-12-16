import hashlib
import hmac
import json
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import TestCase, override_settings
from django.utils import timezone

from .annotation_forum import schedule_post
from .annotation_forum_models import AnnotationForumCategory, AnnotationForumEvent, AnnotationForumPost
from .annotation_forum_worker import _claim, _finish, _raw, SyncError, synchronize_post
from .models import Comment, ContentItem


SECRET = 'staging-webhook-test-only-0123456789'
FORUM = 'https://forum-staging.graviquest.com'


@override_settings(
    GRAVITAS_ANNOTATION_FORUM_ENABLED=True, GRAVITAS_ANNOTATION_FORUM_WEBHOOK_SECRET=SECRET,
    GRAVITAS_FORUM_URL=FORUM, PUBLIC_BASE_URL='https://staging.graviquest.com',
    GRAVITAS_DISCOURSE_API_KEY='staging-test-api-key',
)
class AnnotationForumTests(TestCase):
    def setUp(self):
        self.topic = ContentItem.objects.get(slug='answer-that-looked-right')
        self.author = get_user_model().objects.create_user('forum-author@example.test')
        self.key = self.topic.slug + '-essay-1-annotations'
        self.client.force_login(self.author)

    def test_outage_cannot_delay_a_website_write_and_pending_content_stays_local(self):
        with patch('requests.sessions.Session.request', side_effect=AssertionError('Foreground remote call')):
            response = self.client.post(f'/api/community/comments/{self.key}/', {
                'body': 'Pending annotation',
                'anchor': {'kind': 'passage', 'quote': 'This is the selected passage.'},
            }, content_type='application/json')
        self.assertEqual(response.status_code, 201)
        comment = Comment.objects.get(pk=response.json()['comment']['id'])
        self.assertEqual(comment.status, Comment.Status.PENDING)
        self.assertFalse(AnnotationForumEvent.objects.filter(kind='post').exists())
        comment.status = Comment.Status.PUBLISHED
        comment.save(update_fields=['status', 'updated_at'])
        event = AnnotationForumEvent.objects.get(kind='post')
        self.assertEqual(event.payload, {'id': comment.pk})

    def test_write_and_event_rollback_together(self):
        with self.assertRaises(RuntimeError), transaction.atomic():
            comment = Comment.objects.create(author=self.author, content_key=self.key, body='Rollback',
                                             status=Comment.Status.PUBLISHED)
            self.assertTrue(AnnotationForumEvent.objects.filter(key=f'post:{comment.pk}').exists())
            raise RuntimeError('Test rollback')
        self.assertFalse(Comment.objects.filter(body='Rollback').exists())
        self.assertFalse(AnnotationForumEvent.objects.filter(kind='post').exists())

    def test_webhook_replay_and_environment_boundary(self):
        payload = json.dumps({'post': {'id': 42, 'topic_id': 9, 'raw': 'Do not persist webhook body'}})
        signature = 'sha256=' + hmac.new(SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
        headers = {'X-Discourse-Event-Id': '12', 'X-Discourse-Event': 'post_edited', 'X-Discourse-Instance': FORUM,
                   'X-Discourse-Event-Signature': signature}
        for _ in range(2):
            self.assertEqual(self.client.post('/api/forum/annotation-webhook/', payload,
                                              content_type='application/json', headers=headers).status_code, 202)
        self.assertEqual(AnnotationForumEvent.objects.get(key='webhook:12').payload,
                         {'event': 'post_edited', 'topic': 9, 'post': 42})
        with self.settings(GRAVITAS_FORUM_URL='https://forum.graviquest.com'):
            self.assertEqual(self.client.post('/api/forum/annotation-webhook/', payload,
                                              content_type='application/json', headers=headers).status_code, 404)

    def test_retry_and_concurrent_write_keep_the_latest_event_available(self):
        schedule_post(10)
        before = timezone.now()
        claimed = _claim()
        self.assertEqual(claimed.attempts, 0)
        self.assertEqual(AnnotationForumEvent.objects.get(pk=claimed.pk).attempts, 1)
        _finish(claimed, SyncError('forum_unreachable'))
        event = AnnotationForumEvent.objects.get(pk=claimed.pk)
        self.assertGreater(event.available_at, before)
        self.assertIsNone(event.finished_at)
        schedule_post(10)
        claimed = _claim()
        schedule_post(10)
        _finish(claimed)
        self.assertIsNone(AnnotationForumEvent.objects.get(pk=claimed.pk).finished_at)
        self.assertEqual(_claim().version, claimed.version + 1)

    def test_export_preserves_original_author_timestamp_passage_and_source(self):
        AnnotationForumCategory.objects.create(topic_id=self.topic.pk, section='', discourse_id=30)
        AnnotationForumCategory.objects.create(topic_id=self.topic.pk, section='essay', discourse_id=31)
        comment = Comment.objects.create(author=self.author, content_key=self.key, body='Source observation',
                                         anchor={'kind': 'passage', 'quote': 'Selected passage'}, status=Comment.Status.PUBLISHED)
        api = Mock()
        api.actor.return_value = 'gq_author'
        api.request.return_value = {'id': 100, 'topic_id': 200, 'post_number': 1}
        event = _claim()
        synchronize_post(api, event)
        synchronize_post(api, event)
        api.request.assert_called_once()
        method, path = api.request.call_args.args
        arguments = api.request.call_args.kwargs
        self.assertEqual((method, path, arguments['actor']), ('POST', '/posts.json', 'gq_author'))
        self.assertEqual(arguments['payload']['created_at'], comment.created_at.isoformat())
        self.assertEqual(arguments['payload']['raw'], _raw(self.topic, comment, 'essay'))
        self.assertIn('> Selected passage', arguments['payload']['raw'])
        self.assertIn(f'?annotation={comment.pk}#essay-1', arguments['payload']['raw'])
        self.assertEqual(AnnotationForumPost.objects.get(comment_id=comment.pk).discourse_topic_id, 200)
