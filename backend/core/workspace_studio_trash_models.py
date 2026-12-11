from django.conf import settings
from django.db import models
from django.db.models import Exists, OuterRef
from django.db.models.functions import Cast


class WorkspaceStudioTrash(models.Model):
    """Keep the original row and its identifiers intact until permanent deletion."""

    workspace = models.ForeignKey('core.Workspace', on_delete=models.CASCADE)
    kind = models.CharField(max_length=32)
    object_id = models.CharField(max_length=80)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    removed_at = models.DateTimeField(auto_now_add=True)
    purged_at = models.DateTimeField(null=True, blank=True)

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
