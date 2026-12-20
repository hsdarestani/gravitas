"""Run a single bounded annotation synchronization consumer, or recover its work."""

from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.utils import timezone

from core.annotation_forum import enabled, schedule_post, schedule_reaction, schedule_topic, wake_worker
from core.annotation_forum_models import AnnotationForumEvent
from core.annotation_forum_worker import drain
from core.models import Comment, CommentLike, ContentItem


class Command(BaseCommand):
    def add_arguments(self, parser):
        operation = parser.add_mutually_exclusive_group()
        operation.add_argument('--watch', action='store_true')
        operation.add_argument('--backfill', action='store_true')
        operation.add_argument('--retry-event', type=int)
        operation.add_argument('--enqueue-missing', type=int)
        parser.add_argument('--expected-key')
        parser.add_argument('--expected-origin', required=True)
        parser.add_argument('--limit', type=int, default=20)
        parser.add_argument('--after', type=int, default=0)

    def handle(self, *args, **options):
        from django.conf import settings

        if options['expected_origin'] != settings.PUBLIC_BASE_URL or not enabled():
            raise CommandError('The paired forum is not enabled for this website origin.')
        if connection.vendor != 'postgresql':
            raise CommandError('The synchronization worker requires PostgreSQL.')
        if not 1 <= options['limit'] <= 100 or options['after'] < 0:
            raise CommandError('Choose a batch of 1–100 and a nonnegative cursor.')
        if options['enqueue_missing'] is not None:
            from django.db import transaction
            from core.annotation_forum import content_target, public_reply_chain
            from core.annotation_forum_models import AnnotationForumPost
            with transaction.atomic():
                item = Comment.objects.select_for_update().filter(
                    pk=options['enqueue_missing'], content_key=options['expected_key'],
                    status=Comment.Status.PUBLISHED).first()
                if not item or not content_target(item.content_key)[0] or not public_reply_chain(item):
                    raise CommandError('No matching published comment.')
                if (AnnotationForumPost.objects.filter(comment_id=item.pk).exists()
                        or AnnotationForumEvent.objects.filter(key=f'post:{item.pk}').exists()):
                    raise CommandError('Existing mapping or event requires reconciliation.')
                schedule_post(item.pk)
            self.stdout.write('Queued one previously untracked comment.')
            return
        if options['retry_event'] is not None:
            updated = AnnotationForumEvent.objects.filter(pk=options['retry_event'], finished_at__isnull=False).exclude(
                error='',
            ).update(available_at=timezone.now(), attempts=0, finished_at=None, error='')
            if not updated:
                raise CommandError('No matching failed event.')
            wake_worker()
            return
        if options['backfill']:
            self.backfill(options['after'], options['limit'])
            return

        # Use a separate raw connection to wait. The application connection
        # can close or recycle freely while processing the jobs.
        with connection.Database.connect(**connection.get_connection_params(), autocommit=True) as listener:
            with listener.cursor() as cursor:
                cursor.execute("SELECT pg_try_advisory_lock(hashtextextended('graviquest_annotation_forum', 0))")
                if not cursor.fetchone()[0]:
                    raise CommandError('An annotation synchronization worker is already running.')
                cursor.execute('LISTEN graviquest_annotation_forum')
            while True:
                processed = drain(options['limit'])
                if not options['watch']:
                    self.stdout.write(f'Processed {processed} events.')
                    return
                if processed < options['limit']:
                    # Wake immediately on new commits, and periodically for
                    # due retries or expired leases, even after a restart.
                    for _ in listener.notifies(timeout=2, stop_after=1):
                        break

    def backfill(self, after, limit):
        if not after:
            for topic_id in ContentItem.objects.filter(kind=ContentItem.Kind.TOPIC, status=ContentItem.Status.PUBLISHED).values_list(
                'pk', flat=True,
            ).iterator(chunk_size=100):
                schedule_topic(topic_id)
        posts = list(Comment.objects.filter(pk__gt=after, status=Comment.Status.PUBLISHED).order_by('pk')
                     .values_list('pk', 'content_key')[:limit])
        from core.annotation_forum import content_target

        ids = [comment_id for comment_id, key in posts if content_target(key)[0]]
        for comment_id in ids:
            schedule_post(comment_id)
        for comment_id, user_id in CommentLike.objects.filter(comment_id__in=ids).values_list(
            'comment_id', 'user_id',
        ).iterator(chunk_size=100):
            schedule_reaction(comment_id, user_id)
        self.stdout.write(f'Queued {len(ids)} comments. Next cursor: {posts[-1][0] if posts else after}. Exhausted: {len(posts) < limit}.')
