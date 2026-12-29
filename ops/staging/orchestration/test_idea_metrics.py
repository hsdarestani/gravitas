import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from idea_metrics import sample, summarize


class Metrics(unittest.TestCase):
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
