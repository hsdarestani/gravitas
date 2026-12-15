"""Staging-only Core Admin API for Pulsar operations."""
from datetime import datetime, time, timedelta, timezone as utc
from functools import wraps
import json
from time import monotonic

from django.conf import settings
from django.db import DatabaseError
from django.db.models import Avg, Count, Q, Sum
from django.db.models.functions import TruncDay, TruncHour
from django.http import JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from django.views.decorators.http import require_GET, require_POST

from . import topic_01
from .lab_usage_models import LabUsageEvent
from .layer_models import ActivityEvent
from .models import KnowledgeResource, PulsarMemoryEntry, PulsarRun, PulsarThread
from .platform_access import access_batch, can_view
from .platform_models import WorkspaceProfile
from .platform_runtime_v3 import _canonical_workspace, core_role
from .pulsar_observation_models import PulsarObservation
from .pulsar_feedback_api import ISSUES
from .pulsar_feedback_models import PulsarFeedback
from .pulsar_public_context import public_page
from .pulsar_public_knowledge import published_labs, records, retrieve, topic_inventory
from .pulsar_public_pages import public_pages
from .pulsar_runtime import default_harness
from .pulsar_runtime.context import _candidate_resources, _resource_text, _terms
from .pulsar_runtime.observation import CONTENT_PERMISSION, enabled, redact, retention_days
from .pulsar_runtime.production_provider import ProductionPublicCloudflare, production_budget_status
from .topic_essay_api import TOPIC_01_PAGE


SUMMARY_FIELDS = ('request_id', 'run_id', 'surface', 'status', 'started_at', 'finished_at', 'provider', 'model',
                  'error_code', 'fallback', 'latency_ms', 'retrieval_ms', 'provider_ms', 'context_chars',
                  'input_tokens', 'output_tokens', 'estimated_cost', 'capture')
ACTIVE_AGE = timedelta(minutes=5)
PERCENTILE_LIMIT = 5000


def error(code, status):
    return JsonResponse({'ok': False, 'error': code}, status=status)


def control_admin(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not enabled():
            response = error('pulsar_control_unavailable', 404)
        elif not request.user.is_authenticated:
            response = error('authentication_required', 401)
        else:
            workspace = _canonical_workspace(WorkspaceProfile.Purpose.CORE)
            if workspace is None or core_role(request.user, workspace) not in ('owner', 'admin'):
                response = error('core_admin_required', 403)
            else:
                response = view(request, workspace, *args, **kwargs)
        response['Cache-Control'] = 'private, no-store'
        response['X-Robots-Tag'] = 'noindex, nofollow'
        return response
    return wrapped


def _scoped(request, workspace):
    cutoff = timezone.now() - timedelta(days=retention_days())
    return PulsarObservation.objects.filter(started_at__gte=cutoff).filter(
        Q(public_surface=True, workspace_id__isnull=True) | Q(workspace_id=workspace.pk)
        | Q(workspace_id__isnull=True, user=request.user)
    )


def _audit(request, workspace, action, object_id, *, subject_id=None):
    ActivityEvent.objects.create(layer=ActivityEvent.Layer.CORE, actor=request.user, subject_user_id=subject_id,
                                 action=action, object_type='pulsar_control', object_id=object_id,
                                 detail={'workspace_id': workspace.pk})


def _period(params, now):
    period = params.get('period', '24h')
    if period == 'today':
        start = datetime.combine(now.date(), time.min, tzinfo=utc.utc)
    elif period in ('24h', '7d', '30d'):
        start = now - timedelta(days={'24h': 1, '7d': 7, '30d': 30}[period])
    elif period == 'custom':
        first, last = parse_date(params.get('start', '')), parse_date(params.get('end', ''))
        if not first or not last or not timedelta(0) <= last - first <= timedelta(days=30):
            raise ValueError('invalid_dates')
        start = datetime.combine(first, time.min, tzinfo=utc.utc)
        now = min(now, datetime.combine(last + timedelta(days=1), time.min, tzinfo=utc.utc))
        if start >= now:
            raise ValueError('invalid_dates')
    else:
        raise ValueError('invalid_dates')
    return start, now


def _metrics(rows):
    out = rows.aggregate(total=Count('pk'), successful=Count('pk', filter=Q(status='completed')),
                         failed=Count('pk', filter=Q(status='failed')),
                         users=Count('user_id', distinct=True), identified_requests=Count('user_id'),
                         average_ms=Avg('latency_ms'), context_chars=Avg('context_chars'),
                         retrieval_ms=Avg('retrieval_ms'), provider_ms=Avg('provider_ms'),
                         token_input_sum=Sum('input_tokens'), token_output_sum=Sum('output_tokens'),
                         cost_sum=Sum('estimated_cost'), input_samples=Count('input_tokens'),
                         output_samples=Count('output_tokens'), cost_samples=Count('estimated_cost'),
                         latency_count=Count('latency_ms'))
    out['input_tokens'] = out.pop('token_input_sum')
    out['output_tokens'] = out.pop('token_output_sum')
    out['estimated_cost'] = out.pop('cost_sum')
    terminal = out['successful'] + out['failed']
    out['success_rate'] = out['successful'] / terminal if terminal else None
    if not out['identified_requests']:
        out['users'] = None
    sample = list(rows.filter(latency_ms__isnull=False).order_by('-started_at', '-pk')
                  .values_list('latency_ms', flat=True)[:PERCENTILE_LIMIT])
    from .management.commands.report_pulsar_metrics import percentile
    out.update({f'p{q}_ms': percentile(sample, q / 100) if sample else None for q in (50, 95, 99)})
    out['latency_sample'] = len(sample)
    return out


def _groups(rows, *fields):
    return list(rows.order_by().values(*fields).annotate(total=Count('pk')).order_by('-total', *fields)[:25])


def _read_budget():
    try:
        return production_budget_status()
    except DatabaseError:
        return None


def _lab_metrics(start, end):
    return _groups(LabUsageEvent.objects.filter(received_at__gte=start, received_at__lt=end,
                   provenance='server_confirmed', kind__in=('pulsar_question', 'pulsar_answered', 'pulsar_failed',
                                                            'trial_exhausted')), 'kind')


@require_GET
@control_admin
def overview(request, workspace):
    now = timezone.now()
    try:
        start, end = _period(request.GET, now)
    except (ValueError, OverflowError):
        return error('invalid_dates', 400)
    rows = _scoped(request, workspace)
    active = rows.filter(status='running', started_at__gte=now - ACTIVE_AGE).count()
    selected = rows.filter(started_at__gte=start, started_at__lt=end)
    previous = rows.filter(started_at__gte=start - (end - start), started_at__lt=start)
    truncation = TruncHour if end - start <= timedelta(days=1) else TruncDay
    series = selected.annotate(bucket=truncation('started_at', tzinfo=utc.utc)).values('bucket').annotate(
        total=Count('pk'), failed=Count('pk', filter=Q(status='failed')), latency_ms=Avg('latency_ms'),
    ).order_by('bucket')
    return JsonResponse({'ok': True, 'start': start, 'end': end, 'metrics': _metrics(selected),
                         'previous': _metrics(previous), 'active': active, 'retention_days': retention_days(),
                         'capture_enabled': settings.GQ_PULSAR_CAPTURE_CONTENT,
                         'content_permission_granted': request.user.has_perm(CONTENT_PERMISSION),
                         'series': list(series), 'series_unit': 'hour' if truncation is TruncHour else 'day',
                         'surfaces': _groups(selected, 'surface'), 'providers': _groups(selected, 'provider', 'model'),
                         'errors': _groups(selected.exclude(error_code=''), 'error_code'),
                         'lab_events': _lab_metrics(start, end), 'budget': _read_budget()})


@require_GET
@control_admin
def requests(request, workspace):
    rows = _scoped(request, workspace)
    try:
        start, end = _period(request.GET, timezone.now())
        rows = rows.filter(started_at__gte=start, started_at__lt=end)
        cursor = request.GET.get('before', '')
        if cursor:
            stamp, key = cursor.split('|', 1)
            before = parse_datetime(stamp)
            if not before or timezone.is_naive(before) or len(key) != 32:
                raise ValueError('invalid_cursor')
            rows = rows.filter(Q(started_at__lt=before) | Q(started_at=before, pk__lt=key))
    except (ValueError, OverflowError):
        return error('invalid_filters', 400)
    lookup = request.GET.get('q', '').strip()[:100]
    if lookup:
        rows = rows.filter(Q(request_id__icontains=lookup) | Q(run_id__icontains=lookup) |
                           Q(provider__icontains=lookup) | Q(model__icontains=lookup) |
                           Q(error_code__icontains=lookup))
    for key in ('surface', 'status', 'provider'):
        if request.GET.get(key):
            rows = rows.filter(**{key: request.GET[key][:120]})
    if request.GET.get('diagnostics') == '1':
        rows = rows.filter(Q(fallback=True) | Q(status='failed') | ~Q(error_code=''))
    result = list(rows.order_by('-started_at', '-request_id').values(*SUMMARY_FIELDS)[:41])
    if len(result) > 40:
        result.pop()
        last = result[-1]
        cursor = f"{last['started_at'].isoformat()}|{last['request_id']}"
    else:
        cursor = None
    return JsonResponse({'ok': True, 'requests': result, 'next': cursor})


def _can_read_content(request, row):
    return (row['user_id'] == request.user.pk or (row['public_surface'] and row['user_id'] is None)) and request.user.has_perm(CONTENT_PERMISSION)


@require_GET
@control_admin
def request_detail(request, workspace, request_id):
    rows = _scoped(request, workspace).filter(pk=request_id)
    row = rows.values(*SUMMARY_FIELDS, 'steps', 'user_id', 'public_surface').first()
    if not row:
        return error('request_not_found', 404)
    can_inspect = _can_read_content(request, row)
    row['has_feedback_reason'] = can_inspect and PulsarFeedback.objects.filter(
        pk=request_id, user_id=row['user_id'], rating='dislike',
    ).exclude(reason='').exists()
    has_content = (can_inspect and row['capture'] in ('redacted', 'partial')
                   and rows.exclude(content={}).exists())
    if not can_inspect:
        content_state = 'restricted'
    elif has_content:
        content_state = 'available'
    elif row['status'] == 'running':
        content_state = 'pending'
    elif row['capture'] == 'metadata':
        content_state = 'metadata_only'
    else:
        content_state = 'unavailable'
    row.pop('user_id')
    row.pop('public_surface')
    return JsonResponse({'ok': True, **row, 'can_inspect_content': can_inspect, 'content_state': content_state})


@require_POST
@control_admin
def request_content(request, workspace, request_id):
    rows = _scoped(request, workspace).filter(pk=request_id)
    row = rows.values('user_id', 'public_surface', 'capture').first()
    if not row:
        return error('request_not_found', 404)
    if not _can_read_content(request, row):
        return error('content_permission_required', 403)
    _audit(request, workspace, 'pulsar_context_inspected', request_id, subject_id=row['user_id'])
    content = rows.values_list('content', flat=True).first() or {}
    reason = PulsarFeedback.objects.filter(pk=request_id, user_id=row['user_id'], rating='dislike').values_list(
        'reason', flat=True,
    ).first()
    if reason:
        content['feedback_reason'] = [reason]
    return JsonResponse({'ok': True, 'capture': row['capture'], 'content': content})


@require_GET
@control_admin
def feedback(request, workspace):
    try:
        start, end = _period(request.GET, timezone.now())
    except (ValueError, OverflowError):
        return error('invalid_dates', 400)
    cutoff = timezone.now() - timedelta(days=retention_days())
    ratings = PulsarFeedback.objects.filter(responded_at__gte=max(start, cutoff), responded_at__lt=end).filter(
        Q(public_surface=True, workspace_id__isnull=True) | Q(workspace_id=workspace.pk)
        | Q(workspace_id__isnull=True, user=request.user)
    )
    observations = _scoped(request, workspace).filter(
        finished_at__gte=start, finished_at__lt=end, status='completed',
    ).exclude(feedback_version='')
    for field, trace_field in {'surface': 'surface', 'provider': 'provider', 'model': 'model',
                               'version': 'feedback_version', 'retrieval_strategy': 'feedback_strategy'}.items():
        value = request.GET.get(field, '').strip()[:240]
        if value:
            ratings = ratings.filter(**{field: value})
            observations = observations.filter(**{trace_field: value})
    counts = {'rated': Count('pk'), 'likes': Count('pk', filter=Q(rating='like')),
              'dislikes': Count('pk', filter=Q(rating='dislike'))}
    metrics = ratings.aggregate(**counts)
    responses = observations.count()
    rated_observed = ratings.filter(response_id__in=observations.order_by().values('pk')).count()
    metrics.update(observed_responses=responses, positive_rate=metrics['likes'] / metrics['rated'] if metrics['rated'] else None,
                   observed_feedback_rate=rated_observed / responses if responses else None)
    truncation = TruncHour if end - start <= timedelta(days=1) else TruncDay
    series = ratings.annotate(bucket=truncation('responded_at', tzinfo=utc.utc)).values('bucket').annotate(
        **counts,
    ).order_by('bucket')

    def group(*fields):
        return list(ratings.order_by().values(*fields).annotate(**counts).order_by('-rated', *fields)[:25])

    negative = list(ratings.filter(rating='dislike').order_by('-rated_at', '-pk').values(
        'response_id', 'rated_at', 'surface', 'provider', 'model', 'version', 'issue',
    )[:30])
    observation_ids = set(_scoped(request, workspace).filter(pk__in=[row['response_id'] for row in negative])
                          .values_list('pk', flat=True))
    for row in negative:
        row['can_inspect'] = row['response_id'] in observation_ids
    return JsonResponse({
        'ok': True, 'start': start, 'end': end, 'metrics': metrics, 'series': list(series),
        'models': group('provider', 'model', 'version'), 'strategies': group('retrieval_strategy'),
        'issues': _groups(ratings.filter(rating='dislike').exclude(issue=''), 'issue'), 'issue_labels': ISSUES,
        'recent_negative': negative, 'retention_days': retention_days(),
    })


def public_records():
    return records(public_pages(), topic_inventory(), published_labs())


@require_GET
@control_admin
def knowledge(request, workspace):
    query = request.GET.get('q', '').strip()[:400]
    kind = request.GET.get('kind', '')[:20]
    if kind == 'workspace':
        return _workspace_knowledge(request, workspace, query)
    sources = list(public_records())
    if kind:
        sources = [item for item in sources if item.kind == kind]
    if query and request.GET.get('mode') == 'search':
        page = public_page(request.GET.get('page', '/'))
        section = request.GET.get('section', '')[:90]
        language = request.GET.get('language', 'en')[:12]
        started = monotonic()
        result = retrieve(sources, question=query, history=[], page=page, section=section, level='',
                          topic=topic_01.SLUG if page == TOPIC_01_PAGE else '', language=language,
                          limit=10, with_scores=True)
        return JsonResponse({'ok': True, 'sources': result, 'latency_ms': round((monotonic() - started) * 1000, 3)})
    if query:
        folded = query.casefold()
        sources = [item for item in sources if folded in f'{item.title} {item.url} {item.source_id}'.casefold()]
    try:
        page_index = max(0, min(10_000, int(request.GET.get('offset', 0))))
    except ValueError:
        return error('invalid_offset', 400)
    from collections import Counter
    from dataclasses import asdict
    duplicate_counts = Counter(item.checksum for item in sources)
    entries = [{**asdict(item), 'duplicate_count': duplicate_counts[item.checksum]}
               for item in sources[page_index:page_index+30]]
    return JsonResponse({'ok': True, 'sources': entries, 'count': len(sources),
                         'next': page_index + 30 if page_index + 30 < len(sources) else None,
                         'other_sources': [{'kind': 'Forum', 'availability': 'On demand for an active public thread'},
                                           {'kind': 'Workspace', 'availability': 'Live object ACLs and tool-specific retrieval'}]})



def _workspace_resources(workspace):
    research = _canonical_workspace(WorkspaceProfile.Purpose.RESEARCH, workspace.organization)
    ids = [workspace.pk, research.pk] if research else [workspace.pk]
    return KnowledgeResource.objects.filter(workspace_id__in=ids).select_related('workspace', 'project', 'pulsar_semantic_embedding')


def _workspace_knowledge(request, workspace, query):
    rows = _workspace_resources(workspace)
    mode = request.GET.get('mode')
    started = monotonic()
    try:
        offset = max(0, min(10_000, int(request.GET.get('offset', 0))))
    except ValueError:
        return error('invalid_offset', 400)
    if query and mode == 'search':
        candidates = _candidate_resources(rows, query, limit=120)
        if candidates and not hasattr(candidates[0], '_pulsar_rank'):
            terms = _terms(query)
            candidates = [item for item in candidates if any(
                term in f'{item.title} {_resource_text(item)}'.casefold() for term in terms)]
    else:
        if query:
            rows = rows.filter(title__icontains=query)
        candidates = list(rows.order_by('-updated_at', '-pk')[offset:offset+61])
    with access_batch(request.user, candidates):
        visible = [item for item in candidates if can_view(request.user, item)]
    sources = []
    for item in visible[:60]:
        embedding = getattr(item, 'pulsar_semantic_embedding', None)
        sources.append({'source_id': 'workspace:' + str(item.pk), 'entry_id': item.pk,
                        'kind': item.kind, 'title': redact(item.title, 240), 'url': '', 'language': None,
                        'publication': item.ingestion_status, 'revision': item.updated_at.isoformat(),
                        'checksum': item.checksum or None, 'updated': item.updated_at.isoformat(),
                        'indexed_at': embedding.indexed_at.isoformat() if embedding else None,
                        'score': getattr(item, '_pulsar_rank', None), 'retrieval_eligible': bool(_resource_text(item))})
    return JsonResponse({'ok': True, 'sources': sources, 'can_inspect_content': request.user.has_perm(CONTENT_PERMISSION),
                         'next': offset+60 if len(candidates)>60 and mode != 'search' else None,
                         'latency_ms': round((monotonic() - started) * 1000, 3) if query and mode == 'search' else None})


@require_POST
@control_admin
def knowledge_content(request, workspace, entry_id):
    if not request.user.has_perm(CONTENT_PERMISSION):
        return error('content_permission_required', 403)
    item = _workspace_resources(workspace).filter(pk=entry_id).first()
    if item is None or not can_view(request.user, item):
        return error('knowledge_not_found', 404)
    _audit(request, workspace, 'pulsar_knowledge_inspected', str(entry_id))
    return JsonResponse({'ok': True, 'content': redact(_resource_text(item), 8000)})


@require_GET
@control_admin
def providers(request, workspace):
    rows = _scoped(request, workspace)
    try:
        start, end = _period(request.GET, timezone.now())
    except (ValueError, OverflowError):
        return error('invalid_dates', 400)
    rows = rows.filter(started_at__gte=start, started_at__lt=end).exclude(provider='')
    gateway = ProductionPublicCloudflare()
    budget = _read_budget()
    usage = rows.order_by().values('provider', 'model').annotate(
        requests=Count('pk'), successful=Count('pk', filter=Q(status='completed')),
        failed=Count('pk', filter=Q(status='failed')), fallback=Count('pk', filter=Q(fallback=True)),
        average_ms=Avg('provider_ms'), input_tokens=Sum('input_tokens'), output_tokens=Sum('output_tokens'),
        estimated_cost=Sum('estimated_cost')).order_by('-requests', 'provider', 'model')[:40]
    return JsonResponse({'ok': True, 'providers': default_harness.models.status(), 'usage': list(usage),
                         'gateway': {'provider': gateway.name, 'configured': gateway.configured(),
                                     'tiers': settings.GQ_PULSAR_CF_MODELS, 'connect_timeout_seconds': 8,
                                     'read_timeout_seconds': max(15, settings.CLOUDFLARE_AI_TIMEOUT),
                                     'burst_limit': settings.GQ_PULSAR_BURST_CALLS, 'budget': budget,
                                     'daily_limit': settings.GQ_PULSAR_DAILY_CALLS}})


def _memory_scope(request, workspace):
    return PulsarMemoryEntry.objects.filter(user=request.user).filter(
        Q(scope__workspace_id=str(workspace.pk)) | Q(scope__workspace_id__isnull=True))


@require_GET
@control_admin
def memory(request, workspace):
    memories = list(_memory_scope(request, workspace).values('id', 'kind', 'is_active', 'expires_at',
                    'updated_at', 'source_kind', 'scope')[:40])
    # Thread state may contain multiple workspaces. Only return non-content cross-turn metadata.
    threads = list(PulsarThread.objects.filter(user=request.user).values('id', 'current_surface', 'status',
                   'current_skill', 'updated_at', 'last_run_at')[:40])
    return JsonResponse({'ok': True, 'threads': threads, 'memories': memories,
                         'can_inspect_content': request.user.has_perm(CONTENT_PERMISSION)})


@require_POST
@control_admin
def memory_content(request, workspace, entry_id):
    if not request.user.has_perm(CONTENT_PERMISSION):
        return error('content_permission_required', 403)
    entry = _memory_scope(request, workspace).filter(pk=entry_id).values('content').first()
    if entry is None:
        return error('memory_not_found', 404)
    _audit(request, workspace, 'pulsar_memory_inspected', str(entry_id), subject_id=request.user.pk)
    return JsonResponse({'ok': True, 'content': redact(entry['content'], 12_000)})


@require_GET
@control_admin
def thread(request, workspace, thread_id):
    records = PulsarRun.objects.filter(user=request.user, thread_id=thread_id, thread__user=request.user).filter(
        Q(state__workspace_id=workspace.pk) | Q(state__workspace_id=str(workspace.pk)) | Q(state__workspace_id__isnull=True))
    return JsonResponse({'ok': True, 'turns': list(records.values('run_id', 'status', 'surface', 'provider',
                         'model_name', 'created_at')[:40])})


LIVE_PERMISSION = 'core.run_pulsar_live_evaluation'
STRATEGIES = ('no_context', 'current_page', 'retrieved_knowledge', 'conversation_history', 'memory_enhanced', 'combined')
BENCHMARK_ACTIONS = ('pulsar_offline_evaluated', 'pulsar_live_evaluated')


def _evaluation_history(request, workspace):
    return ActivityEvent.objects.filter(action__in=BENCHMARK_ACTIONS, layer=ActivityEvent.Layer.CORE,
                                        object_type='pulsar_control', detail__workspace_id=workspace.pk)


@require_GET
@control_admin
def evaluation(request, workspace):
    from .pulsar_public_evalset import public_questions

    history = list(_evaluation_history(request, workspace).values('action', 'created_at', 'detail')[:15])
    return JsonResponse({'ok': True, 'strategies': STRATEGIES, 'cases': public_questions(),
                         'history': history, 'can_run_live': request.user.has_perm(LIVE_PERMISSION)})


@require_POST
@control_admin
def run_evaluation(request, workspace):
    from django.core.cache import cache
    from .management.commands.evaluate_pulsar_public import evaluate

    if len(request.body) > 2000:
        return error('invalid_evaluation', 400)
    try:
        data = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        return error('invalid_evaluation', 400)
    if not isinstance(data, dict):
        return error('invalid_evaluation', 400)
    live = data.get('mode') == 'live'
    if live and not request.user.has_perm(LIVE_PERMISSION):
        return error('live_evaluation_permission_required', 403)
    if live and data.get('confirmed') is not True:
        return error('live_evaluation_confirmation_required', 400)
    # Concurrent requests from the same operator cannot stampede retrieval or double spend model calls.
    if not cache.add(f'pulsar-control-evaluation:{request.user.pk}:{live}', 1, 60 if live else 10):
        return error('evaluation_cooldown', 429)
    if live:
        output = _live_evaluation(data, request.user)
        if isinstance(output, JsonResponse):
            return output
    else:
        output = evaluate()
        previous = _evaluation_history(request, workspace).filter(action='pulsar_offline_evaluated').first()
        if (previous and output['mrr'] is not None and previous.detail.get('mrr') is not None
                and previous.detail.get('ranked_cases') == output['ranked_cases']):
            output['mrr_delta'] = round(output['mrr'] - previous.detail['mrr'], 4)
    stored = {k: v for k, v in output.items() if k != 'cases'}
    ActivityEvent.objects.create(layer=ActivityEvent.Layer.CORE, actor=request.user,
                                 action=BENCHMARK_ACTIONS[int(live)], object_type='pulsar_control',
                                 detail={'workspace_id': workspace.pk, **stored})
    return JsonResponse({'ok': True, 'result': output})


def _live_evaluation(data, actor):
    from .pulsar_public_evalset import public_questions
    from .pulsar_public_guide import PUBLIC_SYSTEM, present_answer
    from .pulsar_runtime.errors import PulsarProviderError
    from .pulsar_runtime.observation import observing

    case = next((row for row in public_questions() if row['id'] == data.get('case')), None)
    strategy = data.get('strategy')
    tiers = data.get('tiers', ['general'])
    if (case is None or strategy not in STRATEGIES or not isinstance(tiers, list) or not 1 <= len(tiers) <= 2
            or any(tier not in ('fast', 'general', 'deep') for tier in tiers) or len(tiers) != len(set(tiers))):
        return error('invalid_evaluation', 400)
    gateway = ProductionPublicCloudflare()
    if not gateway.configured():
        return error('production_provider_unavailable', 503)
    budget = _read_budget()
    if budget is None:
        return error('production_budget_unavailable', 503)
    if min(budget['remaining'] - 12, budget['burst_remaining']) < len(tiers):
        return error('evaluation_budget_reserved', 429)

    page = case['page']
    question = case['question']
    payload = {'question': question}
    evidence = []
    if strategy in ('current_page', 'combined'):
        sections = public_pages().get(page, {}).get('sections', [])
        payload['current_page'] = [{'title': item['title'], 'text': item['text'][:600]} for item in sections[:4]]
    if strategy in ('retrieved_knowledge', 'combined'):
        evidence = retrieve(public_records(), question=question, history=[], page=page, section=case.get('section', ''),
                            language=case.get('language', 'en'), level='', topic=topic_01.SLUG if page == TOPIC_01_PAGE else '')
        payload['retrieved_published_evidence'] = evidence
    if strategy in ('conversation_history', 'combined'):
        payload['synthetic_history'] = [{'role': 'user', 'content': 'Help me understand the evidence and where it is published.'}]
    if strategy in ('memory_enhanced', 'combined'):
        payload['synthetic_memory'] = ['The evaluator prefers primary sources and explicit uncertainty.']
    prompt = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    import hashlib
    replies = []
    for tier in tiers:
        with observing('evaluation', actor=actor) as trace:
            try:
                response = gateway.complete(system=PUBLIC_SYSTEM, user=prompt, max_tokens=320, temperature=0, tier=tier, evaluation=True)
            except PulsarProviderError as exc:
                if trace:
                    trace.failure(exc)
                    trace.row['outcome'] = 'failed'
                replies.append({'tier': tier, **exc.diagnostics()})
                break
            allowed = {item['url']: item['title'] for item in evidence}
            answer, links = present_answer(response.text, allowed, page)
            if trace:
                trace.row.update(provider_ms=response.latency_ms, input_tokens=response.input_tokens or None,
                                 output_tokens=response.output_tokens or None, estimated_cost=response.estimated_cost_usd or None)
                trace.step('response', status='validated' if answer else 'empty_response')
                trace.private('response', answer)
            replies.append({'tier': tier, 'provider': response.provider, 'model': response.model,
                            'latency_ms': response.latency_ms, 'input_tokens': response.input_tokens or None,
                            'output_tokens': response.output_tokens or None, 'answer': redact(answer, 2500), 'links': links})
    return {'case': case['id'], 'strategy': strategy, 'input_sha256': hashlib.sha256(prompt.encode()).hexdigest(),
            'sources': [item['source_id'] for item in evidence], 'results': replies}
