import io
import json
import tarfile
import uuid
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from . import openedx_bridge, openedx_import_jobs
from .platform_runtime_v3 import ensure_platform_workspaces
from .lms_models import Course, CourseEnrollment, StagingOlxImport

LEGACY = 'course-v1:GraviQuestStaging+OLXAcceptance+QA20261216'
PATH = '/api/platform/admin/lms/openedx/import/'

# Actual OLX tar.gz with a course hierarchy, unit, HTML, assessment and asset.
OLX_FILES = {
    'course/course.xml': b'<course org="OriginalOrg" course="Science101" url_name="Run"/>',
    'course/course/Run.xml': b'<course display_name="Evidence and verification" course_visibility="public"><chapter url_name="chapter"/></course>',
    'course/chapter/chapter.xml': b'<chapter display_name="Chapter"><sequential url_name="section"/></chapter>',
    'course/sequential/section.xml': b'<sequential display_name="Section"><vertical url_name="unit"/></sequential>',
    'course/vertical/unit.xml': b'<vertical display_name="Unit"><html url_name="intro"/><problem url_name="quiz"/></vertical>',
    'course/html/intro.xml': b'<html display_name="Introduction" filename="intro"/>',
    'course/html/intro.html': b'<p>OLX acceptance unit: verification requires evidence.</p><img src="/static/evidence.svg"/>',
    'course/problem/quiz.xml': b'<problem display_name="Check"><multiplechoiceresponse><choicegroup type="MultipleChoice"><choice correct="true">Evidence</choice><choice correct="false">Guess</choice></choicegroup></multiplechoiceresponse></problem>',
    'course/static/evidence.svg': b'<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20"><circle cx="10" cy="10" r="8"/></svg>',
    'course/policies/Run/policy.json': b'{"course/Run":{"catalog_visibility":"both","course_visibility":"public","invitation_only":false,"allow_public_wiki_access":true,"start":"2020-01-01T00:00:00Z"}}',
}


def archive():
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode='w:gz') as tar:
        for name, content in OLX_FILES.items():
            entry = tarfile.TarInfo(name)
            entry.size = len(content)
            tar.addfile(entry, io.BytesIO(content))
    return SimpleUploadedFile('evidence.tar.gz', output.getvalue(), 'application/gzip')


@override_settings(GRAVIQUEST_STAGING=True, OPENEDX_STAGING_COURSE_KEYS={LEGACY}, SECURE_SSL_REDIRECT=False)
class StagingImportTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser(username='stage-admin', email='admin@example.test', password='Test123!Strong')
        ensure_platform_workspaces(self.admin)
        self.learner = User.objects.create_user(username='stage-learner', email='learner@example.test', password='Test123!Strong')
        self.client.force_login(self.admin)
        self.approved = set()
        self.tasks = {}
        self.states = {}
        self.addCleanup(patch.stopall)
        patch('core.openedx_bridge.configured', return_value=True).start()
        patch('core.openedx_staging_provision.available', return_value=True).start()
        patch('core.openedx_staging_provision.approved', side_effect=lambda key: key in self.approved).start()
        self.provision = patch('core.openedx_staging_provision.call', side_effect=self.provision_course).start()
        self.studio = patch('core.openedx_bridge.studio_import', side_effect=self.studio_import).start()
        patch('core.openedx_bridge.staging_course_details', return_value={'title': 'Evidence and verification'}).start()

    def provision_course(self, action, key, title):
        self.assertRegex(key, r'^course-v1:GraviQuestStaging\+Science101\+Import[a-f0-9]{32}$' if title == 'Evidence and verification' else r'^course-v1:GraviQuestStaging\+')
        if action == 'provision':
            self.assertNotIn(key, self.approved)
            self.approved.add(key)
        else:
            self.assertIn(key, self.approved)

    def studio_import(self, method, key, **kwargs):
        self.assertTrue(openedx_bridge.staging_course_allowed(key))
        if method == 'POST':
            filename, stream, mime = kwargs['files']['course_data']
            with tarfile.open(fileobj=stream, mode='r:gz') as tar:
                self.assertEqual(tar.extractfile('course/vertical/unit.xml').read(), OLX_FILES['course/vertical/unit.xml'])
                self.assertEqual(tar.extractfile('course/problem/quiz.xml').read(), OLX_FILES['course/problem/quiz.xml'])
                self.assertEqual(tar.extractfile('course/static/evidence.svg').read(), OLX_FILES['course/static/evidence.svg'])
                policy = json.load(tar.extractfile('course/policies/Run/policy.json'))['course/Run']
                self.assertEqual(policy['course_visibility'], 'private')
                self.assertEqual(policy['catalog_visibility'], 'none')
                self.assertTrue(policy['invitation_only'])
                self.assertFalse(policy['allow_public_wiki_access'])
                self.assertNotIn(b'course_visibility="public"', tar.extractfile('course/course/Run.xml').read())
                self.assertTrue(json.load(tar.extractfile('course/policies/assets.json'))['evidence.svg']['locked'])
            task = str(uuid.uuid4())
            self.tasks[key] = (task, filename)
            self.states[key] = 'Verifying'
            return {'task_id': task}
        self.assertEqual((kwargs['params']['task_id'], kwargs['params']['filename']), self.tasks[key])
        return {'state': self.states[key]}

    def action(self, action, **data):
        return self.client.post(PATH, json.dumps({'action': action, **data}), content_type='application/json')

    def new(self):
        result = self.client.post(PATH, {'mode': 'new', 'archive': archive()})
        self.assertEqual(result.status_code, 202, result.content)
        queued = result.json()['job']
        self.assertEqual(queued['state'], 'queued')
        self.assertTrue(openedx_import_jobs.process_queued())
        return self.action('poll', job_id=queued['id']).json()['job']

    def complete(self, job):
        self.states[job['key']] = 'Succeeded'
        openedx_import_jobs.poll(StagingOlxImport.objects.get(pk=job['id']))
        result = self.action('poll', job_id=job['id'])
        self.assertEqual(result.status_code, 200, result.content)
        return result.json()['job']

    def test_new_independent_imports_and_private_learner_release(self):
        first, second = self.new(), self.new()
        self.assertNotEqual(first['key'], second['key'])
        self.assertEqual(first['state'], 'pending')
        self.assertFalse(Course.objects.filter(openedx_course_key__in=[first['key'], second['key']]).exists())
        openedx_import_jobs.poll(StagingOlxImport.objects.get(pk=first['id']))
        self.assertEqual(self.action('poll', job_id=first['id']).json()['job']['state'], 'verifying')
        first, second = self.complete(first), self.complete(second)
        self.assertEqual(first['state'], 'succeeded')
        self.assertNotEqual(first['course_id'], second['course_id'])
        self.assertEqual(self.complete(first)['course_id'], first['course_id'])
        course = Course.objects.get(pk=first['course_id'])
        self.assertEqual((course.status, course.access_type), ('draft', 'locked'))
        self.assertEqual(self.client.get(PATH).json()['jobs'][0]['state'], 'succeeded')
        detail = self.client.get(f'/api/lms/courses/{course.pk}/').json()['course']
        chapter, = detail['imported_outline']
        section, = chapter['children']
        unit, = section['children']
        self.assertEqual([x['type'] for x in (chapter, section, unit)], ['chapter', 'sequential', 'vertical'])
        self.assertEqual([(x['type'], x['title']) for x in unit['children']],
                         [('html', 'Introduction'), ('problem', 'Check')])
        self.assertNotIn('multiplechoiceresponse', json.dumps(chapter))
        enrolled = CourseEnrollment.objects.create(course=course, user=self.learner, access_source='admin')
        self.client.force_login(self.learner)
        self.assertEqual(self.client.get(f'/api/lms/courses/{course.pk}/').status_code, 404)
        self.assertEqual(self.action('publish_private', job_id=first['id']).status_code, 403)
        self.client.force_login(self.admin)
        self.assertTrue(self.action('publish_private', job_id=first['id']).json()['job']['private_published'])
        self.client.force_login(self.learner)
        result = self.client.get(f'/api/lms/courses/{course.pk}/')
        self.assertEqual(result.status_code, 200, result.content)
        self.assertIn(first['key'], result.json()['course']['openedx_launch_url'])
        self.assertFalse(result.json()['course']['openedx_studio_url'])
        self.assertNotIn('imported_outline', result.json()['course'])
        catalog = self.client.get('/api/lms/courses/').json()['courses']
        self.assertNotIn(course.pk, [item['id'] for item in catalog])
        enrolled.status = 'revoked'
        enrolled.save()
        self.assertEqual(self.client.get(f'/api/lms/courses/{course.pk}/').status_code, 404)

    def test_explicit_replacement_preserves_mapping_and_rejects_concurrent_requests(self):
        job = self.complete(self.new())
        course = Course.objects.get(pk=job['course_id'])
        rejected = self.client.post(PATH, {'mode': 'replace', 'course_key': job['key'], 'archive': archive()})
        self.assertEqual(rejected.status_code, 400)
        payload = {'mode': 'replace', 'course_key': job['key'], 'replace': 'yes'}
        result = self.client.post(PATH, {**payload, 'archive': archive()})
        self.assertEqual(result.status_code, 202, result.content)
        duplicate = self.client.post(PATH, {**payload, 'archive': archive()})
        self.assertEqual(duplicate.status_code, 409)
        self.assertTrue(openedx_import_jobs.process_queued())
        replaced = self.complete(result.json()['job'])
        self.assertEqual(replaced['course_id'], course.pk)
        self.assertEqual(Course.objects.filter(openedx_course_key=job['key']).count(), 1)

    def test_failed_or_uncertain_import_is_not_associated_or_retried(self):
        job = self.new()
        self.states[job['key']] = 'Failed'
        openedx_import_jobs.poll(StagingOlxImport.objects.get(pk=job['id']))
        failed = self.action('poll', job_id=job['id']).json()['job']
        self.assertEqual(failed['state'], 'failed')
        self.assertFalse(Course.objects.filter(openedx_course_key=job['key']).exists())
        self.studio.side_effect = openedx_bridge.OpenEdXError('openedx_studio_unavailable')
        uncertain = self.new()
        self.assertEqual(uncertain['state'], 'reconcile')
        count = self.studio.call_count
        self.assertEqual(self.action('poll', job_id=uncertain['id']).json()['job']['state'], 'reconcile')
        self.assertEqual(self.studio.call_count, count)

    def test_blank_creation_requires_verified_provisioner_and_prevents_mapping_reassignment(self):
        result = self.action('create_blank', title='Blank science')
        self.assertEqual(result.status_code, 202, result.content)
        job = result.json()['job']
        self.assertEqual(job['state'], 'queued')
        self.assertTrue(openedx_import_jobs.process_queued())
        job = self.action('poll', job_id=job['id']).json()['job']
        self.assertEqual(job['state'], 'succeeded')
        self.studio.assert_not_called()
        result = self.client.patch(f"/api/lms/courses/{job['course_id']}/",
            json.dumps({'openedx_course_key': LEGACY}), content_type='application/json')
        self.assertEqual(result.json()['error'], 'openedx_import_mapping_immutable')

    def test_no_production_or_unregistered_course_and_bad_archive(self):
        denied = self.client.post(PATH, {'mode': 'replace', 'course_key': 'course-v1:Production+Live+Run', 'replace': 'yes', 'archive': archive()})
        self.assertEqual(denied.status_code, 400)
        self.assertFalse(openedx_bridge.staging_course_allowed('course-v1:GraviQuestStaging+Science101+Import' + 'a' * 32))
        malformed = self.client.post(PATH, {'mode': 'new', 'archive': SimpleUploadedFile('bad.tar.gz', b'bad')})
        self.assertEqual(malformed.status_code, 400)
        self.provision.assert_not_called()
        self.studio.assert_not_called()
        self.assertEqual(StagingOlxImport.objects.count(), 0)
        with override_settings(GRAVIQUEST_STAGING=False):
            self.assertEqual(self.client.post(PATH, {'mode': 'new', 'archive': archive()}).status_code, 503)
