"""Small explicitly budgeted public model comparison on authored test questions."""
import json
from time import monotonic

from django.conf import settings
from django.db import DatabaseError
from django.core.management.base import BaseCommand, CommandError

from core import topic_01
from core.pulsar import PulsarError
from core.pulsar_public_evalset import public_questions
from core.pulsar_public_guide import PUBLIC_SYSTEM, present_answer
from core.pulsar_public_knowledge import published_labs, records, retrieve, topic_inventory
from core.pulsar_public_pages import public_pages
from core.pulsar_runtime.production_provider import ProductionPublicCloudflare, production_budget_status
from core.topic_essay_api import TOPIC_01_PAGE


# Only the fixed public topic URL can leave the benchmark in URL Context mode.
TOPIC_URL = 'https://graviquest.com/topic-answer-that-looked-right.html'
PROFILES = ('no-context', 'manual-evidence', 'cloudflare-fast', 'cloudflare-general', 'cloudflare-deep')


class Command(BaseCommand):
    help = 'Compare eligible public providers for one fixed question. Default output is a dry run.'

    def add_arguments(self, parser):
        parser.add_argument('--case', default='reference-verification-1')
        parser.add_argument('--profile', action='append', choices=PROFILES)
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--budget-only', action='store_true')
        parser.add_argument('--reserve', type=int, default=12)
        parser.add_argument('--max-tokens', type=int, default=320)
        parser.add_argument('--public-revision', help='Verified revision of the URL and manually supplied public excerpt.')
        parser.add_argument('--manual-evidence', help='Reviewed public excerpt at that same revision.')

    def handle(self, *args, **options):
        if options['budget_only']:
            self.stdout.write(json.dumps(self._budget(), indent=2))
            return
        if not 1 <= options['max_tokens'] <= 2400 or options['reserve'] < 0:
            raise CommandError('Supply a positive output limit and a nonnegative reserve.')
        case = next((row for row in public_questions() if row['id'] == options['case']), None)
        if not case or case['page'] != TOPIC_01_PAGE:
            raise CommandError('Select a question authored against the verified public topic URL.')
        profiles = list(dict.fromkeys(options['profile'] or PROFILES[:4]))
        if not options['apply']:
            self.stdout.write(json.dumps({'question': case, 'profiles': profiles,
                                         'live_calls': len(profiles), 'public_url': TOPIC_URL}, indent=2))
            return
        budget = self._budget()
        if len(profiles) > min(budget['remaining'] - options['reserve'], budget['burst_remaining']):
            raise CommandError('The comparison would exceed the available budget or the acceptance reserve.')
        if 'manual-evidence' in profiles and not options['public_revision']:
            raise CommandError('Verify and supply the public source revision first.')
        if 'manual-evidence' in profiles and not options['manual_evidence']:
            raise CommandError('Supply a reviewed public excerpt from that revision.')
        cloudflare = ProductionPublicCloudflare()
        evidence = retrieve(records(public_pages(), topic_inventory(), published_labs()), question=case['question'],
                            history=[], page=case['page'], topic=topic_01.SLUG, section='', level='', language='en')
        allowed = {row['url']: row['title'] for row in evidence}
        rows = []
        for profile in profiles:
            started = monotonic()
            payload = {'question': case['question']}
            if profile == 'manual-evidence':
                payload['manually_supplied_public_evidence'] = options['manual_evidence'][:8000]
            if profile.startswith('cloudflare-'):
                payload['retrieved_public_evidence'] = evidence
            parameters = {'system': PUBLIC_SYSTEM, 'user': json.dumps(payload, ensure_ascii=False),
                          'temperature': 0, 'max_tokens': options['max_tokens'], 'tier': 'general'}
            try:
                if not cloudflare.configured():
                    raise CommandError('Production Workers AI is unavailable.')
                tier = profile.removeprefix('cloudflare-') if profile.startswith('cloudflare-') else 'general'
                response = cloudflare.complete(**{**parameters, 'tier': tier}, evaluation=True)
            except PulsarError as exc:
                rows.append({'profile': profile, 'status': 'provider_failure', 'error': str(exc)})
                continue
            reply, links = present_answer(response.text, allowed, case['page'])
            rows.append({'profile': profile, 'status': 'generated', 'reply': reply, 'links': links,
                         'model': response.model, 'provider': response.provider,
                         'input_tokens': response.input_tokens, 'output_tokens': response.output_tokens,
                         'estimated_cost_usd': response.estimated_cost_usd,
                         'latency_ms': round((monotonic() - started) * 1000)})
        self.stdout.write(json.dumps({
            'question': case, 'public_revision': options['public_revision'],
            'evidence': [{k: row[k] for k in ('source_id', 'revision', 'url')} for row in evidence],
            'profiles': rows,
        }, ensure_ascii=False, indent=2))

    def _budget(self):
        if not settings.GQ_PULSAR_V11_PILOT:
            raise CommandError('Live benchmark requires the production pilot to be enabled.')
        try:
            return production_budget_status()
        except DatabaseError as exc:
            raise CommandError('The production budget could not be verified.') from exc
