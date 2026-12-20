from django.db import transaction
from django.contrib import admin
from .forum_models import ForumDiscussion
from .models import CourseInterest


@admin.register(CourseInterest)
class CourseInterestAdmin(admin.ModelAdmin):
    list_display = ('email', 'course', 'level', 'confirmed', 'created_at')
    list_filter = ('course', 'level', 'confirmed')
    search_fields = ('email',)
    readonly_fields = ('created_at', 'updated_at', 'confirmation_sent_at')


@admin.register(ForumDiscussion)
class ForumDiscussionAdmin(admin.ModelAdmin):
    list_display = ('content_key', 'discourse_topic_id', 'is_public', 'content_version')
    search_fields = ('content_key', 'content__title')
    readonly_fields = ('created_at',)

from .models import (
    Collection,
    KnowledgeActivity,
    KnowledgeResource,
    NextcloudIdentity,
    Organization,
    OrganizationMembership,
    ProjectMembership,
    ResearchProject,
    StoragePlan,
    Tag,
    Workspace,
    WorkspaceMembership,
)


admin.site.register(Organization)
admin.site.register(OrganizationMembership)
admin.site.register(Workspace)
admin.site.register(WorkspaceMembership)
admin.site.register(StoragePlan)
admin.site.register(NextcloudIdentity)
admin.site.register(ResearchProject)
admin.site.register(ProjectMembership)
admin.site.register(Collection)
admin.site.register(Tag)
admin.site.register(KnowledgeResource)
admin.site.register(KnowledgeActivity)
from django.utils import timezone

from .models import (
    Comment,
    ContentItem,
    ContentTranslation,
    LabProgress,
    NewsletterSubscriber,
    ReaderSavedItem,
)


class ContentTranslationInline(admin.StackedInline):
    model = ContentTranslation
    extra = 0
    fields = ('locale', 'status', 'title', 'summary', 'body', 'published_at')
    show_change_link = True


@admin.register(ContentItem)
class ContentItemAdmin(admin.ModelAdmin):
    list_display = ('title', 'kind', 'status', 'published_at', 'updated_at')
    list_filter = ('kind', 'status')
    search_fields = ('title', 'slug', 'summary', 'body', 'translations__title')
    prepopulated_fields = {'slug': ('title',)}
    ordering = ('-published_at', '-created_at')
    readonly_fields = ('created_at', 'updated_at')
    actions = ('publish_now', 'move_to_draft')
    inlines = (ContentTranslationInline,)

    @admin.action(description='Publish selected content now')
    def publish_now(self, request, queryset):
        from .annotation_forum import enabled, schedule_topic
        with transaction.atomic():
            ids = list(queryset.filter(kind=ContentItem.Kind.TOPIC).values_list('pk', flat=True)) if enabled() else []
            queryset.update(status=ContentItem.Status.PUBLISHED, published_at=timezone.now())
            for topic_id in ids:
                schedule_topic(topic_id)

    @admin.action(description='Move selected content to draft')
    def move_to_draft(self, request, queryset):
        from .annotation_forum import enabled, schedule_topic
        with transaction.atomic():
            ids = list(queryset.filter(kind=ContentItem.Kind.TOPIC).values_list('pk', flat=True)) if enabled() else []
            queryset.update(status=ContentItem.Status.DRAFT)
            for topic_id in ids:
                schedule_topic(topic_id)

    def save_model(self, request, obj, form, change):
        if obj.status == ContentItem.Status.PUBLISHED and obj.published_at is None:
            obj.published_at = timezone.now()
        super().save_model(request, obj, form, change)


@admin.register(ContentTranslation)
class ContentTranslationAdmin(admin.ModelAdmin):
    list_display = ('title', 'content', 'locale', 'status', 'published_at', 'updated_at')
    list_filter = ('locale', 'status')
    search_fields = ('title', 'summary', 'body', 'content__title', 'content__slug')
    autocomplete_fields = ('content',)
    ordering = ('content__title', 'locale')
    readonly_fields = ('created_at', 'updated_at')

    def save_model(self, request, obj, form, change):
        if obj.status == ContentTranslation.Status.PUBLISHED and obj.published_at is None:
            obj.published_at = timezone.now()
        super().save_model(request, obj, form, change)


@admin.register(NewsletterSubscriber)
class NewsletterSubscriberAdmin(admin.ModelAdmin):
    list_display = ('email', 'is_active', 'source', 'created_at')
    list_filter = ('is_active', 'source')
    search_fields = ('email',)
    ordering = ('-created_at',)
    readonly_fields = ('created_at', 'updated_at')


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    list_display = ('short_body', 'author', 'content_key', 'status', 'created_at')
    list_filter = ('status', 'content_key', 'created_at')
    search_fields = ('body', 'author__username', 'author__email', 'content_key')
    ordering = ('-created_at',)
    readonly_fields = ('created_at', 'updated_at')
    actions = ('publish_comments', 'hide_comments')

    @admin.display(description='Comment')
    def short_body(self, obj):
        return obj.body[:80]

    @admin.action(description='Publish selected comments')
    def publish_comments(self, request, queryset):
        from .annotation_forum import enabled, queue_comment
        with transaction.atomic():
            ids = list(queryset.values_list('pk', flat=True)) if enabled() else []
            queryset.update(status=Comment.Status.PUBLISHED)
            for item in Comment.objects.filter(pk__in=ids).only('id', 'content_key', 'status').iterator():
                queue_comment(item)

    @admin.action(description='Hide selected comments')
    def hide_comments(self, request, queryset):
        from .annotation_forum import enabled, queue_comment
        with transaction.atomic():
            ids = list(queryset.values_list('pk', flat=True)) if enabled() else []
            queryset.update(status=Comment.Status.HIDDEN)
            for item in Comment.objects.filter(pk__in=ids).only('id', 'content_key', 'status').iterator():
                queue_comment(item)


@admin.register(LabProgress)
class LabProgressAdmin(admin.ModelAdmin):
    list_display = ('user', 'lab_key', 'completed', 'score', 'updated_at')
    list_filter = ('completed', 'lab_key')
    search_fields = ('user__username', 'user__email', 'lab_key')
    ordering = ('-updated_at',)
    readonly_fields = ('created_at', 'updated_at')


@admin.register(ReaderSavedItem)
class ReaderSavedItemAdmin(admin.ModelAdmin):
    list_display = ('title', 'user', 'relation', 'kind', 'item_key', 'created_at')
    list_filter = ('relation', 'kind')
    search_fields = ('title', 'item_key', 'user__username', 'user__email')
    ordering = ('-created_at',)
    readonly_fields = ('created_at', 'updated_at')


from .models import ResearchIntelligenceEvent, ResearchIntelligenceItem, ResearchIntelligenceRun


@admin.register(ResearchIntelligenceRun)
class ResearchIntelligenceRunAdmin(admin.ModelAdmin):
    list_display = ('started_at', 'status', 'completed_at')
    list_filter = ('status',)
    ordering = ('-started_at',)
    readonly_fields = ('started_at', 'completed_at', 'counts', 'errors')


@admin.register(ResearchIntelligenceItem)
class ResearchIntelligenceItemAdmin(admin.ModelAdmin):
    list_display = ('title', 'kind', 'source', 'first_seen_at', 'last_seen_at', 'active')
    list_filter = ('kind', 'source', 'active')
    search_fields = ('title', 'summary', 'external_id', 'url')
    ordering = ('-last_seen_at',)
    readonly_fields = ('key', 'first_seen_at', 'last_seen_at', 'payload')


@admin.register(ResearchIntelligenceEvent)
class ResearchIntelligenceEventAdmin(admin.ModelAdmin):
    list_display = ('item', 'event_type', 'observed_at')
    list_filter = ('event_type', 'item__kind', 'item__source')
    search_fields = ('item__title', 'item__external_id')
    ordering = ('-observed_at',)
    readonly_fields = ('item', 'run', 'event_type', 'changed_fields', 'snapshot', 'observed_at')
