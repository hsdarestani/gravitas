"""One current rating per delivered Pulsar response."""
from django.conf import settings
from django.db import models


class PulsarFeedback(models.Model):
    class Rating(models.TextChoices):
        LIKE = 'like', 'Like'
        DISLIKE = 'dislike', 'Dislike'

    response_id = models.CharField(max_length=32, primary_key=True)
    run_id = models.CharField(max_length=32, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.CASCADE)
    workspace_id = models.PositiveBigIntegerField(null=True)
    public_surface = models.BooleanField(default=False)
    surface = models.CharField(max_length=40)
    responded_at = models.DateTimeField(db_index=True)
    rated_at = models.DateTimeField(auto_now=True)
    provider = models.CharField(max_length=120, blank=True)
    model = models.CharField(max_length=240, blank=True)
    version = models.CharField(max_length=80, blank=True)
    retrieval_strategy = models.CharField(max_length=80, blank=True)
    context_id = models.CharField(max_length=32, blank=True)
    source_refs = models.JSONField(default=list)
    latency_ms = models.PositiveIntegerField(null=True)
    input_tokens = models.PositiveIntegerField(null=True)
    output_tokens = models.PositiveIntegerField(null=True)
    rating = models.CharField(max_length=7, choices=Rating.choices)
    issue = models.CharField(max_length=24, blank=True)
    reason = models.CharField(max_length=400, blank=True)

    class Meta:
        indexes = [models.Index(fields=['workspace_id', '-responded_at'], name='pulsar_feedback_scope')]
        constraints = [
            models.CheckConstraint(condition=models.Q(rating__in=('like', 'dislike')),
                                   name='pulsar_feedback_valid_rating'),
        ]
