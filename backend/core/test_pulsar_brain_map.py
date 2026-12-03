import json
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client, TestCase, override_settings

from .brain_map_contract import validate_state
from .models import ContentItem, InteractiveLab, LabRevision, PublicPageSnapshot
from .pulsar_runtime.lab_commands import active_adapter, typed_arguments


BRAIN = '/api/labs/brain-map/controller/'
STATE = {'revision': 1, 'view': 'lateral', 'highlighted_regions': [], 'focused_region': '',
         'previous_region': '', 'show_labels': True, 'show_connections': False,
         'pathway_step': -1, 'playing': False}


class BrainMapTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_superuser('brain-owner', 'owner@example.test', 'test')
        call_command('install_brain_map', '--local-preview', verbosity=0)

    def setUp(self):
        cache.clear()
        self.session = self.client.get(BRAIN).json()['session_token']

    def ask(self, question):
        return self.client.post(BRAIN, {'session_token': self.session, 'state': STATE, 'question': question},
                                content_type='application/json')

    def observe(self, action, changes=None, status='succeeded', **overrides):
        command = action['command']
        observation = {**STATE, **(changes or {}), 'revision': command['expected_state_revision'] + 1}
        receipt = {**{field: command[field] for field in ('command_id', 'lab_id', 'session_id')},
                   'status': status, 'observed_state': observation, 'state_revision': observation['revision'],
                   'previous_state_revision': command['expected_state_revision'], **overrides}
        return self.client.post(BRAIN, {'observation_token': action['observation_token'], 'receipt': receipt},
                                content_type='application/json').json()

    def test_publication_idempotence_and_opaque_sandbox(self):
        call_command('install_brain_map', '--local-preview', verbosity=0)
        self.assertEqual(LabRevision.objects.filter(lab__slug='brain-map').count(), 1)
        self.assertIn('brain-map', [lab['slug'] for lab in self.client.get('/api/labs/').json()['labs']])
        response = self.client.get('/lab-run/brain-map/')
        self.assertIn("sandbox allow-scripts", response['Content-Security-Policy'])
        self.assertIn("connect-src 'none'", response['Content-Security-Policy'])

    @patch('core.pulsar_lab_api.configured', return_value=True)
    @patch('core.pulsar_lab_api.run_text')
    def test_model_selection_dispatch_and_receipt(self, model, configured):
        model.return_value = SimpleNamespace(provider='fake', run_id='test', text=json.dumps({
            'answer': '', 'commands': [{'command': 'highlight_region', 'arguments': {'region_id': 'frontal_lobe'}},
                                       {'command': 'focus_region', 'arguments': {'region_id': 'frontal_lobe'}}],
        }))
        action = self.ask('Show me the frontal lobe, then focus on it.').json()
        self.assertEqual(action['status'], 'accepted')
        self.assertEqual(action['command']['expected_state_revision'], 1)
        self.assertNotIn('reply', action)
        action = self.observe(action, {'highlighted_regions': ['frontal_lobe']})
        self.assertEqual(action['command']['command'], 'focus_region')
        self.assertEqual(action['command']['expected_state_revision'], 2)
        result = self.observe(action, {'focused_region': 'frontal_lobe', 'highlighted_regions': ['frontal_lobe']})
        self.assertEqual(result['status'], 'succeeded')
        self.assertIn('voluntary movement', result['reply'])
        self.assertEqual(result['receipt']['state_revision'], 3)
        model.assert_called_once()

    @patch('core.pulsar_lab_api.configured', return_value=False)
    def test_unknown_stale_and_wrong_session_never_claim_success(self, configured):
        action = self.ask('Show me the frontal lobe.').json()
        self.assertEqual(self.observe(action, status='timed_out')['status'], 'timed_out')
        self.assertEqual(self.observe(action, status='rejected')['status'], 'rejected')
        self.assertEqual(self.observe(action, session_id='wrong')['status'], 'unknown')
        self.assertEqual(self.observe(action)['status'], 'unknown')
        self.assertEqual(self.observe(action, {'highlighted_regions': ['frontal_lobe']},
                                      previous_state_revision=0)['status'], 'unknown')

    @patch('core.pulsar_lab_api.configured', return_value=False)
    def test_multilingual_deterministic_actions_and_read_only_question(self, configured):
        for question, command in (('مخچه را نشان بده', 'highlight_region'),
                                  ('Zeige den Frontallappen.', 'highlight_region'),
                                  ('Show that process step by step.', 'animate_pathway')):
            with self.subTest(question=question):
                action = self.ask(question).json()
                self.assertEqual(action['command']['command'], command)
        self.assertEqual(self.ask('What does this region do?').json()['status'], 'answered')

    @patch('core.pulsar_lab_api.configured', return_value=True)
    @patch('core.pulsar_lab_api.run_text')
    def test_read_only_request_cannot_execute_model_injection(self, model, configured):
        model.return_value = SimpleNamespace(provider='fake', run_id='test', text=json.dumps({
            'answer': 'I reset it.', 'commands': [{'command': 'reset_visualization', 'arguments': {}}],
        }))
        self.assertNotIn('command', self.ask('What does this region do?').json())
        prompt = json.loads(model.call_args.kwargs['user'])
        self.assertEqual(prompt['commands'], {})

    def test_csrf_session_isolation_and_withdrawn_publication(self):
        client = Client(enforce_csrf_checks=True)
        client.get(BRAIN)
        body = {'session_token': self.session, 'state': STATE, 'question': 'Reset the brain map.'}
        self.assertEqual(client.post(BRAIN, body, content_type='application/json').status_code, 403)
        csrf = client.cookies['csrftoken'].value
        self.assertEqual(client.post(BRAIN, body, content_type='application/json', HTTP_X_CSRFTOKEN=csrf).status_code, 400)
        self.assertEqual(self.client.get('/api/labs/nonexistent/controller/').status_code, 404)
        InteractiveLab.objects.filter(slug='brain-map').update(status='draft')
        self.assertEqual(self.client.get(BRAIN).status_code, 404)

    @override_settings(GRAVIQUEST_STAGING=True)
    def test_staging_limits_command_channel_to_authenticated_testers(self):
        self.assertEqual(self.client.get(BRAIN).status_code, 401)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(BRAIN).status_code, 200)

    def test_typed_parameters_for_every_capability(self):
        adapter = active_adapter(InteractiveLab.objects.get(slug='brain-map'))
        good = {'highlight_region': {'region_id': 'brainstem'}, 'highlight_regions': {'region_ids': ['cerebellum']},
                'focus_region': {'region_id': 'brainstem'}, 'show_labels': {'enabled': False},
                'show_connections': {'enabled': True}, 'set_view': {'view': 'visual_pathway'},
                'animate_pathway': {'mode': 'step'}}
        for command in adapter.manifest['commands']:
            self.assertEqual(typed_arguments(adapter, command, good.get(command, {})), good.get(command, {}))
        for command, args in [('highlight_regions', {'region_ids': ['brainstem', 'brainstem']}),
                              ('highlight_region', {'region_id': 'unavailable'}), ('request_host', {}),
                              ('show_labels', {'enabled': 1}), ('set_view', {'view': '/private'})]:
            with self.assertRaises(ValueError):
                typed_arguments(adapter, command, args)
        with self.assertRaises(ValueError):
            validate_state({**STATE, 'revision': True})


class PublicKnowledgeTests(TestCase):
    def setUp(self):
        cache.clear()

    @patch('core.pulsar_api.configured', return_value=True)
    @patch('core.pulsar_api.run_text')
    def test_cross_topic_retrieval_and_publication_state(self, model, configured):
        item = ContentItem.objects.create(kind='topic', status='published', slug='visual-research',
            title='Retinal circuit evidence', summary='Retinal processing uses phototransduction.')
        model.return_value = SimpleNamespace(text='Phototransduction converts light into electrical responses.',
                                             run_id='public-test', provider='fake')

        def ask():
            response = self.client.post('/api/pulsar/ask/', {
                'page': '/', 'message': 'How does phototransduction work?', 'section': '',
            }, content_type='application/json')
            self.assertEqual(response.status_code, 200)
            return json.loads(model.call_args.kwargs['user'])['Retrieved published evidence']

        self.assertIn('Retinal circuit evidence', str(ask()))
        item.status = 'draft'
        item.save()
        self.assertNotIn('Retinal circuit evidence', str(ask()))
        self.assertEqual(model.call_args.kwargs['operation'], 'answer')
        self.assertEqual(model.call_args.kwargs['max_tokens'], 540)

    @patch('core.pulsar_api.configured', return_value=True)
    @patch('core.pulsar_api.run_text')
    def test_navigation_does_not_intercept_a_scientific_question(self, model, configured):
        PublicPageSnapshot.objects.create(path='/lab', content={'observation': {'heading': 'Labs'},
                                                               'sections': []})
        model.return_value = SimpleNamespace(text='Compare visual structure and pathways.', run_id='test', provider='fake')
        response = self.client.post('/api/pulsar/ask/', {
            'page': '/lab', 'message': 'Explain why scientists use a lab to compare hypotheses.',
        }, content_type='application/json')
        self.assertEqual(response.json()['provider'], 'fake')
        self.assertEqual(json.loads(model.call_args.kwargs['user'])['Intent'], 'science')
