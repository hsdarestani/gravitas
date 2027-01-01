"""Bounded staging projection of Pulsar's existing runtime trace."""
from django.conf import settings
from django.db import models


class PulsarObservation(models.Model):
    request_id = models.CharField(max_length=32, primary_key=True)
    run_id = models.CharField(max_length=32, blank=True, db_index=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.CASCADE)
    workspace_id = models.PositiveBigIntegerField(null=True)
    surface = models.CharField(max_length=40)
    public_surface = models.BooleanField(default=False)
    status = models.CharField(max_length=16)
    started_at = models.DateTimeField(db_index=True)
    finished_at = models.DateTimeField(null=True)
    provider = models.CharField(max_length=120, blank=True)
    model = models.CharField(max_length=240, blank=True)
    error_code = models.CharField(max_length=100, blank=True)
    fallback = models.BooleanField(default=False)
    feedback_version = models.CharField(max_length=80, blank=True, db_default='')
    feedback_strategy = models.CharField(max_length=80, blank=True, db_default='')
    latency_ms = models.FloatField(null=True)
    retrieval_ms = models.FloatField(null=True)
    provider_ms = models.FloatField(null=True)
    context_chars = models.PositiveIntegerField(null=True)
    input_tokens = models.PositiveIntegerField(null=True)
    output_tokens = models.PositiveIntegerField(null=True)
    estimated_cost = models.FloatField(null=True)
    capture = models.CharField(max_length=16, default='metadata')
    steps = models.JSONField(default=dict)
    content = models.JSONField(default=dict)

    class Meta:
        permissions = [
            ('inspect_pulsar_content', 'Can inspect captured Pulsar content in permitted scope'),
            ('run_pulsar_live_evaluation', 'Can execute budgeted live Pulsar evaluations'),
        ]
        indexes = [
            models.Index(fields=['-started_at', '-request_id'], name='pulsar_obs_recent'),
            models.Index(fields=['workspace_id', '-started_at'], name='pulsar_obs_scope_recent'),
            models.Index(fields=['surface', '-started_at'], name='pulsar_obs_surface_recent'),
            models.Index(fields=['status', '-started_at'], name='pulsar_obs_status_recent'),
        ]


class PulsarProductionBudget(models.Model):
    """One shared budget for production public and evaluation calls."""

    name = models.CharField(max_length=16, primary_key=True)
    day = models.DateField(null=True)
    minute = models.DateTimeField(null=True)
    daily_calls = models.PositiveIntegerField(default=0)
    minute_calls = models.PositiveIntegerField(default=0)
