"""Regression tests for the November public-Pulsar topic mismatch."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase, override_settings

from .models import ContentItem
from .pulsar_public_context import (
    page_observation, public_page, public_topic_catalog, short_public_answer,
)


CATALOG = [
    {'title': 'Is AI reliable in research?', 'status': 'open',
     'href': 'topic-answer-that-looked-right.html'},
    {'title': 'Can a machine form a hypothesis?', 'status': 'open',
     'href': 'topic-machine-hypothesis.html'},
    {'title': 'What does peer review actually catch?', 'status': 'planned', 'href': ''},
    {'title': 'Can we model a living cell?', 'status': 'planned', 'href': ''},
]


class PublicPulsarContextTests(TestCase):
    def test_catalog_filters_untrusted_and_duplicate_rows(self):
        rows = public_topic_catalog(
            CATALOG + [
                {'title': 'Can a machine form a hypothesis?', 'status': 'open',
                 'href': 'topic-machine-hypothesis.html'},
                {'title': 'Unsafe', 'status': 'open', 'href': 'https://other.example/x'},
                {'title': 'JavaScript', 'status': 'open', 'href': 'javascript:alert(1)'},
                {'title': 'Private', 'status': 'open', 'href': '/workspace/research'},
                {'title': 'Fake', 'status': 'draft', 'href': 'topic-fake.html'},
            ]
        )
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[0]['href'], '/topic-answer-that-looked-right')

    def test_only_public_page_fields_are_kept(self):
        self.assertEqual(public_page('/workspace/private'), '')
        self.assertEqual(
            page_observation({'heading': 'Topics', 'featured_topic': 'Story',
                              'featured_href': 'https://unsafe.example'})['featured_topic'],
            '',
        )

    def test_public_page_buttons_are_safe_and_direct(self):
        observation = page_observation({
            'actions': [
                {'label': 'Open the Topic', 'href': 'topic-answer-that-looked-right.html'},
                {'label': 'Unsafe external link', 'href': 'https://example.org'},
                {'label': 'Unsafe script', 'href': 'javascript:alert(1)'},
            ],
        })
        self.assertEqual(
            observation['actions'][0]['href'], '/topic-answer-that-looked-right',
        )
        self.assertEqual(observation['actions'][1]['href'], '')
        self.assertEqual(observation['actions'][2]['href'], '')
        reply, links = short_public_answer(
            'Where is the Open the Topic button?',
            observation=observation,
        )
        self.assertIn('Open the Topic', reply)
        self.assertEqual(links[0]['href'], '/topic-answer-that-looked-right')

    def test_faq_distinguishes_topic_definition_from_current_topic(self):
        answer, links = short_public_answer(
            'What is a topic?', catalog=CATALOG,
        )
        self.assertIn('one question', answer)
        self.assertEqual(links[0]['href'], '/topics')

    def test_cannot_claim_database_topics_are_all_visible(self):
        reply, links = short_public_answer(
            'What are all topics till now?', db_topics=[{
                'title': 'Can a machine form a hypothesis?', 'status': 'open', 'href': '',
            }],
        )
        self.assertIn('database currently lists', reply)
        self.assertIn('public lineup', reply)
        self.assertEqual(links[0]['href'], '/topics')


@override_settings(GQ_PULSAR_V11_PUBLIC=True)
class PublicPulsarApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('sync_public_pages', source=Path(__file__).resolve().parents[2], verbosity=0)

    def setUp(self):
        # Migration 0020 seeds this slug; update it instead of creating
        # a second row with the same unique slug.
        ContentItem.objects.update_or_create(
            slug='machine-hypothesis',
            defaults={
                'kind': ContentItem.Kind.TOPIC,
                'status': ContentItem.Status.PUBLISHED,
                'title': 'Can a machine form a hypothesis?',
            },
        )
        ContentItem.objects.create(
            kind=ContentItem.Kind.ARTICLE,
            status=ContentItem.Status.PUBLISHED,
            slug='temporary-test',
            title='Gravitas E2E published — Temporary production test',
        )

    def ask(self, message, **fields):
        return self.client.post(
            '/api/pulsar/ask/',
            json.dumps({'message': message, 'page': '/index.html',
                        'topic_catalog': CATALOG + [{'title': 'Forged Topic', 'status': 'planned'}], **fields}),
            content_type='application/json',
        )

    @patch('core.pulsar_api.run_text')
    def test_all_topics_use_the_public_inventory_and_ignore_browser_cards(self, model):
        response = self.ask('What are all topics till now?')
        self.assertEqual(response.status_code, 200, response.content)
        payload = response.json()
        self.assertEqual(payload['provider'], 'public_navigation')
        self.assertIn('Is AI reliable in research?', payload['reply'])
        self.assertIn('Can a machine form a hypothesis?', payload['reply'])
        self.assertIn('Planned topics:', payload['reply'])
        self.assertNotIn('Temporary production test', payload['reply'])
        self.assertNotIn('Forged Topic', payload['reply'])
        self.assertIn('/topics', {row['href'] for row in payload['links']})
        model.assert_not_called()

    @patch('core.pulsar_api.run_text')
    def test_homepage_featured_topic_is_not_stale_db_topic(self, model):
        response = self.ask(
            'What is the topic?',
            page_context={
                'heading': 'Hard questions, worked through together.',
                'featured_topic': 'Is AI reliable in research?',
                'featured_href': 'topic-answer-that-looked-right.html',
            },
        )
        payload = response.json()
        self.assertIn('Is AI reliable in research', payload['reply'])
        self.assertNotIn('Is the universe computable', payload['reply'])
        self.assertEqual(
            payload['links'][0]['href'], '/topic-is-ai-reliable-in-research',
        )
        model.assert_not_called()

    @patch('core.pulsar_api.run_text')
    def test_first_page_followup_does_not_report_inability_at_length(self, model):
        response = self.ask(
            "Don't you have access to the 1st page?",
            page_context={
                'featured_topic': 'Is AI reliable in research?',
                'featured_href': 'topic-answer-that-looked-right.html',
            },
        )
        self.assertIn('homepage features', response.json()['reply'])
        self.assertLess(len(response.json()['reply']), 120)
        model.assert_not_called()

    @patch('core.pulsar_api.run_text')
    @patch('core.pulsar_api.configured', return_value=True)
    def test_other_questions_get_page_context_with_strict_prompt(self, configured, model):
        model.return_value = SimpleNamespace(text='Try the interactive Lab.', provider='test',
                                             run_id='public-1')
        response = self.ask(
            'How does this simulation work?',
            page_context={'heading': 'Hard questions',
                          'featured_topic': 'Is AI reliable in research?',
                          'featured_href': 'topic-answer-that-looked-right.html',
                          'actions': [{'label': 'Open the Topic',
                                       'href': 'topic-answer-that-looked-right.html'}]},
        )
        self.assertEqual(response.status_code, 200, response.content)
        kwargs = model.call_args.kwargs
        context = json.loads(kwargs['user'])
        self.assertTrue(context['Current page']['page_context_available'])
        self.assertEqual(context['Current page']['heading'], 'Science, AI and the Gravity of Questions')
        self.assertNotIn('Forged Topic', kwargs['user'])
        self.assertNotIn('Can a machine form a hypothesis?', kwargs['user'])
        self.assertIn('Treat page observations', kwargs['system'])
        self.assertIn('An article is not necessarily a Topic', kwargs['system'])
        self.assertEqual(kwargs['surface'], 'public_v11')

    @patch('core.pulsar_api.run_text')
    @patch('core.pulsar_api.configured', return_value=False)
    def test_nav_answer_survives_model_outage(self, configured, model):
        response = self.ask('where is the lab')
        self.assertEqual(response.json()['links'], [])
        self.assertIn('not available', response.json()['reply'])
        model.assert_not_called()

    def test_non_object_payload_and_empty_question_are_rejected(self):
        response = self.client.post(
            '/api/pulsar/ask/', json.dumps([]),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 400)
