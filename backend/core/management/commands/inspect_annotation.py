"""Read one website publication and its durable delivery state without remote writes."""
import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db.models.signals import post_save
from django.utils import timezone

from core.annotation_forum import content_target, enabled, public_reply_chain
from core.annotation_forum_models import AnnotationForumCategory, AnnotationForumEvent, AnnotationForumPost
from core.annotation_forum_worker import external_topic_id
from core.email_verification import is_email_verified
from core.models import Comment


class Command(BaseCommand):
    def add_arguments(self, parser):
        parser.add_argument('comment_id', type=int)
        parser.add_argument('--expected-origin', required=True)
        parser.add_argument('--expected-key', required=True)

    def handle(self, *args, **opts):
        if settings.PUBLIC_BASE_URL != opts['expected_origin']:
            raise CommandError('Unexpected website origin.')
        item = Comment.objects.select_related('author').filter(
            pk=opts['comment_id'], content_key=opts['expected_key']).first()
        if not item:
            raise CommandError('Comment and content key did not match.')
        topic, section = content_target(item.content_key, published=False)
        event = AnnotationForumEvent.objects.filter(key=f'post:{item.pk}').first()
        mapping = AnnotationForumPost.objects.filter(comment_id=item.pk).values(
            'discourse_topic_id', 'discourse_post_id', 'post_number', 'withdrawn', 'remote_revision').first()
        category = None
        if topic:
            category = AnnotationForumCategory.objects.filter(
                topic_id=topic.pk, section=section).values_list('discourse_id', flat=True).first()
        self.stdout.write(json.dumps({
            'website': settings.PUBLIC_BASE_URL, 'forum': settings.GRAVITAS_FORUM_URL,
            'comment': item.pk, 'status': item.status, 'parent': item.parent_id,
            'public_chain': public_reply_chain(item), 'enabled': enabled(),
            'post_save_listeners': post_save.has_listeners(Comment),
            'active': item.author.is_active, 'verified': is_email_verified(item.author),
            'topic': topic.pk if topic else None, 'topic_status': topic.status if topic else None,
            'section': section, 'category_mapping': category,
            'test_category': getattr(settings, 'GRAVITAS_TEST_CATEGORIES', {}).get((topic.pk, section)) if topic else None,
            'external_id': external_topic_id(item.pk) if not item.parent_id else None,
            'mapping': mapping,
            'event': None if not event else {
                'id': event.pk, 'attempts': event.attempts, 'error': event.error, 'version': event.version,
                'leased': bool(event.lease_until and event.lease_until > timezone.now()),
                'available': event.available_at, 'started': event.publication_started_at,
                'finished': event.finished_at,
            },
        }, default=str, sort_keys=True))
