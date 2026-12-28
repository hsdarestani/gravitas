"""Aggregate completed synchronization timings, never include payloads or identities."""
import json
import sys
from statistics import median
from datetime import datetime, timezone


def summarize(rows):
    results = {}
    for direction, status, seconds, attempts in rows:
        key = direction + '/' + status
        record = results.setdefault(key, {'rows': 0, 'retries': 0, 'seconds': []})
        record['rows'] += 1
        record['retries'] += max(attempts - 1, 0)
        if seconds is not None and seconds >= 0:
            record['seconds'].append(round(float(seconds), 3))
    for group in results.values():
        values = sorted(group.pop('seconds'))
        if values:
            group.update(samples=len(values), median_s=round(median(values), 3),
                         p95_s=values[(95*len(values)-1)//100], max_s=values[-1])
    return results


def main(start):
    import django
    django.setup()
    from django.conf import settings
    from core.models import StudioIdeaOutbox
    if not settings.GRAVIQUEST_STAGING or settings.PUBLIC_BASE_URL != 'https://staging.graviquest.com':
        raise SystemExit('Not Staging')
    rows = StudioIdeaOutbox.objects.filter(created_at__gte=datetime.fromtimestamp(start, timezone.utc))
    rows = rows.select_related('event').order_by('created_at')[:500]
    samples = []
    for row in rows:
        status = row.status
        elapsed = None
        if row.event_id:
            direction = 'nextcloud-event-to-studio'
            status = row.event.status
            event_time = row.event.payload.get('occurred_at')
            if status == 'processed' and row.event.processed_at and isinstance(event_time, (int, float)):
                elapsed = row.event.processed_at.timestamp() - event_time
        else:
            direction = 'studio-outbox-' + row.operation
            if row.status == 'succeeded' and row.processed_at:
                elapsed = (row.processed_at - row.created_at).total_seconds()
        samples.append((direction, status, elapsed, row.attempts))
    print('staging_sync_metrics=' + json.dumps(summarize(samples), sort_keys=True))


if __name__ == '__main__':
    main(int(sys.argv[1]))
