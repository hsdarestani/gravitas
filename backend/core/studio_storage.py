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
def _provision(due):
    studio = WorkspaceStudioProject.objects.select_for_update(skip_locked=True, of=('self',)).select_related(
        'project__owner',
    ).filter(nextcloud_provision_at__lte=due).order_by('nextcloud_provision_at', 'pk').first()
    if not studio:
        return 'idle'
    try:
        # Keep the claim locked while rolling back a failed adoption. Another
        # worker can claim a different due project without replaying this one.
        with transaction.atomic():
            if not active(studio.project):
                adopt_project(studio.project, studio.project.owner)
    except Exception as exc:
        reason = type(exc).__name__
        if isinstance(exc, RecoveryRequired):
            code = str(exc).partition(':')[0]
            if re.fullmatch(r'canonical_[a-z_]{1,70}', code):
                reason += ':' + code
        studio.nextcloud_provision_at = timezone.now() + timedelta(
            minutes=10 if isinstance(exc, RecoveryRequired) else 2,
        )
        studio.save(update_fields=['nextcloud_provision_at'])
        logger.warning('Studio Team Folder setup deferred: project=%s reason=%s', studio.project_id, reason)
        return 'deferred'
    studio.nextcloud_provision_at = None
    studio.save(update_fields=['nextcloud_provision_at'])
    return 'ready'


def provision_next_team_folder():
    if not settings.WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS:
        return 'disabled'
    return _provision(timezone.now())
