import json

from django.contrib.auth import get_user_model
from django.test import TestCase

from .models import ContentItem
from .topic_public_url import INTERNAL_SLUG, DEFAULT_PUBLIC_SLUG


class DedicatedTopicPublicUrlTests(TestCase):
    def setUp(self):
        self.topic = ContentItem.objects.get(slug=INTERNAL_SLUG)
        self.admin = get_user_model().objects.create_superuser(
            username='topic-address-admin', email='topic-address@example.test', password='test-password')
        self.url = f'/api/platform/admin/site/content/{self.topic.pk}/'

    def test_default_canonical_and_legacy_redirect(self):
        response = self.client.get(f'/api/content/topic-page/{INTERNAL_SLUG}/?ref=old')
        self.assertEqual(response.status_code, 301)
        self.assertEqual(response['Location'], f'/topic-{DEFAULT_PUBLIC_SLUG}?ref=old')
        response = self.client.get(f'/api/content/topic-page/{DEFAULT_PUBLIC_SLUG}/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'https://graviquest.com/topic-{DEFAULT_PUBLIC_SLUG}')
        self.assertContains(self.client.get('/api/content/public-sitemap/'),
                            f'https://graviquest.com/topic-{DEFAULT_PUBLIC_SLUG}')

    def test_admin_can_change_address_twice_without_changing_internal_key(self):
        self.client.force_login(self.admin)
        for slug in ('research-ai', 'reliable-research-ai'):
            response = self.client.patch(self.url, json.dumps({'public_slug': slug}),
                                         content_type='application/json')
            self.assertEqual(response.status_code, 200, response.content)
            self.assertEqual(response.json()['item']['public_slug'], slug)
        self.topic.refresh_from_db()
        self.assertEqual(self.topic.slug, INTERNAL_SLUG)
        self.assertIn('cast', self.topic.topic_data)
        for old in (INTERNAL_SLUG, DEFAULT_PUBLIC_SLUG, 'research-ai'):
            response = self.client.get(f'/api/content/topic-page/{old}/')
            self.assertEqual(response.status_code, 301)
            self.assertEqual(response['Location'], '/topic-reliable-research-ai')
        item = self.client.get(f'/api/content/{INTERNAL_SLUG}/').json()['item']
        self.assertEqual(item['topic_data']['page_url'], '/topic-reliable-research-ai')
        self.assertEqual(self.client.get('/api/content/topic-page/unknown-topic/').status_code, 404)

    def test_invalid_slug_and_stable_key_are_rejected(self):
        self.client.force_login(self.admin)
        for payload in ({'public_slug': '../bad'}, {'slug': 'changed'}):
            response = self.client.patch(self.url, json.dumps(payload), content_type='application/json')
            self.assertEqual(response.status_code, 400)
        self.topic.refresh_from_db()
        self.assertEqual(self.topic.slug, INTERNAL_SLUG)

    def test_unauthenticated_edit_is_rejected(self):
        response = self.client.patch(self.url, json.dumps({'public_slug': 'not-authorized'}),
                                     content_type='application/json')
        self.assertEqual(response.status_code, 401)

    def test_navigation_pages_and_forum_manifest_follow_changed_slug(self):
        from .forum_content import published_manifest
        self.client.force_login(self.admin)
        response = self.client.patch(self.url, json.dumps({'public_slug': 'research-updated'}),
                                     content_type='application/json')
        self.assertEqual(response.status_code, 200)
        for page in ('index', 'topics', 'about'):
            response = self.client.get(f'/api/content/topic-link-page/{page}/')
            self.assertContains(response, 'href="/topic-research-updated')
            self.assertNotContains(response, 'href="/topic-answer-that-looked-right')
        self.assertEqual(self.client.get('/api/content/topic-link-page/workspace/').status_code, 404)
        item = next(row for row in published_manifest()['published_content'] if row['key'] == INTERNAL_SLUG)
        self.assertTrue(item['url'].endswith('/topic-research-updated'))
