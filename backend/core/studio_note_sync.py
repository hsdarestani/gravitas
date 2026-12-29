"""Publish explicitly filed Nextcloud Notes as ordinary Work Studio materials.

The shared bank is one way. Only the exact category below is a publishing
destination. A child category chooses the existing thread, a grandchild the
subthread. There is no implicit adoption by title or user display name.
"""
from collections import Counter
import hashlib
import json
import logging

from django.conf import settings
from django.db import transaction

from .email_verification import is_email_verified
from .layer_access import module_access_level
from .layer_models import ModuleGrant
from .models import (NextcloudIdentity, StudioBankThread, StudioMaterial, StudioNoteSource,
                     Workspace, WorkspaceMembership)
from .nextcloud_notes import native_file_id
from .platform_models import WorkspaceProfile
from .platform_runtime_v3 import _canonical_workspace

ROOT = 'GraviQuest Team Ideas'
logger = logging.getLogger(__name__)


def _local_instance():
    if not settings.WORKSPACE_STUDIO_ENABLED:
        return False
    if getattr(settings, 'GRAVIQUEST_STAGING', False):
        return (settings.PUBLIC_BASE_URL == 'https://staging.graviquest.com'
                and settings.NEXTCLOUD_PUBLIC_URL == 'https://staging.graviquest.com/nextcloud'
                and settings.NEXTCLOUD_INTERNAL_URL == 'http://127.0.0.1:18081')
    return (settings.PUBLIC_BASE_URL == 'https://graviquest.com'
            and settings.NEXTCLOUD_PUBLIC_URL == 'https://cloud.graviquest.com'
            and settings.NEXTCLOUD_INTERNAL_URL == 'http://127.0.0.1:8081')


def _target(category):
    if category == ROOT:
        return ['Nextcloud ideas']
    if not isinstance(category, str) or not category.startswith(ROOT + '/'):
        return None
    parts = category.split('/')[1:]
    if len(parts) > 2 or any(
        not 1 <= len(part) <= 70 or part != part.strip() or part in {'.', '..'}
        or not part.isprintable() or '\\' in part for part in parts
    ):
        raise ValueError('invalid_thread')
    return parts


def _digest(card):
    fields = [card.thread_id, card.title, card.body, card.kind, card.filename, card.url, card.mime]
    return hashlib.sha256(json.dumps(fields).encode()).hexdigest()


def _thread(workspace, author, parts):
    rows = StudioBankThread.objects.filter(workspace=workspace)
    parent = None
    for part in parts:
        matches = list(rows.filter(parent=parent, title=part)[:2])
        if len(matches) > 1:
            raise ValueError('ambiguous_thread')
        if matches:
            parent = matches[0]
        else:
            if rows.count() >= 50:
                raise ValueError('thread_limit')
            parent = rows.create(workspace=workspace, parent=parent, title=part, author=author, icon='light', tone='blue')
    return parent


@transaction.atomic
def _apply(workspace, identity, file_id, note, observed_at):
    # Same lock order as content_bank. No native network request holds a DB lock.
    Workspace.objects.select_for_update(no_key=True).get(pk=workspace.pk)
    current = NextcloudIdentity.objects.select_related('user').filter(
        pk=identity.pk, username=identity.username, user_id=identity.user_id, user__is_active=True,
    ).first()
    if not current or current.username != f'gravitas-u-{current.user_id}':
        return 'denied'
    user = current.user
    membership = WorkspaceMembership.objects.select_for_update().filter(workspace=workspace, user=user)
    if (not membership.exists() or not is_email_verified(user) or
            module_access_level(user, 'core') not in {
                ModuleGrant.AccessLevel.EDIT, ModuleGrant.AccessLevel.MANAGE,
                ModuleGrant.AccessLevel.PARTICIPATE}):
        return 'denied'
    from .studio_idea_sync import binding_collision, publishing_native_file
    links = StudioNoteSource.objects.select_for_update().select_related('material__thread').filter(
        workspace=workspace, file_id=file_id)
    link = links.first()
    if not link and note is not None:
        if publishing_native_file(workspace, user.pk):
            return 'deferred'
        # A sender may have committed between the first lookup and the
        # outbox check. Re-read the exact file identity before creating.
        link = links.first()
    card = link.material if link else None
    if link:
        if card.author_id != user.pk or card.thread.workspace_id != workspace.pk:
            return 'denied'
        state = getattr(card, 'idea_sync_state', None)
        if state and binding_collision(state):
            return 'conflicts'
        if observed_at <= link.observed_at:
            return 'stale'
        link.observed_at = observed_at
        link.save(update_fields=['observed_at'])
        # A team member can remove a card in Studio. Respect that tombstone
        # until the owner explicitly restores or pushes it.
        if card.retired and not link.withdrawn:
            return 'removed'
    if note is not None and (note.get('error') or not isinstance(note.get('category'), str)):
        raise ValueError('incomplete_note')
    parts = _target(note['category']) if note is not None else None
    if not parts:
        if not link or link.withdrawn:
            return 'unchanged'
        card.retired = link.withdrawn = True
        card.save(update_fields=['retired'])
        link.save(update_fields=['withdrawn'])
        return 'withdrawn'
    if note.get('readonly') or note.get('shared'):
        return 'denied'
    # A native reappearance explicitly restores the remote tombstone. Clear
    # the legacy flag before the revision engine compares the two sides.
    if link and link.withdrawn and card.retired:
        card.retired = False
        card.save(update_fields=['retired'])
        link.withdrawn = False
        link.save(update_fields=['withdrawn'])
    title, body = note.get('title'), note.get('content')
    if (not isinstance(title, str) or not 1 <= len(title.strip()) <= 120 or not title.isprintable()
            or not isinstance(body, str) or not body.strip() or len(body) > 163840 or '\x00' in body):
        raise ValueError('invalid_material')
    if not link or link.withdrawn:
        if StudioMaterial.objects.filter(thread__workspace=workspace, retired=False).count() >= 150:
            raise ValueError('material_limit')
    thread = _thread(workspace, user, parts)
    if not link:
        card = StudioMaterial(author=user, thread=thread, title=title.strip(), body=body.strip(),
                              kind='note' if len(body.strip()) <= 6000 else 'markdown',
                              filename=f'idea-{file_id}.md' if len(body.strip()) > 6000 else '')
        card.save()
        link = StudioNoteSource.objects.create(
            workspace=workspace, file_id=file_id, observed_at=observed_at,
            snapshot=_digest(card), material=card,
        )
        from .studio_idea_sync import record_remote_baseline
        record_remote_baseline(card, note, actor=user)
        return 'created'

    # All edits after the baseline pass through the immutable revision graph.
    from .studio_idea_sync import apply_remote_note
    result, conflict = apply_remote_note(card, note, actor=user, observed_at=observed_at)
    if conflict:
        return 'conflicts'
    if result == 'unchanged':
        return 'unchanged'
    return 'updated'


def sync_ideas(user, identity, notes, *, observed_at, reserved_ids, get_note):
    """Use the same account-scoped Notes response as the native reconciliation."""
    counts = Counter()
    if (not _local_instance() or not user.is_active or not user.pk or getattr(identity, 'user_id', None) != user.pk
            or identity.username != f'gravitas-u-{user.pk}'):
        return counts
    workspace = _canonical_workspace(WorkspaceProfile.Purpose.CORE)
    if not workspace or not WorkspaceMembership.objects.filter(workspace=workspace, user=user).exists():
        return counts
    # Event delivery is the primary path. The periodic Notes reconciliation
    # remains a bounded recovery pass and skips linked objects whose remote and
    # local revision hashes have not changed since the common baseline.
    links = {
        row.file_id: row for row in StudioNoteSource.objects.filter(
            workspace=workspace, material__author=user,
        ).select_related('material__thread', 'material__idea_sync_state__local_revision',
                         'material__idea_sync_state__remote_revision')
    }
    active = set(links)
    seen = set()
    for note in notes:
        try:
            file_id = native_file_id(note['id'])
            if file_id in seen or file_id in reserved_ids:
                continue
            seen.add(file_id)
            if file_id not in active and not _target(note.get('category')):
                continue
            link = links.get(file_id)
            if link and observed_at > link.observed_at:
                state = getattr(link.material, 'idea_sync_state', None)
                if state and state.remote_revision_id and state.local_revision_id:
                    from .studio_idea_sync import _json_hash, remote_snapshot, snapshot_for_material
                    remote_hash = _json_hash(remote_snapshot(note, current=snapshot_for_material(link.material)))
                    local_hash = _json_hash(snapshot_for_material(link.material))
                    if (state.remote_revision.content_hash == remote_hash
                            and state.local_revision.content_hash == local_hash
                            and not link.withdrawn):
                        link.observed_at = observed_at
                        link.save(update_fields=['observed_at'])
                        continue
            counts[_apply(workspace, identity, file_id, note, observed_at)] += 1
        except ValueError:
            counts['invalid'] += 1
        except Exception:
            # One bad item must not block other notes or leak their contents into logs.
            logger.warning('Studio idea import failed for a native note. Retry on next reconciliation.')
            counts['errors'] += 1
    # A missing entry in a partial list is not proof of deletion. Confirm it
    # with the same user's Notes client before retiring the exact linked card.
    for file_id in active - seen - reserved_ids:
        try:
            note = get_note(identity, file_id)
            if note is not None and native_file_id(note.get('id')) != file_id:
                raise ValueError('note_identity_mismatch')
            counts[_apply(workspace, identity, file_id, note, observed_at)] += 1
        except Exception:
            logger.warning('Studio idea verification failed. Preserving the current card.')
            counts['errors'] += 1
    return counts
