"""Measure ranked evidence separately from provider output."""
from collections import Counter
import json
from time import monotonic

from django.core.management.base import BaseCommand
from django.db import connection

from core import topic_01
from core.pulsar_public_evalset import public_questions
from core.pulsar_public_knowledge import fixed_chunks, published_labs, records, retrieve, sentence_chunks, topic_inventory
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
        parser.add_argument('--compare-segmentation', action='store_true')
        parser.add_argument('--input-usd-per-million', type=float,
                            help='Optional verified provider input rate for an estimated evidence-only cost.')


    def handle(self, *args, **options):
        questions = public_questions()
        if options['questions_only']:
            self.stdout.write(json.dumps(questions, ensure_ascii=False, indent=2))
            return
        result = compare_segmentation(options['input_usd_per_million']) if options['compare_segmentation'] else evaluate(questions)
        self.stdout.write(json.dumps(result, ensure_ascii=False, indent=2))


def evaluate(questions=None, *, source=None, chunker=fixed_chunks):
    questions = public_questions() if questions is None else questions
    if source is None:
        source = (public_pages(), topic_inventory(), published_labs())
    start = monotonic()
    evidence = tuple(records(*source, chunker=chunker))
    projection_ms = round((monotonic() - start) * 1000, 3)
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
        expected = case.get('expected_source') or EXPECTED_SOURCES.get(case['id'])
        row = {
            'id': case['id'], 'category': case['category'], 'first_hit': hits[0] if hits else None,
            'evidence': [{k: item[k] for k in ('source_id', 'revision', 'url', 'section', 'language')} for item in selected],
            'latency_ms': round((monotonic() - started) * 1000, 3),
            'evidence_bytes': sum(len(item['text'].encode('utf-8')) for item in selected),
            'evidence_concept_coverage': (sum(any(term in item['text'].casefold() for item in selected)
                                              for term in case['evidence_terms']) / len(case['evidence_terms'])
                                          if case.get('evidence_terms') else None),

        }
        if expected:
            row['expected_source'] = expected
            row['expected_source_rank'] = next((i for i, item in enumerate(selected, 1)
                                                 if (item['url'], item['section']) == expected
                                                 and item['language'] == case.get('expected_source_language', item['language'])), None)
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
        'max_ms': max(latencies, default=None), 'projection_ms': projection_ms,
        'failures_by_category': Counter(row['category'] for row in rows if not row['first_hit']),
        'cases': rows,
    }


MULTILINGUAL_CASES = (
    ('fa', 'مسیر بینایی از شبکیه تا قشر مغز را توضیح بده.', '/lab?lab=brain-map', 'visual-pathway', ('شبکیه', 'بینایی')),
    ('de', 'Erkläre die Rolle des Kleinhirns.', '/lab?lab=brain-map', 'cerebellum', ('kleinhirn',)),
    ('de', 'Wie kann ich Zitate in der Forschung überprüfen?', TOPIC_01_PAGE, 'sources', ('citation', 'sources')),
    ('fa', 'منابع این مقاله را چطور بررسی کنم؟', TOPIC_01_PAGE, 'sources', ('sources', 'reference')),
    ('de', 'Wie entstehen visuelle Signale von der Netzhaut bis zur Sehrinde?', '/lab?lab=brain-map', 'visual-pathway', ('netzhaut', 'visuell')),
    ('fa', 'مخچه چه نقشی در هماهنگی حرکت دارد؟', '/lab?lab=brain-map', 'cerebellum', ('مخچه', 'حرکتی')),
    ('de', 'Welche Lernangebote gibt es bei GraviQuest?', '/education-de', '', ('lernen', 'bildung')),
    ('fa', 'دیدگاه‌های پژوهشگران درباره استفاده از هوش مصنوعی چیست؟', TOPIC_01_PAGE, 'views', ('research', 'model')),
    ('de', 'Was hat sich im Zeitverlauf bei KI und Forschung verändert?', TOPIC_01_PAGE, 'timeline', ('research', 'model')),
    ('fa', 'ویدیوی این موضوع درباره چه چیزی است؟', TOPIC_01_PAGE, 'video', ('video', 'research')),
)


def compare_segmentation(input_rate=None):
    source = (public_pages(), topic_inventory(), published_labs())
    queries = [*public_questions(), *[
        {'id': f'localization-{i}', 'category': 'multilingual', 'language': locale, 'question': question,
         'page': url.split('?')[0], 'section': section if url == TOPIC_01_PAGE else '', 'evidence_terms': concepts,
         'expected_source': (url, section),
         **({'expected_source_language': locale} if url.startswith(('/lab?', '/education-de')) else {})}
        for i, (locale, question, url, section, concepts) in enumerate(MULTILINGUAL_CASES, 1)
    ]]
    candidates = {}
    for name, chunker in [('fixed', fixed_chunks), ('sentence_paragraph', sentence_chunks)]:
        result = evaluate(queries, source=source, chunker=chunker)
        rows = result.pop('cases')
        exact = [row for row in rows if 'expected_source_rank' in row]
        coverage = [row['evidence_concept_coverage'] for row in rows if row['evidence_concept_coverage'] is not None]
        estimates = [(row['evidence_bytes'] + 3) // 4 for row in rows]
        result.update(
            exact_source_hit_at_1=sum(row['expected_source_rank'] == 1 for row in exact) / len(exact) if exact else None,
            exact_source_hit_at_5=sum(bool(row['expected_source_rank']) for row in exact) / len(exact) if exact else None,
            evidence_concept_coverage=sum(coverage) / len(coverage) if coverage else None,
            estimated_evidence_tokens_p50=percentile(estimates, 0.5),
            estimated_evidence_tokens_p95=percentile(estimates, 0.95),
            estimated_evidence_input_cost_usd=round(sum(estimates) * input_rate / 1e6, 8) if input_rate is not None else None,
            generated_answer_completeness=None, generated_citation_accuracy=None,
            multilingual_results=[row for row in rows if row['category'] == 'multilingual'],
        )
        candidates[name] = result
    return {'method': 'Same public snapshot, ranker and questions. No provider calls. Token estimates use UTF-8 bytes / 4.',
            'input_usd_per_million': input_rate, 'variants': candidates}
