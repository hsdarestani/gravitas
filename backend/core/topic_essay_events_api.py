"""Authenticated receiver for native Nextcloud filesystem events."""
import hashlib
import hmac
import json
import time
import uuid
from pathlib import PurePosixPath
from datetime import datetime

from django.conf import settings
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .canonical_models import TopicEssayFileEvent, TopicEssaySyncQueue
from .topic_essay_sync import _notify_job
from .models import ResearchProject, TopicEssayPublication
from .topic_essay_figures import figure_dependencies
from .topic_essay_sources import SOURCE_DIRECTORY, event_source_project_id

MAX_EVENT_BYTES = 65536
EVENT_TYPES = {'created', 'written', 'deleted', 'renamed', 'copied', 'touched'}


def _relative_path(raw, project_id):
    if not isinstance(raw, str) or not raw or len(raw) > 1000 or '\x00' in raw or '\\' in raw:
        return ''
    path = PurePosixPath(raw.strip('/'))
    expected_mount = f'GRV-{int(project_id):06d}'
    if path.is_absolute() or '..' in path.parts or not path.parts or path.parts[0] != expected_mount:
        return ''
    relative = PurePosixPath(*path.parts[1:])
    value = str(relative)
    if not value.startswith(SOURCE_DIRECTORY + '/'):
        return ''
    if value.lower().endswith('.md'):
        return value
    if value.startswith(SOURCE_DIRECTORY + '/figures/') and value.lower().endswith(('.svg', '.jpg')):
        return value
    return ''


def _matches(publication, paths, file_id, event_type):
    if publication.source_path in paths:
        return True
    if event_type != 'copied' and file_id:
        if publication.source_file_id and file_id == publication.source_file_id:
            return True
        queued_file_id = TopicEssaySyncQueue.objects.filter(
            publication=publication,
        ).values_list('source_file_id', flat=True).first()
        if queued_file_id and file_id == queued_file_id:
            return True
    parent = PurePosixPath(publication.source_path).parent
    dependencies = set(figure_dependencies(publication.markdown or ''))
    dependencies.update((publication.asset_manifest or {}).keys())
    for dependency in dependencies:
        full = str(parent / dependency)
        if full in paths:
            return True
        item = (publication.asset_manifest or {}).get(dependency) or {}
        if event_type != 'copied' and file_id and item.get('file_id') and str(item['file_id']) == file_id:
            return True
    return False


@csrf_exempt
@require_POST
def nextcloud_essay_event(request):
    secret = getattr(settings, 'GRAVITAS_NEXTCLOUD_EVENT_SECRET', '')
    if not secret or len(secret) < 64:
        return JsonResponse({'ok': False, 'error': 'event_receiver_not_configured'}, status=503)
    raw = request.body
    if not raw or len(raw) > MAX_EVENT_BYTES:
        return JsonResponse({'ok': False, 'error': 'invalid_event_body'}, status=400)

    timestamp = request.headers.get('X-Gravitas-Timestamp', '')
    signature = request.headers.get('X-Gravitas-Signature', '')
    if not timestamp.isascii() or not timestamp.isdigit() or len(timestamp) > 12:
        return JsonResponse({'ok': False, 'error': 'invalid_event_timestamp'}, status=401)
    try:
        sent_at = int(timestamp)
    except (TypeError, ValueError):
        return JsonResponse({'ok': False, 'error': 'invalid_event_timestamp'}, status=401)
    if abs(int(time.time()) - sent_at) > 300:
        return JsonResponse({'ok': False, 'error': 'expired_event'}, status=401)
    expected = 'sha256=' + hmac.new(
        secret.encode('utf-8'), timestamp.encode('ascii') + b'.' + raw, hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected, signature):
        return JsonResponse({'ok': False, 'error': 'invalid_event_signature'}, status=401)

    try:
        payload = json.loads(raw)
        event_id = uuid.UUID(str(payload['event_id']))
        header_event_id = request.headers.get('X-Gravitas-Event-Id')
        if header_event_id and uuid.UUID(header_event_id) != event_id:
            raise ValueError('event_id_header_mismatch')
        project_id = int(payload['project_id'])
        event_type = str(payload['event_type'])
        file_id = str(payload.get('file_id') or '')[:120]
        occurred = datetime.fromtimestamp(
            float(payload.get('occurred_at', sent_at)), tz=timezone.get_current_timezone(),
        )
    except (ValueError, TypeError, KeyError, json.JSONDecodeError, OverflowError):
        return JsonResponse({'ok': False, 'error': 'invalid_event_payload'}, status=400)
    if event_type not in EVENT_TYPES or project_id != event_source_project_id():
        return JsonResponse({'ok': False, 'error': 'event_scope_mismatch'}, status=403)

    source_path = _relative_path(payload.get('source_path', ''), project_id)
    target_path = _relative_path(payload.get('target_path', ''), project_id)
    paths = {target_path} - {''} if event_type == 'copied' else {source_path, target_path} - {''}
    local_project_id = settings.TOPIC_01_RESEARCH_PROJECT_ID
    if not paths:
        return JsonResponse({'ok': True, 'ignored': True}, status=202)

    digest = hashlib.sha256(raw).hexdigest()
    try:
        with transaction.atomic():
            project = ResearchProject.objects.select_for_update().filter(
                pk=local_project_id, archived=False,
            ).first()
            if not project:
                return JsonResponse({'ok': False, 'error': 'project_not_found'}, status=404)
            receipt = TopicEssayFileEvent.objects.create(
                id=event_id, project=project, event_type=event_type,
                source_path=source_path, target_path=target_path, file_id=file_id,
                occurred_at=occurred, payload_sha256=digest,
            )
            publications = TopicEssayPublication.objects.select_for_update().filter(
                project=project,
            ).order_by('pk')
            queued = []
            for publication in publications:
                if not _matches(publication, paths, file_id, event_type):
                    continue
                job, _ = TopicEssaySyncQueue.objects.get_or_create(publication=publication)
                job.generation += 1
                if job.state != TopicEssaySyncQueue.State.PROCESSING:
                    job.state = TopicEssaySyncQueue.State.PENDING
                job.attempts = 0
                job.last_error = ''
                job.completed_at = None
                job.last_latency_ms = 0
                job.last_event_id = receipt.pk
                if file_id and (publication.source_path in paths or
                                (publication.source_file_id and file_id == publication.source_file_id)):
                    job.source_file_id = file_id
                job.save()
                _notify_job(job.pk)
                queued.append(publication.pk)
    except IntegrityError:
        # A redelivery after a lost HTTP response must not enqueue a second
        # active job. If the original job exhausted its transient retries,
        # however, the same authenticated event is a safe retry signal.
        requeued = 0
        receipt = TopicEssayFileEvent.objects.filter(pk=event_id, project_id=local_project_id).first()
        if receipt and not hmac.compare_digest(receipt.payload_sha256, digest):
            return JsonResponse({'ok': False, 'error': 'event_id_conflict'}, status=409)
        if receipt:
            with transaction.atomic():
                publications = TopicEssayPublication.objects.select_for_update().filter(
                    project_id=local_project_id,
                ).order_by('pk')
                for publication in publications:
                    if not _matches(publication, paths, file_id, event_type):
                        continue
                    job = TopicEssaySyncQueue.objects.select_for_update().filter(
                        publication=publication,
                    ).first()
                    if not job or job.state != TopicEssaySyncQueue.State.FAILED or job.attempts < 4:
                        continue
                    job.generation += 1
                    job.state = TopicEssaySyncQueue.State.PENDING
                    job.attempts = 0
                    job.last_error = ''
                    job.completed_at = None
                    job.last_latency_ms = 0
                    job.last_event_id = receipt.pk
                    if file_id and (publication.source_path in paths or
                                    (publication.source_file_id and file_id == publication.source_file_id)):
                        job.source_file_id = file_id
                    job.save()
                    _notify_job(job.pk)
                    requeued += 1
        return JsonResponse({'ok': True, 'duplicate': True, 'queued': requeued}, status=202)

    return JsonResponse({'ok': True, 'queued': len(queued)}, status=202)
