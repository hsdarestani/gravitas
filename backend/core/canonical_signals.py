"""All existing UI surfaces write the same canonical files after adoption."""
from django.db.models.signals import post_save, pre_delete, pre_save, post_delete
from .canonical_projects import SPECS, active, export_object, project_for, suppress, _suppressed, _pending
from .canonical_models import CanonicalFile
from .models import ResearchProject
from .studio_storage import pending_task_write, require_team_folder_ready
from django.apps import apps
from django.conf import settings


def writing(sender, instance, raw=False, **kwargs):
    if raw or _suppressed.get():
        return
    if _pending.get() is not None and not settings.WORKSPACE_STUDIO_AUTO_TEAM_FOLDERS:
        return
    project = project_for(instance)
    if not (sender.__name__ == 'OperatingTask' and _pending.get() is not None
            and pending_task_write.get() == (instance.project_id, instance.pk)):
        require_team_folder_ready(project)
    if _pending.get() is None and active(project):
        from .canonical_journal import _batch, RecoveryRequired
        if _batch.get() is None:
            # Reject BEFORE the SQL write, rather than let a background save
            # commit independent content and then fail during remote export.
            raise RecoveryRequired('use_canonical_operation_for_project_write')


def saved(sender, instance, raw=False, **kwargs):
    if raw or _suppressed.get():
        return
    pending = _pending.get()
    if pending is not None:
        pending.append(('save', instance.__class__, instance.pk))
    else:
        export_object(instance)


def deleting(sender, instance, **kwargs):
    if sender.__name__ == 'OperatingTask' and instance.workflow_position is not None:
        from django.db.models import ProtectedError
        raise ProtectedError('Generated workflow steps belong to the parent task.', [instance])
    project = project_for(instance)
    if _suppressed.get():
        return
    require_team_folder_ready(project)
    if not active(project):
        return
    if isinstance(instance, ResearchProject):
        # Project archival is the supported reversible operation. Hard deletion
        # would also destroy revision and permission records needed for recovery.
        from .canonical_journal import RecoveryRequired
        raise RecoveryRequired('canonical_project_requires_archival')
    pending = _pending.get()
    if pending is not None:
        import copy
        pending.append(('delete', copy.copy(instance)))
        return
    archive_object(instance)


def archive_object(instance):
    project = project_for(instance)
    # The private durable journal retains the content through rollback/crash;
    # the revision cache and tombstone retain the existing object identity.
    file = CanonicalFile.objects.select_for_update().filter(project=project,
        object_type=instance.__class__.__name__, object_id=instance.pk, deleted=False).first()
    if file:
        from . import cloud
        from .canonical_projects import CanonicalConflict, dav_read, cache
        from .canonical_journal import guarded_delete
        full = cloud.project_mountpoint(project) + '/' + file.path
        remote = dav_read(full)
        if not remote or remote['etag'] != file.etag:
            remote = remote or {'content': '', 'etag': ''}
            raise CanonicalConflict(file.path, file.base_content, '', remote['content'], remote['etag'])
        cache(file, remote, source='before_delete')
        if not guarded_delete(project, full, remote['etag']):
            latest = dav_read(full) or {'content': '', 'etag': ''}
            raise CanonicalConflict(file.path, remote['content'], '', latest['content'], latest['etag'])
        file.deleted = True
        file.save(update_fields=['deleted', 'updated_at'])


def install():
    for name in ('ResearchProject', *SPECS):
        model = apps.get_model('core', name)
        pre_save.connect(writing, sender=model, dispatch_uid=f'canonical_pre_save_{name}', weak=False)
        post_save.connect(saved, sender=model, dispatch_uid=f'canonical_save_{name}', weak=False)
        pre_delete.connect(deleting, sender=model, dispatch_uid=f'canonical_delete_{name}', weak=False)
    for name in ('ObjectPolicy', 'AccessGrant', 'ProjectMembership'):
        model = apps.get_model('core', name)
        pre_save.connect(permission_writing, sender=model, dispatch_uid=f'canonical_permission_pre_{name}', weak=False)
        pre_delete.connect(permission_writing, sender=model, dispatch_uid=f'canonical_permission_delete_pre_{name}', weak=False)
        post_save.connect(permission_changed, sender=model, dispatch_uid=f'canonical_permission_save_{name}', weak=False)
        post_delete.connect(permission_changed, sender=model, dispatch_uid=f'canonical_permission_delete_{name}', weak=False)


def permission_object(instance):
    return instance.project if instance.__class__.__name__ == 'ProjectMembership' else instance.content_object


def permission_writing(sender, instance, **kwargs):
    obj = permission_object(instance)
    if obj:
        # Owner metadata classification and any policy change for a task
        # must observe the same row lock before computing native permissions.
        if (obj.__class__.__name__ == 'OperatingTask' and not _suppressed.get()
                and _pending.get() is not None and active(project_for(obj))):
            type(obj).objects.select_for_update().only('id').get(pk=obj.pk)
        writing(sender, obj, **kwargs)


def permission_changed(sender, instance, **kwargs):
    obj = permission_object(instance)
    project = project_for(obj) if obj else None
    if not _suppressed.get() and active(project):
        pending = _pending.get()
        if pending is None:
            from .canonical_journal import RecoveryRequired
            raise RecoveryRequired('canonical_permissions_require_operation_boundary')
        pending.append(('permissions', project.pk))


def flush_pending(pending, actor=None):
    seen = set()
    deleted = {(item[1].__class__, item[1].pk) for item in pending if item[0] == 'delete'}
    for item in pending:
        if item[0] == 'permissions':
            continue
        if item[0] == 'delete':
            archive_object(item[1])
            continue
        _, model, pk = item
        key = (model, pk)
        if key in seen or key in deleted:
            continue
        seen.add(key)
        obj = model.objects.filter(pk=pk).first()
        if obj:
            export_object(obj, actor)
    for project_id in {item[1] for item in pending if item[0] == 'permissions'}:
        from . import nextcloud_bridge
        from .canonical_projects import object_for, file_acl
        from pathlib import PurePosixPath
        project = ResearchProject.objects.get(pk=project_id)
        nextcloud_bridge.ensure_project_space(project)
        for file in CanonicalFile.objects.filter(project=project, deleted=False):
            obj = object_for(file)
            if obj and file.path != 'project.md':
                file_acl(obj, str(PurePosixPath(file.path).parent))
