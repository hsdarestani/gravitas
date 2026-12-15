"""Synchronize deployed static public copy to Pulsar's database context."""
import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core import topic_01
from core.models import PublicPageSnapshot
from core.pulsar_public_pages import apply_published_topic, static_pages


class Command(BaseCommand):
    help = 'Synchronize or audit deployed public HTML snapshots and the Topics catalog.'

    def add_arguments(self, parser):
        parser.add_argument('--source', type=Path, required=True)
        parser.add_argument('--check', action='store_true')

    def handle(self, *args, **options):
        rows = apply_published_topic(static_pages(options['source']), topic_01.snapshot())
        if options['check']:
            existing = dict(PublicPageSnapshot.objects.values_list('path', 'content'))
            report = {
                'missing': sorted(rows.keys() - existing.keys()),
                'stale': sorted(path for path in rows.keys() & existing.keys()
                                if rows[path] != existing[path]),
                'obsolete': sorted(existing.keys() - rows.keys()),
            }
            self.stdout.write(json.dumps(report))
            if any(report.values()):
                raise CommandError('Public page snapshots differ from the deployed source.')
            return

        with transaction.atomic():
            existing = PublicPageSnapshot.objects.in_bulk()
            for path, content in rows.items():
                if path not in existing or existing[path].content != content:
                    PublicPageSnapshot.objects.update_or_create(path=path, defaults={'content': content})
            PublicPageSnapshot.objects.exclude(path__in=rows).delete()
        self.stdout.write(self.style.SUCCESS(f'Synchronized {len(rows)} public pages.'))
