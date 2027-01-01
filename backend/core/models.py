import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone


class NewsletterSubscriber(models.Model):
    email = models.EmailField(unique=True)
    is_active = models.BooleanField(default=True)
    source = models.CharField(max_length=80, default='website')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.email


class NewsletterCampaign(models.Model):
    subject = models.CharField(max_length=240)
    body = models.TextField()
    sent_count = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='gravitas_newsletter_campaigns',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class ContentItem(models.Model):
    class Kind(models.TextChoices):
        ARTICLE = 'article', 'Article'
        DOSSIER = 'dossier', 'Dossier'
        TOPIC = 'topic', 'Topic'
        LEARNING = 'learning', 'Learning path'
        LAB = 'lab', 'Lab / Interactive'

    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        PUBLISHED = 'published', 'Published'

    kind = models.CharField(max_length=24, choices=Kind.choices, default=Kind.ARTICLE)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DRAFT)
    slug = models.SlugField(max_length=180, unique=True)
    title = models.CharField(max_length=220)
    summary = models.TextField(blank=True)
    body = models.TextField(blank=True)
    topic_data = models.JSONField(default=dict, blank=True)
    published_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-published_at', '-created_at']

    def __str__(self):
        return self.title


class ContentTranslation(models.Model):
    class Locale(models.TextChoices):
        GERMAN = 'de', 'Deutsch'
        PERSIAN = 'fa', 'فارسی'

    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        PUBLISHED = 'published', 'Published'

    content = models.ForeignKey(
        ContentItem,
        on_delete=models.CASCADE,
        related_name='translations',
    )
    locale = models.CharField(max_length=8, choices=Locale.choices)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DRAFT)
    title = models.CharField(max_length=220)
    summary = models.TextField(blank=True)
    body = models.TextField(blank=True)
    published_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['content_id', 'locale']
        constraints = [
            models.UniqueConstraint(
                fields=['content', 'locale'],
                name='unique_content_translation_locale',
            ),
        ]

    def __str__(self):
        return f'{self.content.title} · {self.locale}'


class Comment(models.Model):
    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending review'
        PUBLISHED = 'published', 'Published'
        HIDDEN = 'hidden', 'Hidden'

    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='gravitas_comments',
    )
    content_key = models.SlugField(max_length=190, db_index=True)
    parent = models.ForeignKey(
        'self',
        on_delete=models.CASCADE,
        related_name='replies',
        blank=True,
        null=True,
    )
    body = models.TextField(max_length=5000)
    # Where in the thing the comment points, when it points somewhere: a
    # passage of an essay (its quote and the words either side), a section
    # heading, a moment of a video, or the answer a poll reason argues for.
    # Empty for a comment on the whole of its content key. The client decides
    # where to draw it; views.clean_anchor decides what may be stored.
    anchor = models.JSONField(default=dict, blank=True)
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['created_at']
        indexes = [
            models.Index(
                fields=['content_key', 'status', 'created_at'],
                name='grav_comment_state_created',
            ),
        ]

    def __str__(self):
        return f'{self.author} · {self.content_key} · {self.status}'


class CommentLike(models.Model):
    """One member's reaction to a comment. The name is older than dislikes:
    a row is a like unless `value` says otherwise, so every row written
    before dislikes existed still counts as the like it was."""
    class Value(models.TextChoices):
        LIKE = 'like', 'Like'
        DISLIKE = 'dislike', 'Dislike'

    comment = models.ForeignKey(Comment, on_delete=models.CASCADE, related_name='likes')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='gravitas_comment_likes')
    value = models.CharField(max_length=8, choices=Value.choices, default=Value.LIKE)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['comment', 'user'], name='unique_gravitas_comment_like')]


class TopicPollVote(models.Model):
    topic = models.ForeignKey(ContentItem, on_delete=models.CASCADE, related_name='poll_votes')
    voter_key = models.CharField(max_length=64)
    poll_id = models.CharField(max_length=80, default='main')
    option_id = models.CharField(max_length=80)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['topic', 'voter_key', 'poll_id'],
                name='unique_gravitas_topic_poll_voter_key',
            ),
        ]
        indexes = [
            models.Index(fields=['topic', 'poll_id', 'option_id'], name='grav_topic_poll_key_option'),
        ]


class TopicProgress(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='gravitas_topic_progress',
    )
    topic = models.ForeignKey(
        ContentItem,
        on_delete=models.CASCADE,
        related_name='member_progress',
    )
    video_viewed = models.BooleanField(default=False)
    commented = models.BooleanField(default=False)
    voted = models.BooleanField(default=False)
    simulation_played = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']
        constraints = [
            models.UniqueConstraint(fields=['user', 'topic'], name='unique_gravitas_topic_progress'),
        ]


class SupportTicket(models.Model):
    class Status(models.TextChoices):
        OPEN = 'open', 'Open'
        WAITING_MEMBER = 'waiting_member', 'Waiting for member'
        WAITING_TEAM = 'waiting_team', 'Waiting for GraviQuest'
        RESOLVED = 'resolved', 'Resolved'
        CLOSED = 'closed', 'Closed'

    class Priority(models.TextChoices):
        NORMAL = 'normal', 'Normal'
        HIGH = 'high', 'High'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='gravitas_support_tickets',
    )
    subject = models.CharField(max_length=240)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.OPEN, db_index=True)
    priority = models.CharField(max_length=16, choices=Priority.choices, default=Priority.NORMAL)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']
        indexes = [models.Index(fields=['status', '-updated_at'], name='grav_ticket_status_recent')]


class SupportMessage(models.Model):
    ticket = models.ForeignKey(SupportTicket, on_delete=models.CASCADE, related_name='messages')
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='gravitas_support_messages',
    )
    body = models.TextField(max_length=10000)
    is_team_reply = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'id']


class InteractiveLab(models.Model):
    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        PUBLISHED = 'published', 'Published'

    slug = models.SlugField(max_length=180, unique=True)
    title = models.CharField(max_length=240)
    summary = models.TextField(blank=True)
    description = models.TextField(blank=True)
    duration_text = models.CharField(max_length=80, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DRAFT, db_index=True)
    files = models.JSONField(default=list, blank=True)  # Editable draft only.
    config = models.JSONField(default=dict, blank=True)  # Components and Pulsar pedagogy.
    topic_slug = models.SlugField(max_length=180, blank=True, db_index=True)
    version = models.PositiveIntegerField(default=1)
    published_version = models.PositiveIntegerField(default=0)
    published_files = models.JSONField(default=list, blank=True)
    published_config = models.JSONField(default=dict, blank=True)
    studio_enabled = models.BooleanField(default=False, db_index=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='gravitas_interactive_labs',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']


class LabRevision(models.Model):
    """Immutable editable-code checkpoints, separate from the live published snapshot."""

    lab = models.ForeignKey(InteractiveLab, on_delete=models.CASCADE, related_name='revisions')
    version = models.PositiveIntegerField()
    files = models.JSONField(default=list)
    config = models.JSONField(default=dict)
    topic_slug = models.SlugField(max_length=180, blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-version']
        constraints = [
            models.UniqueConstraint(fields=['lab', 'version'], name='grav_lab_revision_unique'),
        ]


class ReaderSavedItem(models.Model):
    """One thing a reader kept from the public site.

    The shopping-basket shape, deliberately: a visitor browses without an
    account, keeps what interests them, and signs up only when they want the
    pile in one place. The guest's pile lives in localStorage and is adopted
    into rows here on the first authenticated request, which is why every
    field a row needs in order to render has to arrive from the client. At
    adoption time the server has nothing else to go on — the public pages are
    static HTML rather than ContentItem rows, so a saved dossier may have no
    database record at all. `title`, `url` and `meta` are a snapshot of the
    card as the reader saw it, not a foreign key.

    One table carries both relations a reader can have with something. Saving
    an article and following a topic differ in what the reader expects to
    happen next, not in what has to be stored, and splitting them would mean
    two models, two endpoints and two adoption paths for one gesture.
    """

    class Kind(models.TextChoices):
        ARTICLE = 'article', 'Article'
        DOSSIER = 'dossier', 'Dossier'
        TOPIC = 'topic', 'Topic'
        PATH = 'path', 'Learning path'
        LAB = 'lab', 'Lab / Interactive'
        PAGE = 'page', 'Page'
        # One part of a Topic page, saved on its own since 2026-11-22: a
        # video or an essay, its url pointing at #video-<n> / #essay-<n>.
        VIDEO = 'video', 'Video'
        ESSAY = 'essay', 'Essay'

    class Relation(models.TextChoices):
        SAVED = 'saved', 'Saved'
        FOLLOWING = 'following', 'Following'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='gravitas_saved_items',
    )
    relation = models.CharField(
        max_length=16,
        choices=Relation.choices,
        default=Relation.SAVED,
        db_index=True,
    )
    kind = models.CharField(max_length=24, choices=Kind.choices, default=Kind.ARTICLE)
    # The client's stable identifier, usually the page slug. Unique per reader
    # and relation, which is what makes both the save toggle and the guest
    # adoption idempotent however many times either one is retried.
    item_key = models.SlugField(max_length=190, db_index=True)
    url = models.CharField(max_length=300, blank=True)
    title = models.CharField(max_length=240)
    summary = models.TextField(blank=True)
    meta = models.JSONField(default=dict, blank=True)
    # When the reader first had this row in front of them on the workspace
    # Library screen. The public header counts only rows where this is empty:
    # a number that stays up after the reader has already looked is a
    # notification nobody can clear, which is what readers complained about.
    seen_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'relation', 'item_key'],
                name='unique_reader_saved_item',
            ),
        ]
        indexes = [
            models.Index(
                fields=['user', 'relation', '-created_at'],
                name='grav_saved_reader_recent',
            ),
        ]

    def __str__(self):
        return f'{self.user} · {self.relation} · {self.item_key}'


class LabProgress(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='gravitas_lab_progress',
    )
    lab_key = models.SlugField(max_length=190)
    state = models.JSONField(default=dict, blank=True)
    result = models.JSONField(default=dict, blank=True)
    score = models.FloatField(blank=True, null=True)
    completed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['user', 'lab_key'], name='unique_user_lab_progress'),
        ]
        ordering = ['-updated_at']

    def __str__(self):
        return f'{self.user} · {self.lab_key}'


class Organization(models.Model):
    name = models.CharField(max_length=180)
    slug = models.SlugField(max_length=180, unique=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='gravitas_organizations_created',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name


class OrganizationMembership(models.Model):
    class Role(models.TextChoices):
        OWNER = 'owner', 'Owner'
        ADMIN = 'admin', 'Admin'
        MEMBER = 'member', 'Member'

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='memberships')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='gravitas_org_memberships')
    role = models.CharField(max_length=16, choices=Role.choices, default=Role.MEMBER)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['organization', 'user'], name='unique_gravitas_org_member'),
        ]


class Workspace(models.Model):
    class Kind(models.TextChoices):
        PERSONAL = 'personal', 'Personal'
        TEAM = 'team', 'Team'

    name = models.CharField(max_length=180)
    kind = models.CharField(max_length=16, choices=Kind.choices, default=Kind.PERSONAL)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='owned_gravitas_workspaces',
        blank=True,
        null=True,
    )
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name='workspaces',
        blank=True,
        null=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['owner'],
                condition=Q(kind='personal'),
                name='one_personal_workspace_per_user',
            ),
            models.CheckConstraint(
                condition=(Q(kind='personal', owner__isnull=False, organization__isnull=True) |
                           Q(kind='team', organization__isnull=False)),
                name='valid_workspace_principal',
            ),
        ]

    def __str__(self):
        return self.name


class WorkspaceMembership(models.Model):
    class Role(models.TextChoices):
        OWNER = 'owner', 'Owner'
        ADMIN = 'admin', 'Admin'
        MEMBER = 'member', 'Member'

    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name='memberships')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='gravitas_workspace_memberships')
    role = models.CharField(max_length=16, choices=Role.choices, default=Role.MEMBER)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['workspace', 'user'], name='unique_gravitas_workspace_member'),
        ]


class StoragePlan(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='gravitas_storage_plan')
    tier = models.CharField(max_length=40, default='free')
    quota_bytes = models.BigIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class NextcloudIdentity(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='gravitas_nextcloud')
    username = models.CharField(max_length=80, unique=True)
    encrypted_password = models.TextField()
    provisioned_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class ResearchProject(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name='projects')
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='gravitas_projects_owned')
    title = models.CharField(max_length=220)
    description = models.TextField(blank=True)
    archived = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']


class WorkspaceStudioCanvas(models.Model):
    project = models.OneToOneField(ResearchProject, on_delete=models.CASCADE, related_name='studio_layout')
    canvas = models.JSONField(default=dict, blank=True)
    versions = models.JSONField(default=list)
    revision = models.PositiveIntegerField(default=0)


class WorkspaceStudioProject(models.Model):
    project = models.OneToOneField(ResearchProject, on_delete=models.CASCADE, related_name='studio_project')
    process = models.ForeignKey('OperatingProcess', on_delete=models.SET_NULL, null=True, blank=True)
    outcome = models.CharField(max_length=8, blank=True)
    kpis = models.JSONField(default=list)
    report = models.JSONField(default=dict)
    completions = models.JSONField(default=list)
    notebook = models.JSONField(default=dict)
    updates = models.JSONField(default=list)
    revision = models.PositiveIntegerField(default=0)
    nextcloud_provision_at = models.DateTimeField(null=True, blank=True, db_index=True)


class WorkspaceStudioWorkflowReview(models.Model):
    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        PENDING = 'pending_review', 'Pending Review'
        CHANGES = 'changes_requested', 'Changes Requested'
        APPROVED = 'approved', 'Approved'
        ACTIVE = 'active', 'Active'
        ARCHIVED = 'archived', 'Archived'

    project = models.ForeignKey(ResearchProject, on_delete=models.CASCADE, related_name='studio_workflow_reviews')
    revision = models.PositiveIntegerField()
    status = models.CharField(max_length=20, choices=Status.choices)
    keeps_active = models.BooleanField(default=False)
    snapshot = models.JSONField(default=dict)
    fingerprint = models.CharField(max_length=64, blank=True)
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    submitted_at = models.DateTimeField(null=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    reviewed_at = models.DateTimeField(null=True)
    activated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    activated_at = models.DateTimeField(null=True)
    decision = models.CharField(max_length=16, blank=True)
    comment = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=('project', 'revision'), name='studio_workflow_review_revision'),
            models.UniqueConstraint(fields=('project',), condition=models.Q(status='pending_review'),
                                    name='studio_workflow_one_pending'),
        ]
        indexes = [models.Index(fields=('status', '-id'), name='studio_workflow_review_queue')]


class StudioBankThread(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    parent = models.ForeignKey('self', null=True, on_delete=models.PROTECT)
    title = models.CharField(max_length=70)
    icon = models.CharField(max_length=20)
    tone = models.CharField(max_length=20)


class StudioMaterial(models.Model):
    thread = models.ForeignKey(StudioBankThread, on_delete=models.PROTECT)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    title = models.CharField(max_length=120)
    kind = models.CharField(max_length=16)
    body = models.TextField(blank=True)
    url = models.URLField(max_length=2048, blank=True)
    filename = models.CharField(max_length=160, blank=True)
    image = models.BinaryField(null=True)
    mime = models.CharField(max_length=32, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    retired = models.BooleanField(default=False)


class StudioNoteSource(models.Model):
    """Stable link between a Nextcloud file and the original team card."""
    material = models.OneToOneField(StudioMaterial, on_delete=models.CASCADE)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    file_id = models.PositiveBigIntegerField()
    observed_at = models.DateTimeField()
    snapshot = models.CharField(max_length=64)
    withdrawn = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=('workspace', 'file_id'), name='studio_unique_cloud_note'),
        ]




class StudioIdeaSyncState(models.Model):
    """Durable synchronization state for one shared Idea Bank card.

    ``shared_id`` is the identity exchanged by both editing surfaces. The
    legacy material and native file identifiers remain intact and are never
    used as a replacement for this identity.
    """

    class Status(models.TextChoices):
        SYNCED = 'synced', 'Synced'
        LOCAL = 'local_changes', 'Local changes'
        INCOMING = 'incoming_changes', 'Incoming changes'
        SYNCING = 'syncing', 'Syncing'
        CONFLICT = 'conflict', 'Conflict'
        PENDING = 'pending', 'Pending'
        OFFLINE = 'offline', 'Offline'
        FAILED = 'failed', 'Sync failed'
        DELETED = 'deleted', 'Deleted'

    shared_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    material = models.OneToOneField(
        'StudioMaterial', on_delete=models.PROTECT, related_name='idea_sync_state',
    )
    workspace = models.ForeignKey('Workspace', on_delete=models.CASCADE, related_name='idea_sync_states')
    native_file_id = models.PositiveBigIntegerField(null=True, blank=True)
    native_file_etag = models.CharField(max_length=255, blank=True)
    native_shared_id = models.CharField(max_length=120, blank=True)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.PENDING)
    common_revision = models.ForeignKey(
        'StudioIdeaRevision', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='+',
    )
    local_revision = models.ForeignKey(
        'StudioIdeaRevision', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='+',
    )
    remote_revision = models.ForeignKey(
        'StudioIdeaRevision', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='+',
    )
    last_synced_at = models.DateTimeField(null=True, blank=True)
    last_event_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=240, blank=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=('workspace', 'status', '-updated_at'), name='studio_idea_sync_status'),
            models.Index(fields=('native_file_id',), name='studio_idea_sync_native'),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=('workspace', 'native_file_id'),
                condition=Q(native_file_id__isnull=False),
                name='studio_idea_sync_native_unique',
            ),
        ]


class StudioIdeaRevision(models.Model):
    """Immutable recoverable snapshot of one Idea Bank revision."""

    class Source(models.TextChoices):
        STUDIO = 'studio', 'Work Studio'
        NEXTCLOUD = 'nextcloud', 'Nextcloud'
        MERGE = 'merge', 'Automatic merge'
        RESTORE = 'restore', 'Restored version'
        MIGRATION = 'migration', 'Migration baseline'
        RESOLUTION = 'resolution', 'Conflict resolution'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    state = models.ForeignKey(StudioIdeaSyncState, on_delete=models.CASCADE, related_name='revisions')
    parent = models.ForeignKey('self', null=True, blank=True, on_delete=models.PROTECT, related_name='children')
    base = models.ForeignKey('self', null=True, blank=True, on_delete=models.PROTECT, related_name='based_revisions')
    content_hash = models.CharField(max_length=64)
    snapshot = models.JSONField(default=dict)
    title = models.CharField(max_length=160)
    category = models.CharField(max_length=512)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    editor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    source = models.CharField(max_length=20, choices=Source.choices)
    is_tombstone = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=('state', '-created_at'), name='studio_idea_revision_history'),
            models.Index(fields=('content_hash',), name='studio_idea_revision_hash'),
        ]


class StudioIdeaConflict(models.Model):
    """Explicit unresolved three-way merge, retaining both sides."""

    class Status(models.TextChoices):
        OPEN = 'open', 'Open'
        RESOLVED = 'resolved', 'Resolved'
        CANCELLED = 'cancelled', 'Cancelled'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    state = models.ForeignKey(StudioIdeaSyncState, on_delete=models.CASCADE, related_name='conflicts')
    base_revision = models.ForeignKey(StudioIdeaRevision, null=True, blank=True, on_delete=models.PROTECT, related_name='+')
    nextcloud_revision = models.ForeignKey(StudioIdeaRevision, null=True, blank=True, on_delete=models.PROTECT, related_name='+')
    studio_revision = models.ForeignKey(StudioIdeaRevision, null=True, blank=True, on_delete=models.PROTECT, related_name='+')
    base_snapshot = models.JSONField(default=dict)
    nextcloud_snapshot = models.JSONField(default=dict)
    studio_snapshot = models.JSONField(default=dict)
    conflicting_fields = models.JSONField(default=list)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.OPEN)
    resolution = models.CharField(max_length=24, blank=True)
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=('state', 'status', '-created_at'), name='studio_idea_conflict_queue'),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=('state',), condition=Q(status='open'), name='studio_idea_one_open_conflict',
            ),
        ]


class StudioIdeaEvent(models.Model):
    """Idempotent receipt for a signed native event or local sync event."""

    class Status(models.TextChoices):
        RECEIVED = 'received', 'Received'
        PROCESSING = 'processing', 'Processing'
        PROCESSED = 'processed', 'Processed'
        FAILED = 'failed', 'Failed'
        IGNORED = 'ignored', 'Ignored'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event_key = models.CharField(max_length=180, unique=True)
    source = models.CharField(max_length=20)
    event_type = models.CharField(max_length=32)
    state = models.ForeignKey(StudioIdeaSyncState, null=True, blank=True, on_delete=models.SET_NULL, related_name='events')
    native_file_id = models.PositiveBigIntegerField(null=True, blank=True)
    shared_id = models.UUIDField(null=True, blank=True)
    payload = models.JSONField(default=dict)
    payload_sha256 = models.CharField(max_length=64)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.RECEIVED)
    occurred_at = models.DateTimeField(null=True, blank=True)
    received_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    last_error = models.CharField(max_length=240, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=('source', 'native_file_id'), name='studio_idea_event_native'),
            models.Index(fields=('status', '-received_at'), name='studio_idea_event_status'),
        ]


class StudioIdeaOutbox(models.Model):
    """Transactional queue for pushes, pulls and received event processing."""

    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        PROCESSING = 'processing', 'Processing'
        SUCCEEDED = 'succeeded', 'Succeeded'
        FAILED = 'failed', 'Failed'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event = models.OneToOneField(StudioIdeaEvent, null=True, blank=True, on_delete=models.SET_NULL, related_name='outbox')
    state = models.ForeignKey(StudioIdeaSyncState, null=True, blank=True, on_delete=models.CASCADE, related_name='outbox')
    operation = models.CharField(max_length=24)
    source = models.CharField(max_length=20, default='studio')
    payload = models.JSONField(default=dict)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    attempts = models.PositiveIntegerField(default=0)
    available_at = models.DateTimeField(default=timezone.now)
    locked_at = models.DateTimeField(null=True, blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=240, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=('status', 'available_at', 'created_at'), name='studio_idea_outbox_ready'),
            models.Index(fields=('state', 'status'), name='studio_idea_outbox_state'),
        ]

class WorkspaceStudioPreferences(models.Model):
    placements = models.JSONField(default=dict, db_default=models.Value({}, output_field=models.JSONField()))
    personal_checks = models.JSONField(default=list, db_default=models.Value([], output_field=models.JSONField()))
    reminders = models.JSONField(default=list, db_default=models.Value([], output_field=models.JSONField()))
    reminder_settings = models.JSONField(default=dict, db_default=models.Value({}, output_field=models.JSONField()))
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    showroom = models.JSONField(default=dict)
    showroom_view = models.JSONField(default=dict)
    profile = models.JSONField(default=dict)
    my_work_columns = models.JSONField(default=list, blank=True, db_default=models.Value([], output_field=models.JSONField()))


class WorkspaceStudioNotebook(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    date = models.DateField()
    blocks = models.JSONField(default=list)
    revision = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=('user', 'date'), name='studio_notebook_user_date')]


class WorkspaceStudioIdea(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    title = models.CharField(max_length=160)
    body = models.TextField(blank=True)
    process = models.ForeignKey('OperatingProcess', on_delete=models.SET_NULL, null=True, blank=True)
    project = models.OneToOneField(ResearchProject, on_delete=models.SET_NULL, null=True, blank=True)
    notes = models.JSONField(default=list)
    referred_at = models.DateTimeField(null=True, blank=True)
    promoted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class WorkspaceStudioCheckIn(models.Model):
    result = models.ForeignKey('KeyResult', on_delete=models.CASCADE, related_name='studio_checkins')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    value = models.DecimalField(max_digits=16, decimal_places=4, null=True, blank=True)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class WorkspaceStudioResultLink(models.Model):
    result = models.ForeignKey('KeyResult', on_delete=models.CASCADE, related_name='studio_links')
    project = models.ForeignKey(ResearchProject, on_delete=models.CASCADE, null=True, blank=True)
    area = models.ForeignKey('OperatingProcess', on_delete=models.CASCADE, null=True, blank=True)
    task = models.ForeignKey('OperatingTask', on_delete=models.CASCADE, null=True, blank=True)
    milestone = models.ForeignKey('OperatingMilestone', on_delete=models.CASCADE, null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=(
                models.Q(project__isnull=False, area__isnull=True, task__isnull=True) |
                models.Q(project__isnull=True, milestone__isnull=True, area__isnull=False, task__isnull=True) |
                models.Q(project__isnull=True, milestone__isnull=True, area__isnull=True, task__isnull=False)
            ), name='okr_link_reference_shape'),
            models.UniqueConstraint(fields=('result', 'area'), name='okr_unique_area_link'),
            models.UniqueConstraint(fields=('result', 'task'), name='okr_unique_task_link'),
            models.UniqueConstraint(fields=('result', 'project'), condition=models.Q(milestone__isnull=True),
                                    name='studio_unique_result_project'),
            models.UniqueConstraint(fields=('result', 'milestone'), condition=models.Q(milestone__isnull=False),
                                    name='studio_unique_result_milestone'),
        ]


class WorkspaceStudioCalendarNote(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    date = models.DateField()
    text = models.CharField(max_length=2400)
    visibility = models.CharField(max_length=8)
    pinned = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)


class WorkspaceStudioContextNote(models.Model):
    annotation = models.JSONField(null=True)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    author_name = models.CharField(max_length=180)
    context_type = models.CharField(max_length=20)
    context_id = models.CharField(max_length=100, blank=True)
    context_anchor = models.PositiveBigIntegerField(default=0)
    source_project_id = models.PositiveBigIntegerField(default=0)
    page = models.CharField(max_length=24, blank=True)
    view = models.CharField(max_length=24, blank=True)
    parent = models.ForeignKey('self', on_delete=models.CASCADE, null=True, related_name='replies')
    client_id = models.UUIDField()
    request_digest = models.CharField(max_length=64)
    body = models.CharField(max_length=6000)
    mentions = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name='+')
    resolved_at = models.DateTimeField(null=True)
    deleted_at = models.DateTimeField(null=True)
    revision = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    edited_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['workspace', 'context_type', 'context_id', 'context_anchor', 'deleted_at'],
                         name='studio_context_note_target'),
            models.Index(fields=['workspace', 'source_project_id', 'deleted_at'], name='studio_context_note_project'),
        ]
        constraints = [
            models.UniqueConstraint(fields=['workspace', 'author', 'client_id'], name='studio_context_note_request'),
        ]


class WorkspaceStudioContextAttachment(models.Model):
    note = models.ForeignKey(WorkspaceStudioContextNote, on_delete=models.CASCADE, related_name='attachments')
    filename = models.CharField(max_length=180)
    content = models.BinaryField()
    size = models.PositiveIntegerField()


class WorkspaceStudioDirectMessage(models.Model):
    """A durable one-to-one Studio conversation message."""
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name='studio_direct_messages')
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='studio_direct_messages_sent')
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='studio_direct_messages_received')
    body = models.CharField(max_length=10000, blank=True)
    references = models.JSONField(default=list, blank=True)
    reply_to = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True, related_name='replies')
    saved_by = models.JSONField(default=list, blank=True)
    edited_at = models.DateTimeField(null=True, blank=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'id']
        indexes = [
            models.Index(fields=['workspace', 'sender', 'recipient', 'created_at'], name='studio_dm_pair_time'),
            models.Index(fields=['workspace', 'recipient', 'read_at'], name='studio_dm_unread'),
        ]


class WorkspaceStudioNotebookImage(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    project = models.ForeignKey(ResearchProject, on_delete=models.CASCADE, null=True, blank=True)
    date = models.DateField(null=True, blank=True)
    filename = models.CharField(max_length=180)
    mime_type = models.CharField(max_length=20)
    content = models.BinaryField()


class WorkspaceStudioTemplate(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    snapshot = models.JSONField()
    revision = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=('workspace','author','name'), name='studio_unique_template_name')]


class WorkspaceStudioTemplateRevision(models.Model):
    template = models.ForeignKey(WorkspaceStudioTemplate, on_delete=models.CASCADE, related_name='past_revisions')
    number = models.PositiveIntegerField()
    description = models.TextField(blank=True)
    snapshot = models.JSONField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=('template', 'number'), name='studio_unique_template_revision')]


class WorkspaceStudioGoogleCalendar(models.Model):
    workspace = models.OneToOneField(Workspace, on_delete=models.CASCADE)
    connection = models.ForeignKey('GoogleCalendarConnection', on_delete=models.CASCADE)
    calendar_id = models.CharField(max_length=255)
    next_sync_at = models.DateTimeField(null=True, blank=True)
    sync_error = models.CharField(max_length=80, blank=True)
    last_sync_at = models.DateTimeField(null=True, blank=True)
    sync_token = models.TextField(blank=True, db_default='')
    full_sync_at = models.DateTimeField(null=True, blank=True)
    requested_revision = models.PositiveBigIntegerField(default=0, db_default=0)
    lease_until = models.DateTimeField(null=True, blank=True)
    watch_channel = models.UUIDField(unique=True, null=True, blank=True)
    watch_token_digest = models.CharField(max_length=64, blank=True, db_default='')
    watch_resource = models.CharField(max_length=255, blank=True, db_default='')
    watch_expires_at = models.DateTimeField(null=True, blank=True)
    watch_retry_at = models.DateTimeField(null=True, blank=True)
    watch_message_number = models.PositiveBigIntegerField(default=0, db_default=0)


class WorkspaceStudioGoogleEvent(models.Model):
    calendar = models.ForeignKey(WorkspaceStudioGoogleCalendar, on_delete=models.CASCADE)
    meeting = models.OneToOneField('OperatingMeeting', on_delete=models.CASCADE, related_name='studio_google_event')
    event_id = models.CharField(max_length=255)
    snapshot = models.JSONField(default=dict, blank=True)
    meet_url = models.URLField(max_length=500, blank=True)
    cancelled = models.BooleanField(default=False)
    all_day = models.BooleanField(default=False)
    recurring = models.BooleanField(default=False)
    recurring_parent = models.CharField(max_length=255, blank=True, db_default='', db_index=True)
    pending_push = models.BooleanField(default=False, db_default=False)
    sync_error = models.CharField(max_length=80, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=('calendar', 'event_id'), name='studio_google_event_identity'),
        ]


class WorkspaceStudioMeetingSeries(models.Model):
    first = models.OneToOneField('OperatingMeeting', on_delete=models.CASCADE)
    start = models.DateField()
    end = models.DateField(null=True, blank=True)
    defaults = models.JSONField()


class WorkspaceStudioMeetingDetails(models.Model):
    meeting = models.OneToOneField('OperatingMeeting', on_delete=models.CASCADE, related_name='studio_details')
    series = models.ForeignKey(WorkspaceStudioMeetingSeries, on_delete=models.SET_NULL, null=True, blank=True)
    slot = models.DateField(null=True, blank=True)
    participant_ids = models.JSONField(default=list, blank=True)
    agenda = models.JSONField(default=list)
    references = models.JSONField(default=list)
    followups = models.JSONField(default=list)
    pinned = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=('series','slot'), name='studio_unique_meeting_slot')]


class ProjectMembership(models.Model):
    class Role(models.TextChoices):
        OWNER = 'owner', 'Owner'
        EDITOR = 'editor', 'Editor'
        VIEWER = 'viewer', 'Viewer'

    project = models.ForeignKey(ResearchProject, on_delete=models.CASCADE, related_name='memberships')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='gravitas_project_memberships')
    role = models.CharField(max_length=16, choices=Role.choices, default=Role.VIEWER)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['project', 'user'], name='unique_gravitas_project_member'),
        ]


class Collection(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name='collections')
    project = models.ForeignKey(ResearchProject, on_delete=models.CASCADE, related_name='collections', blank=True, null=True)
    parent = models.ForeignKey('self', on_delete=models.CASCADE, related_name='children', blank=True, null=True)
    name = models.CharField(max_length=180)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='gravitas_collections_created')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name']
        constraints = [
            models.UniqueConstraint(fields=['workspace', 'parent', 'name'], name='unique_gravitas_collection_name'),
        ]


class Tag(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name='tags')
    name = models.CharField(max_length=80)
    slug = models.SlugField(max_length=90)
    color = models.CharField(max_length=16, default='#7566f6')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']
        constraints = [
            models.UniqueConstraint(fields=['workspace', 'slug'], name='unique_gravitas_tag_slug'),
        ]


class KnowledgeResource(models.Model):
    class Kind(models.TextChoices):
        NOTE = 'note', 'Note'
        FILE = 'file', 'File'
        DATASET = 'dataset', 'Dataset'
        PAPER = 'paper', 'Paper / reference'

    class IngestionStatus(models.TextChoices):
        NOT_QUEUED = 'not_queued', 'Not queued'
        PENDING = 'pending', 'Pending'
        PROCESSING = 'processing', 'Processing'
        READY = 'ready', 'Ready'
        FAILED = 'failed', 'Failed'

    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name='resources')
    project = models.ForeignKey(ResearchProject, on_delete=models.SET_NULL, related_name='resources', blank=True, null=True)
    collection = models.ForeignKey(Collection, on_delete=models.SET_NULL, related_name='resources', blank=True, null=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='gravitas_resources_owned')
    kind = models.CharField(max_length=16, choices=Kind.choices, db_index=True)
    title = models.CharField(max_length=240)
    description = models.TextField(blank=True)
    body = models.TextField(blank=True)
    source_url = models.URLField(max_length=1000, blank=True)
    storage_path = models.CharField(max_length=1000, blank=True)
    original_name = models.CharField(max_length=255, blank=True)
    mime_type = models.CharField(max_length=160, blank=True)
    file_size = models.BigIntegerField(default=0)
    checksum = models.CharField(max_length=128, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    ingestion_status = models.CharField(max_length=24, choices=IngestionStatus.choices, default=IngestionStatus.NOT_QUEUED)
    ingestion_error = models.TextField(blank=True)
    tags = models.ManyToManyField(Tag, related_name='resources', blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']
        indexes = [
            models.Index(fields=['workspace', 'kind', '-updated_at'], name='grav_resource_recent'),
            models.Index(fields=['workspace', 'project'], name='grav_resource_project'),
        ]


class KnowledgeLink(models.Model):
    source = models.ForeignKey(KnowledgeResource, on_delete=models.CASCADE, related_name='outgoing_links')
    target = models.ForeignKey(KnowledgeResource, on_delete=models.CASCADE, related_name='incoming_links')
    relation = models.CharField(max_length=40, default='related')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['source', 'target', 'relation'], name='unique_gravitas_knowledge_link'),
            models.CheckConstraint(condition=~Q(source=models.F('target')), name='no_self_gravitas_knowledge_link'),
        ]


class KnowledgeActivity(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name='activities')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, related_name='gravitas_activities', blank=True, null=True)
    resource = models.ForeignKey(KnowledgeResource, on_delete=models.CASCADE, related_name='activities', blank=True, null=True)
    project = models.ForeignKey(ResearchProject, on_delete=models.CASCADE, related_name='activities', blank=True, null=True)
    action = models.CharField(max_length=40)
    detail = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class ResearchIntelligenceRun(models.Model):
    class Status(models.TextChoices):
        RUNNING = 'running', 'Running'
        SUCCESS = 'success', 'Success'
        PARTIAL = 'partial', 'Partial'
        FAILED = 'failed', 'Failed'

    status = models.CharField(max_length=16, choices=Status.choices, default=Status.RUNNING, db_index=True)
    counts = models.JSONField(default=dict, blank=True)
    errors = models.JSONField(default=list, blank=True)
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        ordering = ['-started_at']
        indexes = [
            models.Index(fields=['status', '-started_at'], name='ri_run_status_time'),
        ]


class ResearchIntelligenceItem(models.Model):
    key = models.CharField(max_length=64, unique=True)
    kind = models.CharField(max_length=32, db_index=True)
    source = models.CharField(max_length=120, db_index=True)
    external_id = models.CharField(max_length=320, blank=True)
    title = models.CharField(max_length=500)
    summary = models.TextField(blank=True)
    url = models.URLField(max_length=1200, blank=True)
    payload = models.JSONField(default=dict, blank=True)
    first_seen_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(auto_now=True)
    active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ['-last_seen_at']
        indexes = [
            models.Index(fields=['kind', '-last_seen_at'], name='ri_item_kind_seen'),
            models.Index(fields=['source', '-last_seen_at'], name='ri_item_src_seen'),
        ]


class ResearchIntelligenceEvent(models.Model):
    class EventType(models.TextChoices):
        NEW = 'new', 'New'
        UPDATED = 'updated', 'Updated'

    item = models.ForeignKey(
        ResearchIntelligenceItem,
        on_delete=models.CASCADE,
        related_name='history_events',
    )
    run = models.ForeignKey(
        ResearchIntelligenceRun,
        on_delete=models.SET_NULL,
        related_name='events',
        blank=True,
        null=True,
    )
    event_type = models.CharField(max_length=16, choices=EventType.choices, db_index=True)
    changed_fields = models.JSONField(default=list, blank=True)
    snapshot = models.JSONField(default=dict, blank=True)
    observed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-observed_at']
        indexes = [
            models.Index(fields=['event_type', '-observed_at'], name='ri_event_type_time'),
            models.Index(fields=['item', '-observed_at'], name='ri_event_item_time'),
        ]



class ResearchIntelligenceSavedItem(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='gravitas_research_intelligence_saves',
    )
    item_key = models.CharField(max_length=400)
    snapshot = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'item_key'],
                name='unique_research_intelligence_save',
            ),
        ]
        indexes = [
            models.Index(
                fields=['user', '-updated_at'],
                name='ri_saved_user_recent',
            ),
        ]

    def __str__(self):
        return f'{self.user} · {self.item_key}'



class ResearchIntelligenceSourceProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='gravitas_research_intelligence_sources',
    )
    enabled_sources = models.JSONField(default=list, blank=True)
    custom_sources = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['user_id']

    def __str__(self):
        return f'{self.user} · Research Intelligence sources'

class PulsarUserMemoryProfile(models.Model):
    """Per-user Pulsar memory and capability envelope.

    This profile narrows what Pulsar may attempt for a user. Live object ACLs
    are still authoritative and must be rechecked before every read or write.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='gravitas_pulsar_memory_profile',
    )
    allowed_skills = models.JSONField(default=list, blank=True)
    permission_scope = models.JSONField(default=dict, blank=True)
    approval_defaults = models.JSONField(default=dict, blank=True)
    preferences = models.JSONField(default=dict, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['user_id']

    def __str__(self):
        return f'Pulsar memory profile · {self.user}'



class PulsarMemoryEntry(models.Model):
    """Scoped long-term memory for Pulsar.

    Memory is continuity context, not an authorization source or source of
    truth. Live Gravitas data and ACL checks always win.
    """

    class Kind(models.TextChoices):
        EPISODIC = 'episodic', 'Episodic'
        SEMANTIC = 'semantic', 'Semantic'
        PREFERENCE = 'preference', 'Preference'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='gravitas_pulsar_memories',
    )
    kind = models.CharField(max_length=16, choices=Kind.choices, db_index=True)
    content = models.TextField()
    scope = models.JSONField(default=dict, blank=True)
    source_kind = models.CharField(max_length=40, default='user')
    source_ref = models.CharField(max_length=240, blank=True)
    source_url = models.URLField(max_length=1000, blank=True)
    confidence = models.FloatField(default=1.0)
    fingerprint = models.CharField(max_length=64)
    is_active = models.BooleanField(default=True, db_index=True)
    last_verified_at = models.DateTimeField(blank=True, null=True)
    expires_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'fingerprint'],
                name='unique_pulsar_memory_fingerprint',
            ),
        ]
        indexes = [
            models.Index(
                fields=['user', 'kind', 'is_active', '-updated_at'],
                name='pulsar_mem_user_kind',
            ),
        ]


class PulsarThread(models.Model):
    class Status(models.TextChoices):
        ACTIVE = 'active', 'Active'
        WAITING = 'waiting', 'Waiting'
        COMPLETED = 'completed', 'Completed'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='gravitas_pulsar_threads',
    )
    thread_key = models.CharField(max_length=160)
    title = models.CharField(max_length=240, blank=True)
    current_surface = models.CharField(max_length=32, default='unknown')
    current_skill = models.CharField(max_length=40, default='general')
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    state = models.JSONField(default=dict, blank=True)
    context_snapshot = models.JSONField(default=dict, blank=True)
    last_run_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'thread_key'],
                name='unique_pulsar_thread_user_key',
            ),
        ]


class PulsarRun(models.Model):
    class Status(models.TextChoices):
        RUNNING = 'running', 'Running'
        WAITING_USER = 'waiting_user', 'Waiting for user'
        WAITING_TIME = 'waiting_time', 'Waiting for time'
        COMPLETED = 'completed', 'Completed'
        FAILED = 'failed', 'Failed'
        CANCELLED = 'cancelled', 'Cancelled'

    thread = models.ForeignKey(PulsarThread, on_delete=models.CASCADE, related_name='runs')
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='gravitas_pulsar_runs',
    )
    run_id = models.CharField(max_length=32, unique=True)
    surface = models.CharField(max_length=32, default='unknown')
    skill = models.CharField(max_length=40, default='general')
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.RUNNING)
    input_text = models.TextField(blank=True)
    output_text = models.TextField(blank=True)
    state = models.JSONField(default=dict, blank=True)
    provider = models.CharField(max_length=120, blank=True)
    model_name = models.CharField(max_length=240, blank=True)
    wait_until = models.DateTimeField(blank=True, null=True)
    error_code = models.CharField(max_length=240, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(
                fields=['user', 'status', '-created_at'],
                name='pulsar_run_user_status',
            ),
        ]



class PulsarResourceEmbedding(models.Model):
    """Portable semantic index row for a KnowledgeResource.

    Vectors are stored as JSON so deployments do not require a PostgreSQL
    extension. The semantic service owns the storage contract, allowing a
    pgvector backend to replace this representation without changing the
    Context Engine or Pulsar tools.
    """

    resource = models.OneToOneField(
        KnowledgeResource,
        on_delete=models.CASCADE,
        related_name='pulsar_semantic_embedding',
    )
    provider = models.CharField(max_length=80, default='openai-compatible')
    model_name = models.CharField(max_length=240)
    dimensions = models.PositiveIntegerField(default=0)
    vector = models.JSONField(default=list)
    content_hash = models.CharField(max_length=64, db_index=True)
    indexed_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-indexed_at']
        indexes = [
            models.Index(
                fields=['model_name', '-indexed_at'],
                name='pulsar_embed_model_time',
            ),
        ]
# Lab records are imported here so Django's normal model discovery includes them.
from .lab_knowledge_models import LabKnowledgeDocument, LabScenario, LabRunSnapshot, LabCoachTrial, LabConversation  # noqa: E402,F401
from .lab_usage_models import LabUsageVisit, LabUsageEvent  # noqa: E402,F401
from .forum_models import ForumDiscussion, ForumLogout, ForumModerationBudget, ForumModerationDecision  # noqa: E402,F401


class PublicPageSnapshot(models.Model):
    path = models.CharField(max_length=180, primary_key=True)
    content = models.JSONField()


class TopicEssayPublication(models.Model):
    class Depth(models.TextChoices):
        # A slot is one essay at one reading level (topic_essay_sources.SLOTS).
        # The first two kept their pre-level names: Essay 1 and Essay 2 at the
        # Researcher level.
        OVERVIEW = 'overview', 'Essay 1 · Researcher'
        DEEP = 'deep', 'Essay 2 · Researcher'
        E1_CURIOUS = 'e1-curious', 'Essay 1 · Curious'
        E1_UNDERGRAD = 'e1-undergrad', 'Essay 1 · Undergrad'
        E2_CURIOUS = 'e2-curious', 'Essay 2 · Curious'
        E2_UNDERGRAD = 'e2-undergrad', 'Essay 2 · Undergrad'

    # Only Topic 01 uses this editorial workflow. The project and the file
    # path identify the private source; the Markdown is the public snapshot.
    depth = models.CharField(max_length=12, choices=Depth.choices, unique=True)
    project = models.ForeignKey(ResearchProject, on_delete=models.SET_NULL, null=True)
    source_path = models.CharField(max_length=800)
    source_etag = models.CharField(max_length=255)
    source_file_id = models.CharField(max_length=120, blank=True, default='')
    asset_manifest = models.JSONField(default=dict, blank=True)
    sync_checked_at = models.DateTimeField(null=True, blank=True)
    sync_error = models.TextField(blank=True, default='')
    markdown = models.TextField()
    published_at = models.DateTimeField()
    published_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)


class TopicEssayVersion(models.Model):
    """A permanent snapshot of one publication in an essay's reading level."""

    publication = models.ForeignKey(TopicEssayPublication, on_delete=models.PROTECT, related_name='versions')
    number = models.PositiveIntegerField()
    project = models.ForeignKey(ResearchProject, on_delete=models.SET_NULL, null=True)
    source_path = models.CharField(max_length=800)
    source_etag = models.CharField(max_length=255)
    source_file_id = models.CharField(max_length=120, blank=True, default='')
    asset_manifest = models.JSONField(default=dict, blank=True)
    markdown = models.TextField()
    published_at = models.DateTimeField()
    published_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    publisher_name = models.CharField(max_length=150, blank=True)
    change_note = models.CharField(max_length=1000, blank=True)
    restored_from = models.PositiveIntegerField(null=True)
    # Null for pre-migration history, {} for an explicitly absent cover.
    cover_snapshot = models.JSONField(null=True, blank=True)

    class Meta:
        ordering = ['-number']
        constraints = [
            models.UniqueConstraint(fields=['publication', 'number'], name='unique_topic_essay_version'),
        ]


class TopicEssayReaction(models.Model):
    """One reader's answer to "Was this essay useful to you?" on Topic 01.

    Keyed like a poll vote, by a hash of the session, so a reader can answer
    without an account and change the answer later. The counts the page shows
    are these rows and nothing else.
    """
    class Value(models.TextChoices):
        USEFUL = 'useful', 'Useful'
        NOT_USEFUL = 'not_useful', 'Not for me'

    essay = models.PositiveSmallIntegerField()
    voter_key = models.CharField(max_length=64)
    value = models.CharField(max_length=12, choices=Value.choices)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['essay', 'voter_key'], name='unique_topic_essay_reaction_voter'),
        ]
        indexes = [models.Index(fields=['essay', 'value'], name='topic_essay_reaction_value')]


class CourseInterest(models.Model):
    """One reader's wish for a course that is not open yet.

    The landing page's Learn chapter lets a visitor say how keen they are on
    a course and leave an email to hear when it opens. The email is held as
    unconfirmed until the link sent to it is followed, so an address typed by
    someone else never lands on a launch list. The course is a slug from the
    fixed catalogue in `course_interest.COURSES`, not a foreign key: courses
    still being built have no row anywhere else to point at.
    """

    class Level(models.IntegerChoices):
        # 0 since 2026-11-17: the scale had only keen answers, and a doubter's
        # vote is worth as much to the tally as a fan's.
        SKEPTICAL = 0, 'Skeptical'
        CURIOUS = 1, 'Curious'
        KEEN = 2, 'Keen'
        ALL_IN = 3, 'Count me in'

    course = models.SlugField(max_length=80)
    email = models.EmailField()
    level = models.PositiveSmallIntegerField(choices=Level.choices, default=Level.KEEN)
    confirmed = models.BooleanField(default=False)
    confirmation_sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [models.UniqueConstraint(fields=('course', 'email'), name='course_interest_once')]

    def __str__(self):
        return f'{self.email} · {self.course}'


class PrelaunchFeedback(models.Model):
    """Anonymous survey submission; browser session only holds the random ID."""

    import uuid as _uuid

    id = models.UUIDField(primary_key=True, default=_uuid.uuid4, editable=False)
    survey_version = models.CharField(max_length=48, default='prelaunch-2026-v1', db_index=True)
    name = models.CharField(max_length=120, blank=True)
    answers = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.name or 'Anonymous response'

# Registered here with the other Core models for migration discovery.
from .pulsar_observation_models import PulsarObservation, PulsarProductionBudget  # noqa: E402,F401
from .workspace_studio_trash_models import WorkspaceStudioTrash  # noqa: E402,F401

from .annotation_forum_models import AnnotationForumCategory, AnnotationForumEvent, AnnotationForumPost, AnnotationForumVote  # noqa: E402,F401
