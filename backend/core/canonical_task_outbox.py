"""Durably reconcile locally committed Core task edits with canonical Nextcloud files.

This is intentionally executed by a systemd worker, never inside task PATCH.
DB commit is confirmed immediately; Nextcloud sync is separate and conflict-aware.
"""
import logging
from datetime import timedelta

from django.db.models import F
from django.utils import timezone

from .canonical_models import CanonicalTaskSyncOutbox, CanonicalFile, CanonicalProject
from .canonical_projects import CanonicalConflict, export_object
from . import canonical_journal
from .operating_models import OperatingTask
from .workspace_studio_trash_models import is_trashed

from .workspace_studio_trash_models import exclude_retired_projects
from .workspace_studio_trash_models import project_is_trashed

logger = logging.getLogger(__name__)


def queue_task_sync(task):
    """Enqueue a committed task snapshot while its row is locked."""
    job, created = CanonicalTaskSyncOutbox.objects.get_or_create(
        project_id=task.project_id, task_id=task.pk,
        defaults={'generation': 1, 'next_attempt_at': timezone.now()},
    )
    if not created:
        CanonicalTaskSyncOutbox.objects.filter(pk=job.pk).update(
            generation=F('generation') + 1, next_attempt_at=timezone.now(),
            state='pending', last_error='', attempts=0,
        )


def process_task_sync_outbox(*, limit=5):
    now = timezone.now()
    # Adoption may have captured an earlier task snapshot. Keep the durable
    # edit queued until the native folder and its initial export have committed.
    due = exclude_retired_projects(CanonicalTaskSyncOutbox.objects.filter(
        next_attempt_at__lte=now, state='pending', project__canonical_storage__enabled=True,
    ))
    jobs = list(due.order_by('next_attempt_at', 'pk')[:max(1, min(limit, 10))])
    totals = {'synced': 0, 'deferred': 0, 'conflict': 0, 'skipped': 0}
    for job in jobs:
        attempt = job.attempts + 1
        claimed = due.filter(pk=job.pk, generation=job.generation, attempts=job.attempts).update(
            next_attempt_at=timezone.now() + timedelta(minutes=8), attempts=attempt,
        )
        if not claimed:
            continue
        lease = CanonicalTaskSyncOutbox.objects.filter(pk=job.pk, generation=job.generation, attempts=attempt)
        try:
            with canonical_journal.canonical_operation():
                # Serialize native writers before loading the projection. No
                # lock on the task or job row is held while DAV is in flight.
                storage = CanonicalProject.objects.select_for_update(no_key=True).get(
                    project_id=job.project_id, enabled=True,
                )
                if not lease.exists() or project_is_trashed(job.project_id):
                    continue
                canonical_journal.recover_project(storage.project)
                task = OperatingTask.objects.filter(pk=job.task_id, project_id=job.project_id).first()
                # The object must be read from the latest DB projection and
                # conflicts with changed native ETags must fail closed.
                # Never recreate a deleted task; its immutable audit rows
                # still need mirroring before the witness can be removed.
                if task is not None:
                    if is_trashed(task.workspace, 'task', task.pk):
                        from .canonical_signals import archive_object
                        archive_object(task)
                    else:
                        export_object(task, reject_external_changes=True)
                # Project task PATCH commits its immutable audit rows in the
                # same SQL transaction. Mirror every not-yet-exported row
                # before clearing the task's durable synchronization witness.
                from .platform_models import ProjectAuditEvent
                exported_audits = CanonicalFile.objects.filter(
                    project_id=job.project_id, object_type='ProjectAuditEvent',
                    deleted=False,
                ).values_list('object_id', flat=True)
                audits = ProjectAuditEvent.objects.filter(
                    project_id=job.project_id, object_type='OperatingTask',
                    object_id=str(job.task_id), action__in=('task_created', 'task_updated'),
                ).exclude(pk__in=exported_audits).order_by('pk')
                for audit in audits:
                    export_object(audit, reject_external_changes=True)
            # Concurrent later saves increment generation and remain queued;
            # successful export of an earlier snapshot cannot clear them.
            lease.delete()
            totals['synced' if task is not None else 'skipped'] += 1
        except CanonicalConflict:
            lease.update(state='conflict', last_error='native_revision_conflict')
            logger.warning('Task canonical sync needs native revision review: job=%s', job.pk)
            totals['conflict'] += 1
        except Exception as exc:
            delay = min(30, 2 ** min(attempt, 4))
            lease.update(next_attempt_at=timezone.now() + timedelta(minutes=delay),
                         last_error=type(exc).__name__[:128])
            logger.warning('Task canonical sync deferred: job=%s reason=%s',
                           job.pk, type(exc).__name__)
            totals['deferred'] += 1
    return totals
