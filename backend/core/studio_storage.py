"""Prepare canonical Nextcloud project folders outside Studio's HTTP requests."""

import logging
import re
from contextvars import ContextVar
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .canonical_journal import RecoveryRequired
from .canonical_projects import active, adopt_project
from .models import WorkspaceStudioProject
from .workspace_studio_trash_models import exclude_retired_projects, project_is_trashed

logger = logging.getLogger(__name__)
pending_task_write = ContextVar('studio_pending_task_write', default=None)


class StudioStoragePending(Exception):
    code = 'studio_project_storage_pending'


def queue_team_folder(project_id):
    if settings.WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS:
        WorkspaceStudioProject.objects.filter(project_id=project_id, nextcloud_provision_at__isnull=True).update(
            nextcloud_provision_at=timezone.now(),
        )


def team_folder_pending(project_id):
    return bool(settings.WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS and project_id
                and WorkspaceStudioProject.objects.filter(
                    project_id=project_id, nextcloud_provision_at__isnull=False,
                ).exists())


def require_team_folder_ready(project):
    if project and team_folder_pending(project.pk):
        raise StudioStoragePending


@transaction.atomic
def _claim_provision(due):
    eligible = exclude_retired_projects(WorkspaceStudioProject.objects.all())
    studio = eligible.select_for_update(skip_locked=True, of=('self',)).select_related(
        'project__owner',
    ).filter(nextcloud_provision_at__lte=due).order_by('nextcloud_provision_at', 'pk').first()
    if studio:
        # The staging service has a twenty-minute hard timeout. A terminated
        # process leaves a future due time so the next worker can recover it.
        studio.nextcloud_provision_at = due + timedelta(minutes=25)
        studio.save(update_fields=['nextcloud_provision_at'])
    return studio


def _provision(due):
    studio = _claim_provision(due)
    if not studio:
        return 'idle'
    claim = WorkspaceStudioProject.objects.filter(pk=studio.pk, nextcloud_provision_at=studio.nextcloud_provision_at)
    try:
        # Adoption owns its canonical transaction and journal. The Studio row
        # is free for reporting and KPI updates while native I/O runs.
        with transaction.atomic():
            if not active(studio.project):
                adopt_project(studio.project, studio.project.owner)
    except Exception as exc:
        reason = type(exc).__name__
        if isinstance(exc, RecoveryRequired):
            code = str(exc).partition(':')[0]
            if re.fullmatch(r'canonical_[a-z_]{1,70}', code):
                reason += ':' + code
        claim.update(nextcloud_provision_at=timezone.now() + timedelta(
            minutes=10 if isinstance(exc, RecoveryRequired) else 2,
        ))
        logger.warning('Studio Team Folder setup deferred: project=%s reason=%s', studio.project_id, reason)
        return 'deferred'
    if project_is_trashed(studio.project_id):
        return 'deferred'
    claim.update(nextcloud_provision_at=None)
    return 'ready'


def provision_next_team_folder():
    if not settings.WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS:
        return 'disabled'
    return _provision(timezone.now())
