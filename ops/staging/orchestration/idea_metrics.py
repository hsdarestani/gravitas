"""Aggregate timings and optionally identify the single #901 QA push without exposing content."""
import json
import sys
from math import isfinite
from statistics import median
from datetime import datetime, timezone


def summarize(rows):
    results = {}
    for direction, status, seconds, attempts in rows:
        key = direction + '/' + status
        record = results.setdefault(key, {'rows': 0, 'retries': 0, 'seconds': []})
        record['rows'] += 1
        record['retries'] += max(attempts - 1, 0)
        if seconds is not None and isfinite(seconds) and seconds >= 0:
            record['seconds'].append(round(float(seconds), 3))
    for group in results.values():
        values = sorted(group.pop('seconds'))
        if values:
            group.update(samples=len(values), median_s=round(median(values), 3),
                         p95_s=values[(95*len(values)-1)//100], max_s=values[-1])
    return results


def sample(row):
    # Both local edits and signed callbacks own event rows. Only the latter
    # carry a timestamp from the Nextcloud listener.
    status = row.status
    elapsed = None
    if row.operation == 'event' and row.source == 'nextcloud' and row.event_id:
        direction = 'nextcloud-event-to-studio'
        if status == 'succeeded':
            status = row.event.status
            event_time = row.event.payload.get('occurred_at')
            if status == 'processed' and row.event.processed_at and type(event_time) in (int, float):
                elapsed = row.event.processed_at.timestamp() - event_time
    elif row.source == 'studio' and row.operation in {'push', 'pull', 'sync', 'delete'}:
        direction = 'studio-outbox-' + row.operation
        if status == 'succeeded' and row.processed_at and row.state_id:
            elapsed = (row.processed_at - row.created_at).total_seconds()
    else:
        direction = 'unclassified'
    return direction, status, elapsed, row.attempts


def main(start):
    import django
    django.setup()
    from django.conf import settings
    from core.models import StudioIdeaOutbox
    if not settings.GRAVIQUEST_STAGING or settings.PUBLIC_BASE_URL != 'https://staging.graviquest.com':
        raise SystemExit('Not Staging')
    if start == '--qa-receipt':
        from core.models import StudioIdeaSyncState
        from core.nextcloud_oidc_logout import enabled
        print('staging_logout_enabled=' + str(bool(enabled())).lower())
        state = StudioIdeaSyncState.objects.filter(
            material_id=3, material__title='GQ QA 901 listener', material__kind='note',
            material__retired=False, material__thread__title='GQ QA 901',
        ).select_related('material__thread').first()
        if not state or state.workspace_id != state.material.thread.workspace_id or not state.local_revision_id:
            print('qa_901_push=unavailable')
            return
        jobs = list(StudioIdeaOutbox.objects.filter(
            source='studio', operation='push', state=state,
            payload__revision_id=str(state.local_revision_id),
        ).only('id', 'status', 'attempts', 'last_error')[:2])
        if len(jobs) != 1:
            print('qa_901_push=missing_or_ambiguous')
            return
        job = jobs[0]
        print('qa_901_push=' + json.dumps(dict(
            receipt=str(job.pk), attempts=job.attempts, locked=job.last_error == 'notes_http_423',
            status=job.status if job.status in StudioIdeaOutbox.Status.values else 'unknown',
        ), sort_keys=True))
        return
    rows = StudioIdeaOutbox.objects.filter(created_at__gte=datetime.fromtimestamp(int(start), timezone.utc))
    rows = list(rows.select_related('event').order_by('created_at', 'pk')[:501])
    print('staging_sync_metrics_truncated=' + str(len(rows) > 500).lower())
    print('staging_sync_metrics=' + json.dumps(summarize(sample(row) for row in rows[:500]), sort_keys=True))


if __name__ == '__main__':
    main(sys.argv[1])
