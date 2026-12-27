import base64
import hashlib
import hmac
import json
from unittest.mock import Mock, patch
from urllib.parse import parse_qs

from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import TestCase, override_settings
from django.utils import timezone

from .annotation_forum import schedule_post
from .annotation_forum_models import AnnotationForumCategory, AnnotationForumEvent, AnnotationForumPost, AnnotationForumVote
from .annotation_forum_worker import _category, _approve_website_review, _claim, _finish, _import_post, _raw, _withdraw, Forum, SyncError, synchronize_post
from .email_verification import mark_email_verified
from .forum_models import ForumDiscussion
from .models import Comment, ContentItem


SECRET = 'staging-webhook-test-only-0123456789'
FORUM = 'https://forum-staging.graviquest.com'


@override_settings(
    GRAVITAS_ANNOTATION_FORUM_ENABLED=True, GRAVITAS_ANNOTATION_FORUM_WEBHOOK_SECRET=SECRET,
    GRAVITAS_FORUM_URL=FORUM, PUBLIC_BASE_URL='https://staging.graviquest.com',
    GRAVITAS_ANNOTATION_FORUM_API_KEY='staging-test-api-key',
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

    def test_hidden_root_and_its_descendants_stay_out_of_public_discussion(self):
        root = Comment.objects.create(author=self.author, content_key=self.key, body='Hidden root',
                                      status=Comment.Status.HIDDEN)
        child = Comment.objects.create(author=self.author, content_key=self.key, body='Formerly visible reply',
                                       parent=root, status=Comment.Status.PUBLISHED)
        Comment.objects.create(author=self.author, content_key=self.key, body='Nested reply', parent=child,
                               status=Comment.Status.PUBLISHED)
        route = f'/api/community/comments/{self.key}/'
        self.assertEqual(self.client.get(route).json()['comments'], [])
        reply = self.client.post(route, {'body': 'Do not reply', 'parent_id': child.pk}, content_type='application/json')
        self.assertEqual(reply.status_code, 400)
        reaction = self.client.post(f'{route}{child.pk}/reaction/', {'value': 'like'}, content_type='application/json')
        self.assertEqual(reaction.status_code, 404)

    def test_supported_vote_commits_locally_and_retries_idempotently(self):
        comment = Comment.objects.create(author=self.author, content_key=self.key, body='Votable',
                                         status=Comment.Status.PUBLISHED)
        post = AnnotationForumPost.objects.create(
            comment_id=comment.pk, website_topic_id=self.topic.pk, discourse_topic_id=11,
            discourse_post_id=12, post_number=1, root=True, votable=True,
        )
        with patch('requests.sessions.Session.request', side_effect=AssertionError('Foreground remote call')):
            for _ in range(2):
                response = self.client.post(f'/api/forum/annotations/{comment.pk}/vote/', {'selected': True},
                                            content_type='application/json')
                self.assertEqual(response.json(), {'ok': True, 'selected': True, 'vote_count': 1})
        self.assertEqual(AnnotationForumVote.objects.filter(post=post).count(), 1)
        self.assertTrue(AnnotationForumEvent.objects.filter(kind='vote', payload__post=post.pk).exists())
        row = self.client.get(f'/api/community/comments/{self.key}/').json()['comments'][0]
        self.assertEqual(row['forum_vote'], {'count': 1, 'selected': True})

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

    def test_native_signed_post_liked_queues_reaction(self):
        payload = json.dumps({'like': {'post': {'id': 42, 'topic_id': 9}, 'user': {'id': 23}}})
        signature = 'sha256=' + hmac.new(SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
        headers = {'X-Discourse-Event-Id': '13', 'X-Discourse-Event': 'post_liked',
                   'X-Discourse-Instance': FORUM, 'X-Discourse-Event-Signature': signature}
        self.assertEqual(self.client.post('/api/forum/annotation-webhook/', payload,
                                          content_type='application/json', headers=headers).status_code, 202)
        self.assertEqual(AnnotationForumEvent.objects.get(key='webhook:13').payload,
                         {'event': 'post_liked', 'topic': 9, 'post': 42, 'user': 23})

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

    def test_coalescing_preserves_evidence_of_an_ambiguous_remote_create(self):
        schedule_post(10)
        before = timezone.now()
        event = AnnotationForumEvent.objects.get(key='post:10')
        AnnotationForumEvent.objects.filter(pk=event.pk).update(publication_started_at=before, attempts=4)
        schedule_post(10)
        event.refresh_from_db()
        self.assertEqual(event.attempts, 0)
        self.assertEqual(event.publication_started_at, before)

    @override_settings(GRAVITAS_DISCOURSE_CONNECT_SECRET='isolated-discourse-connect-key-12345')
    def test_background_identity_provisioning_uses_verified_native_connect(self):
        self.author.email = 'forum-author@example.test'
        self.author.save(update_fields=['email'])
        mark_email_verified(self.author)
        forum = Forum()
        self.addCleanup(forum.close)
        with patch.object(forum, 'request', side_effect=[None, {}, {'user': {'username': 'gq_author'}}]) as request:
            self.assertEqual(forum.actor(self.author.pk), 'gq_author')
        operation = request.call_args_list[1]
        self.assertEqual(operation.args, ('POST', '/admin/users/sync_sso.json'))
        data = operation.kwargs['payload']
        details = parse_qs(base64.b64decode(data['sso']).decode())
        self.assertEqual(details['external_id'], [f'graviquest:{self.author.pk}'])
        self.assertNotIn('admin', details)
        self.assertNotIn('moderator', details)

    def test_native_approval_reconciles_the_original_post_without_duplicate(self):
        category = AnnotationForumCategory.objects.create(topic_id=self.topic.pk, section='essay', discourse_id=31)
        comment = Comment.objects.create(author=self.author, content_key=self.key, body='Approved annotation',
                                         status=Comment.Status.PUBLISHED)
        remote = {
            'id': 42, 'topic_id': 9, 'user_id': 12, 'post_number': 1, 'post_type': 1,
            'raw': _raw(self.topic, comment, 'essay'), 'version': 1,
        }
        api = Mock()
        api.request.return_value = remote
        api.website_user.return_value = self.author.pk
        _import_post(api, {'id': 9}, remote, category, self.topic, None)
        self.assertEqual(Comment.objects.filter(content_key=self.key).count(), 1)
        self.assertEqual(AnnotationForumPost.objects.get(discourse_post_id=42).comment_id, comment.pk)

    def test_only_exact_website_approved_native_review_can_be_approved(self):
        comment = Comment.objects.create(author=self.author, content_key=self.key, body='Approved annotation',
                                         status=Comment.Status.PUBLISHED)
        raw = _raw(self.topic, comment, 'essay')
        matching = {'id': 42, 'version': 0, 'type': 'ReviewableQueuedPost', 'target_created_by_id': 12,
                    'topic_id': None, 'payload': {'raw': raw}}
        queue = {'users': [{'id': 12, 'username': 'gq_author'}, {'id': 13, 'username': 'unrelated'}],
                 'reviewables': [{**matching, 'id': 43, 'target_created_by_id': 13},
                                 {**matching, 'id': 44, 'payload': {'raw': 'Unrelated'}},
                                 {**matching, 'id': 45, 'topic_id': 900}, matching]}
        api = Mock()
        api.request.side_effect = [queue, {}]
        self.assertTrue(_approve_website_review(api, self.topic, 'essay', comment, raw, 'gq_author', 31, None))
        self.assertEqual(api.request.call_args.args, ('PUT', '/review/42/perform/approve_post.json'))
        self.assertEqual(api.request.call_args.kwargs, {'payload': {'version': 0}})

        # A website moderation change between dispatch and native approval
        # must leave the queued native post untouched.
        comment.status = Comment.Status.PENDING
        comment.save(update_fields=['status', 'updated_at'])
        api.reset_mock()
        api.request.side_effect = [queue]
        with self.assertRaisesRegex(SyncError, 'unpublished_website_origin'):
            _approve_website_review(api, self.topic, 'essay', comment, raw, 'gq_author', 31, None)
        api.request.assert_called_once()

    def test_queued_website_post_is_reconciled_without_second_submission(self):
        AnnotationForumCategory.objects.create(topic_id=self.topic.pk, section='', discourse_id=30)
        AnnotationForumCategory.objects.create(topic_id=self.topic.pk, section='essay', discourse_id=31)
        comment = Comment.objects.create(author=self.author, content_key=self.key, body='Approved annotation',
                                         status=Comment.Status.PUBLISHED)
        api = Mock()
        api.actor.return_value = 'gq_author'
        api.request.side_effect = [None, {'reviewables': [], 'users': []}]
        event = AnnotationForumEvent.objects.get(key=f'post:{comment.pk}')
        event.error = 'forum_creation_requires_reconciliation'
        event.publication_started_at = timezone.now()
        with self.assertRaisesRegex(SyncError, 'forum_creation_requires_reconciliation'):
            synchronize_post(api, event)
        self.assertEqual([call.args[0] for call in api.request.call_args_list], ['GET', 'GET'])
        self.assertFalse(AnnotationForumPost.objects.filter(comment_id=comment.pk).exists())

    def test_export_preserves_original_author_timestamp_passage_and_source(self):
        AnnotationForumCategory.objects.create(topic_id=self.topic.pk, section='', discourse_id=30)
        AnnotationForumCategory.objects.create(topic_id=self.topic.pk, section='essay', discourse_id=31)
        comment = Comment.objects.create(author=self.author, content_key=self.key, body='Source observation',
                                         anchor={'kind': 'passage', 'quote': 'Selected passage'}, status=Comment.Status.PUBLISHED)
        api = Mock()
        api.actor.return_value = 'gq_author'
        raw = _raw(self.topic, comment, 'essay')
        api.request.side_effect = [
            {'id': 100, 'topic_id': 200, 'post_number': 1},
            {'id': 100, 'topic_id': 200, 'post_number': 1, 'post_type': 1,
             'username': 'gq_author', 'raw': raw},
            {'id': 200, 'category_id': 31, 'visible': True, 'archetype': 'regular',
             'post_stream': {'posts': [{'id': 100, 'post_number': 1}]}},
        ]
        event = _claim()
        synchronize_post(api, event)
        synchronize_post(api, event)
        method, path = api.request.call_args_list[0].args
        arguments = api.request.call_args_list[0].kwargs
        self.assertEqual((method, path, arguments['actor']), ('POST', '/posts.json', 'gq_author'))
        self.assertEqual(arguments['payload']['created_at'], comment.created_at.isoformat())
        self.assertEqual(arguments['payload']['raw'], _raw(self.topic, comment, 'essay'))
        self.assertIn('> Selected passage', arguments['payload']['raw'])
        self.assertIn(f'?annotation={comment.pk}#essay-1', arguments['payload']['raw'])
        self.assertEqual(AnnotationForumPost.objects.get(comment_id=comment.pk).discourse_topic_id, 200)

    def test_ambiguous_create_response_never_binds_an_unrelated_native_topic(self):
        AnnotationForumCategory.objects.create(topic_id=self.topic.pk, section='', discourse_id=30)
        AnnotationForumCategory.objects.create(topic_id=self.topic.pk, section='essay', discourse_id=31)
        comment = Comment.objects.create(author=self.author, content_key=self.key, body='Response mismatch',
                                         status=Comment.Status.PUBLISHED)
        api = Mock()
        api.actor.return_value = 'gq_author'
        api.request.side_effect = [
            {'id': 1, 'topic_id': 1, 'post_number': 1},
            {'id': 1, 'topic_id': 1, 'post_number': 1, 'post_type': 1,
             'username': 'system', 'raw': 'Discussion about this site'},
            {'id': 1, 'category_id': 2, 'visible': True, 'archetype': 'regular'},
        ]
        event = _claim()
        with self.assertRaisesRegex(SyncError, 'forum_creation_requires_reconciliation'):
            synchronize_post(api, event)
        self.assertFalse(AnnotationForumPost.objects.filter(comment_id=comment.pk).exists())

    def test_withdrawal_never_deletes_system_topic_from_an_invalid_mapping(self):
        comment = Comment.objects.create(author=self.author, content_key=self.key, body='Invalid mapping',
                                         status=Comment.Status.PUBLISHED)
        mapping = AnnotationForumPost.objects.create(
            comment_id=comment.pk, website_topic_id=self.topic.pk, discourse_topic_id=1,
            discourse_post_id=1, post_number=1, root=True,
        )
        api = Mock()
        api.request.return_value = {
            'id': 1, 'topic_id': 1, 'post_number': 1, 'post_type': 1,
            'username': 'system', 'raw': 'Discussion about this site',
        }
        _withdraw(api, mapping)
        mapping.refresh_from_db()
        self.assertTrue(mapping.withdrawn)
        api.request.assert_not_called()

    def test_category_retry_recovers_the_existing_native_subcategory(self):
        api = Mock()
        api.request.return_value = {'category_list': {'categories': [{
            'id': 30, 'subcategory_list': [{'id': 31, 'slug': f'gq-topic-{self.topic.pk}-essay'}],
        }]}}
        self.assertEqual(_category(api, self.topic, 'essay', 30), 31)
        api.request.assert_called_once_with('GET', '/categories.json?include_subcategories=true')

    @override_settings(GRAVITAS_FORUM_URL='https://forum.graviquest.com', PUBLIC_BASE_URL='https://graviquest.com')
    def test_category_reuses_a_verified_unshared_native_room(self):
        ForumDiscussion.objects.create(content=self.topic, content_key=self.topic.slug, is_public=True,
                                       discourse_topic_id=156, discourse_category_id=6)
        api = Mock()
        api.request.return_value = {
            'category_list': {'categories': [{'id': 6, 'slug': 'ai-in-research', 'read_restricted': False}]},
        }
        self.assertEqual(_category(api, self.topic, ''), 6)
        api.request.assert_called_once_with('GET', '/categories.json?include_subcategories=true')

    def test_external_redirect_distinguishes_numeric_topic_and_post(self):
        forum = Forum()
        self.addCleanup(forum.close)
        with patch.object(forum.http, 'request') as request:
            request.return_value.status_code = 302
            for path in ['/t/42/1', '/t/a-slug/42/1', '/t/42.json']:
                request.return_value.headers = {'Location': path}
                self.assertEqual(forum.request('GET', '/t/external_id/example.json', redirect=True), {'id': 42})
            request.return_value.headers = {'Location': 'https://forum.graviquest.com/t/42/1'}
            with self.assertRaisesRegex(SyncError, 'forum_redirect'):
                forum.request('GET', '/t/external_id/example.json', redirect=True)
