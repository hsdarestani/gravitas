"""Caches and revision provenance for authoritative Nextcloud project files."""
from django.conf import settings
from django.db import models
import uuid


class CanonicalWriteCommit(models.Model):
    """Commit witness written in the same DB transaction as the projections."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)


class CanonicalProject(models.Model):
    project = models.OneToOneField('core.ResearchProject', on_delete=models.CASCADE, related_name='canonical_storage')
    enabled = models.BooleanField(default=False)
    schema_version = models.PositiveIntegerField(default=1)
    activated_at = models.DateTimeField(null=True, blank=True)
    migration_backup_path = models.CharField(max_length=1000, blank=True)
    last_error = models.TextField(blank=True)


class CanonicalFile(models.Model):
    project = models.ForeignKey('core.ResearchProject', on_delete=models.CASCADE, related_name='canonical_files')
    path = models.CharField(max_length=1000)
    object_type = models.CharField(max_length=80, blank=True)
    object_id = models.PositiveBigIntegerField(null=True, blank=True)
    etag = models.CharField(max_length=240, blank=True)
    file_id = models.CharField(max_length=120, blank=True)
    # Explicitly a revision cache / three-way merge base, never independent content.
    base_content = models.TextField(blank=True)
    deleted = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['project', 'path'], name='unique_canonical_project_path')]


class CanonicalFileRevision(models.Model):
    file = models.ForeignKey(CanonicalFile, on_delete=models.CASCADE, related_name='revisions')
    etag = models.CharField(max_length=240, blank=True)
    content = models.TextField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    source = models.CharField(max_length=32, default='gravitas')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class CanonicalTaskSyncOutbox(models.Model):
    """Durable local-commit witness for asynchronous task projection sync.

    Each accepted PATCH commits the task and increments generation atomically.
    A worker can delete a job only if no newer PATCH arrived while it ran.
    """
    project = models.ForeignKey('core.ResearchProject', on_delete=models.CASCADE)
    task_id = models.PositiveBigIntegerField()
    generation = models.PositiveBigIntegerField(default=0)
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(db_index=True)
    state = models.CharField(max_length=16, default='pending')
    last_error = models.CharField(max_length=128, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=['project', 'task_id'], name='canonical_task_sync_unique'
        )]


class CanonicalStudioExport(models.Model):
    """Durable export of a new Studio note or immutable audit event."""

    project = models.ForeignKey('core.ResearchProject', on_delete=models.CASCADE)
    object_type = models.CharField(max_length=32, choices=[
        ('KnowledgeResource', 'Project note'), ('ProjectAuditEvent', 'Audit event'),
    ])
    object_id = models.PositiveBigIntegerField()
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(db_index=True)
    state = models.CharField(max_length=16, default='pending')
    last_error = models.CharField(max_length=128, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=('project', 'object_type', 'object_id'),
                                               name='canonical_studio_export_unique')]


class TopicEssayFileEvent(models.Model):
    """Idempotent receipt of one authenticated native Nextcloud filesystem event."""
    id = models.UUIDField(primary_key=True, editable=False)
    project = models.ForeignKey('core.ResearchProject', on_delete=models.CASCADE)
    event_type = models.CharField(max_length=16)
    source_path = models.CharField(max_length=800, blank=True)
    target_path = models.CharField(max_length=800, blank=True)
    file_id = models.CharField(max_length=120, blank=True)
    occurred_at = models.DateTimeField()
    payload_sha256 = models.CharField(max_length=64)
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=['project', 'file_id', 'occurred_at'], name='essay_event_file_time'),
            models.Index(fields=['project', 'source_path'], name='essay_event_source_path'),
        ]


class TopicEssaySyncQueue(models.Model):
    """One durable, generation-coalesced wake-up per publication."""
    class State(models.TextChoices):
        IDLE = 'idle', 'Idle'
        PENDING = 'pending', 'Pending'
        PROCESSING = 'processing', 'Processing'
        FAILED = 'failed', 'Failed'

    publication = models.OneToOneField(
        'core.TopicEssayPublication', on_delete=models.CASCADE, related_name='event_sync_queue'
    )
    generation = models.PositiveBigIntegerField(default=0)
    processed_generation = models.PositiveBigIntegerField(default=0)
    state = models.CharField(max_length=16, choices=State.choices, default=State.IDLE, db_index=True)
    attempts = models.PositiveIntegerField(default=0)
    source_file_id = models.CharField(max_length=120, blank=True)
    last_event_id = models.UUIDField(null=True, blank=True)
    last_error = models.CharField(max_length=160, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    last_latency_ms = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=['state', 'updated_at'], name='essay_sync_state_time'),
        ]
