"""Staging gateway contract; no real inference or production credentials in CI."""
import base64
import json
import requests
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PrivateFormat, NoEncryption
from django.test import SimpleTestCase, override_settings
from core.pulsar_runtime.errors import PulsarProviderError
from core.pulsar_runtime.providers import ModelGateway
from core.pulsar_runtime.staging_provider import StagingCloudflareGateway, models_for_surface


@override_settings(
    GRAVIQUEST_STAGING=True, GQ_STAGING_PULSAR_ENABLED=True,
    GQ_STAGING_PULSAR_CF_WORKER_URL='https://graviquest-pulsar-staging.hsdf7rb.workers.dev/v1/run',
    GQ_STAGING_PULSAR_CF_MODEL_FAST='@cf/meta/llama-3.3-70b-instruct-fp8-fast',
    GQ_STAGING_PULSAR_CF_MODEL_GENERAL='@cf/google/gemma-4-26b-a4b-it',
    GQ_STAGING_PULSAR_CF_MODEL_DEEP='@cf/google/gemma-4-26b-a4b-it',
    GQ_STAGING_PULSAR_CF_ALLOW_THIRD_PARTY=False,
    GQ_STAGING_PULSAR_DAILY_CALLS=2,
    PULSAR_MODEL_FALLBACK='',
)
class StagingGatewayTests(SimpleTestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.key = Ed25519PrivateKey.generate()
        path = Path(self.temp.name) / 'signing.pem'
        path.write_bytes(self.key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
        path.chmod(0o600)
        cfg = override_settings(STAGING_STATE=Path(self.temp.name), GQ_STAGING_PULSAR_CF_SIGNING_KEY=path)
        cfg.enable()
        self.addCleanup(cfg.disable)

    def complete(self, **kw):
        return StagingCloudflareGateway().complete(system='scientific tutor', user='What is a DOI?', **kw)

    @patch('core.pulsar_runtime.staging_provider.requests.post')
    def test_gateway_request_and_response(self, post):
        post.return_value = Mock(status_code=200)
        post.return_value.json.return_value = {'success': True, 'result': {
            'choices': [{'message': {'content': 'Persistent identifier'}, 'finish_reason': 'stop'}],
            'usage': {'prompt_tokens': 10, 'completion_tokens': 3}}}
        result = self.complete()
        self.assertEqual(result.text, 'Persistent identifier')
        self.assertEqual(result.provider, 'cloudflare-ai-gateway')
        self.assertEqual(result.input_tokens, 10)
        args, kwargs = post.call_args
        self.assertEqual(args[0], 'https://graviquest-pulsar-staging.hsdf7rb.workers.dev/v1/run')
        body = kwargs['data']
        self.assertEqual(json.loads(body)['model'], '@cf/google/gemma-4-26b-a4b-it')
        headers = kwargs['headers']
        self.key.public_key().verify(base64.b64decode(headers['X-Pulsar-Signature']),
                                     headers['X-Pulsar-Timestamp'].encode() + bytes([10]) + body)
        self.assertNotIn('Authorization', headers)
        self.assertFalse(kwargs['allow_redirects'])
        self.assertTrue(models_for_surface(ModelGateway(providers=[]), 'lab_controller').configured())

    @patch('core.pulsar_runtime.staging_provider.requests.post')
    def test_fast_model_and_budget_shared(self, post):
        post.return_value = Mock(status_code=200)
        post.return_value.json.return_value = {'success': True, 'result': {'response':'OK'}}
        self.complete(tier='fast')
        self.assertEqual(json.loads(post.call_args.kwargs['data'])['model'], '@cf/meta/llama-3.3-70b-instruct-fp8-fast')
        self.complete()
        with self.assertRaisesRegex(PulsarProviderError, 'staging_ai_budget_exhausted'):
            self.complete()
        self.assertEqual(post.call_count, 2)

    @patch('core.pulsar_runtime.staging_provider.requests.post')
    def test_reject_unapproved_model_and_no_production_use(self, post):
        with self.assertRaisesRegex(PulsarProviderError, 'staging_cloudflare_model_not_allowed'):
            self.complete(model_override='openai/gpt-5.5')
        with override_settings(GRAVIQUEST_STAGING=False):
            self.assertFalse(StagingCloudflareGateway().configured())
        default = ModelGateway(providers=[])
        self.assertIs(models_for_surface(default, 'workspace'), default)
        post.assert_not_called()

    @patch('core.pulsar_runtime.staging_provider.requests.post')
    def test_reject_incomplete_answer_and_keep_diagnostics_sanitized(self, post):
        post.return_value = Mock(status_code=200)
        post.return_value.json.return_value = {'result':{'choices':[
            {'message':{'content':'partial'},'finish_reason':'length'}]}}
        with self.assertRaisesRegex(PulsarProviderError, 'staging_cloudflare_truncated_response'):
            self.complete()
        post.return_value = Mock(status_code=429)
        post.return_value.json.return_value = {'success':False,'errors':[{'code':4006,'message':'private'}]}
        with self.assertRaisesRegex(PulsarProviderError, 'cloudflare_ai_quota_exhausted') as err:
            self.complete()
        self.assertNotIn('private', str(err.exception.diagnostics()))

    @patch('core.pulsar_runtime.staging_provider.requests.post')
    def test_transient_timeout_retries_same_model_once_with_fresh_nonce(self, post):
        success = Mock(status_code=200)
        success.json.return_value = {'success': True, 'result': {'response': 'OK'}}
        post.side_effect = [requests.ReadTimeout(), success]
        self.assertEqual(self.complete().text, 'OK')
        self.assertEqual(post.call_count, 2)
        first, second = [json.loads(call.kwargs['data']) for call in post.call_args_list]
        self.assertNotEqual(first.pop('nonce'), second.pop('nonce'))
        self.assertEqual(first, second)
        self.assertEqual(first['model'], '@cf/google/gemma-4-26b-a4b-it')
        self.assertEqual(post.call_args.kwargs['timeout'], (4, 20))
        with self.assertRaisesRegex(PulsarProviderError, 'staging_ai_budget_exhausted'):
            self.complete()
        self.assertEqual(post.call_count, 2)

    @patch('core.pulsar_runtime.staging_provider.requests.post')
    def test_two_timeouts_stop_without_a_third_call(self, post):
        post.side_effect = requests.ReadTimeout()
        with self.assertRaisesRegex(PulsarProviderError, 'staging_cloudflare_timeout'):
            self.complete()
        self.assertEqual(post.call_count, 2)
