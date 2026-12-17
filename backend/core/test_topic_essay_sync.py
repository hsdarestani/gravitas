from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone

from .canonical_models import TopicEssaySyncQueue
from .models import ResearchProject, TopicEssayPublication, Workspace
from .topic_essay_sync import enqueue_unverified_publications, sync_publications
from .topic_essay_sources import SOURCE_DIRECTORY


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

    @override_settings(TOPIC_01_RESEARCH_PROJECT_ID=17)
    def test_staging_worker_never_reads_production_publications(self):
        with patch('core.topic_essay_sync.sync_publication', return_value={'changed': False}) as sync_one:
            result = sync_publications()
        self.assertEqual(result['checked'], 1)
        sync_one.assert_called_once_with(self.stage_publication.pk)

    @override_settings(TOPIC_01_RESEARCH_PROJECT_ID=213)
    def test_production_worker_never_reads_staging_publications(self):
        with patch('core.topic_essay_sync.sync_publication', return_value={'changed': False}) as sync_one:
            result = sync_publications()
        self.assertEqual(result['checked'], 1)
        sync_one.assert_called_once_with(self.production_publication.pk)
