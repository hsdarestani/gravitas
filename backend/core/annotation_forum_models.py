"""Environment-local mappings and durable work for website Topic discussions."""

from django.conf import settings
from django.db import models
from django.utils import timezone


class AnnotationForumCategory(models.Model):
    topic_id = models.PositiveBigIntegerField()
    section = models.SlugField(max_length=32, blank=True)
    discourse_id = models.PositiveIntegerField(unique=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=('topic_id', 'section'), name='annotation_forum_category_key')]


class AnnotationForumPost(models.Model):
    # A tombstone keeps the remote identity after a website thread is deleted.
    comment_id = models.PositiveBigIntegerField(unique=True)
    website_topic_id = models.PositiveBigIntegerField(db_index=True)
    discourse_topic_id = models.PositiveBigIntegerField(db_index=True)
    discourse_post_id = models.PositiveBigIntegerField(unique=True)
    post_number = models.PositiveIntegerField()
    root = models.BooleanField(default=False)
    votable = models.BooleanField(default=False)
    remote_revision = models.PositiveIntegerField(default=0)
    digest = models.CharField(max_length=64, blank=True)
    withdrawn = models.BooleanField(default=False)
    # Legacy staging identifiers belong to a different Discourse database.
    shared_test = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=('discourse_topic_id', 'post_number'), name='annotation_forum_post_number'),
            models.UniqueConstraint(fields=('discourse_topic_id',), condition=models.Q(root=True), name='annotation_forum_topic_root'),
        ]


class AnnotationForumEvent(models.Model):
    key = models.CharField(max_length=100, unique=True)
    kind = models.CharField(max_length=30)
    payload = models.JSONField()
    version = models.PositiveBigIntegerField(default=1)
    available_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)
    lease = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)
    publication_started_at = models.DateTimeField(null=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    error = models.CharField(max_length=64, blank=True)

    class Meta:
        indexes = [models.Index(fields=('available_at', 'id'), condition=models.Q(finished_at__isnull=True),
                                name='annotation_forum_due')]


class AnnotationForumVote(models.Model):
    post = models.ForeignKey(AnnotationForumPost, on_delete=models.CASCADE, related_name='votes')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)

    class Meta:
        constraints = [models.UniqueConstraint(fields=('post', 'user'), name='annotation_forum_vote_user')]
