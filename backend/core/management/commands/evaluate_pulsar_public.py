"""Measure ranked evidence separately from provider output."""
from collections import Counter
import json
from time import monotonic

from django.core.management.base import BaseCommand

from core import topic_01
from core.models import PublicPageSnapshot
from core.pulsar_public_evalset import public_questions
from core.pulsar_public_knowledge import published_labs, records, retrieve, topic_inventory
from core.topic_essay_api import TOPIC_01_PAGE


class Command(BaseCommand):
    help = 'Export the public Pulsar question bank and run provider-free retrieval checks.'

    def add_arguments(self, parser):
        parser.add_argument('--questions-only', action='store_true')

    def handle(self, *args, **options):
        questions = public_questions()
        if options['questions_only']:
            self.stdout.write(json.dumps(questions, ensure_ascii=False, indent=2))
            return
        pages = dict(PublicPageSnapshot.objects.values_list('path', 'content'))
        current = topic_01.snapshot()
        if current:
            pages[TOPIC_01_PAGE] = current
        evidence = tuple(records(pages, topic_inventory(), published_labs()))
        rows = []
        for case in questions:
            if not (case.get('evidence_terms') or case.get('expected_page')):
                continue  # These cases have workflow or human-review expectations.
            started = monotonic()
            selected = retrieve(evidence, question=case['question'], history=[], page=case['page'],
                                topic=topic_01.SLUG if case['page'] == TOPIC_01_PAGE else '',
                                section=case.get('section', ''), level='', language='en')
            hits = [
                i + 1 for i, row in enumerate(selected)
                if (case.get('expected_page') and row['url'].split('#')[0] == case['expected_page'])
                or any(term in row['text'].casefold() for term in case.get('evidence_terms', []))
            ]
            rows.append({'id': case['id'], 'first_hit': hits[0] if hits else None,
                         'evidence': [{k: row[k] for k in ('source_id', 'revision', 'url')} for row in selected],
                         'latency_ms': round((monotonic() - started) * 1000, 2)})
        self.stdout.write(json.dumps({
            'question_count': len(questions), 'categories': Counter(c['category'] for c in questions),
            'records': len(evidence), 'ranked_cases': len(rows),
            'heuristic_hits': sum(row['first_hit'] is not None for row in rows), 'cases': rows,
        }, ensure_ascii=False, indent=2))
