"""Versioned, event-driven synchronization for the shared Idea Bank.

The module deliberately keeps the legacy ``StudioMaterial`` and
``StudioNoteSource`` rows as the product's stable local representation.  New
rows provide an immutable revision graph, an idempotent event inbox, an
outbox, and explicit conflicts.  No write silently selects a last writer.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import logging
import queue
import threading
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, close_old_connections, connection, transaction
from django.db.models import Q
from django.utils import timezone

from .email_verification import is_email_verified
from .layer_access import module_access_level
from .layer_models import ModuleGrant
from .models import (
    NextcloudIdentity,
    StudioBankThread,
    StudioIdeaConflict,
    StudioIdeaEvent,
    StudioIdeaOutbox,
    StudioIdeaRevision,
    StudioIdeaSyncState,
    StudioMaterial,
    StudioNoteSource,
    Workspace,
)
from .nextcloud_notes import NotesConflict, NotesError, _delete_remote, _get_remote, _request, native_file_id
from .platform_runtime_v3 import _canonical_workspace
from .platform_models import WorkspaceProfile

ROOT = 'GraviQuest Team Ideas'
MAX_TITLE = 120
MAX_BODY = 163840
SYNC_FIELDS = ('title', 'body', 'kind', 'filename', 'url', 'mime', 'category', 'retired')
logger = logging.getLogger(__name__)


class IdeaSyncError(Exception):
    transient = False


class IdeaSyncConflict(IdeaSyncError):
    pass


class IdeaSyncUnavailable(IdeaSyncError):
    transient = True


def _retry_reason(exc):
    # Never surface arbitrary exception strings, URLs or response bodies.
    code = str(exc)
    if isinstance(exc, IdeaSyncUnavailable) and code in {
        'notes_revision_missing', 'remote_revision_changed_retry_merge',
        'remote_disappeared_retry_merge', 'notes_update_failed', 'notes_create_failed',
        'notes_readback_mismatch', 'native_note_not_visible',
    }:
        return code
    if isinstance(exc, NotesError):
        for status in (400, 401, 403, 404, 409, 412, 423, 429, 500, 502, 503, 504):
            if code == f'Cloud storage returned HTTP {status}':
                return f'notes_http_{status}'
        if code in ('notes_invalid_response', 'notes_invalid_note'):
            return code
    return 'nextcloud_unavailable'


def _json_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf-8')).hexdigest()


def _legacy_digest(card):
    """Keep the PR #880 source snapshot compatible during migration."""
    fields = [card.thread_id, card.title, card.body, card.kind, card.filename, card.url, card.mime]
    return hashlib.sha256(json.dumps(fields).encode()).hexdigest()


def _thread_parts(thread):
    parts, seen = [], set()
    while thread is not None and thread.pk not in seen:
        seen.add(thread.pk)
        parts.append(thread.title)
        thread = thread.parent
    parts.reverse()
    return parts


def category_for_thread(thread):
    parts = _thread_parts(thread)
    if parts == ['Nextcloud ideas']:
        return ROOT
    return ROOT + (('/' + '/'.join(parts)) if parts else '')


def _category_parts(category):
    if not isinstance(category, str) or category == ROOT:
        return ['Nextcloud ideas'] if category == ROOT else None
    if not category.startswith(ROOT + '/'):
        return None
    parts = category.split('/')[1:]
    if not parts or len(parts) > 3:
        return None
    if any(not isinstance(part, str) or not 1 <= len(part.strip()) <= 70 or part != part.strip()
           or part in {'.', '..'} or not part.isprintable() or '\\' in part for part in parts):
        return None
    return parts


def snapshot_for_material(material):
    return {
        'title': material.title,
        'body': material.body or '',
        'kind': material.kind,
        'filename': material.filename or '',
        'url': material.url or '',
        'mime': material.mime or '',
        'category': category_for_thread(material.thread),
        'retired': bool(material.retired),
    }


def normalize_snapshot(snapshot, *, fallback=None):
    fallback = fallback or {}
    value = dict(fallback)
    if not isinstance(snapshot, dict):
        return value
    for field in SYNC_FIELDS:
        if field in snapshot:
            value[field] = snapshot[field]
    value['title'] = str(value.get('title') or '').strip()[:MAX_TITLE]
    value['body'] = str(value.get('body') or '')
    value['kind'] = str(value.get('kind') or 'note')
    value['filename'] = str(value.get('filename') or '')[:160]
    value['url'] = str(value.get('url') or '')[:2048]
    value['mime'] = str(value.get('mime') or '')[:32]
    value['category'] = str(value.get('category') or ROOT)
    value['retired'] = bool(value.get('retired'))
    return value


def remote_snapshot(note, *, current=None):
    current = current or {}
    return normalize_snapshot({
        'title': str((note or {}).get('title') or '').strip()[:MAX_TITLE],
        'body': str((note or {}).get('content') or ''),
        'kind': current.get('kind') or ('markdown' if len(str((note or {}).get('content') or '')) > 6000 else 'note'),
        'filename': current.get('filename') or '',
        'url': current.get('url') or '',
        'mime': current.get('mime') or '',
        'category': str((note or {}).get('category') or ROOT),
        'retired': False,
    }, fallback=current)


def three_way_merge(base, incoming, local):
    """Merge two snapshots against their last common revision.

    Returns ``(merged_snapshot, conflicting_fields)``.  A field changed on
    only one side is accepted automatically.  Overlapping edits, including a
    delete versus an edit and rename/move collisions, remain explicit.
    """
    base = normalize_snapshot(base)
    incoming = normalize_snapshot(incoming, fallback=base)
    local = normalize_snapshot(local, fallback=base)
    merged = dict(base)
    conflicts = []
    # A delete and a parallel edit never commute, even on different fields.
    if incoming['retired'] != local['retired'] and incoming != base and local != base:
        conflicts.append('retired')
    for field in SYNC_FIELDS:
        old, remote_value, local_value = base.get(field), incoming.get(field), local.get(field)
        if remote_value == local_value:
            merged[field] = remote_value
        elif remote_value == old:
            merged[field] = local_value
        elif local_value == old:
            merged[field] = remote_value
        else:
            merged[field] = local_value
            conflicts.append(field)
    return normalize_snapshot(merged), conflicts


# Alias used by integration tests and operational diagnostics.
merge_snapshots = three_way_merge


def _state_for_material(material, *, lock=False):
    query = StudioIdeaSyncState.objects
    if lock:
        query = query.select_for_update(of=('self',))
    return query.filter(material_id=material.pk).select_related(
        'material__thread', 'common_revision', 'local_revision', 'remote_revision',
    ).first()


def ensure_sync_state(material, *, actor=None, baseline_source=None, native=None, lock=False):
    """Return a state row, lazily baselining legacy cards when necessary."""
    state = _state_for_material(material, lock=lock)
    if state is None:
        native_id = None
        if native and native.get('id') is not None:
            try:
                native_id = native_file_id(native['id'])
            except (TypeError, ValueError):
                native_id = None
        state = StudioIdeaSyncState.objects.create(
            material_id=material.pk,
            workspace_id=material.thread.workspace_id,
            native_file_id=native_id,
            native_file_etag=str((native or {}).get('etag') or ''),
            status=StudioIdeaSyncState.Status.SYNCED if native_id else StudioIdeaSyncState.Status.LOCAL,
        )
    if not state.local_revision_id:
        snapshot = snapshot_for_material(material)
        rev = StudioIdeaRevision.objects.create(
            state=state,
            content_hash=_json_hash(snapshot),
            snapshot=snapshot,
            title=snapshot['title'],
            category=snapshot['category'],
            author_id=material.author_id,
            editor_id=getattr(actor, 'pk', None) or material.author_id,
            source=baseline_source or (StudioIdeaRevision.Source.NEXTCLOUD if state.native_file_id else StudioIdeaRevision.Source.MIGRATION),
            is_tombstone=bool(snapshot['retired']),
        )
        state.local_revision = rev
        if state.native_file_id:
            state.common_revision = rev
            state.remote_revision = rev
            state.status = StudioIdeaSyncState.Status.DELETED if snapshot['retired'] else StudioIdeaSyncState.Status.SYNCED
        else:
            state.status = StudioIdeaSyncState.Status.DELETED if snapshot['retired'] else StudioIdeaSyncState.Status.LOCAL
        state.save(update_fields=['local_revision', 'common_revision', 'remote_revision', 'status', 'updated_at'])
    return state


def _revision_for_snapshot(state, snapshot, *, actor=None, source=StudioIdeaRevision.Source.STUDIO,
                           parent=None, base=None, tombstone=None):
    snapshot = normalize_snapshot(snapshot)
    digest = _json_hash(snapshot)
    current = state.local_revision
    if current and current.content_hash == digest and current.snapshot == snapshot:
        return current
    return StudioIdeaRevision.objects.create(
        state=state,
        parent=parent or current,
        base=base or state.common_revision,
        content_hash=digest,
        snapshot=snapshot,
        title=snapshot['title'],
        category=snapshot['category'],
        author_id=state.material.author_id,
        editor_id=getattr(actor, 'pk', None),
        source=source,
        is_tombstone=bool(snapshot['retired'] if tombstone is None else tombstone),
    )


def _ensure_thread(workspace, author, category):
    parts = _category_parts(category)
    if not parts:
        raise ValueError('invalid_thread')
    rows = StudioBankThread.objects.filter(workspace=workspace)
    parent = None
    for part in parts:
        match = list(rows.filter(parent=parent, title=part)[:2])
        if len(match) > 1:
            raise ValueError('ambiguous_thread')
        if match:
            parent = match[0]
            continue
        if rows.count() >= 50:
            raise ValueError('thread_limit')
        parent = rows.create(workspace=workspace, parent=parent, title=part, author=author, icon='light', tone='blue')
    return parent


def apply_snapshot(material, snapshot, *, actor=None):
    snapshot = normalize_snapshot(snapshot, fallback=snapshot_for_material(material))
    if not snapshot['title'] or not snapshot['title'].isprintable() or '\x00' in snapshot['body']:
        raise ValueError('invalid_material')
    if len(snapshot['body']) > MAX_BODY:
        raise ValueError('invalid_material')
    thread = _ensure_thread(material.thread.workspace, actor or material.author, snapshot['category'])
    material.thread = thread
    material.title = snapshot['title']
    material.body = snapshot['body']
    material.kind = snapshot['kind'] if snapshot['kind'] in {'note', 'markdown', 'link', 'image'} else 'note'
    material.filename = snapshot['filename']
    material.url = snapshot['url'] if material.kind == 'link' else ''
    material.mime = snapshot['mime']
    material.retired = bool(snapshot['retired'])
    material.save(update_fields=['thread', 'title', 'body', 'kind', 'filename', 'url', 'mime', 'retired'])
    return material


def _open_conflict(state):
    return StudioIdeaConflict.objects.filter(state=state, status=StudioIdeaConflict.Status.OPEN).order_by('-created_at').first()


def binding_collision(state):
    # A collision is not a content merge. There is no authorized "other"
    # snapshot, and choosing a file by title or copying a binding is unsafe.
    return state.last_error == 'native_identity_already_bound'


def _require_binding(state):
    if binding_collision(state):
        raise IdeaSyncConflict('native_identity_already_bound')


def publishing_native_file(workspace, author_id):
    # Restore retains the *old* ID until the replacement POST and readback
    # commit. The callback and the recovery scan must both defer adoption.
    return StudioIdeaOutbox.objects.filter(
        Q(state__native_file_id__isnull=True) | Q(state__deleted_at__isnull=False),
        status=StudioIdeaOutbox.Status.PROCESSING, operation__in=('push', 'sync'),
        state__workspace=workspace, state__material__author_id=author_id,
    ).exists()


def create_conflict(state, *, base, incoming, local, fields, incoming_revision=None, local_revision=None):
    current = _open_conflict(state)
    if current:
        return current
    return StudioIdeaConflict.objects.create(
        state=state,
        base_revision=state.common_revision,
        nextcloud_revision=incoming_revision,
        studio_revision=local_revision or state.local_revision,
        base_snapshot=normalize_snapshot(base),
        nextcloud_snapshot=normalize_snapshot(incoming, fallback=base),
        studio_snapshot=normalize_snapshot(local, fallback=base),
        conflicting_fields=list(dict.fromkeys(fields)),
    )


def _set_state(state, **values):
    for key, value in values.items():
        setattr(state, key, value)
    values['updated_at'] = timezone.now()
    state.save(update_fields=list(values))
    return state


def _bind_native(state, identity, note):
    try:
        file_id = native_file_id(note.get('id'))
    except (TypeError, ValueError) as exc:
        raise IdeaSyncError('invalid_native_file_id') from exc
    collision = StudioNoteSource.objects.select_for_update().filter(
        workspace=state.workspace, file_id=file_id,
    ).exclude(material_id=state.material_id).first()
    if collision:
        raise IdeaSyncConflict('native_identity_already_bound')
    link, _ = StudioNoteSource.objects.select_for_update().get_or_create(
        material_id=state.material_id,
        defaults={'workspace_id': state.workspace_id, 'file_id': file_id,
                  'observed_at': timezone.now(), 'snapshot': _legacy_digest(state.material)},
    )
    if link.workspace_id != state.workspace_id:
        raise IdeaSyncConflict('workspace_identity_mismatch')
    link.file_id = file_id
    link.workspace_id = state.workspace_id
    link.observed_at = timezone.now()
    link.withdrawn = bool(state.material.retired)
    link.snapshot = _legacy_digest(state.material)
    link.save(update_fields=['file_id', 'workspace', 'observed_at', 'withdrawn', 'snapshot'])
    state.native_file_id = file_id
    state.native_file_etag = str(note.get('etag') or '')
    return state


def _validate_team_note(note):
    # A formerly linked note can move outside the publication folder. Never
    # retain its new contents in a team revision, even during manual pull.
    if (not isinstance(note, dict) or note.get('readonly') or note.get('shared')
            or not _category_parts(note.get('category'))):
        raise IdeaSyncError('note_outside_team_scope')
    if (note.get('error') or not isinstance(note.get('content'), str)
            or not isinstance(note.get('title'), str) or not note['title'].strip()
            or len(note['title']) > MAX_TITLE or len(note['content']) > MAX_BODY):
        raise IdeaSyncError('incomplete_team_note')


def _native_payload(material):
    snapshot = snapshot_for_material(material)
    if snapshot['retired']:
        raise IdeaSyncError('deleted_card_requires_tombstone')
    return {
        'title': snapshot['title'],
        'content': snapshot['body'],
        'category': snapshot['category'],
        'favorite': False,
    }


def _create_remote(state, identity):
    status, note, _headers = _request(
        'POST', '/notes', identity=identity, expected=(200,), body=_native_payload(state.material),
    )
    if status != 200 or not isinstance(note, dict) or note.get('id') is None:
        raise IdeaSyncUnavailable('notes_create_failed')
    verified = _get_remote(identity, note['id'])
    if not verified or str(verified.get('content') or '') != state.material.body:
        raise IdeaSyncUnavailable('notes_readback_mismatch')
    _validate_team_note(verified)
    _bind_native(state, identity, verified)
    return verified


def _update_remote(state, identity, remote):
    if remote.get('readonly'):
        raise IdeaSyncError('nextcloud_note_readonly')
    etag = str(remote.get('etag') or '')
    if not etag:
        raise IdeaSyncUnavailable('notes_revision_missing')
    if not etag.startswith('"'):
        etag = '"' + etag + '"'
    status, note, _headers = _request(
        'PUT', f'/notes/{int(remote["id"])}', identity=identity,
        expected=(200, 404, 412), body=_native_payload(state.material), headers={'If-Match': etag},
    )
    if status == 412:
        raise IdeaSyncUnavailable('remote_revision_changed_retry_merge')
    if status == 404:
        raise IdeaSyncUnavailable('remote_disappeared_retry_merge')
    if not isinstance(note, dict) or str(note.get('id')) != str(remote['id']):
        raise IdeaSyncUnavailable('notes_update_failed')
    verified = _get_remote(identity, note['id'])
    if not verified or str(verified.get('content') or '') != state.material.body:
        raise IdeaSyncUnavailable('notes_readback_mismatch')
    _validate_team_note(verified)
    _bind_native(state, identity, verified)
    return verified


def record_studio_change(material, *, actor=None, expected_revision=None, source=StudioIdeaRevision.Source.STUDIO):
    """Record an immutable local revision and enqueue its remote push."""
    with transaction.atomic():
        state = ensure_sync_state(material, actor=actor, baseline_source=source, lock=True)
        _require_binding(state)
        if _open_conflict(state):
            raise IdeaSyncConflict('idea_conflict_requires_resolution')
        if expected_revision and str(expected_revision) not in {
            str(state.local_revision_id or ''), state.local_revision.content_hash if state.local_revision else '',
        }:
            raise IdeaSyncConflict('stale_idea_revision')
        snapshot = snapshot_for_material(material)
        revision = _revision_for_snapshot(state, snapshot, actor=actor, source=source)
        state.local_revision = revision
        state.status = StudioIdeaSyncState.Status.DELETED if snapshot['retired'] else StudioIdeaSyncState.Status.LOCAL
        state.last_error = ''
        state.save(update_fields=['local_revision', 'status', 'last_error', 'updated_at'])
        operation = 'delete' if snapshot['retired'] else 'push'
        outbox = enqueue_outbox(state, operation, actor=actor, payload={'revision_id': str(revision.pk)})
    return state, revision, outbox


def record_remote_baseline(material, note, *, actor=None):
    """Create the initial common revision for a native Notes import."""
    with transaction.atomic():
        _validate_team_note(note)
        state = ensure_sync_state(material, actor=actor, baseline_source=StudioIdeaRevision.Source.NEXTCLOUD,
                                  native=note, lock=True)
        snapshot = remote_snapshot(note, current=snapshot_for_material(material))
        if snapshot != snapshot_for_material(material):
            apply_snapshot(material, snapshot, actor=actor)
        revision = state.local_revision
        if not revision or revision.content_hash != _json_hash(snapshot):
            revision = _revision_for_snapshot(state, snapshot, actor=actor, source=StudioIdeaRevision.Source.NEXTCLOUD)
            state.local_revision = revision
        state.common_revision = state.remote_revision = revision
        state.status = StudioIdeaSyncState.Status.DELETED if snapshot['retired'] else StudioIdeaSyncState.Status.SYNCED
        state.last_synced_at = timezone.now()
        state.last_error = ''
        _bind_native(state, None, note)
        state.save(update_fields=['local_revision', 'common_revision', 'remote_revision', 'status', 'last_synced_at', 'last_error', 'updated_at', 'native_file_id', 'native_file_etag'])
        StudioNoteSource.objects.filter(material=material).update(snapshot=_legacy_digest(material), withdrawn=material.retired,
                                                                  observed_at=timezone.now())
    return state


def apply_remote_note(material, note, *, actor=None, observed_at=None, pushing=False):
    """Apply one remote revision through a three-way merge."""
    with transaction.atomic():
        material = StudioMaterial.objects.select_for_update().select_related('thread').get(pk=material.pk)
        _validate_team_note(note)
        state = ensure_sync_state(material, actor=actor, native=note, lock=True)
        _require_binding(state)
        if state.native_file_id and state.native_file_id != native_file_id(note.get('id')):
            raise IdeaSyncError('native_identity_mismatch')
        conflict = _open_conflict(state)
        if conflict:
            return 'conflict', conflict
        current = snapshot_for_material(material)
        incoming = remote_snapshot(note, current=current)
        base = state.common_revision.snapshot if state.common_revision_id else current
        local_changed = not state.common_revision_id or current != base
        if local_changed and state.local_revision.snapshot != current:
            state.local_revision = _revision_for_snapshot(state, current, actor=actor)
        previous_remote_hash = state.remote_revision.content_hash if state.remote_revision_id else ''
        remote_hash = _json_hash(incoming)
        remote_changed = bool(not state.remote_revision_id or previous_remote_hash != remote_hash)
        incoming_revision = None
        if remote_changed:
            incoming_revision = StudioIdeaRevision.objects.create(
                state=state, parent=state.remote_revision or state.common_revision,
                base=state.common_revision, content_hash=remote_hash, snapshot=incoming,
                title=incoming['title'], category=incoming['category'],
                author_id=material.author_id, editor_id=getattr(actor, 'pk', None),
                source=StudioIdeaRevision.Source.NEXTCLOUD, is_tombstone=False,
            )
            state.remote_revision = incoming_revision
        if local_changed and remote_changed:
            merged, fields = three_way_merge(base, incoming, current)
            if fields:
                conflict = create_conflict(state, base=base, incoming=incoming, local=current,
                                           fields=fields, incoming_revision=incoming_revision,
                                           local_revision=state.local_revision)
                state.status = StudioIdeaSyncState.Status.CONFLICT
                state.last_error = 'conflict:' + ','.join(fields)
                if observed_at:
                    state.last_event_at = observed_at
                state.native_file_etag = str(note.get('etag') or '')
                state.save(update_fields=['status', 'last_error', 'last_event_at', 'remote_revision', 'local_revision', 'native_file_etag', 'updated_at'])
                return 'conflict', conflict
            apply_snapshot(material, merged, actor=actor)
            revision = _revision_for_snapshot(state, merged, actor=actor, source=StudioIdeaRevision.Source.MERGE,
                                              parent=state.local_revision, base=state.common_revision)
            state.local_revision = revision
            if merged == incoming:
                state.common_revision = state.remote_revision = revision
                state.status = StudioIdeaSyncState.Status.SYNCED
            else:
                # The cloud has only acknowledged its own version. Keep it
                # as the merge base until the conditional write is verified.
                state.common_revision = incoming_revision
                state.status = StudioIdeaSyncState.Status.LOCAL
                if not pushing:
                    enqueue_outbox(state, 'push', actor=actor, payload={'revision_id': str(revision.pk)})
        elif remote_changed:
            apply_snapshot(material, incoming, actor=actor)
            revision = incoming_revision or _revision_for_snapshot(state, incoming, actor=actor, source=StudioIdeaRevision.Source.NEXTCLOUD)
            state.local_revision = state.common_revision = state.remote_revision = revision
            state.status = StudioIdeaSyncState.Status.SYNCED
        elif local_changed:
            state.status = StudioIdeaSyncState.Status.LOCAL
        else:
            state.status = StudioIdeaSyncState.Status.SYNCED
        _bind_native(state, None, note)
        state.last_synced_at = timezone.now() if state.status == StudioIdeaSyncState.Status.SYNCED else state.last_synced_at
        if state.status == StudioIdeaSyncState.Status.SYNCED and not material.retired:
            state.deleted_at = None
        state.last_error = '' if state.status != StudioIdeaSyncState.Status.CONFLICT else state.last_error
        if observed_at:
            state.last_event_at = observed_at
        state.save(update_fields=['local_revision', 'common_revision', 'remote_revision', 'status', 'last_synced_at', 'last_error', 'last_event_at', 'native_file_id', 'native_file_etag', 'deleted_at', 'updated_at'])
        StudioNoteSource.objects.filter(material=material).update(snapshot=_legacy_digest(material), withdrawn=material.retired,
                                                                  observed_at=observed_at or timezone.now())
        return ('updated' if remote_changed else 'unchanged'), None


def sync_card_to_nextcloud(state, *, actor=None):
    """Push one local revision with a native Notes compare-and-swap."""
    with transaction.atomic():
        material = StudioMaterial.objects.select_for_update(of=('self',)).select_related(
            'thread', 'author').get(pk=state.material_id)
        state = StudioIdeaSyncState.objects.select_for_update(of=('self',)).select_related(
            'material__thread', 'common_revision', 'local_revision', 'remote_revision',
        ).get(pk=state.pk)
        _require_binding(state)
        if _open_conflict(state):
            raise IdeaSyncConflict('idea_conflict_requires_resolution')
        state.status = StudioIdeaSyncState.Status.SYNCING
        state.save(update_fields=['status', 'updated_at'])
        from .nextcloud_bridge import ensure_user
        identity = ensure_user(material.author)
        remote = _get_remote(identity, state.native_file_id) if state.native_file_id else None
        if remote is not None:
            # An up-to-date ETag is not evidence that the remote version
            # was seen in Studio. Reconcile *before* using it for a write.
            _validate_team_note(remote)
            incoming = remote_snapshot(remote, current=snapshot_for_material(material))
            if not state.remote_revision_id or incoming != state.remote_revision.snapshot:
                _, conflict = apply_remote_note(material, remote, actor=actor, pushing=True)
                if conflict:
                    # Commit the conflict and both snapshots before surfacing it.
                    return conflict.state
                state.refresh_from_db()
                material = state.material
                if state.status == StudioIdeaSyncState.Status.SYNCED:
                    return state
        elif state.native_file_id and not material.retired and not state.deleted_at:
            # A native delete racing a local edit must never recreate the note.
            return _apply_missing_remote(state, material, actor=actor)
        if material.retired:
            if remote is not None:
                etag = str(remote.get('etag') or '').strip('"')
                if not etag:
                    raise IdeaSyncUnavailable('notes_revision_missing')
                status, _, _ = _request(
                    'DELETE', f'/notes/{int(state.native_file_id)}', identity=identity,
                    headers={'If-Match': f'"{etag}"'}, expected=(200, 404, 412),
                )
                if status == 412:
                    raise IdeaSyncUnavailable('remote_revision_changed_retry_merge')
            state.common_revision = state.remote_revision = state.local_revision
            state.status = StudioIdeaSyncState.Status.DELETED
            state.deleted_at = timezone.now()
            state.last_synced_at = timezone.now()
            state.last_error = ''
            state.save(update_fields=['common_revision', 'remote_revision', 'status', 'deleted_at', 'last_synced_at', 'last_error', 'updated_at'])
            StudioNoteSource.objects.filter(material=material).update(withdrawn=True, observed_at=timezone.now())
            return state
        if remote is None:
            remote = _create_remote(state, identity)
        elif remote_snapshot(remote, current=snapshot_for_material(material)) != snapshot_for_material(material):
            remote = _update_remote(state, identity, remote)
        else:
            _bind_native(state, identity, remote)
        current = snapshot_for_material(material)
        revision = state.local_revision or _revision_for_snapshot(state, current, actor=actor)
        state.local_revision = state.common_revision = state.remote_revision = revision
        state.status = StudioIdeaSyncState.Status.DELETED if material.retired else StudioIdeaSyncState.Status.SYNCED
        state.last_synced_at = timezone.now()
        state.last_error = ''
        state.deleted_at = timezone.now() if material.retired else None
        state.save(update_fields=['local_revision', 'common_revision', 'remote_revision', 'status', 'last_synced_at', 'last_error', 'deleted_at', 'native_file_id', 'native_file_etag', 'updated_at'])
        StudioNoteSource.objects.filter(material=material).update(snapshot=_legacy_digest(material), withdrawn=material.retired,
                                                                  observed_at=timezone.now())
    return state


def _apply_missing_remote(state, material, *, actor=None):
    _require_binding(state)
    current = snapshot_for_material(material)
    base = state.common_revision.snapshot if state.common_revision_id else current
    if state.deleted_at and not current['retired'] and base.get('retired'):
        # A late delete callback for the old file cannot cancel the user's
        # restore while its replacement is still queued.
        return state
    if current != base and not current['retired']:
        create_conflict(state, base=base, incoming={**base, 'retired': True},
                        local=current, fields=['retired', 'body'])
        return _set_state(state, status=StudioIdeaSyncState.Status.CONFLICT, last_error='deleted_in_nextcloud')
    if not current['retired']:
        apply_snapshot(material, {**base, 'retired': True}, actor=actor)
    revision = _revision_for_snapshot(state, snapshot_for_material(material), actor=actor,
                                      source=StudioIdeaRevision.Source.NEXTCLOUD, tombstone=True)
    StudioNoteSource.objects.filter(material=material).update(withdrawn=True, observed_at=timezone.now())
    return _set_state(state, local_revision=revision, common_revision=revision, remote_revision=revision,
                      status=StudioIdeaSyncState.Status.DELETED, deleted_at=timezone.now(), last_synced_at=timezone.now())


def pull_state(state, *, actor=None):
    _require_binding(state)
    material = StudioMaterial.objects.select_related('author').get(pk=state.material_id)
    from .nextcloud_bridge import ensure_user
    identity = ensure_user(material.author)
    if not state.native_file_id:
        raise IdeaSyncError('nextcloud_note_not_created')
    remote = _get_remote(identity, state.native_file_id)
    if remote is None:
        with transaction.atomic():
            material = StudioMaterial.objects.select_for_update().get(pk=state.material_id)
            locked = _state_for_material(material, lock=True)
            if locked.native_file_id != state.native_file_id or _open_conflict(locked):
                return locked
            return _apply_missing_remote(locked, material, actor=actor)
    result, conflict = apply_remote_note(material, remote, actor=actor)
    if conflict:
        raise IdeaSyncConflict(str(conflict.id))
    return StudioIdeaSyncState.objects.get(pk=state.pk)


@transaction.atomic
def request_card_sync(state, operation, *, actor):
    """Reuse the caller's current receipt on a duplicate click or explicit lock retry."""
    state = StudioIdeaSyncState.objects.select_for_update().get(pk=state.pk)
    _require_binding(state)
    revision = str(state.local_revision_id or '')
    # Serialize enqueue with local changes, but leave the lock before the
    # on-commit wakeup. A pending job keeps its existing backoff and lease.
    prior = StudioIdeaOutbox.objects.select_for_update().filter(
        state=state, source='studio', operation=operation, payload__actor_id=actor.pk,
        payload__revision_id=revision,
    ).order_by('-created_at', '-pk').first()
    if prior and prior.status in ('pending', 'processing'):
        return prior
    if (prior and operation == 'push' and prior.status == 'failed' and state.status == 'failed'
            and prior.last_error == state.last_error == 'notes_http_423' and not _open_conflict(state)):
        # A manual Push can resume a receipt exhausted on the previous release.
        # Keep the original UUID, event and attempt count. At or beyond the
        # retry ceiling only this explicit attempt is allowed.
        prior.status = StudioIdeaOutbox.Status.PENDING
        prior.available_at = timezone.now()
        prior.locked_at = None
        prior.save(update_fields=['status', 'available_at', 'locked_at', 'updated_at'])
        _set_state(state, status=StudioIdeaSyncState.Status.PENDING)
        transaction.on_commit(lambda oid=str(prior.pk): _kick(oid))
        return prior
    return enqueue_outbox(state, operation, actor=actor, payload={'revision_id': revision})


def enqueue_outbox(state, operation, *, actor=None, payload=None, event=None):
    payload = dict(payload or {})
    if actor is not None:
        payload.setdefault('actor_id', actor.pk)
    if event is None:
        event = StudioIdeaEvent.objects.create(
            event_key=f'local:{uuid.uuid4()}', source='studio', event_type=operation,
            state=state, native_file_id=state.native_file_id,
            shared_id=state.shared_id, payload=payload, payload_sha256=_json_hash(payload),
            occurred_at=timezone.now(),
        )
    outbox = StudioIdeaOutbox.objects.create(
        event=event, state=state, operation=operation, source=event.source,
        payload=payload, status=StudioIdeaOutbox.Status.PENDING,
    )
    transaction.on_commit(lambda oid=str(outbox.pk): _kick(oid))
    return outbox


_WORK_QUEUE = queue.Queue(maxsize=256)
_WORKER_STARTED = False
_WORKER_LOCK = threading.Lock()


def _kick(outbox_id):
    # SQLite is used for the unit suite, where a daemon DB connection would
    # race TestCase teardown. The durable management command remains the
    # fallback for every deployment and for workers after restart.
    if connection.vendor == 'sqlite' or getattr(settings, 'STUDIO_IDEA_SYNC_DISABLE_AUTOWORKER', False):
        return
    global _WORKER_STARTED
    with _WORKER_LOCK:
        if not _WORKER_STARTED:
            threading.Thread(target=_outbox_worker, name='studio-idea-sync', daemon=True).start()
            _WORKER_STARTED = True
    try:
        _WORK_QUEUE.put_nowait(outbox_id)
    except queue.Full:
        logger.warning('Idea Bank sync queue is full; durable outbox remains pending.')


def _outbox_worker():
    while True:
        try:
            outbox_id = _WORK_QUEUE.get()
            close_old_connections()
            process_outbox(limit=1, outbox_id=outbox_id)
        except Exception:
            logger.exception('Idea Bank outbox worker failed')
        finally:
            close_old_connections()
            try:
                _WORK_QUEUE.task_done()
            except ValueError:
                pass


def _process_row(row):
    state = row.state
    actor = None
    actor_id = (row.payload or {}).get('actor_id') if isinstance(row.payload, dict) else None
    if actor_id:
        from django.contrib.auth import get_user_model
        actor = get_user_model().objects.filter(pk=actor_id).first()
    if row.operation == 'event':
        try:
            process_event(row.event)
        finally:
            # The callback never waits on the card's lock. Bind this receipt
            # only after the worker has resolved the native file identity.
            row.state_id = row.event.state_id
        return
    if not state:
        return
    if row.operation in {'push', 'delete', 'sync'}:
        result = sync_card_to_nextcloud(state, actor=actor)
    elif row.operation == 'pull':
        result = pull_state(state, actor=actor)
    else:
        raise IdeaSyncError('unknown_sync_operation')
    if result.status == StudioIdeaSyncState.Status.CONFLICT:
        raise IdeaSyncConflict('idea_conflict_requires_resolution')


def process_outbox(*, limit=50, outbox_id=None):
    now = timezone.now()
    processed = succeeded = failed = 0
    # A worker can exit after claiming a row but before acknowledging it.
    # Retry only expired claims. Fresh operations remain owned by their worker.
    if outbox_id is None:
        StudioIdeaOutbox.objects.filter(
            status=StudioIdeaOutbox.Status.PROCESSING, locked_at__lt=now - timedelta(minutes=10),
        ).update(status=StudioIdeaOutbox.Status.PENDING, locked_at=None, available_at=now)
        ids = list(StudioIdeaOutbox.objects.filter(
            status=StudioIdeaOutbox.Status.PENDING, available_at__lte=now,
        ).order_by('created_at').values_list('pk', flat=True)[:max(1, int(limit))])
    else:
        # A callback wakeup is for one specific receipt, not the oldest
        # retry in the entire workspace. The timer still drains the backlog.
        ids = [outbox_id]
    for pk in ids:
        with transaction.atomic():
            row = StudioIdeaOutbox.objects.select_for_update(of=('self',)).select_related('state', 'event').filter(
                pk=pk, status=StudioIdeaOutbox.Status.PENDING, available_at__lte=now,
            ).first()
            if not row:
                continue
            row.status = StudioIdeaOutbox.Status.PROCESSING
            row.attempts += 1
            row.locked_at = now
            row.save(update_fields=['status', 'attempts', 'locked_at', 'updated_at'])
        try:
            _process_row(row)
        except IdeaSyncConflict as exc:
            row.status = StudioIdeaOutbox.Status.FAILED
            row.last_error = str(exc)[:240]
            failed += 1
            if row.state_id:
                StudioIdeaSyncState.objects.filter(pk=row.state_id).update(status=StudioIdeaSyncState.Status.CONFLICT,
                                                                            last_error=str(exc)[:240])
        except (IdeaSyncUnavailable, NotesError, OSError, TimeoutError) as exc:
            row.last_error = _retry_reason(exc)
            locked = row.last_error == 'notes_http_423'
            # Text can keep a native file locked beyond the ordinary retry
            # window. Respect its lock. Keep the same receipt and re-read the
            # native version before each conditional write, even on recovery.
            retry = row.attempts < (16 if locked else 9)
            delay = 2 ** min(row.attempts, 9)
            if locked:
                delay = min(300, 30 * 2 ** min(row.attempts - 1, 4))
            row.status = StudioIdeaOutbox.Status.PENDING if retry else StudioIdeaOutbox.Status.FAILED
            row.available_at = timezone.now() + timedelta(seconds=delay)
            failed += 1
            if row.state_id:
                status = StudioIdeaSyncState.Status.PENDING if locked else StudioIdeaSyncState.Status.OFFLINE
                states = StudioIdeaSyncState.objects.filter(pk=row.state_id)
                if row.state:
                    # Do not let a delayed failure hide a newly committed edit or conflict.
                    states = states.filter(local_revision_id=row.state.local_revision_id,
                                           last_synced_at=row.state.last_synced_at)
                states.exclude(status=StudioIdeaSyncState.Status.CONFLICT).update(
                    status=status if retry else StudioIdeaSyncState.Status.FAILED,
                    last_error=row.last_error,
                )
        except Exception as exc:
            row.status = StudioIdeaOutbox.Status.FAILED
            row.last_error = str(exc)[:240] if isinstance(exc, IdeaSyncError) else 'idea_sync_failed'
            failed += 1
            logger.warning('Idea Bank sync operation failed without exposing payload contents.')
        else:
            row.status = StudioIdeaOutbox.Status.SUCCEEDED
            row.processed_at = timezone.now()
            row.last_error = ''
            succeeded += 1
            if row.event_id and row.operation != 'event':
                StudioIdeaEvent.objects.filter(pk=row.event_id).update(status=StudioIdeaEvent.Status.PROCESSED,
                                                                        processed_at=timezone.now())
        StudioIdeaOutbox.objects.filter(
            pk=row.pk, status=StudioIdeaOutbox.Status.PROCESSING, locked_at=row.locked_at,
        ).update(status=row.status, state_id=row.state_id, available_at=row.available_at, last_error=row.last_error,
                 processed_at=row.processed_at, updated_at=timezone.now(), locked_at=None)
        processed += 1
    return {'processed': processed, 'succeeded': succeeded, 'failed': failed, 'pending': StudioIdeaOutbox.objects.filter(status='pending').count()}


@transaction.atomic
def record_remote_event(payload, *, event_key, source='nextcloud'):
    """Persist a signed event once and enqueue it, tolerating redelivery."""
    raw_hash = _json_hash(payload)
    try:
        with transaction.atomic():
            event = StudioIdeaEvent.objects.create(
                id=uuid.UUID(str(payload.get('event_id') or uuid.uuid4())),
                event_key=str(event_key)[:180], source=source,
                event_type=str(payload.get('event_type') or 'changed')[:32],
                native_file_id=native_file_id(payload['file_id']) if payload.get('file_id') is not None else None,
                shared_id=uuid.UUID(str(payload['shared_id'])) if payload.get('shared_id') else None,
                payload=payload, payload_sha256=raw_hash,
                occurred_at=timezone.now(),
            )
    except IntegrityError:
        event = StudioIdeaEvent.objects.filter(event_key=str(event_key)[:180]).first()
        if event and event.payload_sha256 != raw_hash:
            raise IdeaSyncError('event_id_conflict')
        if event and hasattr(event, 'outbox'):
            return event, False
        if not event:
            raise
        return event, False
    # A Notes PUT or DELETE can synchronously call us while the sending
    # transaction holds the state row FOR UPDATE. Even a foreign key to that
    # row can wait on it at COMMIT. Persist both receipts independently, then
    # resolve and verify the binding in process_event after acknowledgement.
    enqueue_outbox(None, 'event', payload=payload, event=event)
    return event, True


def process_event(event):
    payload = event.payload if isinstance(event.payload, dict) else {}
    state = event.state
    if not state and payload.get('shared_id'):
        state = StudioIdeaSyncState.objects.filter(shared_id=payload['shared_id']).first()
    if not state and payload.get('file_id') is not None:
        try:
            state = StudioIdeaSyncState.objects.filter(native_file_id=native_file_id(payload['file_id'])).first()
        except ValueError:
            state = None
    if not state:
        # A signed event for a new native note has no shared identity yet.
        # Resolve the owner from the listener metadata and use the same
        # publication, membership and attribution gates as the recovery pass.
        # Events without a verified owner remain ignored and are never matched
        # by title or content.
        owner_uid = str(payload.get('owner_uid') or '').strip()
        identity = NextcloudIdentity.objects.select_related('user').filter(
            username=owner_uid, user__is_active=True,
        ).first() if owner_uid else None
        from .studio_note_sync import _local_instance
        if _local_instance() and identity and identity.username == f'gravitas-u-{identity.user_id}':
            workspace = _canonical_workspace(WorkspaceProfile.Purpose.CORE)
            if workspace:
                if publishing_native_file(workspace, identity.user_id):
                    raise IdeaSyncUnavailable('native_note_not_visible')
                from .studio_note_sync import _apply
                note = None
                try:
                    note = _get_remote(identity, native_file_id(payload['file_id']))
                except (KeyError, TypeError, ValueError) as exc:
                    raise IdeaSyncError('invalid_native_identity') from exc
                if note is None and event.event_type != 'deleted':
                    raise IdeaSyncUnavailable('native_note_not_visible')
                try:
                    result = _apply(workspace, identity, native_file_id(payload['file_id']), note, timezone.now())
                    if result == 'deferred':
                        raise IdeaSyncUnavailable('native_note_not_visible')
                except IdeaSyncUnavailable:
                    raise
                except Exception:
                    # The durable event remains available for the fallback
                    # reconciliation. Do not expose note contents in logs.
                    logger.warning('New Idea Bank event could not be adopted; recovery will retry.')
                link = StudioNoteSource.objects.filter(
                    workspace=workspace, file_id=native_file_id(payload['file_id']),
                ).select_related('material__idea_sync_state').first()
                if link and hasattr(link.material, 'idea_sync_state'):
                    state = link.material.idea_sync_state
                    event.state = state
        if not state:
            event.status = StudioIdeaEvent.Status.IGNORED
            event.processed_at = timezone.now()
            event.save(update_fields=['status', 'processed_at'])
            return
    event.state = state
    event.status = StudioIdeaEvent.Status.PROCESSING
    event.attempts += 1
    event.save(update_fields=['state', 'status', 'attempts'])
    from .nextcloud_bridge import ensure_user
    identity = ensure_user(state.material.author)
    if (payload.get('owner_uid') and payload['owner_uid'] != identity.username) or (
            payload.get('file_id') is not None and native_file_id(payload['file_id']) != state.native_file_id):
        raise IdeaSyncError('native_identity_mismatch')
    note = _get_remote(identity, state.native_file_id)
    if note is None:
        if pull_state(state).status == StudioIdeaSyncState.Status.CONFLICT:
            raise IdeaSyncConflict('idea_conflict_requires_resolution')
    else:
        result, conflict = apply_remote_note(state.material, note, observed_at=timezone.now())
        if conflict:
            raise IdeaSyncConflict(str(conflict.id))
    event.status = StudioIdeaEvent.Status.PROCESSED
    event.processed_at = timezone.now()
    event.save(update_fields=['status', 'processed_at'])


def resolve_conflict(conflict_id, *, actor, strategy, merged_snapshot=None, return_job=False):
    with transaction.atomic():
        conflict = StudioIdeaConflict.objects.select_for_update(of=('self',)).select_related(
            'state__material__thread', 'state__local_revision', 'state__common_revision',
        ).filter(pk=conflict_id, status=StudioIdeaConflict.Status.OPEN).first()
        if not conflict:
            raise IdeaSyncError('conflict_not_found')
        if strategy == 'cancel':
            return (conflict, None) if return_job else conflict
        if strategy == 'keep_nextcloud':
            if conflict.nextcloud_snapshot.get('unavailable'):
                raise IdeaSyncError('native_snapshot_unavailable')
            snapshot = conflict.nextcloud_snapshot
        elif strategy == 'keep_studio':
            snapshot = conflict.studio_snapshot
        elif strategy == 'merge':
            if not isinstance(merged_snapshot, dict):
                raise ValueError('merged_snapshot_required')
            snapshot = merged_snapshot
        else:
            raise ValueError('invalid_conflict_strategy')
        snapshot = normalize_snapshot(snapshot, fallback=conflict.studio_snapshot)
        material = conflict.state.material
        apply_snapshot(material, snapshot, actor=actor)
        revision = _revision_for_snapshot(conflict.state, snapshot, actor=actor,
                                          source=StudioIdeaRevision.Source.RESOLUTION,
                                          parent=conflict.state.local_revision,
                                          base=conflict.state.common_revision)
        conflict.state.local_revision = revision
        if conflict.nextcloud_snapshot.get('retired') and not snapshot['retired']:
            conflict.state.deleted_at = timezone.now()
        conflict.state.status = StudioIdeaSyncState.Status.LOCAL
        conflict.state.last_error = ''
        conflict.state.save(update_fields=['local_revision', 'status', 'deleted_at', 'last_error', 'updated_at'])
        conflict.status = StudioIdeaConflict.Status.RESOLVED
        conflict.resolution = strategy
        conflict.resolved_by = actor
        conflict.resolved_at = timezone.now()
        conflict.save(update_fields=['status', 'resolution', 'resolved_by', 'resolved_at', 'updated_at'])
        job = enqueue_outbox(conflict.state, 'push', actor=actor, payload={'revision_id': str(revision.pk)})
    return (conflict, job) if return_job else conflict


def restore_revision(state, revision_id, *, actor, return_job=False, expected_revision=None):
    with transaction.atomic():
        # Use the same lock order as edits and outgoing sync.
        StudioMaterial.objects.select_for_update().get(pk=state.material_id)
        state = StudioIdeaSyncState.objects.select_for_update(of=('self',)).select_related('material__thread').get(pk=state.pk)
        _require_binding(state)
        if expected_revision is not None and str(state.local_revision_id) != str(expected_revision):
            raise IdeaSyncConflict('stale_idea_revision')
        if _open_conflict(state):
            raise IdeaSyncConflict('idea_conflict_requires_resolution')
        if state.material.retired and not (state.local_revision_id and state.local_revision.is_tombstone):
            raise IdeaSyncConflict('content_card_unavailable')
        revision = StudioIdeaRevision.objects.get(pk=revision_id, state=state)
        snapshot = normalize_snapshot(revision.snapshot)
        snapshot['retired'] = False
        apply_snapshot(state.material, snapshot, actor=actor)
        created = _revision_for_snapshot(state, snapshot, actor=actor,
                                         source=StudioIdeaRevision.Source.RESTORE,
                                         parent=state.local_revision, base=state.common_revision)
        state.local_revision = created
        state.status = StudioIdeaSyncState.Status.LOCAL
        # Keep the deletion marker until the restored native note is verified.
        state.save(update_fields=['local_revision', 'status', 'updated_at'])
        job = enqueue_outbox(state, 'push', actor=actor, payload={'revision_id': str(created.pk)})
    return (created, job) if return_job else created


def revision_history(state):
    return list(state.revisions.select_related('author', 'editor').order_by('-created_at', '-pk'))


def revision_diff(left, right):
    left = normalize_snapshot(left)
    right = normalize_snapshot(right)
    fields = {}
    for field in SYNC_FIELDS:
        if left.get(field) == right.get(field):
            continue
        entry = {'from': left.get(field), 'to': right.get(field)}
        if field == 'body':
            entry['lines'] = list(difflib.unified_diff(
                str(left.get(field) or '').splitlines(), str(right.get(field) or '').splitlines(),
                fromfile='previous', tofile='current', lineterm='',
            ))[:400]
        fields[field] = entry
    return fields
