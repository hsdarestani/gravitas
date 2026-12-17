from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0116_pulsar_production_budget'),
    ]

    operations = [
        migrations.AddField(
            model_name='topicesessaypublication',
            name='source_file_id',
            field=models.CharField(blank=True, default='', max_length=120),
        ),
        migrations.AddField(
            model_name='topicesessaypublication',
            name='asset_manifest',
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AddField(
            model_name='topicesessaypublication',
            name='sync_checked_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='topicesessaypublication',
            name='sync_error',
            field=models.TextField(blank=True, default=''),
        ),
        migrations.AddField(
            model_name='topicesessayversion',
            name='source_file_id',
            field=models.CharField(blank=True, default='', max_length=120),
        ),
        migrations.AddField(
            model_name='topicesessayversion',
            name='asset_manifest',
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.CreateModel(
            name='TopicEssayFileEvent',
            fields=[
                ('id', models.UUIDField(editable=False, primary_key=True, serialize=False)),
                ('event_type', models.CharField(max_length=16)),
                ('source_path', models.CharField(blank=True, max_length=800)),
                ('target_path', models.CharField(blank=True, max_length=800)),
                ('file_id', models.CharField(blank=True, max_length=120)),
                ('occurred_at', models.DateTimeField()),
                ('payload_sha256', models.CharField(max_length=64)),
                ('received_at', models.DateTimeField(auto_now_add=True)),
                ('project', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='core.researchproject')),
            ],
            options={
                'indexes': [
                    models.Index(fields=['project', 'file_id', 'occurred_at'], name='essay_event_file_time'),
                    models.Index(fields=['project', 'source_path'], name='essay_event_source_path'),
                ],
            },
        ),
        migrations.CreateModel(
            name='TopicEssaySyncQueue',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('generation', models.PositiveBigIntegerField(default=0)),
                ('processed_generation', models.PositiveBigIntegerField(default=0)),
                ('state', models.CharField(choices=[('idle', 'Idle'), ('pending', 'Pending'), ('processing', 'Processing'), ('failed', 'Failed')], db_index=True, default='idle', max_length=16)),
                ('attempts', models.PositiveIntegerField(default=0)),
                ('source_file_id', models.CharField(blank=True, max_length=120)),
                ('last_event_id', models.UUIDField(blank=True, null=True)),
                ('last_error', models.CharField(blank=True, max_length=160)),
                ('completed_at', models.DateTimeField(blank=True, null=True)),
                ('last_latency_ms', models.PositiveIntegerField(default=0)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('publication', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='event_sync_queue', to='core.topicesessaypublication')),
            ],
            options={
                'indexes': [
                    models.Index(fields=['state', 'updated_at'], name='essay_sync_state_time'),
                ],
            },
        ),
    ]
