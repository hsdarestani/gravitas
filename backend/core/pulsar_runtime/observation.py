"""Request-local trace capture and a bounded, best-effort Django projection."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import timedelta
from functools import wraps
import json
import logging
import queue
import re
from threading import Lock, Thread
from time import monotonic
from uuid import uuid4

from django.conf import settings
from django.db import close_old_connections, connections, transaction
from django.utils import timezone

from .errors import PulsarError, PulsarProviderError

logger = logging.getLogger('core.pulsar')
current = ContextVar('pulsar_observation', default=None)
_PENDING = queue.Queue(maxsize=256)
_LOCK = Lock()
_worker = None
_last_drop = float('-inf')
_STEPS = ('input', 'intent', 'assembly', 'retrieval', 'selection', 'routing', 'inference', 'tools', 'response')
_MAX_CONTENT = 48_000
_MAX_ROWS = 20_000
_SECRET = re.compile(
    r'-----BEGIN [^-\n]*PRIVATE KEY-----[\s\S]*?(?:-----END [^-\n]*PRIVATE KEY-----|\Z)'
    r'|\b(?:Bearer\s+|sk-(?:proj-)?|gh[pousr]_|github_pat_|AKIA)[A-Za-z0-9._~+/-]{8,}=?'
    r'|(\b[\w.-]{0,40}(?:token|password|secret|signature|api[_-]?key|authorization|cookie)[\w.-]{0,40}["\']?\s*[:=]\s*)'
    r'(?:"(?:\\.|[^"\\])*"|\'[^\']*\'|[^\s,;&}\]]+)'
    r'|\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b', re.I,
)


def enabled():
    return getattr(settings, 'GRAVIQUEST_STAGING', False) and getattr(settings, 'GQ_PULSAR_OBSERVATIONS', False)


def retention_days():
    try:
        return max(1, min(30, int(getattr(settings, 'GQ_PULSAR_RETENTION_DAYS', 7))))
    except (ValueError, TypeError):
        return 7


def safe_code(value, default='runtime_failure'):
    return value if isinstance(value, str) and re.fullmatch(r'[a-zA-Z0-9_.-]{1,100}', value) else default


def redact(value, limit):
    # Redact before slicing so a secret split at the capture boundary is removed.
    if limit <= 0:
        return ''
    return _SECRET.sub(lambda match: (match[1] or '') + '[redacted]', value[:limit + 2048])[:limit]


def prune_observations(model):
    cutoff = timezone.now() - timedelta(days=retention_days())
    ids = list(model.objects.filter(started_at__lt=cutoff).order_by('started_at').values_list('pk', flat=True)[:500])
    if not ids:
        ids = list(model.objects.order_by('-started_at', '-pk').values_list('pk', flat=True)[_MAX_ROWS:_MAX_ROWS+500])
    if ids:
        model.objects.filter(pk__in=ids).delete()


def _writer():
    from core.pulsar_observation_models import PulsarObservation

    last_prune = float('-inf')
    while True:
        row = _PENDING.get()
        try:
            close_old_connections()
            request_id = row.pop('request_id')
            if 'lab_receipt' in row:
                _apply_receipt(PulsarObservation, request_id, row)
            else:
                PulsarObservation.objects.update_or_create(request_id=request_id, defaults=row)
            if monotonic() - last_prune >= 60:
                prune_observations(PulsarObservation)
                last_prune = monotonic()
        except Exception as exc:
            logger.warning('pulsar_observation_write_failed type=%s', type(exc).__name__)
        finally:
            connections.close_all()
            _PENDING.task_done()


def enqueue(row):
    global _worker, _last_drop
    try:
        _PENDING.put_nowait(row)
    except queue.Full:
        if monotonic() - _last_drop > 60:
            _last_drop = monotonic()
            logger.warning('pulsar_observation_queue_full')
        return
    if _worker is None:
        with _LOCK:
            if _worker is None:
                worker = Thread(target=_writer, name='pulsar-observation', daemon=True)
                try:
                    worker.start()
                except RuntimeError:
                    logger.warning('pulsar_observation_worker_unavailable')
                else:
                    _worker = worker


class Observation:
    def __init__(self, surface, *, actor=None, workspace_id=None, public_surface=False):
        self.started = monotonic()
        self.row = {
            'request_id': uuid4().hex, 'surface': safe_code(surface, 'unknown')[:40],
            'public_surface': public_surface,
            'user_id': actor.pk if getattr(actor, 'is_authenticated', False) else None,
            'workspace_id': workspace_id if type(workspace_id) is int and workspace_id > 0 else None,
            'started_at': timezone.now(), 'status': 'running',
        }
        self.steps = {}
        self.content = {}
        self.remaining = _MAX_CONTENT
        self.capture = getattr(settings, 'GQ_PULSAR_CAPTURE_CONTENT', False) and surface != 'forum_moderation'
        self.partial = False

    def start(self):
        enqueue(dict(self.row))

    def step(self, key, *, started=None, status='recorded', **details):
        if key not in _STEPS:
            return
        events = self.steps.setdefault(key, [])
        if len(events) >= 16:
            self.partial = True
            return
        duration = details.pop('duration_ms', elapsed(started))
        events.append({'status': status, 'duration_ms': duration, **details})

    def private(self, key, value):
        if not self.capture or not isinstance(value, str):
            return
        cleaned = redact(value, min(self.remaining, 24_000))
        self.partial |= len(cleaned) < len(value) or '[redacted]' in cleaned
        if cleaned:
            self.content.setdefault(key, []).append(cleaned)
            self.remaining -= len(cleaned)

    def failure(self, exc):
        cause = exc
        for _ in range(8):
            if isinstance(cause, PulsarProviderError) or not cause.__cause__:
                break
            cause = cause.__cause__
        code = safe_code(getattr(cause, 'code', None) or (cause.args[0] if isinstance(cause, PulsarError) and cause.args else None), type(cause).__name__)
        self.row['error_code'] = code
        return code

    def finish(self, status):
        self.row.update(status=status, finished_at=timezone.now(), latency_ms=elapsed(self.started),
                        capture=('metadata' if not self.capture else 'partial' if self.partial
                                 else 'redacted' if self.content else 'unavailable'),
                        steps=self.steps, content=self.content)
        enqueue(self.row)


def elapsed(start):
    return round((monotonic() - start) * 1000, 3) if start is not None else None


@contextmanager
def observing(surface, *, actor=None, workspace_id=None, public_surface=False):
    parent = current.get()
    if parent is not None or not enabled():
        yield parent
        return
    trace = Observation(surface, actor=actor, workspace_id=workspace_id, public_surface=public_surface)
    token = current.set(trace)
    trace.start()
    try:
        yield trace
    except Exception as exc:
        trace.failure(exc)
        trace.finish('failed')
        raise
    else:
        trace.finish(trace.row.pop('outcome', 'completed'))
    finally:
        current.reset(token)


def observe_view(surface, *, feedback=False):
    """Record the validated HTTP outcome, including deterministic responses."""
    def decorate(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            started = monotonic()
            with observing(surface, actor=request.user, public_surface=True) as trace:
                response = view(request, *args, **kwargs)
                if trace is None and not feedback:
                    return response
                payload = None
                if response.get('Content-Type', '').startswith('application/json'):
                    try:
                        payload = json.loads(response.content)
                    except (ValueError, UnicodeDecodeError):
                        pass
                if trace is not None:
                    response['X-Pulsar-Request-ID'] = trace.row['request_id']
                    if isinstance(payload, dict):
                        trace.row.setdefault('provider', safe_code(payload.get('provider'), ''))
                        response_run = payload.get('run_id')
                        if isinstance(response_run, str) and re.fullmatch(r'[a-f0-9]{32}', response_run):
                            trace.row['run_id'] = response_run
                        err = payload.get('error')
                        if err:
                            trace.row['error_code'] = safe_code(err)
                        trace.private('response', payload.get('reply'))
                        trace.step('response', status='failed' if response.status_code >= 400 else 'recorded',
                                   http_status=response.status_code, result=safe_code(payload.get('status'), None))
                    if response.status_code >= 400:
                        trace.row['outcome'] = 'failed'
                if (feedback and response.status_code == 200 and isinstance(payload, dict) and payload.get('ok')
                        and payload.get('reply') and payload.get('provider') != 'public_context_missing'):
                    from core.pulsar_feedback_api import response_receipt

                    payload['feedback_receipt'] = response_receipt(
                        request.user, surface=surface, version=payload['version'], provider=payload.get('provider', ''),
                        public_surface=True, started=started, **getattr(request, '_public_feedback', {}),
                    )
                    response.content = json.dumps(payload)
                    response['Cache-Control'] = 'private, no-store'
                return response
        return wrapped
    return decorate


def observe_harness(method):
    @wraps(method)
    def wrapped(self, **kwargs):
        with observing(kwargs.get('surface', 'unknown'), actor=kwargs.get('actor'),
                       workspace_id=kwargs.get('workspace_id')) as trace:
            if trace and not trace.steps.get('input'):
                trace.step('input', status='recorded', locale=safe_code(kwargs.get('locale'), None))
                trace.private('question', (kwargs.get('metadata') or {}).get('turn_input'))
            return method(self, **kwargs)
    return wrapped


def observe_agent(method):
    @wraps(method)
    def wrapped(self, actor, message, **kwargs):
        surface = kwargs.get('surface', 'core')
        feedback = kwargs.pop('feedback_receipt', False)
        started = monotonic()
        workspace_id = None
        if enabled() and getattr(actor, 'is_authenticated', False) and surface in ('core', 'workspace', 'telegram'):
            from core.platform_models import WorkspaceProfile
            from core.platform_runtime_v3 import _canonical_workspace, core_access

            core = _canonical_workspace(WorkspaceProfile.Purpose.CORE)
            if core and core_access(actor, core):
                workspace_id = core.pk
        with observing(surface, actor=actor, workspace_id=workspace_id) as trace:
            if trace:
                trace.step('input', confirm=bool(kwargs.get('confirm')), cancel=bool(kwargs.get('cancel')))
                trace.private('question', message)
            result = method(self, actor, message, **kwargs)
            if trace:
                trace.step('response', status=safe_code(result.status), run_id=result.run_id)
                trace.private('response', result.reply)
                trace.row['outcome'] = {'cancelled': 'cancelled', 'failed': 'failed',
                                        'approval_required': 'waiting'}.get(result.status, 'completed')
            if feedback and result.status == 'completed' and result.reply and result.run_id:
                from core.pulsar_feedback_api import response_receipt

                result.feedback_receipt = response_receipt(
                    actor, surface=surface, version='pulsar-runtime-v1', result=result.model_result,
                    run_id=result.run_id, strategy='agent-tools' if result.tool else '',
                    sources=result.sources, thread_id=kwargs.get('thread_id') or '', started=started,
                )
            return result
    return wrapped


def dispatch(provider, model, system, user, max_tokens, *, temperature):
    """Record model-facing text at the adapter boundary, with no transport headers."""
    trace = current.get()
    if trace is None:
        return
    trace.row.update(provider=provider, model=model, context_chars=len(str(system)) + len(str(user)))
    trace.step('inference', status='dispatch_attempted', provider=provider, model=model,
               run_id=trace.row.get('run_id'), max_output_tokens=max_tokens, temperature=temperature,
               context_chars=trace.row['context_chars'])
    trace.private('dispatched_system', str(system))
    trace.private('dispatched_user', str(user))


def record_lab_receipt(request_id, *, status, command, state_revision, response=None):
    if not enabled() or not isinstance(request_id, str) or not re.fullmatch(r'[a-f0-9]{32}', request_id):
        return
    enqueue({'request_id': request_id, 'lab_receipt': {'status': safe_code(status),
              'command': safe_code(command), 'state_revision': state_revision},
              'response': redact(response, 1500) if isinstance(response, str)
                          and getattr(settings, 'GQ_PULSAR_CAPTURE_CONTENT', False) else None})


def _apply_receipt(model, request_id, row):
    with transaction.atomic():
        target = model.objects.select_for_update().filter(pk=request_id, surface='lab_controller').first()
        if target is None:
            return
        events = target.steps.setdefault('tools', [])
        detail = row['lab_receipt']
        if detail in events or len(events) >= 16:
            return
        events.append(detail)
        status = detail['status']
        if status not in ('succeeded', 'step_succeeded'):
            target.error_code = 'lab_receipt_' + status
            target.status = 'failed'
        elif status == 'succeeded':
            target.status = 'completed'
        if status != 'step_succeeded':
            target.steps.setdefault('response', []).append({'status': status})
        if row['response'] and target.capture in ('redacted', 'partial'):
            target.content.setdefault('response', []).append(row['response'])
        target.save(update_fields=['steps', 'status', 'content', 'error_code'])
