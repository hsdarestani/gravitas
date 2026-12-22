"""Private staging OLX import orchestration; Studio remains the importer."""
import hashlib
import io
import json
import re
import tarfile
import uuid
from datetime import timedelta
from urllib.parse import quote

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import JsonResponse
from django.utils import timezone
from django.utils.text import slugify
from lxml import etree

from . import openedx_bridge as bridge, openedx_staging_provision as provision
from .lms_models import Course, StagingOlxImport
from .layer_access import record_activity
from .layer_models import ActivityEvent
from .openedx_olx import OLX_MAX_BYTES, private_olx_archive

TERMINAL = {'succeeded', 'failed'}
PROVIDER_PENDING = {
    'pending', 'in progress', 'in_progress', 'retrying', 'unpacking', 'verifying', 'updating',
}


def error(code, status=400):
    return JsonResponse({'ok': False, 'error': code}, status=status)


def job_json(job):
    linked = job.course_id and job.state == 'succeeded' and bridge.staging_course_allowed(job.course_key)
    key = quote(job.course_key, safe=':+')
    return {
        'id': str(job.pk), 'title': job.title, 'key': job.course_key,
        'mode': job.mode, 'state': job.state, 'error': job.error,
        'source': {k: v for k, v in job.source_metadata.items() if k != 'outline'},
        'course_id': job.course_id,
        'studio_url': f'{bridge.settings.OPENEDX_CMS_URL}/course/{key}' if linked else '',
        'learner_url': f'{bridge.settings.OPENEDX_LMS_URL}/courses/{key}/course/' if linked else '',
        'private_published': bool(job.private_published_at),
        'updated_at': job.updated_at.isoformat(),
    }


def response(job, status=200):
    return JsonResponse({'ok': True, 'job': job_json(job)}, status=status)


def update(job, state, code=''):
    StagingOlxImport.objects.filter(pk=job.pk).exclude(state__in=TERMINAL).update(
        state=state, error=code, updated_at=timezone.now())
    job.refresh_from_db(fields=['state', 'error', 'course_id', 'title', 'task_id', 'updated_at', 'private_published_at'])


def approved_keys():
    keys = set(bridge.settings.OPENEDX_STAGING_COURSE_KEYS)
    keys.update(StagingOlxImport.objects.filter(state='succeeded').values_list('course_key', flat=True))
    return sorted(key for key in keys if bridge.staging_course_allowed(key))


def catalog():
    return JsonResponse({
        'ok': True,
        'courses': [{'key': key, 'name': key} for key in approved_keys()],
        'jobs': [job_json(job) for job in StagingOlxImport.objects.defer('archive_payload').all()[:100]],
        'provisioning_available': provision.available(),
    })


def _new_key(code):
    return f'course-v1:GraviQuestStaging+{code}+Import{uuid.uuid4().hex}'


def _reserve(actor, key, title, mode, payload=None, metadata=None):
    try:
        # The partial unique constraint serializes explicit replacement of the
        # same course even from different admin sessions.
        with transaction.atomic():
            return StagingOlxImport.objects.create(
                actor=actor, course_key=key, title=title, mode=mode,
                filename=f'gravitas-{uuid.uuid4()}.tar.gz',
                state='queued', archive_payload=payload, source_metadata=metadata or {},
            )
    except IntegrityError:
        return None


def _associate(job):
    key = job.course_key
    if not bridge.staging_course_allowed(key):
        raise bridge.OpenEdXError('openedx_staging_course_required')
    details = bridge.staging_course_details(key)
    title = ' '.join(str(details.get('title') or job.title).split())[:240]
    digest = hashlib.sha256(key.encode()).hexdigest()[:20]
    with transaction.atomic():
        job = StagingOlxImport.objects.defer('archive_payload').select_for_update().get(pk=job.pk)
        if job.state == 'succeeded':
            return job
        existing = Course.objects.filter(provider=Course.Provider.OPENEDX, openedx_course_key=key).order_by('pk').first()
        if existing is None:
            existing, _ = Course.objects.get_or_create(
                slug=f'{slugify(key)[:145]}-{digest}',
                defaults={
                    'title': title, 'summary': job.source_metadata.get('summary', ''), 'provider': Course.Provider.OPENEDX,
                    'openedx_course_key': key, 'access_type': Course.AccessType.LOCKED,
                    'created_by': job.actor,
                },
            )
        if existing.provider != Course.Provider.OPENEDX or existing.openedx_course_key != key:
            raise bridge.OpenEdXError('openedx_course_mapping_conflict')
        if existing.status != Course.Status.DRAFT or existing.access_type != Course.AccessType.LOCKED:
            raise bridge.OpenEdXError('openedx_staging_course_private')
        job.course, job.title, job.state, job.error = existing, title, 'succeeded', ''
        job.save(update_fields=['course', 'title', 'state', 'error', 'updated_at'])
        record_activity(layer=ActivityEvent.Layer.LMS, action='course.staging_olx_associated',
                        actor=job.actor, object_type='course', object_id=existing.pk,
                        detail={'import_id': str(job.pk), 'mode': job.mode, 'course_key': key})
        return job


def start(request):
    mode = request.POST.get('mode')
    if mode not in {'new', 'replace'}:
        return error('invalid_import_mode')
    if not provision.available():
        return error('openedx_provisioner_unavailable', 503)
    if StagingOlxImport.objects.filter(archive_payload__isnull=False).count() >= 8:
        return error('openedx_import_queue_full', 409)
    dest = request.POST.get('course_key')
    if mode == 'replace' and (request.POST.get('replace') != 'yes' or dest not in approved_keys()):
        return error('openedx_destination_required')
    if mode == 'new' and dest:
        return error('openedx_new_destination_not_allowed')
    archive = request.FILES.get('archive')
    if not archive or not archive.name.lower().endswith('.tar.gz'):
        return error('olx_archive_required')
    if archive.size > OLX_MAX_BYTES:
        return error('olx_archive_too_large', 413)
    if archive.read(2) != b'\x1f\x8b':
        return error('olx_archive_required')
    archive.seek(0)
    metadata = {}
    try:
        with private_olx_archive(archive, metadata) as normalized:
            key = _new_key(metadata['code']) if mode == 'new' else dest
            # Persist the normalized archive only until the protected staging
            # worker has submitted it. No browser connection is needed after
            # the durable 202 response.
            job = _reserve(request.user, key, metadata['title'], mode, normalized.read(), metadata)
            if job is None:
                return error('openedx_import_already_active', 409)
            return response(job, 202)
    except (OSError, EOFError, tarfile.TarError, etree.XMLSyntaxError, UnicodeError, json.JSONDecodeError):
        return error('olx_invalid_archive')
    except ValueError as exc:
        return error(str(exc), 413 if str(exc) == 'olx_archive_too_large' else 400)


def create_blank(request, data):
    if not provision.available():
        return error('openedx_provisioner_unavailable', 503)
    title = ' '.join(str(data.get('title') or '').split())
    if not title or len(title) > 240:
        return error('openedx_title_required')
    code = re.sub(r'[^A-Za-z0-9_-]', '-', slugify(title)).strip('-_')[:60] or 'Course'
    job = _reserve(request.user, _new_key(code), title, 'blank')
    if job is None:
        return error('openedx_import_already_active', 409)
    return response(job, 202)


def process_queued():
    if (not getattr(bridge.settings, 'GRAVIQUEST_STAGING', False)
            or not provision.available() or not bridge.configured()):
        return False
    # The conditional state transition claims exactly one job even if a
    # second worker is accidentally started. Never re-submit claimed work.
    queued = StagingOlxImport.objects.filter(state='queued').order_by('created_at').values('pk', 'mode').first()
    if not queued:
        return False
    phase = 'uploading' if queued['mode'] == 'replace' else 'provisioning'
    if not StagingOlxImport.objects.filter(pk=queued['pk'], state='queued').update(state=phase, updated_at=timezone.now()):
        return False
    job = StagingOlxImport.objects.get(pk=queued['pk'])
    try:
        if job.mode != 'replace':
            provision.call('provision', job.course_key, job.title)
        if job.mode == 'blank':
            _associate(job)
        else:
            update(job, 'uploading')
            if not job.archive_payload:
                raise bridge.OpenEdXError('olx_archive_missing')
            with io.BytesIO(job.archive_payload) as stream:
                result = bridge.studio_import('POST', job.course_key, files={
                    'course_data': (job.filename, stream, 'application/gzip'),
                })
            job.task_id = uuid.UUID(str(result.get('task_id')))
            job.state = 'pending'
            job.save(update_fields=['task_id', 'state', 'updated_at'])
    except (bridge.OpenEdXError, ValueError):
        update(job, 'reconcile', 'openedx_import_submission_unconfirmed')
    finally:
        # A lost upstream response still needs reconciliation, not resubmission.
        # Avoid retaining uploaded course content once submission is attempted.
        StagingOlxImport.objects.filter(pk=job.pk).update(archive_payload=None)
    return True


def process_statuses():
    if not getattr(bridge.settings, 'GRAVIQUEST_STAGING', False) or not bridge.configured():
        return
    # Provider polls are intentionally bounded, and a single failed response
    # does not prevent other independent courses from being checked.
    jobs = StagingOlxImport.objects.defer('archive_payload').exclude(state__in=TERMINAL | {'queued'})
    jobs = jobs.filter(Q(task_id__isnull=False) | Q(state__in=['provisioning', 'uploading']))
    for job in jobs.order_by('updated_at')[:1]:
        poll(job)



def poll(job):
    if job.state in TERMINAL or job.state == 'queued':
        return response(job)
    if job.state == 'associating' and job.updated_at >= timezone.now() - timedelta(minutes=5):
        return response(job)
    if not job.task_id:
        # A concurrent upload/provision may still be executing. Never pretend
        # a missing task identifier is proof of failure or restart a submission.
        if job.updated_at < timezone.now() - timedelta(minutes=5) and job.state != 'reconcile':
            update(job, 'reconcile', 'openedx_import_submission_unconfirmed')
            StagingOlxImport.objects.filter(pk=job.pk, state='reconcile').update(archive_payload=None)
        return response(job)
    try:
        result = bridge.studio_import('GET', job.course_key, params={
            'task_id': str(job.task_id), 'filename': job.filename,
        })
    except bridge.OpenEdXError as exc:
        if str(exc) == 'openedx_studio_http_500' and not job.error and job.updated_at > timezone.now() - timedelta(seconds=30):
            return response(job)
        update(job, job.state, str(exc))
        return response(job)
    state = str(result.get('state') or '').strip().lower()
    if state in PROVIDER_PENDING:
        update(job, state)
    elif state in {'failed', 'canceled', 'cancelled'}:
        update(job, 'failed', 'openedx_import_failed')
    elif state == 'succeeded':
        # Claim finalization so concurrent browser and worker polls cannot
        # run two native verification operations against the same course.
        if not StagingOlxImport.objects.filter(pk=job.pk, state=job.state, updated_at=job.updated_at).update(
                state='associating', updated_at=timezone.now()):
            job.refresh_from_db(fields=['state', 'error', 'course_id', 'title', 'task_id', 'updated_at', 'private_published_at'])
            return response(job)
        job.refresh_from_db(fields=['state', 'error', 'course_id', 'title', 'task_id', 'updated_at', 'private_published_at'])
        # Recheck native privacy via the operator before associating a new run.
        # Only the original pre-approved replacement runs use the legacy path.
        try:
            provision.call('verify', job.course_key, job.title)
            job = _associate(job)
        except bridge.OpenEdXError as exc:
            update(job, 'reconcile', str(exc))
    else:
        update(job, job.state, 'openedx_import_unknown_state')
    return response(job)


def private_published(course):
    if (not getattr(bridge.settings, 'GRAVIQUEST_STAGING', False)
            or course.provider != Course.Provider.OPENEDX
            or course.access_type != Course.AccessType.LOCKED
            or course.status != Course.Status.DRAFT
            or not provision.approved(course.openedx_course_key)):
        return False
    latest = StagingOlxImport.objects.defer('archive_payload').filter(course_key=course.openedx_course_key).first()
    return bool(latest and latest.state == 'succeeded' and latest.course_id == course.pk and latest.private_published_at)


def publish(job, actor):
    # This releases the private GraviQuest mapping to entitled learners only.
    # Studio remains responsible for authoring and publishing its native units.
    if job.state != 'succeeded' or not job.course_id or not provision.approved(job.course_key):
        return error('openedx_import_not_ready', 409)
    if StagingOlxImport.objects.filter(course_key=job.course_key, created_at__gt=job.created_at).exists():
        return error('openedx_import_superseded', 409)
    course = job.course
    if course.status != Course.Status.DRAFT or course.access_type != Course.AccessType.LOCKED:
        return error('openedx_staging_course_private', 409)
    provision.call('verify', job.course_key, job.title)
    job.private_published_at = timezone.now()
    job.save(update_fields=['private_published_at', 'updated_at'])
    record_activity(layer=ActivityEvent.Layer.LMS, action='course.staging_private_published',
                    actor=actor, object_type='course', object_id=job.course_id,
                    detail={'import_id': str(job.pk), 'course_key': job.course_key})
    return response(job)


def dispatch(request, data):
    action = data.get('action')
    if action == 'create_blank':
        return create_blank(request, data)
    try:
        job = StagingOlxImport.objects.defer('archive_payload').select_related('course').get(pk=uuid.UUID(str(data.get('job_id'))))
    except (ValueError, StagingOlxImport.DoesNotExist):
        return error('openedx_import_not_found', 404)
    if action == 'poll':
        return response(job)
    if action == 'publish_private':
        return publish(job, request.user)
    return error('invalid_import_action')
