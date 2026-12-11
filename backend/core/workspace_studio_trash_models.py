from django.conf import settings
from django.db import models
from django.db.models import CharField, Exists, OuterRef
from django.db.models.functions import Cast


class WorkspaceStudioTrash(models.Model):
    """Keep the original row and its identifiers intact until permanent deletion."""

    workspace = models.ForeignKey('core.Workspace', on_delete=models.CASCADE)
    kind = models.CharField(max_length=32)
    object_id = models.CharField(max_length=80)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    removed_at = models.DateTimeField(auto_now_add=True)
    purged_at = models.DateTimeField(null=True, blank=True)
    cascade_root = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='cascade_members')
    native_operation = models.CharField(max_length=12, blank=True)
    native_state = models.CharField(max_length=12, blank=True)
    native_due_at = models.DateTimeField(null=True, blank=True, db_index=True)
    native_snapshot = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=('workspace', 'kind', 'object_id'), name='studio_trash_object_once'),
        ]
        indexes = [models.Index(fields=('workspace', '-id'), name='studio_trash_recent')]


def exclude_trashed(rows, workspace, kind):
    return rows.filter(~Exists(WorkspaceStudioTrash.objects.filter(
        workspace=workspace, kind=kind, object_id=Cast(OuterRef('pk'), output_field=models.CharField()),
    )))


def is_trashed(workspace, kind, object_id):
    return WorkspaceStudioTrash.objects.filter(workspace=workspace, kind=kind, object_id=str(object_id)).exists()


def project_is_trashed(project_id):
    return WorkspaceStudioTrash.objects.filter(kind='project', object_id=str(project_id)).exists()

def exclude_retired_projects(queryset, *, field='project_id'):
    # Project identifiers are globally unique, including Research records
    # whose operational Trash entry belongs to their organization's Core.
    return queryset.filter(~Exists(WorkspaceStudioTrash.objects.filter(
        kind='project', object_id=Cast(OuterRef(field), output_field=CharField()),
    )))


def exclude_workspace_retirements(queryset, kind):
    return queryset.filter(~Exists(WorkspaceStudioTrash.objects.filter(
        workspace_id=OuterRef('workspace_id'), kind=kind,
        object_id=Cast(OuterRef('pk'), output_field=CharField()),
    )))
