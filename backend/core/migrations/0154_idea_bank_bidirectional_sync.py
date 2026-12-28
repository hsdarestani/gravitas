# Generated for the durable, versioned Idea Bank synchronization layer.
import hashlib
import json
import uuid

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
from django.db.models import Q
from django.utils import timezone


def _category(thread_model, thread_id):
    rows = []
    current = thread_model.objects.filter(pk=thread_id).first()
    seen = set()
    while current is not None and current.pk not in seen:
        seen.add(current.pk)
        rows.append(current.title)
        current = current.parent
    rows.reverse()
    if rows == ['Nextcloud ideas']:
        return 'GraviQuest Team Ideas'
    return 'GraviQuest Team Ideas' + (('/' + '/'.join(rows)) if rows else '')


def _snapshot(material, thread_model):
    category = _category(thread_model, material.thread_id)
    return {
        'title': material.title,
        'body': material.body or '',
        'kind': material.kind,
        'filename': material.filename or '',
        'url': material.url or '',
        'mime': material.mime or '',
        'category': category,
        'retired': bool(material.retired),
    }


def _hash(snapshot):
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()

def _legacy_digest(material):
    fields = [material.thread_id, material.title, material.body, material.kind, material.filename, material.url, material.mime]
    return hashlib.sha256(json.dumps(fields).encode()).hexdigest()


def baseline_existing_cards(apps, schema_editor):
    Material = apps.get_model('core', 'StudioMaterial')
    Thread = apps.get_model('core', 'StudioBankThread')
    Source = apps.get_model('core', 'StudioNoteSource')
    State = apps.get_model('core', 'StudioIdeaSyncState')
    Revision = apps.get_model('core', 'StudioIdeaRevision')
    Conflict = apps.get_model('core', 'StudioIdeaConflict')
    for material in Material.objects.select_related('thread').iterator():
        if State.objects.filter(material_id=material.pk).exists():
            continue
        source = Source.objects.filter(material_id=material.pk).first()
        snapshot = _snapshot(material, Thread)
        digest = _hash(snapshot)
        status = 'synced' if source and not source.withdrawn else 'local_changes'
        if source and source.snapshot and source.snapshot != _legacy_digest(material):
            status = 'conflict'
        state = State.objects.create(
            material_id=material.pk,
            workspace_id=material.thread.workspace_id,
            native_file_id=source.file_id if source else None,
            status=status,
            last_synced_at=timezone.now() if source else None,
        )
        revision = Revision.objects.create(
            state_id=state.pk,
            content_hash=digest,
            snapshot=snapshot,
            title=material.title,
            category=snapshot['category'],
            author_id=material.author_id,
            editor_id=material.author_id,
            source='migration',
            is_tombstone=bool(material.retired),
        )
        State.objects.filter(pk=state.pk).update(
            common_revision_id=revision.pk if source else None,
            local_revision_id=revision.pk,
            remote_revision_id=revision.pk if source else None,
        )
        if status == 'conflict':
            Conflict.objects.create(
                state_id=state.pk,
                base_revision_id=revision.pk,
                nextcloud_snapshot={'unavailable': True, 'legacy_snapshot': source.snapshot},
                studio_revision_id=revision.pk,
                base_snapshot=snapshot,
                studio_snapshot=snapshot,
                conflicting_fields=['legacy_snapshot'],
            )


def reverse_baseline(apps, schema_editor):
    apps.get_model('core', 'StudioIdeaConflict').objects.all().delete()
    apps.get_model('core', 'StudioIdeaRevision').objects.all().delete()
    apps.get_model('core', 'StudioIdeaSyncState').objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [
        ('core', '0153_studio_note_source'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='StudioIdeaSyncState',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('shared_id', models.UUIDField(default=uuid.uuid4, editable=False, unique=True)),
                ('native_file_id', models.PositiveBigIntegerField(blank=True, null=True)),
                ('native_file_etag', models.CharField(blank=True, max_length=255)),
                ('native_shared_id', models.CharField(blank=True, max_length=120)),
                ('status', models.CharField(choices=[('synced', 'Synced'), ('local_changes', 'Local changes'), ('incoming_changes', 'Incoming changes'), ('syncing', 'Syncing'), ('conflict', 'Conflict'), ('pending', 'Pending'), ('offline', 'Offline'), ('failed', 'Sync failed'), ('deleted', 'Deleted')], default='pending', max_length=24)),
                ('last_synced_at', models.DateTimeField(blank=True, null=True)),
                ('last_event_at', models.DateTimeField(blank=True, null=True)),
                ('last_error', models.CharField(blank=True, max_length=240)),
                ('deleted_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('material', models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name='idea_sync_state', to='core.studiomaterial')),
                ('workspace', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='idea_sync_states', to='core.workspace')),
            ],
            options={
                'indexes': [models.Index(fields=['workspace', 'status', '-updated_at'], name='studio_idea_sync_status'), models.Index(fields=['native_file_id'], name='studio_idea_sync_native')],
                'constraints': [models.UniqueConstraint(condition=models.Q(('native_file_id__isnull', False)), fields=('workspace', 'native_file_id'), name='studio_idea_sync_native_unique')],
            },
        ),
        migrations.CreateModel(
            name='StudioIdeaRevision',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('content_hash', models.CharField(max_length=64)),
                ('snapshot', models.JSONField(default=dict)),
                ('title', models.CharField(max_length=160)),
                ('category', models.CharField(max_length=512)),
                ('source', models.CharField(choices=[('studio', 'Work Studio'), ('nextcloud', 'Nextcloud'), ('merge', 'Automatic merge'), ('restore', 'Restored version'), ('migration', 'Migration baseline'), ('resolution', 'Conflict resolution')], max_length=20)),
                ('is_tombstone', models.BooleanField(default=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('author', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('base', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='based_revisions', to='core.studioidearevision')),
                ('editor', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('parent', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='children', to='core.studioidearevision')),
                ('state', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='revisions', to='core.studioideasyncstate')),
            ],
            options={'indexes': [models.Index(fields=['state', '-created_at'], name='studio_idea_revision_history'), models.Index(fields=['content_hash'], name='studio_idea_revision_hash')]},
        ),
        migrations.AddField(model_name='studioideasyncstate', name='common_revision', field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='core.studioidearevision')),
        migrations.AddField(model_name='studioideasyncstate', name='local_revision', field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='core.studioidearevision')),
        migrations.AddField(model_name='studioideasyncstate', name='remote_revision', field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='core.studioidearevision')),
        migrations.CreateModel(
            name='StudioIdeaConflict',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('base_snapshot', models.JSONField(default=dict)),
                ('nextcloud_snapshot', models.JSONField(default=dict)),
                ('studio_snapshot', models.JSONField(default=dict)),
                ('conflicting_fields', models.JSONField(default=list)),
                ('status', models.CharField(choices=[('open', 'Open'), ('resolved', 'Resolved'), ('cancelled', 'Cancelled')], default='open', max_length=16)),
                ('resolution', models.CharField(blank=True, max_length=24)),
                ('resolved_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('base_revision', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.studioidearevision')),
                ('nextcloud_revision', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.studioidearevision')),
                ('resolved_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('state', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='conflicts', to='core.studioideasyncstate')),
                ('studio_revision', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.studioidearevision')),
            ],
            options={
                'indexes': [models.Index(fields=['state', 'status', '-created_at'], name='studio_idea_conflict_queue')],
                'constraints': [models.UniqueConstraint(condition=models.Q(('status', 'open')), fields=('state',), name='studio_idea_one_open_conflict')],
            },
        ),
        migrations.CreateModel(
            name='StudioIdeaEvent',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('event_key', models.CharField(max_length=180, unique=True)),
                ('source', models.CharField(max_length=20)),
                ('event_type', models.CharField(max_length=32)),
                ('native_file_id', models.PositiveBigIntegerField(blank=True, null=True)),
                ('shared_id', models.UUIDField(blank=True, null=True)),
                ('payload', models.JSONField(default=dict)),
                ('payload_sha256', models.CharField(max_length=64)),
                ('occurred_at', models.DateTimeField(blank=True, null=True)),
                ('received_at', models.DateTimeField(auto_now_add=True)),
                ('processed_at', models.DateTimeField(blank=True, null=True)),
                ('attempts', models.PositiveIntegerField(default=0)),
                ('last_error', models.CharField(blank=True, max_length=240)),
                ('status', models.CharField(choices=[('received', 'Received'), ('processing', 'Processing'), ('processed', 'Processed'), ('failed', 'Failed'), ('ignored', 'Ignored')], default='received', max_length=16)),
                ('state', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='events', to='core.studioideasyncstate')),
            ],
            options={'indexes': [models.Index(fields=['source', 'native_file_id'], name='studio_idea_event_native'), models.Index(fields=['status', '-received_at'], name='studio_idea_event_status')]},
        ),
        migrations.CreateModel(
            name='StudioIdeaOutbox',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('operation', models.CharField(max_length=24)),
                ('source', models.CharField(default='studio', max_length=20)),
                ('payload', models.JSONField(default=dict)),
                ('status', models.CharField(choices=[('pending', 'Pending'), ('processing', 'Processing'), ('succeeded', 'Succeeded'), ('failed', 'Failed')], default='pending', max_length=16)),
                ('attempts', models.PositiveIntegerField(default=0)),
                ('available_at', models.DateTimeField(default=timezone.now)),
                ('locked_at', models.DateTimeField(blank=True, null=True)),
                ('processed_at', models.DateTimeField(blank=True, null=True)),
                ('last_error', models.CharField(blank=True, max_length=240)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('event', models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='outbox', to='core.studioideaevent')),
                ('state', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='outbox', to='core.studioideasyncstate')),
            ],
            options={'indexes': [models.Index(fields=['status', 'available_at', 'created_at'], name='studio_idea_outbox_ready'), models.Index(fields=['state', 'status'], name='studio_idea_outbox_state')]},
        ),
        migrations.RunPython(baseline_existing_cards, reverse_baseline),
    ]
