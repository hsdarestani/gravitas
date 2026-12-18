from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, override_settings
from django.utils import timezone

from .canonical_models import TopicEssaySyncQueue
from .models import ResearchProject, TopicEssayPublication, Workspace
from .topic_essay_sync import enqueue_unverified_publications
from .topic_essay_sources import SOURCE_DIRECTORY, shared_nextcloud_read


class TopicEssaySyncIsolationTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(username='essay-event-owner', password='unused')
        workspace = Workspace.objects.create(
            name='Essay event isolation test',
            kind=Workspace.Kind.PERSONAL,
            owner=user,
        )
        self.staging = ResearchProject.objects.create(
            pk=17, workspace=workspace, owner=user, title='Staging essay project',
        )
        self.production = ResearchProject.objects.create(
            pk=213, workspace=workspace, owner=user, title='Production essay project',
        )
        self.stage_publication = TopicEssayPublication.objects.create(
            depth='overview',
            project=self.staging,
            source_path=f'{SOURCE_DIRECTORY}/staging-essay.md',
            source_etag='"stage-1"',
            markdown='# Staging',
            published_at=timezone.now(),
        )
        self.production_publication = TopicEssayPublication.objects.create(
            depth='deep',
            project=self.production,
            source_path=f'{SOURCE_DIRECTORY}/production-essay.md',
            source_etag='"prod-1"',
            markdown='# Production',
            published_at=timezone.now(),
        )

    @override_settings(TOPIC_01_RESEARCH_PROJECT_ID=17, TOPIC_ESSAY_SHARED_NEXTCLOUD_READER=('reader', 'test'))
    def test_editor_requires_project_access_and_never_uses_staging_reader_to_edit(self):
        from .topic_essay_sources import SOURCE_PATHS
        url = '/api/topics/answer-that-looked-right/essays/overview/editor/'
        self.stage_publication.source_path = SOURCE_PATHS['overview']
        self.stage_publication.save(update_fields=['source_path'])
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.staging.owner)
        with patch('core.topic_essay_api._open_version_source') as open_source:
            self.assertEqual(self.client.get(url).json()['versions_url'],
                             '/api/platform/projects/17/topic-essays/overview/versions/')
            self.assertEqual(self.client.get(url + '?open=source')['Location'],
                             'https://graviquest.com' + url + '?open=source')
            with self.settings(TOPIC_ESSAY_SHARED_NEXTCLOUD_READER=None):
                from urllib.parse import urlencode
                expected = '/workspace/research/projects/17/structure?' + urlencode({'file': SOURCE_PATHS['overview']})
                self.assertEqual(self.client.get(url + '?open=source')['Location'], expected)
            open_source.assert_not_called()
            self.assertEqual(self.client.get(url.replace('overview', 'deep')).status_code, 403)

    @override_settings(TOPIC_01_RESEARCH_PROJECT_ID=17)
    @patch('core.topic_essay_sync._notify_job')
    def test_one_time_bootstrap_queues_only_staging_publications(self, notify):
        queued = enqueue_unverified_publications()
        self.assertEqual(len(queued), 1)
        job = TopicEssaySyncQueue.objects.get(pk=queued[0])
        self.assertEqual(job.publication_id, self.stage_publication.pk)
        self.assertEqual(job.publication.project_id, 17)
        self.assertEqual(job.state, TopicEssaySyncQueue.State.PENDING)
        notify.assert_called_once_with(job.pk)

    @override_settings(TOPIC_01_RESEARCH_PROJECT_ID=213)
    @patch('core.topic_essay_sync._notify_job')
    def test_one_time_bootstrap_queues_only_production_publications(self, notify):
        queued = enqueue_unverified_publications()
        self.assertEqual(len(queued), 1)
        job = TopicEssaySyncQueue.objects.get(pk=queued[0])
        self.assertEqual(job.publication_id, self.production_publication.pk)
        self.assertEqual(job.publication.project_id, 213)
        self.assertEqual(job.state, TopicEssaySyncQueue.State.PENDING)
        notify.assert_called_once_with(job.pk)

    @override_settings(TOPIC_ESSAY_SHARED_NEXTCLOUD_READER=('staging reader', 'test-credential'))
    @patch('core.topic_essay_sources.cloud._request')
    def test_shared_dav_reads_use_the_canonical_mount_and_dedicated_reader(self, request):
        path = self.stage_publication.source_path
        shared_nextcloud_read('GET', path, expected={200})
        request.assert_called_once_with(
            'GET', f'https://cloud.graviquest.com/remote.php/dav/files/staging%20reader/GRV-000213/{path}',
            auth=('staging reader', 'test-credential'), allow_redirects=False, expected={200},
        )
        with self.assertRaises(PermissionError):
            shared_nextcloud_read('PUT', path, expected={204})
        with self.assertRaises(PermissionError):
            shared_nextcloud_read('GET', f'{SOURCE_DIRECTORY}/../private.md', expected={200})
        self.assertEqual(request.call_count, 1)

    @override_settings(
        TOPIC_01_RESEARCH_PROJECT_ID=17,
        TOPIC_ESSAY_SHARED_NEXTCLOUD_READER=('reader', 'test-credential'),
    )
    def test_native_fixture_cleanup_preserves_real_publication_versions(self):
        token = 'a' * 32
        payload = f'# GraviQuest event fixture {token}\n\nNative Nextcloud event publication check.'
        fixture = TopicEssayPublication.objects.create(
            depth='event-probe', project=self.staging,
            source_path=f'{SOURCE_DIRECTORY}/gq-event-probe-{token}.md',
            markdown=payload, published_at=timezone.now(),
        )
        for publication in (fixture, self.stage_publication):
            publication.versions.create(
                number=1, project=publication.project, source_path=publication.source_path,
                markdown=publication.markdown, published_at=publication.published_at,
            )

        with patch.dict(connection.settings_dict, {'NAME': 'gravitas_workspace_staging'}):
            call_command('verify_topic_essay_event_e2e', 'cleanup', token)

        self.assertFalse(TopicEssayPublication.objects.filter(pk=fixture.pk).exists())
        self.assertTrue(self.stage_publication.versions.filter(number=1).exists())
