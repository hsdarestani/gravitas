"""Pulsar response receipts authorize feedback without writing during generation."""
import json
from time import monotonic
from uuid import uuid4

from django.core import signing
from django.http import JsonResponse
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.dateparse import parse_datetime
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .pulsar_feedback_models import PulsarFeedback
from .pulsar_runtime.observation import current, redact, safe_code

RECEIPT_SALT = 'pulsar.response-feedback.v1'
RECEIPT_AGE = 30 * 24 * 60 * 60
ISSUES = {
    'inaccurate': 'Inaccurate answer',
    'incomplete': 'Incomplete answer',
    'irrelevant': 'Did not answer the question',
    'sources': 'Missing or incorrect sources',
    'other': 'Other',
}


def _subject(user):
    if not getattr(user, 'is_authenticated', False):
        return ''
    return salted_hmac(RECEIPT_SALT, str(user.pk), algorithm='sha256').hexdigest()


def _reference_ids(rows):
    if not isinstance(rows, (list, tuple)):
        return []
    references = []
    for row in rows[:20]:
        if not isinstance(row, dict):
            continue
        key = row.get('source_id') or row.get('id')
        if type(key) is int and key > 0:
            key = str(key)
        if (isinstance(key, str) and 0 < len(key) <= 180
                and all(c.isascii() and (c.isalnum() or c in ':/_.?-') for c in key)):
            kind = safe_code(row.get('kind'), '')
            references.append(f'{kind}:{key}' if kind else key)
    return list(dict.fromkeys(references))


def response_receipt(user, *, surface, version, strategy='', result=None, run_id=None, provider='',
                     sources=(), thread_id='', public_surface=False, started=None):
    trace = current.get()
    observation = trace.row if trace else {}
    if trace:
        observation.update(feedback_version=version, feedback_strategy=strategy)
    response_id = observation.get('request_id') or uuid4().hex
    subject = _subject(user)
    context_id = salted_hmac(RECEIPT_SALT + '.context', subject + ':' + surface + ':' + thread_id,
                             algorithm='sha256').hexdigest()[:32] if thread_id else ''
    metadata = {
        'response_id': response_id,
        'run_id': safe_code(run_id or getattr(result, 'run_id', None), '')[:32],
        'public_surface': public_surface,
        'workspace_id': observation.get('workspace_id'),
        'surface': observation.get('surface') or safe_code(surface, 'unknown')[:40],
        'responded_at': timezone.now().isoformat(),
        'version': version,
        'retrieval_strategy': strategy,
        'provider': (getattr(result, 'provider', None) or provider or observation.get('provider', ''))[:120],
        'model': (getattr(result, 'model', None) or observation.get('model', ''))[:240],
        'context_id': context_id,
        'source_refs': _reference_ids(sources),
        'latency_ms': round((monotonic() - started) * 1000) if started is not None else getattr(result, 'latency_ms', None),
        'input_tokens': getattr(result, 'input_tokens', None),
        'output_tokens': getattr(result, 'output_tokens', None),
    }
    return {'response_id': response_id, 'token': signing.dumps({'subject': subject, 'metadata': metadata},
                                                             salt=RECEIPT_SALT, compress=True)}


def _error(code, status):
    return JsonResponse({'ok': False, 'error': code}, status=status)


@csrf_exempt
@require_POST
@never_cache
def response_feedback(request):
    # The signed per-response capability is mandatory even for signed-in
    # callers. A session cookie alone authorizes neither a read nor a write.
    if request.content_type != 'application/json' or len(request.body) > 8000:
        return _error('invalid_feedback', 400)
    try:
        data = json.loads(request.body)
        token = data['token']
        if not isinstance(token, str) or not 1 <= len(token) <= 6000:
            raise ValueError
        receipt = signing.loads(token, salt=RECEIPT_SALT, max_age=RECEIPT_AGE)
    except signing.SignatureExpired:
        return _error('feedback_expired', 410)
    except (signing.BadSignature, ValueError, UnicodeDecodeError, KeyError, TypeError):
        return _error('invalid_feedback', 400)
    if not constant_time_compare(receipt['subject'], _subject(request.user)):
        return _error('feedback_not_found', 404)

    metadata = receipt['metadata']
    actor_id = request.user.pk if request.user.is_authenticated else None
    response_id = metadata['response_id']
    ratings = PulsarFeedback.objects.filter(pk=response_id, user_id=actor_id)
    action = data.get('action')
    if action == 'read':
        rating = ratings.values('rating', 'issue', 'reason').first()
        return JsonResponse({'ok': True, 'feedback': rating})
    if action == 'remove':
        ratings.delete()
        return JsonResponse({'ok': True, 'feedback': None})

    rating = data.get('rating')
    issue = data.get('issue', '')
    reason = data.get('reason', '')
    if (action != 'rate' or rating not in PulsarFeedback.Rating.values
            or not isinstance(issue, str) or issue not in ('', *ISSUES)
            or not isinstance(reason, str) or len(reason) > 400
            or rating == PulsarFeedback.Rating.LIKE and (issue or reason)):
        return _error('invalid_feedback', 400)
    reason = redact(reason.strip(), 400)
    details = {'rating': rating, 'issue': issue, 'reason': reason}
    PulsarFeedback.objects.update_or_create(pk=response_id, user_id=actor_id, defaults=details, create_defaults={
        **metadata, **details, 'user_id': actor_id, 'responded_at': parse_datetime(metadata['responded_at']),
    })
    return JsonResponse({'ok': True, 'feedback': details})
