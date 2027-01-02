from hashlib import sha256
from shutil import copyfile
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from lxml import html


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
            'essay_covers': [{'image_url': self.picture('b', (240, 240), fmt='PNG')}],
        }
        self.topic.save()
        self.page = f'/api/content/topic-page/{DEFAULT_PUBLIC_SLUG}/'
        self.admin = get_user_model().objects.create_superuser(username='og-admin', password='test')
        self.editor = Client()
        self.editor.force_login(self.admin)

    def picture(self, digit, size, fmt='JPEG'):
        name = digit * 32 + ('.jpg' if fmt == 'JPEG' else '.png')
        fixtures = {
            'a': ('core/topic_seed/media/82bd06fe919cd7726596ffa5e485bb0f.jpg', (1280, 720)),
            'b': ('../assets/img/brand/pfp-pulsar.png', (240, 240)),
            'c': ('../assets/img/topic-01/og-home.jpg', (1200, 630)),
            'd': ('../assets/img/brand/og-home-v2.png', (1200, 630)),
        }
        fixture, expected = fixtures[digit]
        self.assertEqual(size, expected)
        copyfile(Path(__file__).resolve().parents[1] / fixture, Path(self.temp.name) / name)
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
        expected = {'a': (1280, 720), 'b': (240, 240), 'c': (1200, 630), 'd': (1200, 630)}
        self.assertEqual(expected[Path(source).name[0]],
                         (int(meta['og:image:width']), int(meta['og:image:height'])))
        self.assertEqual(meta['og:image:type'], 'image/png' if source.endswith('.png/') else 'image/jpeg')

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
        new_data = {'videos': [{'role': 'teaser', 'poster_url': self.picture('c', (1200, 630))}]}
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
        source = self.picture('d', (1200, 630), fmt='PNG')
        topic = ContentItem.objects.create(kind='topic', status='published', slug='other-topic',
            title='Other Topic', topic_data={'essays': [{'title': 'Other Essay',
                'overview_html': '<p>Essay overview</p>', 'image_url': source}]})
        page = '/api/content/topic-page/?slug=' + topic.slug
        meta = self.metadata(page)
        self.assertEqual(meta['og:title'], topic.title)
        self.assertTrue(meta['og:url'].endswith('/topic?slug=other-topic'))
        _, fallback = self.bytes_for(meta['og:image'])
        self.assertTrue(fallback.startswith(b'\x89PNG'))
        self.assertEqual((meta['og:image:width'], meta['og:image:height']), ('1200', '630'))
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
        copyfile(Path(__file__).resolve().parents[2] / 'assets/img/topic-01/og-home.jpg',
                 root / ('a'*32 + '.jpg'))

    def test_webp_and_truncated_media(self):
        from .social_metadata import image_info
        media = '/api/content/media/476d59905090e7e409805485208dc6e0.webp/'
        picture = image_info(media)
        self.assertEqual((picture.mime, picture.width, picture.height), ('image/webp', 480, 480))
        dest = Path(self.temp.name) / Path(media).name
        for raw in (b'not an image', b'\xff\xd8\xff\xd9', b'RIFF', b'GIF89a'):
            dest.write_bytes(raw)
            self.assertIsNone(image_info(media))

    def cover_history(self):
        from .models import ResearchProject, Workspace
        from .topic_essay_versions import record_publication
        project = ResearchProject.objects.create(
            pk=813, owner=self.admin, title='Topic 01',
            workspace=Workspace.objects.create(name='Social history', owner=self.admin))
        version = record_publication(None, depth='overview', project=project, path='essay.md',
                                     etag='etag', markdown='# Public', publisher=self.admin)
        return version, '/api/platform/projects/813/topic-essays/overview/versions/'

    def change_cover(self, cover):
        data = dict(self.topic.topic_data, essay_covers=[cover, {'image_alt': 'Other essay'}])
        response = self.editor.patch(f'/api/platform/admin/site/content/{self.topic.pk}/',
                                     {'topic_data': data}, content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        self.topic.refresh_from_db()

    def restore(self, history, number, client=None):
        pub = TopicEssayPublication.objects.get(depth='overview')
        return (client or self.editor).post(history, {
            'number': number, 'version': pub.published_at.isoformat(), 'confirm': True,
        }, content_type='application/json')

    @override_settings(TOPIC_01_RESEARCH_PROJECT_ID=813)
    def test_cover_only_edit_and_restore_updates_crawler_and_shared_levels(self):
        from .topic_essay_versions import record_publication
        first, history = self.cover_history()
        other = record_publication(None, depth='e1-curious', project=first.project,
                                   path='intro.md', etag='v1', markdown='# Intro', publisher=self.admin)
        old = self.metadata(self.page + '?essay=1')
        self.change_cover({'image_url': self.picture('c', (1200, 630)), 'image_alt': 'New'})
        second = self.metadata(self.page + '?essay=1')
        self.assertNotEqual(second['og:image'], old['og:image'])
        self.change_cover(self.topic.topic_data['essay_covers'][0])
        self.assertEqual(first.publication.versions.count(), 2)
        result = self.restore(history, first.number)
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(self.metadata(self.page + '?essay=1'), old)
        self.assert_image(old, first.cover_snapshot['image_url'])
        self.topic.refresh_from_db()
        self.assertEqual(self.topic.topic_data['essay_covers'][1], {'image_alt': 'Other essay'})
        self.assertEqual(other.publication.versions.first().cover_snapshot, first.cover_snapshot)
        self.assertEqual(first.publication.versions.first().restored_from, first.number)

    @override_settings(TOPIC_01_RESEARCH_PROJECT_ID=813)
    def test_legacy_record_stays_unknown_and_explicit_empty_is_restorable(self):
        first, history = self.cover_history()
        first.cover_snapshot = None
        first.save(update_fields=['cover_snapshot'])
        self.change_cover({})
        empty = first.publication.versions.first()
        self.assertEqual(empty.cover_snapshot, {})
        self.assertEqual(empty.number, 3)
        new = self.picture('c', (1200, 630))
        self.change_cover({'image_url': new})
        self.assertEqual(self.restore(history, 1).status_code, 200)
        self.assert_image(self.metadata(self.page + '?essay=1'), new)
        first.refresh_from_db()
        self.assertIsNone(first.cover_snapshot)
        self.assertEqual(self.restore(history, empty.number).status_code, 200)
        self.topic.refresh_from_db()
        self.assertNotIn('image_url', self.topic.topic_data['essay_covers'][0])

    @override_settings(TOPIC_01_RESEARCH_PROJECT_ID=813)
    def test_cover_restore_requires_content_permission_and_original_media(self):
        from .models import ProjectMembership
        first, history = self.cover_history()
        reader = get_user_model().objects.create_user('essay-author')
        ProjectMembership.objects.create(project=first.project, user=reader, role='editor')
        restricted = Client()
        restricted.force_login(reader)
        self.change_cover({})
        result = self.restore(history, 1, restricted)
        self.assertEqual(result.status_code, 403, result.content)
        self.assertEqual(result.json()['error'], 'core_admin_required')
        Path(self.temp.name, Path(first.cover_snapshot['image_url']).name).unlink()
        result = self.restore(history, 1)
        self.assertEqual(result.status_code, 409, result.content)
        self.assertEqual(result.json()['error'], 'essay_cover_unavailable')
        self.assertEqual(first.publication.versions.count(), 2)
