from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import DatabaseError
from django.utils import timezone

from core.pulsar_feedback_models import PulsarFeedback
from core.pulsar_observation_models import PulsarObservation
from core.pulsar_runtime.observation import enabled, prune_observations
from core.canonical_studio_exports import process_studio_exports
from core.canonical_task_outbox import process_task_sync_outbox
from core.workspace_studio_google_calendar import sync_due_calendars


class Command(BaseCommand):
    help = "Reconcile durable task save commits with conflict-aware native Nextcloud files."

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=5)

    def handle(self, *args, **options):
        result = process_task_sync_outbox(limit=max(1, options['limit']))
        self.stdout.write(
            "canonical_task_synced={synced} deferred={deferred} "
            "conflicts={conflict} skipped={skipped}".format(**result)
        )
        studio = process_studio_exports(limit=options['limit'])
        self.stdout.write(
            "canonical_studio_synced={synced} deferred={deferred} "
            "conflicts={conflict} skipped={skipped}".format(**studio)
        )
        sync_due_calendars()
        if enabled():
            try:
                prune_observations(PulsarObservation)
            except DatabaseError:
                self.stderr.write('Pulsar observation retention cleanup could not run.')
        try:
            expired = list(PulsarFeedback.objects.filter(responded_at__lt=timezone.now() - timedelta(days=30))
                           .order_by('responded_at').values_list('pk', flat=True)[:500])
            if expired:
                PulsarFeedback.objects.filter(pk__in=expired).delete()
        except DatabaseError:
            self.stderr.write('Pulsar feedback retention cleanup could not run.')
