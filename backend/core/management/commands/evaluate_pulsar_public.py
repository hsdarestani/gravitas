"""Measure ranked evidence separately from provider output."""
from collections import Counter
import json
from time import monotonic

from django.core.management.base import BaseCommand
from django.db import connection

from core import topic_01
from core.pulsar_public_evalset import public_questions
from core.pulsar_public_knowledge import published_labs, records, retrieve, topic_inventory
from core.pulsar_public_pages import public_pages
from core.topic_essay_api import TOPIC_01_PAGE


# A section/URL audit is independent of the legacy keyword signal. These
# representative mappings point to published source sections, not answer text.
EXPECTED_SOURCES = {
    'page-home-1': ('/', ''),
    'page-sources-1': (TOPIC_01_PAGE, 'sources'),
    'page-viewpoints-1': (TOPIC_01_PAGE, 'views'),
    'page-timeline-1': (TOPIC_01_PAGE, 'timeline'),
    'visual-pathway-1': ('/lab?lab=brain-map', 'visual-pathway'),
    'anatomy-1': ('/lab?lab=brain-map', 'cerebellum'),
}


def percentile(values, proportion):
    ordered = sorted(values)
    if not ordered:
        return None
    index = (len(ordered) - 1) * proportion
    lower = int(index)
    return round(ordered[lower] + (ordered[min(lower + 1, len(ordered) - 1)] - ordered[lower])
                 * (index - lower), 3)


class Command(BaseCommand):
    help = 'Export the public Pulsar question bank and run provider-free retrieval checks.'

    def add_arguments(self, parser):
        parser.add_argument('--questions-only', action='store_true')

    def handle(self, *args, **options):
        questions = public_questions()
        if options['questions_only']:
            self.stdout.write(json.dumps(questions, ensure_ascii=False, indent=2))
            return
        self.stdout.write(json.dumps(evaluate(questions), ensure_ascii=False, indent=2))


def evaluate(questions=None):
    questions = public_questions() if questions is None else questions
    evidence = tuple(records(public_pages(), topic_inventory(), published_labs()))
    rows = []
    for case in questions:
        if not (case.get('evidence_terms') or case.get('expected_page')):
            continue
        started = monotonic()
        selected = retrieve(evidence, question=case['question'], history=[], page=case['page'],
                            topic=topic_01.SLUG if case['page'] == TOPIC_01_PAGE else '',
                            section=case.get('section', ''), level='', language=case.get('language', 'en'))
        hits = [
            i + 1 for i, row in enumerate(selected)
            if (case.get('expected_page') and row['url'].split('#')[0] == case['expected_page'])
            or any(term in row['text'].casefold() for term in case.get('evidence_terms', []))
        ]
        expected = EXPECTED_SOURCES.get(case['id'])
        row = {
            'id': case['id'], 'category': case['category'], 'first_hit': hits[0] if hits else None,
            'evidence': [{k: item[k] for k in ('source_id', 'revision', 'url', 'section')} for item in selected],
            'latency_ms': round((monotonic() - started) * 1000, 3),
        }
        if expected:
            row['expected_source'] = expected
            row['expected_source_rank'] = next((i for i, item in enumerate(selected, 1)
                                                 if (item['url'], item['section']) == expected), None)
        rows.append(row)
    ranks = [row['first_hit'] for row in rows if row['first_hit']]
    latencies = [row['latency_ms'] for row in rows]
    sourced = [row for row in rows if 'expected_source' in row]
    source_matches = sum(bool(row['expected_source_rank']) for row in sourced)
    return {
        'question_count': len(questions), 'categories': Counter(c['category'] for c in questions),
        'database': connection.vendor, 'records': len(evidence),
        'records_by_kind': Counter(row.kind for row in evidence),
        'indexed_destinations': sorted({row.url for row in evidence}),
        'ranked_cases': len(rows), 'cases_with_results': sum(bool(row['evidence']) for row in rows),
        'heuristic_hits': len(ranks), 'first_result_hits': ranks.count(1),
        'mrr': round(sum(1 / rank for rank in ranks) / len(rows), 4) if rows else None,
        'hit_at_1': ranks.count(1) / len(rows) if rows else None,
        'hit_at_5': len(ranks) / len(rows) if rows else None,
        'exact_source_hit_at_5': source_matches / len(sourced) if sourced else None,
        'exact_source_cases': len(sourced),
        'p50_ms': percentile(latencies, 0.5), 'p95_ms': percentile(latencies, 0.95),
        'failures_by_category': Counter(row['category'] for row in rows if not row['first_hit']),
        'cases': rows,
    }
