from time import time
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser, Permission
from django.db import connection
from django.db.migrations.loader import MigrationLoader
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from .layer_models import ActivityEvent
from .models import WorkspaceMembership
from .platform_runtime_v3 import ensure_platform_workspaces
from .pulsar_feedback_api import RECEIPT_AGE, response_receipt
from .pulsar_feedback_models import PulsarFeedback
from .pulsar_observation_models import PulsarObservation
from .pulsar_runtime.types import HarnessResult


FEEDBACK = '/api/pulsar/feedback/'
CONTROL = '/api/workspace-v2/pulsar/'


@override_settings(WORKSPACE_STUDIO_ENABLED=True, GRAVIQUEST_STAGING=True, GQ_PULSAR_OBSERVATIONS=True)
class PulsarFeedbackTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.owner = users.create_user('feedback-owner@example.test')
        self.member = users.create_user('feedback-member@example.test')
        self.workspace = ensure_platform_workspaces(self.owner)['core']
        WorkspaceMembership.objects.create(workspace=self.workspace, user=self.member)
        self.client.force_login(self.owner)

    def send(self, client, receipt, action='rate', **kwargs):
        return client.post(FEEDBACK, {'token': receipt['token'], 'action': action, **kwargs},
                           content_type='application/json')

    def test_previous_release_can_record_observations_after_schema_upgrade(self):
        state = MigrationLoader(connection).project_state(('core', '0134_canonical_studio_exports'))
        previous_observation = state.apps.get_model('core', 'PulsarObservation')
        now = timezone.now()
        previous_observation.objects.create(request_id=uuid4().hex, surface='core', status='completed',
                                            started_at=now, finished_at=now)
        row = PulsarObservation.objects.get()
        self.assertEqual((row.feedback_version, row.feedback_strategy), ('', ''))

    def test_public_receipt_stays_bound_to_the_response_and_supports_retry_change_remove(self):
        anonymous = Client(enforce_csrf_checks=True)
        with patch('core.pulsar_runtime.observation.enqueue') as write:
            answer = anonymous.post('/api/pulsar/ask/', {'message': 'Which labs are available?', 'page': '/lab',
                                    'thread_id': 'synthetic'}, content_type='application/json')
        self.assertEqual(answer.status_code, 200, answer.content)
        receipt = answer.json()['feedback_receipt']
        trace = write.call_args.args[0]
        self.assertEqual(receipt['response_id'], trace['request_id'])
        self.assertFalse(PulsarFeedback.objects.exists())
        self.assertEqual(self.send(self.client, receipt, rating='like').status_code, 404)
        for _ in range(2):
            self.assertEqual(self.send(anonymous, receipt, rating='like').status_code, 200)
        self.assertEqual(PulsarFeedback.objects.count(), 1)
        disliked = self.send(anonymous, receipt, rating='dislike', issue='sources', reason='Missing DOI user@example.test')
        self.assertEqual(disliked.status_code, 200, disliked.content)
        row = PulsarFeedback.objects.get()
        self.assertEqual((row.pk, row.rating, row.reason), (receipt['response_id'], 'dislike', 'Missing DOI [redacted]'))
        self.assertTrue(row.public_surface)
        self.assertIsNone(row.user_id)
        self.assertTrue(row.context_id)
        self.assertEqual(self.send(anonymous, receipt, 'read').json()['feedback']['issue'], 'sources')
        self.assertEqual(self.send(anonymous, receipt, 'remove').status_code, 200)
        self.assertIsNone(self.send(anonymous, receipt, 'read').json()['feedback'])
        self.assertFalse(PulsarFeedback.objects.exists())

    def test_authenticated_model_reply_retains_metadata_and_rejects_other_accounts(self):
        result = HarnessResult('Cited model reply', 'model-provider', 'model-name', 'general', 'research',
                               uuid4().hex, 'test', input_tokens=25, output_tokens=7)
        with patch('core.assistant_api.configured', return_value=True), patch('core.assistant_api.run_text', return_value=result):
            answer = self.client.post('/api/platform/ai/ask/', {'question': 'Summarize existing notes'},
                                      content_type='application/json')
        self.assertEqual(answer.status_code, 200, answer.content)
        receipt = answer.json()['feedback_receipt']
        other = Client()
        other.force_login(self.member)
        self.assertEqual(self.send(other, receipt, rating='like').status_code, 404)
        self.assertEqual(self.send(Client(), receipt, rating='like').status_code, 404)
        self.assertEqual(self.send(self.client, receipt, rating='like').status_code, 200)
        row = PulsarFeedback.objects.get()
        self.assertEqual((row.run_id, row.user_id, row.model, row.input_tokens, row.output_tokens),
                         (result.run_id, self.owner.pk, 'model-name', 25, 7))

    def test_invalid_and_expired_receipts_never_write_feedback(self):
        receipt = response_receipt(AnonymousUser(), surface='public', version='public-guide-v2', public_surface=True)
        anonymous = Client()
        self.assertEqual(self.send(anonymous, {'token': 'changed.' + receipt['token']}, rating='like').status_code, 400)
        self.assertEqual(self.send(anonymous, receipt, rating='like', reason='Invalid rating state').status_code, 400)
        with patch('django.core.signing.time.time', return_value=time() + RECEIPT_AGE + 2):
            self.assertEqual(self.send(anonymous, receipt, rating='like').status_code, 410)
        self.assertFalse(PulsarFeedback.objects.exists())

    def test_authenticated_navigation_and_fallback_responses_have_distinct_receipts(self):
        questions = (('Where is Research Intelligence?', 'workspace_navigation'),
                     ('Summarize synthetic project notes', 'fallback'))
        with patch('core.assistant_api.configured', return_value=False), patch('core.pulsar_runtime.observation.enqueue'):
            for question, provider in questions:
                result = self.client.post('/api/platform/ai/ask/', {'question': question, 'surface': 'core'},
                                          content_type='application/json').json()
                receipt = result['feedback_receipt']
                self.assertEqual(self.send(self.client, receipt, rating='like').status_code, 200)
                self.assertEqual(PulsarFeedback.objects.get(pk=receipt['response_id']).provider, provider)
        self.assertEqual(PulsarFeedback.objects.count(), 2)

    def test_analytics_excludes_other_scopes_and_audits_reason_reveal(self):
        key = uuid4().hex
        now = timezone.now()
        PulsarObservation.objects.create(request_id=key, surface='core', status='completed',
            user=self.owner, started_at=now, finished_at=now, provider='example', model='v1',
            feedback_version='pulsar-runtime-v1', feedback_strategy='lexical')
        row = dict(surface='core', rating='dislike', provider='example', model='v1', version='pulsar-runtime-v1',
                   retrieval_strategy='lexical', responded_at=now, issue='sources', reason='Synthetic reason')
        PulsarFeedback.objects.create(response_id=key, user=self.owner, **row)
        PulsarFeedback.objects.create(response_id=uuid4().hex, user=self.member,
                                      workspace_id=self.workspace.pk + 100, **row)
        scoped = self.client.get(CONTROL + 'feedback/').json()
        self.assertEqual(scoped['metrics'], {'rated': 1, 'likes': 0, 'dislikes': 1, 'observed_responses': 1,
                                             'positive_rate': 0.0, 'observed_feedback_rate': 1.0})
        self.assertEqual(scoped['issues'], [{'issue': 'sources', 'total': 1}])
        self.assertNotIn('Synthetic reason', str(scoped))
        self.assertEqual(self.client.get(CONTROL + 'feedback/', {'model': 'other'}).json()['metrics']['rated'], 0)
        self.assertEqual(self.client.get(CONTROL + 'feedback/', {'period': 'custom'}).status_code, 400)
        member = Client()
        member.force_login(self.member)
        self.assertEqual(member.get(CONTROL + 'feedback/').status_code, 403)
        detail = CONTROL + f'requests/{key}/'
        self.assertFalse(self.client.get(detail).json()['has_feedback_reason'])
        self.assertEqual(self.client.post(detail + 'content/').status_code, 403)
        self.owner.user_permissions.add(Permission.objects.get(codename='inspect_pulsar_content'))
        self.assertTrue(self.client.get(detail).json()['has_feedback_reason'])
        self.assertEqual(self.client.post(detail + 'content/').json()['content']['feedback_reason'], ['Synthetic reason'])
        self.assertTrue(ActivityEvent.objects.filter(action='pulsar_context_inspected', object_id=key).exists())
