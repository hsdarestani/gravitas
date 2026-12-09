"""Reconcile Studio notes and audit events through the canonical DAV journal."""
import logging
from datetime import timedelta

from django.db.models import F
from django.utils import timezone

from .canonical_journal import canonical_operation, recover_project
from .canonical_models import CanonicalProject, CanonicalStudioExport
from .canonical_projects import CanonicalConflict, active, export_object, suppress
from .models import KnowledgeResource
from .platform_api import _audit
from .platform_models import ProjectAuditEvent
from .studio_storage import team_folder_pending

logger = logging.getLogger(__name__)
EXPORT_MODELS = {'KnowledgeResource': KnowledgeResource, 'ProjectAuditEvent': ProjectAuditEvent}


def queue_studio_export(obj):
    # If adoption races with the save, either the pending marker or the
    # enabled canonical project is observable. Both cases warrant a job.
    if not (team_folder_pending(obj.project_id) or active(obj.project)):
        return False
    CanonicalStudioExport.objects.get_or_create(
        project_id=obj.project_id, object_type=obj.__class__.__name__, object_id=obj.pk,
        defaults={'next_attempt_at': timezone.now()},
    )
    return True


def studio_audit(project, user, action, obj):
    with suppress():
        event = _audit(project, user, action, obj)
    return queue_studio_export(event)


def process_studio_exports(*, limit, project_id=None, confirmed_journals=None):
    due = CanonicalStudioExport.objects.filter(
        state='pending', next_attempt_at__lte=timezone.now(), project__canonical_storage__enabled=True,
    )
    if project_id is not None:
        due = due.filter(project_id=project_id)
    if confirmed_journals is None:
        confirmed_journals = {}
    totals = {'synced': 0, 'deferred': 0, 'conflict': 0, 'skipped': 0}
    for job in list(due.order_by('next_attempt_at', 'pk')[:max(1, min(limit, 10))]):
        if not due.filter(pk=job.pk, attempts=job.attempts).update(
            attempts=F('attempts') + 1, next_attempt_at=timezone.now() + timedelta(minutes=8),
        ):
            continue
        attempt = job.attempts + 1
        lease = CanonicalStudioExport.objects.filter(pk=job.pk, attempts=attempt)
        try:
            with canonical_operation():
                state = CanonicalProject.objects.select_for_update(no_key=True).get(
                    project_id=job.project_id, enabled=True,
                )
                if not lease.exists():
                    continue
                obj = EXPORT_MODELS[job.object_type].objects.filter(pk=job.object_id, project_id=job.project_id).first()
                if obj:
                    recover_project(state.project, confirmed=confirmed_journals)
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
