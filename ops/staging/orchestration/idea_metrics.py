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


def capacity(meminfo, *, cpus, available_bytes, load):
    memory = {}
    for line in meminfo.splitlines():
        if line.partition(':')[0] in {'MemTotal', 'MemAvailable', 'SwapTotal', 'SwapFree'}:
            name, number, unit = line.split()
            if unit != 'kB':
                raise ValueError('Unknown memory unit')
            memory[name[:-1] + '_MiB'] = int(number) // 1024
    if len(memory) != 4:
        raise ValueError('Incomplete host inventory')
    return {**memory, 'cpus': cpus, 'load': list(load), 'free_disk_MiB': available_bytes // 2**20,
            # ops/staging/services/tutor.sh excludes this Core host regardless of free RAM.
            'eligible_dedicated_tutor_host': False}


# Include the original role-named synthetic fixture. Never match arbitrary QA accounts.
CONTRIBUTOR_PATTERN = r'^workspace-staging-qa-(member|contributor-[^@]+)@example[.]test$'


def acceptance_inventory():
    """Only boolean predicates and counts. No chat, member, secret, note or course identifiers."""
    import os
    from pathlib import Path
    from shutil import disk_usage
    from django.conf import settings
    from django.db import connection, transaction
    from core.email_verification import is_email_verified
    from core.lms_models import Course
    from core.models import WorkspaceMembership, NextcloudIdentity, StudioIdeaSyncState
    from core.operating_models import KeyResultMilestone, TaskNotificationPreference
    from core import openedx_sso, readly_access
    if (not settings.GRAVIQUEST_STAGING or settings.PUBLIC_BASE_URL != 'https://staging.graviquest.com'
            or connection.vendor != 'postgresql'
            or connection.settings_dict['NAME'] != 'gravitas_workspace_staging'):
        raise ValueError('Staging required')
    snapshot = capacity(Path('/proc/meminfo').read_text(), cpus=os.cpu_count(),
                        available_bytes=disk_usage('/var/lib/gravitas-workspace-staging').free,
                        load=os.getloadavg())
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute('SET TRANSACTION READ ONLY')
            cursor.execute("SET LOCAL statement_timeout = '4s'")
        assignment = KeyResultMilestone.objects.filter(
            pk=81, result_id=38, result__objective_id=11, result__objective__code='QA901',
            result__objective__quarter='QA901', result__code='QA901.KR1', month=1,
            title='GQ QA 901 isolated milestone',
        ).values('result__owner_id', 'result__objective__owner_id', 'result__objective__workspace_id').first()
        snapshot.update(
            telegram_bot_configured=bool(settings.GRAVITAS_TELEGRAM_BOT_TOKEN),
            telegram_webhook_configured=bool(settings.GRAVITAS_TELEGRAM_WEBHOOK_SECRET),
            staging_readly_registered=bool(readly_access.registration()),
            staging_edx_registered=bool(openedx_sso.registration()),
            edx_bridge_enabled=bool(settings.OPENEDX_ENABLED),
            edx_urls_isolated=(settings.OPENEDX_LMS_URL == settings.OPENEDX_INTERNAL_URL ==
                               'https://learn-staging.graviquest.com' and
                               settings.OPENEDX_CMS_URL == 'https://studio-staging.graviquest.com'),
            qa_course_references=Course.objects.filter(provider='openedx',
                openedx_course_key__startswith='course-v1:GraviQuestStaging+').count(),
            review_fixture_found=bool(assignment))
        if assignment:
            workspace_id = assignment['result__objective__workspace_id']
            members = WorkspaceMembership.objects.filter(
                workspace_id=workspace_id, user__is_active=True,
                user__email__iregex=r'^workspace-staging-qa-[^@]+@example[.]test$')
            owner = assignment['result__owner_id']
            contributors = members.filter(role='member',
                user__email__iregex=CONTRIBUTOR_PATTERN, user__is_staff=False, user__is_superuser=False)
            candidate = contributors.select_related('user').first() if contributors.count() == 1 else None
            snapshot.update(
                designated_owner_matches=bool(owner and owner == assignment['result__objective__owner_id']
                                              and members.filter(role='owner', user_id=owner).exists()),
                qa_members=members.filter(role='member').count(),
                contributor_candidates=contributors.count(),
                contributor_verified=bool(candidate and is_email_verified(candidate.user)),
                contributor_mapped=bool(candidate and NextcloudIdentity.objects.filter(
                    user_id=candidate.user_id, username=f'gravitas-u-{candidate.user_id}').exists()),
                qa_telegram_binding_exists=TaskNotificationPreference.objects.filter(
                    user_id__in=members.values('user_id'), telegram_chat_id__isnull=False).exists(),
                quarantined_bindings=StudioIdeaSyncState.objects.filter(
                    workspace_id=workspace_id, last_error='native_identity_already_bound').count())
    return snapshot


def main(start):
    import django
    django.setup()
    from django.conf import settings
    from core.models import StudioIdeaOutbox
    if not settings.GRAVIQUEST_STAGING or settings.PUBLIC_BASE_URL != 'https://staging.graviquest.com':
        raise SystemExit('Not Staging')
    if start == '--inventory-920':
        try:
            print('staging_acceptance_inventory=' + json.dumps(acceptance_inventory(), sort_keys=True))
        except Exception:
            # Diagnostic gaps must not change the result of the worker rebind.
            print('staging_acceptance_inventory=unavailable')
        return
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
