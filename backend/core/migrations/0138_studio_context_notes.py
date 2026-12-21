from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('core', '0136_workspace_studio_trash'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='WorkspaceStudioContextNote',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('author_name', models.CharField(max_length=180)),
                ('context_type', models.CharField(max_length=20)),
                ('context_id', models.CharField(blank=True, max_length=100)),
                ('context_anchor', models.PositiveBigIntegerField(default=0)),
                ('source_project_id', models.PositiveBigIntegerField(default=0)),
                ('page', models.CharField(blank=True, max_length=24)),
                ('view', models.CharField(blank=True, max_length=24)),
                ('client_id', models.UUIDField()),
                ('request_digest', models.CharField(max_length=64)),
                ('body', models.CharField(max_length=6000)),
                ('resolved_at', models.DateTimeField(null=True)),
                ('deleted_at', models.DateTimeField(null=True)),
                ('revision', models.PositiveIntegerField(default=1)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('edited_at', models.DateTimeField(null=True)),
                ('author', models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL,
                                             related_name='+', to=settings.AUTH_USER_MODEL)),
                ('mentions', models.ManyToManyField(blank=True, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('parent', models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE,
                                             related_name='replies', to='core.workspacestudiocontextnote')),
                ('workspace', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='core.workspace')),
            ],
            options={
                'ordering': ['-created_at', '-id'],
                'indexes': [
                    models.Index(fields=['workspace', 'context_type', 'context_id', 'context_anchor', 'deleted_at'],
                                 name='studio_context_note_target'),
                    models.Index(fields=['workspace', 'source_project_id', 'deleted_at'], name='studio_context_note_project'),
                ],
                'constraints': [
                    models.UniqueConstraint(fields=('workspace', 'author', 'client_id'), name='studio_context_note_request'),
                ],
            },
        ),
        migrations.CreateModel(
            name='WorkspaceStudioContextAttachment',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('filename', models.CharField(max_length=180)),
                ('content', models.BinaryField()),
                ('size', models.PositiveIntegerField()),
                ('note', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='attachments',
                                           to='core.workspacestudiocontextnote')),
            ],
        ),
    ]
