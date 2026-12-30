import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from idea_metrics import sample, summarize


class Metrics(unittest.TestCase):
    def test_qa901_member_inventory_matches_browser_scope(self):
        from idea_metrics import CONTRIBUTOR_PATTERN
        for part in ('member', 'contributor-idea'):
            self.assertRegex(f'workspace-staging-qa-{part}@example.test', CONTRIBUTOR_PATTERN)
        for part in ('member-other', 'owner', 'admin', 'contributor', 'member+test'):
            self.assertNotRegex(f'workspace-staging-qa-{part}@example.test', CONTRIBUTOR_PATTERN)

    def test_no_synthetic_samples(self):
        self.assertEqual(summarize([]), {})
        rows = [('studio-outbox-push', 'failed', None, 2),
                ('nextcloud-event-to-studio', 'processed', -4, 1)]
        for aggregate in summarize(rows).values():
            self.assertNotIn('median_s', aggregate)

    def test_distinct_directions_and_retries(self):
        result = summarize([('incoming', 'processed', 2, 1),
                            ('outgoing', 'succeeded', 3.4, 2),
                            ('outgoing', 'succeeded', 1.8, 1),
                            ('outgoing', 'succeeded', 2.4, 1)])
        self.assertEqual(result['incoming/processed']['max_s'], 2)
        stats = result['outgoing/succeeded']
        self.assertEqual((stats['median_s'], stats['p95_s'], stats['retries']), (2.4, 3.4, 1))

    def test_local_event_link_is_not_an_inbound_webhook(self):
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        end = start + timedelta(seconds=2)
        event = SimpleNamespace(status='processed', processed_at=end, payload={})
        row = SimpleNamespace(source='studio', operation='push', event_id=1, event=event,
                              state_id=2, status='succeeded', created_at=start, processed_at=end, attempts=1)
        self.assertEqual(sample(row), ('studio-outbox-push', 'succeeded', 2, 1))
        row.state_id = None
        self.assertIsNone(sample(row)[2])

    def test_listener_timestamp_and_delivery_outcome(self):
        end = datetime(2026, 1, 1, tzinfo=timezone.utc)
        event = SimpleNamespace(status='processed', processed_at=end, payload={'occurred_at': end.timestamp()-3.5})
        row = SimpleNamespace(source='nextcloud', operation='event', event_id=1, event=event,
                              status='succeeded', attempts=2)
        self.assertEqual(sample(row), ('nextcloud-event-to-studio', 'processed', 3.5, 2))
        row.status = 'failed'
        self.assertEqual(sample(row)[1:3], ('failed', None))
        row.status = 'succeeded'
        event.status = 'ignored'
        self.assertEqual(sample(row)[1:3], ('ignored', None))
        event.status = 'processed'
        event.payload = {}
        self.assertIsNone(sample(row)[2])


class CapacityInventory(unittest.TestCase):
    def test_only_capacity_fields_and_never_eligible_on_shared_host(self):
        from idea_metrics import capacity
        info = 'MemTotal: 33554432 kB\nMemAvailable: 31457280 kB\nPrivate: 17 kB\nSwapFree: 0 kB\nSwapTotal: 0 kB'
        result = capacity(info, cpus=8, available_bytes=1024**3, load=(1, 2, 3))
        self.assertEqual(result, {'MemTotal_MiB': 32768, 'MemAvailable_MiB': 30720, 'SwapFree_MiB': 0,
                                  'SwapTotal_MiB': 0, 'cpus': 8, 'free_disk_MiB': 1024,
                                  'load': [1, 2, 3], 'eligible_dedicated_tutor_host': False})
        for invalid in (info.replace('MemTotal:', 'Missing:'), info.replace('kB', 'MB')):
            with self.assertRaises(ValueError):
                capacity(invalid, cpus=2, available_bytes=1, load=(1, 1, 1))
