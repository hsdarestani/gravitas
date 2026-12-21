"""Reconcile Studio project Trash with its dedicated Nextcloud Team Folder."""

import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from . import cloud
from .canonical_models import CanonicalFile, CanonicalProject, CanonicalStudioExport, CanonicalTaskSyncOutbox
from .canonical_journal import recover_project
from .models import ResearchProject, WorkspaceStudioProject
from .workspace_studio_trash_models import WorkspaceStudioTrash

logger = logging.getLogger(__name__)


def queue(entry, operation):
    entry.native_operation = operation
    entry.native_state = 'queued'
    entry.native_due_at = timezone.now()
    entry.save(update_fields=['native_operation', 'native_state', 'native_due_at'])


def _folder(project, folders):
    expected = cloud.project_mountpoint(project)
    matches = [folder for folder in folders if folder.get('mount_point') == expected]
    if len(matches) > 1:
        raise cloud.CloudError('Project Team Folder identity is ambiguous')
    return matches[0] if matches else None


def _snapshot(project):
    folder = _folder(project, cloud.list_team_folders())
    if not folder:
        if CanonicalFile.objects.filter(project=project, deleted=False).exists():
            raise cloud.CloudError('The canonical Team Folder could not be located')
        return {'folder_id': None, 'groups': {}}
    raw = folder.get('groups') or {}
    group = cloud.project_group_id(project)
    native = cloud.canonical_native_groups(project)
    if not isinstance(raw, dict) or group not in raw or set(raw) - {group, *native.values()}:
        raise cloud.CloudError('The Team Folder has access outside its dedicated project groups')
    return {
        'folder_id': int(folder['id']),
        'groups': {key: int(value['permissions'] if isinstance(value, dict) else value)
                   for key, value in raw.items() if key != native['service']},
    }


def _verified_folder(project, snapshot, *, deleting=False):
    folders = cloud.list_team_folders()
    folder = _folder(project, folders)
    folder_id = snapshot['folder_id']
    if folder is None and (folder_id is None or deleting):
        if folder_id is not None and any(int(item['id']) == folder_id for item in folders):
            raise cloud.CloudError('The retired Team Folder was renamed')
        return
    if not folder or int(folder['id']) != folder_id:
        raise cloud.CloudError('The Team Folder identity changed during retirement')
    raw = folder.get('groups') or {}
    allowed = {*snapshot['groups'], cloud.canonical_native_groups(project)['service']}
    if set(raw) - allowed or any(key not in raw for key in snapshot['groups']):
        raise cloud.CloudError('Access changed on the retired Team Folder')
    return folder


def _apply(entry, project):
    operation = entry.native_operation
    snapshot = entry.native_snapshot
    with transaction.atomic():
        CanonicalProject.objects.select_for_update().get_or_create(project=project)
        folder = _verified_folder(project, snapshot, deleting=operation == 'purge')
        if operation in ('trash', 'restore') and folder:
            if operation == 'trash':
                if CanonicalFile.objects.filter(project=project, deleted=False).exists():
                    recover_project(project)
                for group_id in snapshot['groups']:
                    cloud.set_existing_team_folder_group_permission(folder['id'], group_id, 0)
            else:
                for group_id, permissions in snapshot['groups'].items():
                    cloud.set_existing_team_folder_group_permission(folder['id'], group_id, permissions)
        if operation == 'purge':
            if folder:
                if any(int(value['permissions'] if isinstance(value, dict) else value)
                       for key, value in (folder.get('groups') or {}).items() if key in snapshot['groups']):
                    raise cloud.CloudError('Project access must be suspended before permanent deletion')
                cloud.delete_team_folder(folder['id'])
                if _verified_folder(project, snapshot, deleting=True):
                    raise cloud.CloudError('The Team Folder is still present')
            CanonicalFile.objects.filter(project=project).update(deleted=True)
            CanonicalProject.objects.filter(project=project).update(enabled=False)
            CanonicalTaskSyncOutbox.objects.filter(project=project).delete()
            CanonicalStudioExport.objects.filter(project=project).delete()
            WorkspaceStudioProject.objects.filter(project=project).update(nextcloud_provision_at=None)
            entry.cascade_members.update(purged_at=timezone.now())
            entry.purged_at = timezone.now()
        if operation == 'restore':
            entry.cascade_members.all().delete()
            entry.delete()
        else:
            entry.native_state = 'complete'
            entry.native_due_at = None
            entry.save(update_fields=['native_state', 'native_due_at', 'purged_at'])


def process_next():
    current = timezone.now()
    with transaction.atomic():
        entry = WorkspaceStudioTrash.objects.select_for_update(skip_locked=True).filter(
            kind='project', native_due_at__lte=current, native_state__in=('queued', 'working'),
            purged_at__isnull=True,
        ).order_by('native_due_at', 'pk').first()
        if entry is None:
            return False
        entry.native_state = 'working'
        entry.native_due_at = current + timedelta(minutes=25)
        entry.save(update_fields=['native_state', 'native_due_at'])
    try:
        project = ResearchProject.objects.get(pk=int(entry.object_id))
        if not entry.native_snapshot:
            # Commit the access snapshot before the first external mutation.
            with transaction.atomic():
                CanonicalProject.objects.select_for_update().get_or_create(project=project)
                entry.native_snapshot = _snapshot(project)
                entry.save(update_fields=['native_snapshot'])
        _apply(entry, project)
    except Exception as exc:
        WorkspaceStudioTrash.objects.filter(pk=entry.pk).update(native_state='failed', native_due_at=None)
        logger.warning('Native Studio retirement requires retry: entry=%s reason=%s', entry.pk, type(exc).__name__)
    return True
