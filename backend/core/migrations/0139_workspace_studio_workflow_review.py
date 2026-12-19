import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('core', '0138_studio_context_notes'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='WorkspaceStudioWorkflowReview',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('revision', models.PositiveIntegerField()),
                ('status', models.CharField(max_length=20, choices=[
                    ('draft', 'Draft'), ('pending_review', 'Pending Review'), ('changes_requested', 'Changes Requested'),
                    ('approved', 'Approved'), ('active', 'Active'), ('archived', 'Archived'),
                ])),
                ('keeps_active', models.BooleanField(default=False)),
                ('snapshot', models.JSONField(default=dict)),
                ('fingerprint', models.CharField(blank=True, max_length=64)),
                ('submitted_at', models.DateTimeField(null=True)),
                ('reviewed_at', models.DateTimeField(null=True)),
                ('activated_at', models.DateTimeField(null=True)),
                ('decision', models.CharField(blank=True, max_length=16)),
                ('comment', models.TextField(blank=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('project', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                              related_name='studio_workflow_reviews', to='core.researchproject')),
                ('submitted_by', models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL,
                                                   related_name='+', to=settings.AUTH_USER_MODEL)),
                ('reviewed_by', models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL,
                                                  related_name='+', to=settings.AUTH_USER_MODEL)),
                ('activated_by', models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL,
                                                    related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'constraints': [
                    models.UniqueConstraint(fields=('project', 'revision'), name='studio_workflow_review_revision'),
                    models.UniqueConstraint(condition=models.Q(status='pending_review'), fields=('project',),
                                            name='studio_workflow_one_pending'),
                ],
                'indexes': [models.Index(fields=('status', '-id'), name='studio_workflow_review_queue')],
            },
        ),
    ]
