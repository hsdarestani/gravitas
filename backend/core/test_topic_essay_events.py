import hashlib
import hmac
import json
import time
import uuid
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from .canonical_models import TopicEssayFileEvent, TopicEssaySyncQueue
from .models import ResearchProject, TopicEssayPublication, Workspace
from .topic_essay_sources import SOURCE_DIRECTORY
from .topic_essay_sync import EssaySyncError, _resolve_source_path, process_queue_item


EVENT_SECRET = 'a' * 64
SOURCE = f'{SOURCE_DIRECTORY}/essay-1-the-reference-that-never-existed.md'
MARKDOWN = """# Essay

::: figure id=chart src=figures/chart.svg narrow=figures/chart.narrow.svg
**Figure 1. Caption.**
Alt: Accessible chart
:::
"""


@override_settings(
    TOPIC_01_RESEARCH_PROJECT_ID=213,
    GRAVITAS_NEXTCLOUD_EVENT_SECRET=EVENT_SECRET,
)
class NextcloudEssayEventReceiverTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(username='essay-event-owner', password='unused')
        workspace = Workspace.objects.create(name='Essay event test', kind=Workspace.Kind.PERSONAL, owner=user)
        self.project = ResearchProject.objects.create(
            pk=213, workspace=workspace, owner=user, title='Essay event project',
        )
        self.publication = TopicEssayPublication.objects.create(
            depth='overview', project=self.project, source_path=SOURCE,
            source_etag='"source-1"', markdown=MARKDOWN, published_at=timezone.now(),
        )
        self.client = Client()

    def send(self, *, event_id=None, event_type='written', source_path=None, target_path='', file_id='42',
             project_id=213, signature_override=None, occurred_at=None):
        payload = {
            'event_id': str(event_id or uuid.uuid4()),
            'project_id': project_id,
            'event_type': event_type,
            'source_path': source_path or f'GRV-000213/{SOURCE}',
            'target_path': target_path,
            'file_id': file_id,
            'occurred_at': time.time() if occurred_at is None else occurred_at,
        }
        raw = json.dumps(payload, separators=(',', ':')).encode()
        timestamp = str(int(time.time()))
        signature = 'sha256=' + hmac.new(
            EVENT_SECRET.encode(), timestamp.encode() + b'.' + raw, hashlib.sha256,
        ).hexdigest()
        if signature_override is not None:
            signature = signature_override
        return self.client.post(
            '/api/nextcloud/essay-events/', data=raw, content_type='application/json',
            HTTP_X_GRAVITAS_TIMESTAMP=timestamp,
            HTTP_X_GRAVITAS_SIGNATURE=signature,
            HTTP_X_GRAVITAS_EVENT_ID=payload['event_id'],
        ), payload

    @patch('core.topic_essay_events_api._notify_job')
    def test_authenticated_markdown_event_is_durably_queued(self, notify):
        response, payload = self.send(file_id='source-node-213')
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()['queued'], 1)
        event = TopicEssayFileEvent.objects.get(pk=payload['event_id'])
        self.assertEqual(event.project_id, 213)
        self.assertEqual(event.source_path, SOURCE)
        job = TopicEssaySyncQueue.objects.get(publication=self.publication)
        self.assertEqual(job.generation, 1)
        self.assertEqual(job.state, TopicEssaySyncQueue.State.PENDING)
        self.assertEqual(job.source_file_id, 'source-node-213')
        notify.assert_called_once_with(job.pk)

    @override_settings(
        TOPIC_01_RESEARCH_PROJECT_ID=17,
        TOPIC_ESSAY_SHARED_NEXTCLOUD_READER=('reader', 'test-credential'),
    )
    @patch('core.topic_essay_events_api._notify_job')
    def test_shared_source_notifies_only_the_local_publication(self, notify):
        local = ResearchProject.objects.create(pk=17, workspace=self.project.workspace,
                                               owner=self.project.owner, title='Staging topic')
        publication = TopicEssayPublication.objects.create(
            depth='deep', project=local, source_path=SOURCE,
            source_etag='"stage-1"', markdown=MARKDOWN, published_at=timezone.now(),
        )
        response, payload = self.send()
        self.assertEqual(response.status_code, 202)
        self.assertEqual(TopicEssayFileEvent.objects.get(pk=payload['event_id']).project_id, local.pk)
        job = TopicEssaySyncQueue.objects.get()
        self.assertEqual(job.publication_id, publication.pk)
        notify.assert_called_once_with(job.pk)
        invalid, _ = self.send(project_id=17, source_path=f'GRV-000017/{SOURCE}')
        self.assertEqual(invalid.status_code, 403)

    @patch('core.topic_essay_events_api._notify_job')
    def test_duplicate_delivery_is_idempotent(self, notify):
        event_id = uuid.uuid4()
        first, payload = self.send(event_id=event_id)
        second, _ = self.send(event_id=event_id, occurred_at=payload['occurred_at'])
        self.assertEqual(first.status_code, 202)
        self.assertEqual(second.status_code, 202)
        self.assertTrue(second.json()['duplicate'])
        self.assertEqual(TopicEssayFileEvent.objects.count(), 1)
        self.assertEqual(TopicEssaySyncQueue.objects.get(publication=self.publication).generation, 1)
        notify.assert_called_once()

    @patch('core.topic_essay_events_api._notify_job')
    def test_duplicate_delivery_retries_only_an_exhausted_transient_job(self, notify):
        event_id = uuid.uuid4()
        first, payload = self.send(event_id=event_id, file_id='source-node-213')
        job = TopicEssaySyncQueue.objects.get(publication=self.publication)
        job.state = TopicEssaySyncQueue.State.FAILED
        job.attempts = 4
        job.last_error = 'CloudError'
        job.save()
        duplicate, _ = self.send(event_id=event_id, file_id='source-node-213', occurred_at=payload['occurred_at'])
        job.refresh_from_db()
        self.assertEqual(first.status_code, 202)
        self.assertEqual(duplicate.status_code, 202)
        self.assertTrue(duplicate.json()['duplicate'])
        self.assertEqual(duplicate.json()['queued'], 1)
        self.assertEqual(job.generation, 2)
        self.assertEqual(job.state, TopicEssaySyncQueue.State.PENDING)
        self.assertEqual(job.attempts, 0)
        self.assertEqual(TopicEssayFileEvent.objects.count(), 1)
        self.assertEqual(notify.call_count, 2)

    @patch('core.topic_essay_events_api._notify_job')
    def test_figure_change_queues_only_dependent_essay(self, notify):
        path = f'GRV-000213/{SOURCE_DIRECTORY}/figures/chart.narrow.svg'
        response, _ = self.send(source_path=path, file_id='asset-node-9')
        self.assertEqual(response.status_code, 202)
        job = TopicEssaySyncQueue.objects.get(publication=self.publication)
        self.assertEqual(job.generation, 1)
        self.assertEqual(job.source_file_id, '')
        notify.assert_called_once_with(job.pk)

    def test_invalid_signature_is_rejected(self):
        response, _ = self.send(signature_override='sha256=' + ('0' * 64))
        self.assertEqual(response.status_code, 401)
        self.assertEqual(TopicEssayFileEvent.objects.count(), 0)

    def test_project_scope_rejects_cross_environment_event(self):
        response, _ = self.send(project_id=17)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(TopicEssayFileEvent.objects.count(), 0)

    @patch('core.topic_essay_events_api._notify_job')
    def test_path_traversal_is_ignored(self, notify):
        path = f'GRV-000213/{SOURCE_DIRECTORY}/../outside.md'
        response, _ = self.send(source_path=path)
        self.assertEqual(response.status_code, 202)
        self.assertTrue(response.json()['ignored'])
        self.assertEqual(TopicEssayFileEvent.objects.count(), 0)
        notify.assert_not_called()

    @patch('core.topic_essay_events_api._notify_job')
    def test_event_during_processing_increments_generation_without_releasing_claim(self, notify):
        first, _ = self.send(file_id='source-node-processing')
        job = TopicEssaySyncQueue.objects.get(publication=self.publication)
        job.state = TopicEssaySyncQueue.State.PROCESSING
        job.save()
        second, _ = self.send(file_id='source-node-processing')
        job.refresh_from_db()
        self.assertEqual(first.status_code, 202)
        self.assertEqual(second.status_code, 202)
        self.assertEqual(job.generation, 2)
        self.assertEqual(job.state, TopicEssaySyncQueue.State.PROCESSING)
        self.assertEqual(notify.call_count, 2)

    @patch('core.topic_essay_events_api._notify_job')
    def test_followup_write_after_source_rename_matches_pending_file_identity(self, notify):
        new_path = f'{SOURCE_DIRECTORY}/essay-renamed.md'
        first, _ = self.send(
            event_type='renamed',
            source_path=f'GRV-000213/{SOURCE}',
            target_path=f'GRV-000213/{new_path}',
            file_id='source-node-rename',
        )
        second, _ = self.send(
            event_type='written',
            source_path=f'GRV-000213/{new_path}',
            file_id='source-node-rename',
        )
        self.assertEqual(first.status_code, 202)
        self.assertEqual(second.status_code, 202)
        job = TopicEssaySyncQueue.objects.get(publication=self.publication)
        self.assertEqual(job.generation, 2)
        self.assertEqual(job.source_file_id, 'source-node-rename')
        self.assertEqual(notify.call_count, 2)

    @patch('core.topic_essay_events_api._notify_job')
    def test_distinct_events_increment_one_publication_generation(self, notify):
        self.send(event_type='written', file_id='source-node-213')
        self.send(event_type='touched', file_id='source-node-213')
        job = TopicEssaySyncQueue.objects.get(publication=self.publication)
        self.assertEqual(job.generation, 2)
        self.assertEqual(TopicEssayFileEvent.objects.count(), 2)
        self.assertEqual(notify.call_count, 2)


class NextcloudEssayEventWorkerTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(username='essay-event-worker', password='unused')
        workspace = Workspace.objects.create(name='Essay worker test', kind=Workspace.Kind.PERSONAL, owner=user)
        self.project = ResearchProject.objects.create(
            pk=213, workspace=workspace, owner=user, title='Essay worker project',
        )
        self.publication = TopicEssayPublication.objects.create(
            depth='overview', project=self.project, source_path=SOURCE,
            source_etag='"source-1"', markdown=MARKDOWN, published_at=timezone.now(),
        )

    def test_ordered_rename_chain_resolves_latest_source_path(self):
        now = timezone.now()
        file_id = 'source-node-213'
        path_a = SOURCE
        path_b = f'{SOURCE_DIRECTORY}/essay-renamed.md'
        path_c = f'{SOURCE_DIRECTORY}/essay-final.md'
        TopicEssayFileEvent.objects.create(
            id=uuid.uuid4(), project=self.project, event_type='renamed',
            source_path=path_a, target_path=path_b, file_id=file_id,
            occurred_at=now, payload_sha256='a' * 64,
        )
        TopicEssayFileEvent.objects.create(
            id=uuid.uuid4(), project=self.project, event_type='renamed',
            source_path=path_b, target_path=path_c, file_id=file_id,
            occurred_at=now + timedelta(seconds=1), payload_sha256='b' * 64,
        )
        self.assertEqual(_resolve_source_path(self.publication, file_id), path_c)

    @patch('core.topic_essay_sync._notify_job')
    @patch('core.topic_essay_sync.sync_publication')
    def test_concurrent_event_is_coalesced_without_losing_new_generation(self, sync, notify):
        event_id = uuid.uuid4()
        event = TopicEssayFileEvent.objects.create(
            id=event_id, project=self.project, event_type='written',
            source_path=SOURCE, file_id='source-node-213',
            occurred_at=timezone.now(), payload_sha256='c' * 64,
        )
        job = TopicEssaySyncQueue.objects.create(
            publication=self.publication, generation=1, state=TopicEssaySyncQueue.State.PENDING,
            source_file_id='source-node-213', last_event_id=event.pk,
        )

        def publish_and_receive_another_event(publication_id, source_file_id=''):
            TopicEssaySyncQueue.objects.filter(pk=job.pk).update(
                generation=2, state=TopicEssaySyncQueue.State.PENDING,
            )
            return {'changed': True, 'figures': 1}

        sync.side_effect = publish_and_receive_another_event
        self.assertTrue(process_queue_item(job.pk))
        job.refresh_from_db()
        self.assertEqual(job.processed_generation, 1)
        self.assertEqual(job.generation, 2)
        self.assertEqual(job.state, TopicEssaySyncQueue.State.PENDING)
        notify.assert_called_once_with(job.pk)

    @patch('core.topic_essay_sync.sync_publication', side_effect=EssaySyncError('figure_missing'))
    def test_validation_failure_keeps_last_valid_snapshot(self, sync):
        job = TopicEssaySyncQueue.objects.create(
            publication=self.publication, generation=1, state=TopicEssaySyncQueue.State.PENDING,
        )
        original = self.publication.markdown
        self.assertFalse(process_queue_item(job.pk))
        job.refresh_from_db()
        self.publication.refresh_from_db()
        self.assertEqual(job.state, TopicEssaySyncQueue.State.FAILED)
        self.assertEqual(job.last_error, 'figure_missing')
        self.assertEqual(self.publication.markdown, original)
        self.assertEqual(self.publication.sync_error, 'figure_missing')
