"""Signed Nextcloud Notes event ingress for Idea Bank synchronization."""

import hashlib
import hmac
import json
import time
import uuid
from datetime import datetime

from django.conf import settings
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .studio_idea_sync import IdeaSyncError, record_remote_event

MAX_EVENT_BYTES = 65536


def _error(code, status):
    return JsonResponse({'ok': False, 'error': code}, status=status)


@csrf_exempt
@require_POST
def nextcloud_idea_event(request):
    from .studio_note_sync import _local_instance
    if not _local_instance():
        return _error('event_receiver_not_configured', 503)
    secret = str(getattr(settings, 'GRAVITAS_NEXTCLOUD_EVENT_SECRET', '') or '')
    if len(secret) < 64:
        return _error('event_receiver_not_configured', 503)
    raw = request.body
    if not raw or len(raw) > MAX_EVENT_BYTES:
        return _error('invalid_event_body', 400)
    timestamp = request.headers.get('X-Gravitas-Timestamp', '')
    signature = request.headers.get('X-Gravitas-Signature', '')
    if not timestamp.isascii() or not timestamp.isdigit() or len(timestamp) > 12:
        return _error('invalid_event_timestamp', 401)
    sent_at = int(timestamp)
    if abs(int(time.time()) - sent_at) > 300:
        return _error('expired_event', 401)
    expected = 'sha256=' + hmac.new(
        secret.encode(), timestamp.encode('ascii') + b'.' + raw, hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected, signature):
        return _error('invalid_event_signature', 401)
    try:
        payload = json.loads(raw)
        event_id = uuid.UUID(str(payload['event_id']))
        header_id = request.headers.get('X-Gravitas-Event-Id')
        if header_id and uuid.UUID(header_id) != event_id:
            raise ValueError('event_id_header_mismatch')
        event_type = str(payload.get('event_type') or 'changed')
        if event_type not in {'created', 'written', 'touched', 'deleted', 'renamed', 'copied', 'changed'}:
            raise ValueError('event_scope_mismatch')
        if payload.get('file_id') is None and not payload.get('shared_id'):
            raise ValueError('event_identity_missing')
        if 'note' in payload:
            raise ValueError('metadata_only')
        if payload.get('file_id') is not None:
            from .nextcloud_notes import native_file_id
            native_file_id(payload['file_id'])
        if payload.get('shared_id'):
            uuid.UUID(str(payload['shared_id']))
        payload['event_id'] = str(event_id)
        payload['occurred_at'] = float(payload.get('occurred_at', sent_at))
    except (ValueError, TypeError, KeyError, json.JSONDecodeError, OverflowError):
        return _error('invalid_event_payload', 400)
    try:
        event, created = record_remote_event(
            payload, event_key=f'nextcloud:{event_id}', source='nextcloud',
        )
    except IdeaSyncError as exc:
        return _error(str(exc), 409)
    return JsonResponse({'ok': True, 'queued': bool(created), 'duplicate': not created}, status=202)
