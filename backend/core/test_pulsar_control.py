from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from .layer_models import ActivityEvent
from .models import PulsarMemoryEntry, WorkspaceMembership
from .platform_runtime_v3 import ensure_platform_workspaces
from .pulsar_observation_models import PulsarObservation, PulsarProductionBudget


CONTROL = '/api/platform/admin/pulsar/'


@override_settings(GQ_PULSAR_V11_PILOT=True, GQ_PULSAR_OBSERVATIONS=True)
class PulsarControlTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.owner = users.create_user('control-owner@example.test')
        self.member = users.create_user('control-member@example.test')
        self.other = users.create_user('control-other@example.test')
        self.workspace = ensure_platform_workspaces(self.owner)['core']
        WorkspaceMembership.objects.create(workspace=self.workspace, user=self.member)
        self.client.force_login(self.owner)

    def row(self, **fields):
        return PulsarObservation.objects.create(request_id=uuid4().hex, surface='core', started_at=timezone.now(),
                                                status='completed', **fields)

    def grant_content(self):
        self.owner.user_permissions.add(Permission.objects.get(codename='inspect_pulsar_content'))

    def test_control_available_only_to_core_roles_during_production_pilot(self):
        self.assertEqual(self.client.get(CONTROL + 'overview/').status_code, 200)
        self.assertEqual(Client().get(CONTROL + 'overview/').status_code, 401)
        member = Client()
        member.force_login(self.member)
        self.assertEqual(member.get(CONTROL + 'overview/').status_code, 403)
        with override_settings(GQ_PULSAR_OBSERVATIONS=False):
            self.assertEqual(self.client.get(CONTROL + 'overview/').status_code, 404)

    def test_metrics_and_cursor_exclude_other_tenants_and_unscoped_users(self):
        self.row(user=self.owner, latency_ms=127, input_tokens=90)
        self.row(user=self.other, workspace_id=self.workspace.pk, latency_ms=340)
        self.row(user=self.other, workspace_id=self.workspace.pk + 100, latency_ms=9000)
        self.row(user=self.other, latency_ms=8000)
        result = self.client.get(CONTROL + 'overview/').json()
        metrics = result['metrics']
        self.assertEqual((metrics['total'], metrics['successful'], metrics['p95_ms']), (2, 2, 340))
        self.assertEqual((metrics['input_tokens'], metrics['output_tokens']), (90, None))
        for _ in range(40):
            self.row(user=self.owner)
        first = self.client.get(CONTROL + 'requests/').json()
        second = self.client.get(CONTROL + 'requests/', {'before': first['next']}).json()
        self.assertEqual(len(first['requests']), 40)
        self.assertEqual(len(second['requests']), 2)
        self.assertFalse({row['request_id'] for row in first['requests']} & {row['request_id'] for row in second['requests']})

    def test_content_requires_explicit_csrf_protected_audited_access_and_subject_scope(self):
        private = self.row(user=self.owner, capture='redacted', content={'question': ['own question']})
        team = self.row(user=self.other, workspace_id=self.workspace.pk, capture='redacted', content={'question': ['other question']})
        foreign = self.row(user=self.owner, workspace_id=self.workspace.pk + 100)
        path = CONTROL + 'requests/'
        self.assertNotContains(self.client.get(path + private.pk + '/'), 'own question')
        self.assertEqual(self.client.post(path + private.pk + '/content/').status_code, 403)
        self.grant_content()
        self.assertEqual(self.client.get(path + foreign.pk + '/').status_code, 404)
        self.assertEqual(self.client.post(path + team.pk + '/content/').status_code, 403)
        self.assertEqual(self.client.post(path + private.pk + '/content/').json()['content']['question'], ['own question'])
        audit = ActivityEvent.objects.get(action='pulsar_context_inspected')
        self.assertEqual((audit.actor_id, audit.subject_user_id, audit.object_id), (self.owner.pk, self.owner.pk, private.pk))
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.owner)
        self.assertEqual(csrf_client.post(path + private.pk + '/content/').status_code, 403)

    @override_settings(GQ_PULSAR_CAPTURE_CONTENT=True)
    def test_owner_requires_explicit_permission_to_capture_and_reveal(self):
        from .pulsar_runtime.observation import observing

        overview = self.client.get(CONTROL + 'overview/').json()
        self.assertTrue(overview['capture_enabled'])
        self.assertFalse(overview['content_permission_granted'])
        with patch('core.pulsar_runtime.observation.enqueue') as write:
            with observing('core', actor=self.owner) as trace:
                trace.private('question', 'Private text')
            record = write.call_args.args[0]
        self.assertEqual(record['capture'], 'metadata')
        self.assertEqual(record['content'], {})
        row = PulsarObservation.objects.create(**record)
        path = CONTROL + f'requests/{row.pk}/'
        self.assertEqual(self.client.get(path).json()['content_state'], 'restricted')

        self.grant_content()
        self.owner.refresh_from_db()
        self.assertTrue(self.client.get(CONTROL + 'overview/').json()['content_permission_granted'])
        self.assertEqual(self.client.get(path).json()['content_state'], 'metadata_only')
        completed = self.row(user=self.owner, capture='redacted', content={'response': ['Visible to the subject']})
        self.assertEqual(self.client.get(CONTROL + f'requests/{completed.pk}/').json()['content_state'], 'available')
        empty = self.row(user=self.owner, capture='partial')
        self.assertEqual(self.client.get(CONTROL + f'requests/{empty.pk}/').json()['content_state'], 'unavailable')

    def test_memory_scope_remains_self_and_workspace_scoped(self):
        self.grant_content()
        allowed = PulsarMemoryEntry.objects.create(user=self.owner, scope={'workspace_id': str(self.workspace.pk)},
                                                   fingerprint='allowed', content='password=local-test-secret')
        denied = PulsarMemoryEntry.objects.create(user=self.other, scope={'workspace_id': str(self.workspace.pk)},
                                                  fingerprint='denied', content='other tenant data')
        rows = self.client.get(CONTROL + 'memory/').json()['memories']
        self.assertEqual([row['id'] for row in rows], [allowed.pk])
        self.assertEqual(self.client.post(f'{CONTROL}memory/{denied.pk}/content/').status_code, 404)
        self.assertEqual(self.client.post(f'{CONTROL}memory/{allowed.pk}/content/').json()['content'], 'password=[redacted]')

    def test_offline_benchmark_uses_existing_question_bank(self):
        with patch('core.pulsar_runtime.providers.requests.post') as provider:
            response = self.client.post(CONTROL + 'evaluation/run/', {'mode':'offline'}, content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        provider.assert_not_called()
        result = response.json()['result']
        self.assertGreater(result['ranked_cases'], 0)
        self.assertTrue(self.client.get(CONTROL + 'evaluation/').json()['history'])
        live = self.client.post(CONTROL + 'evaluation/run/', {'mode':'live','confirmed':True}, content_type='application/json')
        self.assertEqual(live.status_code, 403)

    @override_settings(GQ_PULSAR_CAPTURE_CONTENT=True, GQ_PULSAR_DAILY_CALLS=2,
                       CLOUDFLARE_AI_ACCOUNT_ID='production-test', CLOUDFLARE_AI_API_TOKEN='test-token')
    def test_actual_transport_payload_capture_and_quota_rejection(self):
        self.grant_content()
        with patch('core.pulsar_runtime.observation.enqueue') as write, \
                patch('core.pulsar_runtime.providers.requests.post') as provider:
            provider.return_value.status_code = 200
            provider.return_value.json.return_value = {'success': True, 'result': {'response': 'Verify the DOI.',
                                                        'usage': {'input_tokens': 50, 'output_tokens': 9}}}
            payload = {'message':'How can a researcher verify a generated citation? password=local-test-secret',
                       'page':'/topic-answer-that-looked-right', 'section':'sources'}
            successful = self.client.post('/api/pulsar/ask/', payload, content_type='application/json')
            self.assertEqual(successful.status_code, 200, successful.content)
            self.assertEqual(PulsarProductionBudget.objects.get().daily_calls, 1)
            done = write.call_args.args[0]
            outbound = provider.call_args.kwargs['json']
            self.assertEqual(done['request_id'], successful.headers['X-Pulsar-Request-ID'])
            self.assertEqual(done['content']['dispatched_system'], [outbound['messages'][0]['content']])
            self.assertNotIn('local-test-secret', str(done['content']))
            self.assertEqual(done['input_tokens'], 50)
            self.assertIn('score', done['steps']['retrieval'][0]['evidence'][0])
            provider.return_value.status_code = 429
            provider.return_value.json.return_value = {'success': False, 'errors': [{'code': 4006}]}
            failed = self.client.post('/api/pulsar/ask/', payload, content_type='application/json')
            self.assertEqual(failed.status_code, 429)
            self.assertEqual(write.call_args.args[0]['error_code'], 'cloudflare_ai_quota_exhausted')
            self.assertEqual(PulsarProductionBudget.objects.get().daily_calls, 2)
            exhausted = self.client.post('/api/pulsar/ask/', payload, content_type='application/json')
            self.assertEqual(exhausted.status_code, 429)
            rejected = write.call_args.args[0]
            self.assertEqual(rejected['error_code'], 'pulsar_production_budget_exhausted')
            self.assertNotIn('dispatched_user', rejected['content'])
            self.assertEqual(provider.call_count, 2)
