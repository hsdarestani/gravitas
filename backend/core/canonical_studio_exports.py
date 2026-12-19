"""Reconcile Studio notes and audit events through the canonical DAV journal."""
import logging
from datetime import timedelta

from django.utils import timezone

from .canonical_journal import canonical_operation, recover_project
from .canonical_models import CanonicalProject, CanonicalStudioExport
from .canonical_projects import CanonicalConflict, active, export_object, suppress
from .models import KnowledgeResource
from .platform_api import _audit
from .platform_models import ProjectAuditEvent
from .studio_storage import team_folder_pending
from .workspace_studio_trash_models import WorkspaceStudioTrash

from .workspace_studio_trash_models import exclude_retired_projects
from .workspace_studio_trash_models import project_is_trashed

logger = logging.getLogger(__name__)
EXPORT_MODELS = {'KnowledgeResource': KnowledgeResource, 'ProjectAuditEvent': ProjectAuditEvent}


def queue_studio_export(obj):
    # If adoption races with the save, either the pending marker or the
    # enabled canonical project is observable. Both cases warrant a job.
    if not (team_folder_pending(obj.project_id) or active(obj.project)):
        return False
    job, created = CanonicalStudioExport.objects.get_or_create(
        project_id=obj.project_id, object_type=obj.__class__.__name__, object_id=obj.pk,
        defaults={'next_attempt_at': timezone.now()},
    )
    if not created:
        CanonicalStudioExport.objects.filter(pk=job.pk).update(
            attempts=0, state='pending', last_error='', next_attempt_at=timezone.now(),
        )
    return True


def studio_audit(project, user, action, obj):
    with suppress():
        event = _audit(project, user, action, obj)
    return queue_studio_export(event)


def process_studio_exports(*, limit):
    due = exclude_retired_projects(CanonicalStudioExport.objects.filter(
        state='pending', next_attempt_at__lte=timezone.now(), project__canonical_storage__enabled=True,
    ))
    totals = {'synced': 0, 'deferred': 0, 'conflict': 0, 'skipped': 0}
    for job in list(due.order_by('next_attempt_at', 'pk')[:max(1, min(limit, 10))]):
        attempt = job.attempts + 1
        leased_until = timezone.now() + timedelta(minutes=8)
        if not due.filter(pk=job.pk, attempts=job.attempts, next_attempt_at=job.next_attempt_at).update(
            attempts=attempt, next_attempt_at=leased_until,
        ):
            continue
        lease = CanonicalStudioExport.objects.filter(
            pk=job.pk, attempts=attempt, next_attempt_at=leased_until,
        )
        try:
            with canonical_operation():
                state = CanonicalProject.objects.select_for_update(no_key=True).get(
                    project_id=job.project_id, enabled=True,
                )
                if not lease.exists() or project_is_trashed(job.project_id):
                    continue
                obj = EXPORT_MODELS[job.object_type].objects.filter(pk=job.object_id, project_id=job.project_id).first()
                if obj:
                    recover_project(state.project)
                    if job.object_type == 'KnowledgeResource' and WorkspaceStudioTrash.objects.filter(
                            kind__in=('project-note', 'resource'), object_id=str(obj.pk)).exists():
                        from .canonical_signals import archive_object
                        archive_object(obj)
                    else:
                        export_object(obj, reject_external_changes=True)
            lease.delete()
            totals['synced' if obj else 'skipped'] += 1
        except CanonicalConflict:
            lease.update(state='conflict', last_error='native_revision_conflict')
            logger.warning('Studio canonical export needs native revision review: job=%s', job.pk)
            totals['conflict'] += 1
        except Exception as exc:
            lease.update(next_attempt_at=timezone.now() + timedelta(minutes=2 ** min(attempt, 4)),
                         last_error=type(exc).__name__[:128])
            logger.warning('Studio canonical export deferred: job=%s reason=%s', job.pk, type(exc).__name__)
            totals['deferred'] += 1
    return totals
