import unittest
from idea_metrics import summarize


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
