"""Member session -> moderation -> durable delivery -> native link. Mock only Discourse."""
import base64
import hashlib
import hmac
from unittest.mock import patch
from urllib.parse import parse_qs, unquote, urlsplit

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from .annotation_forum_models import AnnotationForumCategory, AnnotationForumEvent, AnnotationForumPost
from .annotation_forum_worker import Forum, SyncError, drain
from .email_verification import is_email_verified
from .forum import external_id, member_alias
from .layer_models import CommunityProfile
from .models import Comment, ContentItem
from .test_forum import BASE, SECRET, signed


@override_settings(GRAVITAS_ANNOTATION_FORUM_ENABLED=True, GRAVITAS_FORUM_URL=BASE,
                   PUBLIC_BASE_URL='https://graviquest.com', GRAVITAS_DISCOURSE_CONNECT_SECRET=SECRET,
                   GRAVITAS_ANNOTATION_FORUM_API_KEY='test-annotation-key',
                   GRAVITAS_ANNOTATION_FORUM_WEBHOOK_SECRET='test-hook-secret-for-delivery-only-123')
class OrdinaryMembers(TestCase):
    def setUp(self):
        self.topic = ContentItem.objects.get(slug='answer-that-looked-right')
        self.url = f'/api/community/comments/{self.topic.slug}-essay-1-annotations/'
        self.users = [get_user_model().objects.create_user(
            username=f'member{n}@example.test', email=f'member{n}@example.test', password='login-fixture')
            for n in (1, 2)]
        self.native = {}
        self.posts = []
        self.private = False

    def sign_in(self, user):
        self.assertFalse(user.is_staff or user.is_superuser or is_email_verified(user))
        result = self.client.post('/api/auth/login/', {'email': user.email, 'password': 'login-fixture'},
                                  content_type='application/json')
        self.assertEqual(result.status_code, 200, result.content[:150])

    def submit(self, user, parent=None):
        self.sign_in(user)
        result = self.client.post(self.url, {'body': 'Ordinary member annotation', 'parent_id': parent,
                                  'author_id': self.users[1].pk, 'anchor': {'kind':'passage','quote':'reviewers'}},
                                  content_type='application/json')
        self.assertEqual(result.status_code, 201)
        row = Comment.objects.get(pk=result.json()['comment']['id'])
        self.assertEqual(row.author, user)
        self.assertEqual(row.status, 'pending')
        self.assertFalse(AnnotationForumEvent.objects.filter(key=f'post:{row.pk}').exists())
        row.status = Comment.Status.PUBLISHED
        row.save(update_fields=['status'])
        return row

    def remote(self, method, path, **kwargs):
        if self.private:
            self.assertFalse(path.startswith(('/admin/', '/u/')))
            if path == '/c/32/show.json':
                return {'category':dict(id=32, slug='gq-staging-essay', read_restricted=True)}
            if path.startswith('/t/external_id/'):
                return None
            if path.startswith('/t/'):
                return {'category_id':32}
            if path.startswith('/posts/') and method == 'GET':
                return self.posts[int(path.split('/')[2].split('.')[0])-101]
        if path.startswith('/u/by-external/'):
            identity = unquote(path.split('/')[-1][:-5])
            return {'user': self.native[identity]} if identity in self.native else None
        if path == '/admin/users/sync_sso.json':
            self.assertEqual(method, 'POST')
            payload = kwargs['payload']
            self.assertEqual(payload['sig'], hmac.new(SECRET.encode(), payload['sso'].encode(), hashlib.sha256).hexdigest())
            fields = parse_qs(base64.b64decode(payload['sso']).decode())
            key = fields['external_id'][0]
            self.assertNotIn(key, self.native)
            self.assertFalse({'admin','moderator','add_groups'} & fields.keys())
            self.native[key] = dict(id=len(self.native)+21, username=fields['username'][0], active=True,
                                    admin=False, moderator=False, email=fields['email'][0], single_sign_on_record={'external_id':key})
            return {}
        if path.startswith('/admin/users/'):
            return next(row for row in self.native.values() if path == f"/admin/users/{row['id']}.json")
        self.assertEqual((method, path), ('POST','/posts.json'))
        payload = kwargs['payload']
        topic = payload.get('topic_id', 201+len(self.posts))
        if 'topic_id' not in payload:
            self.assertEqual(payload['category'], 32)
        row = dict(topic_id=topic, id=101+len(self.posts), post_number=2 if 'topic_id' in payload else 1,
                   username=kwargs['actor'], raw=payload['raw'])
        self.posts.append(row)
        return row

    def run_flow(self):
        with patch.object(Forum, 'request', side_effect=self.remote):
            first, second = [self.submit(user) for user in self.users]
            drain()
            self.assertEqual(len(self.posts), 2)
            self.submit(self.users[1], first.pk)
            drain()
            drain()
            self.assertEqual(len(self.posts), 3)
            self.assertEqual(self.posts[-1]['topic_id'], self.posts[0]['topic_id'])
            self.assertEqual(AnnotationForumPost.objects.count(), 3)
            self.assertFalse(AnnotationForumEvent.objects.filter(kind='post', finished_at=None).exists())
            links = {row['discourse_url'] for row in self.client.get(self.url).json()['comments']}
            self.assertEqual(links, {BASE+'/t/201/1', BASE+'/t/202/1', BASE+'/t/201/2'})
            for member in self.users:
                self.assertFalse(is_email_verified(member))
                self.assertTrue(all(member.email not in p['raw'] for p in self.posts))
            return first, second

    def test_two_independent_production_identities_and_signed_browser_handoff(self):
        for section, pk in [('',31), ('essay',32)]:
            AnnotationForumCategory.objects.create(topic_id=self.topic.pk, section=section, discourse_id=pk)
        self.run_flow()
        self.assertEqual(len(self.native),2)
        for i, member in enumerate(self.users):
            row = self.native[external_id(member)]
            self.assertEqual(row['email'],member_alias(member))
            self.assertEqual(self.posts[i]['username'],row['username'])
            self.sign_in(member)
            with patch.object(Forum,'request',side_effect=self.remote):
                result = self.client.get('/api/forum/sso/',signed())
            self.assertEqual(result.status_code,302)
            fields = parse_qs(base64.b64decode(parse_qs(urlsplit(result['Location']).query)['sso'][0]).decode())
            self.assertEqual(fields['external_id'],[external_id(member)])
            self.assertEqual(set(fields), {'external_id', 'nonce'})
            self.assertEqual(fields['nonce'], ['a-one-time-nonce'])
        self.assertEqual(self.posts[2]['username'],self.posts[1]['username'])
        self.assertNotEqual(self.posts[0]['username'],self.posts[1]['username'])

    def test_wrong_binding_never_posts_or_grants_browser_access(self):
        member = self.users[0]
        self.sign_in(member)
        self.native[external_id(member)] = dict(id=45, username='someone', email=member_alias(member),
            active=True, admin=False, moderator=False, single_sign_on_record={'external_id':external_id(self.users[1])})
        with patch.object(Forum,'request',side_effect=self.remote):
            forum = Forum()
            self.addCleanup(forum.close)
            with self.assertRaises(SyncError):
                forum.actor(member.pk)
            self.assertEqual(self.client.get('/api/forum/sso/',signed()).status_code,403)
        self.assertFalse(self.posts)

    def test_native_privilege_or_suspension_blocks_alias_access(self):
        member = self.users[0]
        self.sign_in(member)
        for flag in ('admin','moderator','suspended_till','silenced_till'):
            row = dict(id=45, username='native', active=True, admin=False, moderator=False,
                       single_sign_on_record={'external_id':external_id(member)})
            row[flag] = True
            self.native[external_id(member)] = row
            with patch.object(Forum,'request',side_effect=self.remote):
                forum = Forum()
                self.addCleanup(forum.close)
                with self.assertRaises(SyncError):
                    forum.actor(member.pk)
                self.assertEqual(self.client.get('/api/forum/sso/',signed()).status_code,403)
        self.assertFalse(self.posts)

    def test_membership_revoked_between_publication_and_delivery(self):
        self.assertEqual(self.client.post(self.url,{},content_type='application/json').status_code,401)
        member = self.users[0]
        self.submit(member)
        profile, _ = CommunityProfile.objects.update_or_create(user=member,defaults={'status':'suspended'})
        with patch.object(Forum,'request',side_effect=AssertionError('unexpected network')):
            forum = Forum()
            self.addCleanup(forum.close)
            with self.assertRaises(SyncError):
                forum.actor(member.pk)
            self.assertEqual(self.client.post(self.url,{'body':'denied'},content_type='application/json').status_code,403)
            profile.status='active'
            profile.email_verification_required=True
            profile.save()
            with self.assertRaises(SyncError):
                forum.actor(member.pk)
            member.is_active=False
            member.save()
            with self.assertRaises(SyncError):
                forum.actor(member.pk)

    def test_two_staging_members_never_select_a_production_user(self):
        self.private = True
        with self.settings(GRAVIQUEST_STAGING=True, PUBLIC_BASE_URL='https://staging.graviquest.com',
                           GRAVITAS_DISCOURSE_CONNECT_SECRET='', GRAVITAS_DISCOURSE_API_KEY='',
                           GRAVITAS_DISCOURSE_API_USERNAME='gq_staging_bridge',
                           GRAVITAS_TEST_CATEGORIES={(self.topic.pk,'essay'):32}):
            self.run_flow()
        self.assertEqual({p['username'] for p in self.posts},{'gq_staging_bridge'})
        refs=[p['raw'].split('Staging test member ')[1] for p in self.posts]
        self.assertNotEqual(refs[0],refs[1])
        self.assertEqual(refs[1],refs[2])
        self.assertFalse(self.native)
