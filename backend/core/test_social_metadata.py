from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from lxml import html
from PIL import Image

from .models import ContentItem, TopicEssayPublication
from .topic_public_url import DEFAULT_PUBLIC_SLUG, INTERNAL_SLUG


class PublishedSocialMetadataTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.settings = override_settings(
            TOPIC_MEDIA_ROOT=Path(self.temp.name), PUBLIC_BASE_URL='https://graviquest.com',
        )
        self.settings.enable()
        self.addCleanup(self.settings.disable)
        self.topic = ContentItem.objects.get(slug=INTERNAL_SLUG)
        self.topic.title = 'Published "topic" & title'
        self.topic.summary = 'Published description'
        self.topic.topic_data = {
            'videos': [{'role': 'teaser', 'poster_url': self.picture('a', (1280, 720))}],
            'essay_covers': [{'image_url': self.picture('b', (800, 600), fmt='PNG')}],
        }
        self.topic.save()
        self.page = f'/api/content/topic-page/{DEFAULT_PUBLIC_SLUG}/'
        self.admin = get_user_model().objects.create_superuser(username='og-admin', password='test')
        self.editor = Client()
        self.editor.force_login(self.admin)

    def picture(self, digit, size, fmt='JPEG'):
        name = digit * 32 + ('.jpg' if fmt == 'JPEG' else '.png')
        Image.new('RGB', size, 'blue').save(Path(self.temp.name) / name, format=fmt)
        return '/api/content/media/' + name + '/'

    def metadata(self, url):
        response = self.client.get(url, HTTP_USER_AGENT='TelegramBot (like TwitterBot)')
        self.assertEqual(response.status_code, 200, response.content[:500])
        self.assertIn('no-store', response['Cache-Control'])
        doc = html.fromstring(response.content)
        meta = {}
        for tag in doc.xpath('//head/meta[starts-with(@property,"og:") or starts-with(@name,"twitter:")]'):
            key = tag.get('property') or tag.get('name')
            self.assertNotIn(key, meta)
            meta[key] = tag.get('content')
        for key in ('og:title','og:description','og:image','og:image:type','og:image:width',
                    'og:image:height','og:url','og:type','twitter:card','twitter:title',
                    'twitter:description','twitter:image'):
            self.assertIn(key, meta)
        self.assertEqual(doc.xpath('//head/link[@rel="canonical"]/@href'), [meta['og:url']])
        self.assertEqual(meta['og:image'], meta['twitter:image'])
        self.assertEqual(meta['og:title'], meta['twitter:title'])
        return meta

    def bytes_for(self, url):
        response = self.client.get(urlsplit(url).path, HTTP_USER_AGENT='TelegramBot')
        self.assertEqual(response.status_code, 200)
        return response, b''.join(response.streaming_content)

    def assert_image(self, meta, source):
        response, data = self.bytes_for(meta['og:image'])
        _, original = self.bytes_for(source)
        self.assertEqual(data, original)
        self.assertEqual(response['Content-Type'], meta['og:image:type'])
        self.assertTrue(meta['og:image'].endswith(sha256(data).hexdigest() + '/'))
        with Image.open(BytesIO(data)) as picture:
            self.assertEqual(picture.size, (int(meta['og:image:width']), int(meta['og:image:height'])))

    def test_dedicated_topic_metadata_and_legacy_alias(self):
        meta = self.metadata(self.page)
        self.assertEqual(meta['og:title'], self.topic.title)
        self.assertEqual(meta['og:description'], self.topic.summary)
        self.assert_image(meta, self.topic.topic_data['videos'][0]['poster_url'])
        redirect = self.client.get(f'/api/content/topic-page/{INTERNAL_SLUG}/?essay=1')
        self.assertEqual(redirect['Location'], f'/topic-{DEFAULT_PUBLIC_SLUG}?essay=1')
        self.assertEqual(self.client.get('/api/content/topic-page/?slug=' + INTERNAL_SLUG)['Location'],
                         f'/topic-{DEFAULT_PUBLIC_SLUG}')

    def test_admin_update_text_only_and_restore_image(self):
        old = self.metadata(self.page)
        new_data = {'videos': [{'role': 'teaser', 'poster_url': self.picture('c', (640, 480))}]}
        url = f'/api/platform/admin/site/content/{self.topic.pk}/'
        for data in ({'summary': 'Revised text'}, {'topic_data': new_data}, {'topic_data': self.topic.topic_data}):
            response = self.editor.patch(url, data, content_type='application/json')
            self.assertEqual(response.status_code, 200, response.content)
            meta = self.metadata(self.page)
            if 'summary' in data:
                self.assertEqual(meta['og:image'], old['og:image'])
            elif data['topic_data'] == new_data:
                self.assertNotEqual(meta['og:image'], old['og:image'])
                self.assert_image(meta, new_data['videos'][0]['poster_url'])
                self.assertEqual(self.client.get(urlsplit(old['og:image']).path).status_code, 404)
            else:
                self.assertEqual(meta['og:image'], old['og:image'])

    def test_published_essay_uses_cover_and_public_markdown_only(self):
        publication, _ = TopicEssayPublication.objects.update_or_create(
            depth='overview', defaults={'markdown': '# Published Essay\n\nPublic abstract.',
                'source_path': 'private/path.md', 'source_etag': 'rev1', 'published_at': timezone.now()})
        meta = self.metadata(self.page + '?essay=1')
        self.assertEqual(meta['og:title'], 'Published Essay')
        self.assertIn('Public abstract.', meta['og:description'])
        self.assertNotIn('private/path', str(meta))
        self.assert_image(meta, self.topic.topic_data['essay_covers'][0]['image_url'])
        publication.markdown = '# Revision two\n\nAnother abstract.'
        publication.save()
        updated = self.metadata(self.page + '?essay=1')
        self.assertEqual(updated['og:title'], 'Revision two')
        self.assertEqual(updated['og:image'], meta['og:image'])
        publication.markdown = '# Published Essay\n\nPublic abstract.'
        publication.save()
        self.assertEqual(self.metadata(self.page + '?essay=1'), meta)

    def test_generic_topic_essay_and_fallback(self):
        source = self.picture('d', (400, 300), fmt='PNG')
        topic = ContentItem.objects.create(kind='topic', status='published', slug='other-topic',
            title='Other Topic', topic_data={'essays': [{'title': 'Other Essay',
                'overview_html': '<p>Essay overview</p>', 'image_url': source}]})
        page = '/api/content/topic-page/?slug=' + topic.slug
        meta = self.metadata(page)
        self.assertEqual(meta['og:title'], topic.title)
        self.assertTrue(meta['og:url'].endswith('/topic?slug=other-topic'))
        _, fallback = self.bytes_for(meta['og:image'])
        with Image.open(BytesIO(fallback)) as picture:
            self.assertEqual(picture.format, 'PNG')
        essay = self.metadata(page + '&essay=1')
        self.assertEqual(essay['og:description'], 'Essay overview')
        self.assert_image(essay, source)
        self.assertEqual(self.client.get('/api/content/topic-page/other-topic/')['Location'],
                         '/topic?slug=other-topic')
        self.assertEqual(self.client.get(page + '&essay=42').status_code, 404)

    def test_unpublished_and_private_images_are_not_resolved(self):
        self.topic.topic_data = {'videos': [{'poster_url': 'https://cloud.graviquest.com/private.png'}]}
        self.topic.save()
        meta = self.metadata(self.page)
        self.assertNotIn('cloud.graviquest.com', str(meta))
        self.topic.status = 'draft'
        self.topic.save()
        self.assertEqual(self.client.get(self.page).status_code, 404)
        self.assertEqual(self.client.get(urlsplit(meta['og:image']).path).status_code, 404)
        self.assertEqual(self.client.get('/api/content/social-image/unknown/0/' + 'a'*64 + '/').status_code, 404)

    def test_staging_uses_its_own_origin_and_media_root(self):
        prod = self.metadata(self.page)
        with TemporaryDirectory() as stage:
            with override_settings(PUBLIC_BASE_URL='https://staging.graviquest.com', TOPIC_MEDIA_ROOT=Path(stage)):
                self.picture_in_stage(Path(stage))
                meta = self.metadata(self.page)
                self.assertTrue(meta['og:url'].startswith('https://staging.graviquest.com/'))
                self.assertTrue(meta['og:image'].startswith('https://staging.graviquest.com/'))
                self.assertNotEqual(urlsplit(prod['og:image']).path, urlsplit(meta['og:image']).path)
        self.assertEqual(self.metadata(self.page), prod)

    def picture_in_stage(self, root):
        Image.new('RGB', (320, 240), 'red').save(root / ('a'*32 + '.jpg'))
