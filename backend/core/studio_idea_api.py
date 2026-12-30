"""Authenticated Work Studio controls for Idea Bank synchronization."""

import json
from datetime import datetime
from uuid import UUID

from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from .models import StudioIdeaOutbox, StudioIdeaConflict, StudioIdeaSyncState, StudioIdeaRevision, StudioMaterial
from .platform_runtime_v3 import core_role
from .studio_idea_sync import (
    IdeaSyncError,
    IdeaSyncConflict,
    binding_collision,
    enqueue_outbox,
    request_card_sync,
    process_outbox,
    resolve_conflict,
    restore_revision,
    revision_diff,
    revision_history,
)
from .studio_bank import error
from .studio_note_sync import ROOT
from .workspace_studio_api import _body, studio_access
from .workspace_studio_context import studio_id


def _json_state(state):
    conflict = state.conflicts.filter(status=StudioIdeaConflict.Status.OPEN).order_by('-created_at').first()
    return {
        'status': state.status,
        'shared_id': str(state.shared_id),
        'revision': str(state.local_revision_id or ''),
        'common_revision': str(state.common_revision_id or ''),
        'remote_revision': str(state.remote_revision_id or ''),
        'native_file_id': state.native_file_id,
        'last_synced_at': state.last_synced_at,
        'last_event_at': state.last_event_at,
        'last_error': state.last_error,
        'conflict_id': str(conflict.pk) if conflict else None,
    }


def _card_for(workspace, card_id, *, include_retired=False):
    cards = StudioMaterial.objects.filter(thread__workspace=workspace)
    if not include_retired:
        cards = cards.filter(retired=False)
    return cards.select_related('thread', 'author').filter(pk=studio_id(card_id)).first()


def _can_write(request, card, workspace):
    return card and (card.author_id == request.user.pk or core_role(request.user, workspace) in ('owner', 'admin'))


def _payload(request):
    data = _body(request)
    return data if isinstance(data, dict) else {}


@require_GET
@studio_access
def idea_sync_status(request, workspace):
    if 'card' in request.GET:
        # A visible card only needs a compact local change stamp. No Notes
        # requests, note contents, history, or arbitrary transport errors.
        raw = request.GET['card']
        if (set(request.GET) != {'card'} or len(request.GET.getlist('card')) != 1
                or not raw.isascii() or not raw.isdecimal() or not 1 <= len(raw) <= 18):
            return error('invalid_sync_receipt', 400)
        row = StudioIdeaSyncState.objects.filter(
            workspace=workspace, material__thread__workspace=workspace,
            material_id=int(raw), material__retired=False,
        ).values('status', 'shared_id', 'local_revision_id', 'last_synced_at', 'last_error').first()
        if not row:
            return JsonResponse({'ok': True, 'removed': True})
        return JsonResponse({
            'ok': True, 'sharedId': str(row['shared_id']), 'status': row['status'],
            'revision': str(row['local_revision_id'] or ''), 'lastSyncedAt': row['last_synced_at'],
            'locked': row['last_error'] == 'notes_http_423',
        })

    if request.GET.get('deleted') == '1' and 'jobs' not in request.GET:
        # Show only actual tombstones. A note withdrawn from the publication
        # category must not be offered for republishing from this list.
        rows = StudioIdeaSyncState.objects.filter(
            workspace=workspace, material__thread__workspace=workspace,
            material__retired=True, local_revision__is_tombstone=True,
        )
        if core_role(request.user, workspace) not in ('owner', 'admin'):
            rows = rows.filter(material__author=request.user)
        if 'before' in request.GET:
            cursor = request.GET['before']
            if not (cursor.isascii() and cursor.isdecimal() and 1 <= len(cursor) <= 18):
                return error('invalid_sync_receipt', 400)
            rows = rows.filter(pk__lt=int(cursor))
        page = list(rows.order_by('-pk').values(
            'pk', 'material_id', 'material__title', 'local_revision_id', 'local_revision__created_at',
        )[:51])
        conflicts = dict(StudioIdeaConflict.objects.filter(
            state_id__in=[row['pk'] for row in page[:50]], status='open',
        ).values_list('state_id', 'pk'))
        return JsonResponse({
            'ok': True, 'before': str(page[49]['pk']) if len(page) > 50 else None,
            'items': [{'id': str(row['material_id']), 'title': row['material__title'],
                       'revision': str(row['local_revision_id']), 'removed_at': row['local_revision__created_at'],
                       'conflict': conflicts.get(row['pk'])} for row in page[:50]],
        })
    if 'jobs' in request.GET:
        # Receipt reads are bounded primary-key queries. They never touch
        # Nextcloud, and never return payloads, private paths or error text.
        raw = request.GET.get('jobs', '').split(',')
        if not 1 <= len(raw) <= 32:
            return error('invalid_sync_receipt', 400)
        try:
            ids = {UUID(item) for item in raw}
        except ValueError:
            return error('invalid_sync_receipt', 400)
        rows = StudioIdeaOutbox.objects.filter(
            pk__in=ids, state__workspace=workspace, source='studio', payload__actor_id=request.user.pk,
        )
        if core_role(request.user, workspace) not in ('owner', 'admin'):
            rows = rows.filter(state__material__author=request.user)
        statuses = list(rows.values_list('status', flat=True))
        if len(statuses) != len(ids):
            return error('sync_receipt_unavailable', 404)
        return JsonResponse({
            'ok': True, 'pending': sum(status in ('pending', 'processing') for status in statuses),
            'failed': statuses.count('failed'),
        })
    rows = StudioIdeaSyncState.objects.filter(workspace=workspace).select_related(
        'material', 'local_revision', 'common_revision', 'remote_revision',
    ).order_by('-updated_at')[:500]
    return JsonResponse({
        'ok': True,
        'items': [_json_state(row) for row in rows],
        'last_successful_sync': max((row.last_synced_at for row in rows if row.last_synced_at), default=None),
    })


@require_POST
@studio_access
def idea_sync_control(request, workspace):
    data = _payload(request)
    action = str(data.get('action') or 'sync-now')
    raw_ids = data.get('ids') if isinstance(data.get('ids'), list) else [data.get('id')]
    raw_ids = [value for value in raw_ids if value not in (None, '')]
    cards = []
    if raw_ids:
        for value in raw_ids:
            card = _card_for(workspace, value, include_retired=True)
            if not card:
                return error('content_card_unavailable', 404)
            if not _can_write(request, card, workspace):
                return error('permission_denied', 403)
            cards.append(card)
    else:
        states = StudioIdeaSyncState.objects.filter(workspace=workspace, material__retired=False).select_related('material')
        cards = [row.material for row in states if _can_write(request, row.material, workspace)]
    if action not in {'push', 'pull', 'sync-now'}:
        return error('invalid_sync_action', 400)
    operation = 'sync' if action == 'sync-now' else action
    outboxes = []
    # Keep bulk work separate from an explicit single-card retry.
    submit = request_card_sync if data.get('id') and 'ids' not in data and action in {'push', 'pull'} else enqueue_outbox
    for card in cards:
        state = getattr(card, 'idea_sync_state', None)
        if state is None:
            from .studio_idea_sync import ensure_sync_state
            state = ensure_sync_state(card, actor=request.user)
        if binding_collision(state):
            if raw_ids:
                return error('native_identity_already_bound', 409)
            continue
        try:
            outboxes.append(submit(state, operation, actor=request.user))
        except IdeaSyncConflict as exc:
            return error(str(exc), 409)
    # studio_access commits after this response. The on-commit wakeup runs
    # only after the user edits and durable jobs are visible to other workers.
    result = {'pending': len(outboxes)} if action == 'sync-now' else None
    return JsonResponse({
        'ok': True,
        'queued': len(outboxes),
        'outbox_ids': [str(row.pk) for row in outboxes],
        'sync': result,
    })


@require_GET
@studio_access
def idea_history(request, workspace, card_id):
    card = _card_for(workspace, card_id, include_retired=True)
    if not card or (card.retired and not _can_write(request, card, workspace)):
        return error('content_card_unavailable', 404)
    state = getattr(card, 'idea_sync_state', None)
    if not state:
        return JsonResponse({'ok': True, 'items': []})
    items = []
    for row in revision_history(state):
        items.append({
            'id': str(row.pk), 'parent': str(row.parent_id or ''), 'base': str(row.base_id or ''),
            'hash': row.content_hash, 'title': row.title, 'category': row.category,
            'source': row.source, 'tombstone': row.is_tombstone,
            'author': row.author_id, 'editor': row.editor_id, 'created_at': row.created_at,
            'snapshot': row.snapshot,
        })
    info = _json_state(state)
    return JsonResponse({'ok': True, 'shared_id': str(state.shared_id), 'items': items,
                         'can_restore': _can_write(request, card, workspace) and not info['conflict_id']
                         and not binding_collision(state)
                         and (not card.retired or bool(state.local_revision_id and state.local_revision.is_tombstone)),
                         'state': info})


@require_GET
@studio_access
def idea_diff(request, workspace, card_id):
    card = _card_for(workspace, card_id, include_retired=True)
    if not card or (card.retired and not _can_write(request, card, workspace)):
        return error('content_card_unavailable', 404)
    state = getattr(card, 'idea_sync_state', None)
    if not state:
        return JsonResponse({'ok': True, 'fields': {}})
    left_id = request.GET.get('from') or request.GET.get('base')
    right_id = request.GET.get('to') or request.GET.get('revision')
    left = state.common_revision.snapshot if state.common_revision_id else {}
    right = state.local_revision.snapshot if state.local_revision_id else {}
    if left_id:
        left_row = state.revisions.filter(pk=left_id).first()
        if not left_row:
            return error('revision_not_found', 404)
        left = left_row.snapshot
    if right_id:
        right_row = state.revisions.filter(pk=right_id).first()
        if not right_row:
            return error('revision_not_found', 404)
        right = right_row.snapshot
    return JsonResponse({'ok': True, 'fields': revision_diff(left, right),
                         'from': str(left_id or state.common_revision_id or ''),
                         'to': str(right_id or state.local_revision_id or '')})


@require_POST
@studio_access
def idea_restore(request, workspace, card_id):
    card = _card_for(workspace, card_id, include_retired=True)
    if not card:
        return error('content_card_unavailable', 404)
    if not _can_write(request, card, workspace):
        return error('permission_denied', 403)
    data = _payload(request)
    state = getattr(card, 'idea_sync_state', None)
    revision_id = data.get('revision_id')
    if not state or not revision_id:
        return error('revision_not_found', 404)
    try:
        revision, job = restore_revision(
            state, UUID(str(revision_id)), actor=request.user, return_job=True,
            expected_revision=data.get('expected_revision'),
        )
    except IdeaSyncConflict as exc:
        return error(str(exc), 409)
    except (ValueError, StudioIdeaSyncState.DoesNotExist, StudioIdeaRevision.DoesNotExist):
        return error('revision_not_found', 404)
    return JsonResponse({'ok': True, 'revision': str(revision.pk), 'status': 'local_changes',
                         'outbox_id': str(job.pk)})


@require_http_methods(['GET', 'POST'])
@studio_access
def idea_conflict(request, workspace, conflict_id):
    conflict = StudioIdeaConflict.objects.select_related('state__material__thread').filter(
        pk=conflict_id, state__workspace=workspace,
    ).first()
    if not conflict:
        return error('conflict_not_found', 404)
    if not _can_write(request, conflict.state.material, workspace):
        return error('permission_denied', 403)
    if request.method == 'POST':
        data = _payload(request)
        try:
            row, job = resolve_conflict(conflict.pk, actor=request.user, return_job=True,
                                   strategy=str(data.get('strategy') or ''),
                                   merged_snapshot=data.get('snapshot'))
        except (ValueError, IdeaSyncError) as exc:
            return JsonResponse({'ok': False, 'error': str(exc)}, status=409)
        return JsonResponse({'ok': True, 'conflict': str(row.pk), 'status': row.status,
                             'resolution': row.resolution, 'outbox_id': str(job.pk) if job else None})
    return JsonResponse({'ok': True, 'id': str(conflict.pk), 'state': _json_state(conflict.state),
                         'base': conflict.base_snapshot, 'nextcloud': conflict.nextcloud_snapshot,
                         'studio': conflict.studio_snapshot, 'fields': conflict.conflicting_fields,
                         'status': conflict.status})
