"""Prepare one private QA run and scoped OAuth client on the shared Open edX host."""
import argparse
import base64
import fcntl
import json
import os
import re
import secrets
import stat
import subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

STAGING = Path('/etc/gravitas-workspace-staging')
RUNTIME = STAGING / 'application.env'
RECEIPT = STAGING / 'shared-openedx-bridge.json'
TUTOR = ['/opt/gravitas-tutor/bin/tutor', '--root=/var/lib/openedx/tutor']
ORGANIZATION = 'GraviQuestStaging'
COURSE = 'OLXAcceptance'
ENV_KEYS = (
    'GQ_STAGING_OPENEDX_ENABLED', 'GQ_STAGING_OPENEDX_COURSE_KEYS',
    'GQ_STAGING_OPENEDX_CLIENT_ID', 'GQ_STAGING_OPENEDX_CLIENT_SECRET',
)

# Executed by the existing CMS management shell. The host passes configuration
# over stdin so credentials stay out of process arguments and Actions logs.
PROVISION = """
from django.contrib.auth import get_user_model
from django.db import transaction
from django.contrib.auth.hashers import check_password
from oauth2_provider.models import get_application_model
from opaque_keys.edx.keys import CourseKey
from openedx.core.djangoapps.oauth_dispatch.models import ApplicationAccess
from common.djangoapps.student.auth import has_course_author_access
from common.djangoapps.student.models import CourseAccessRole, CourseEnrollment, UserProfile
from common.djangoapps.student.roles import CourseInstructorRole, CourseStaffRole, get_authz_compat_course_access_roles_for_user
from cms.djangoapps.contentstore.toggles import default_enable_flexible_peer_openassessments
from cms.djangoapps.contentstore.utils import add_instructor, initialize_permissions, update_course_discussions_settings
from cms.djangoapps.contentstore.views.course import create_new_course
from organizations.api import add_organization_course, ensure_organization
from xmodule.modulestore.django import modulestore

if not __debug__:
    raise SystemExit('CMS must enforce the safety checks.')

User = get_user_model()
Application = get_application_model()
username = 'gravitas_staging_bridge'
app_name = 'gravitas-staging-bridge'
scopes = {'read', 'write', 'profile'}
key = CourseKey.from_string(config['key'])
assert key.org == 'GraviQuestStaging' and key.course == 'OLXAcceptance'
author = User.objects.get(username=config['author'], is_active=True)
assert author.username != username and not (author.is_staff or author.is_superuser), 'Use the dedicated QA author.'
store = modulestore()
settings = {
    'display_name': 'GraviQuest private OLX acceptance ' + config['client_id'][-12:],
    'catalog_visibility': 'none',
    'course_visibility': 'private',
    'invitation_only': True,
    'allow_public_wiki_access': False,
}

email = f"{username}+{config['client_id'][-12:]}@example.test"

with transaction.atomic():
    if not UserProfile.objects.filter(user=author).exists():
        assert author.username == 'graviquest_qa_author' and author.email == 'graviquest_qa_author@example.test', (
            'Only the dedicated synthetic QA author may receive a missing profile.'
        )
        UserProfile.objects.get_or_create(user=author, defaults={'name': 'GraviQuest QA Author'})

    user, created = User.objects.get_or_create(username=username, defaults={'email': email})
    if created:
        user.set_unusable_password()
        user.save(update_fields=['password'])
    assert user.email == email and user.is_active, 'This bridge identity was not created by this preparation.'
    assert not (user.is_staff or user.is_superuser or user.has_usable_password()), 'Unexpected bridge identity.'
    assert not (user.groups.exists() or user.user_permissions.exists()), 'The bridge has extra permissions.'
    roles = list(CourseAccessRole.objects.filter(user=user)) + list(get_authz_compat_course_access_roles_for_user(user))
    assert {(str(role.course_id), role.role) for role in roles} <= {(str(key), 'staff')}, (
        'The bridge has an unrelated course or organization role.'
    )

    existing_apps = list(Application.objects.filter(user=user).values_list('client_id', flat=True))
    assert existing_apps in ([], [config['client_id']]), 'The bridge owns a different OAuth client.'
    app = Application.objects.filter(client_id=config['client_id']).first()
    if app is not None:
        assert app.user_id == user.pk and app.name == app_name, 'Unexpected OAuth application owner.'
        assert app.client_type == Application.CLIENT_CONFIDENTIAL
        assert app.authorization_grant_type == Application.GRANT_CLIENT_CREDENTIALS
        assert check_password(config['client_secret'], app.client_secret), 'The protected client secret differs.'
        assert set(ApplicationAccess.get_scopes(app)) == scopes, 'The bridge scopes differ.'

    course = store.get_course(key)
    if course is None:
        assert not store.has_course(key, ignore_case=True), 'A course already uses this key.'
        course = create_new_course(author, key.org, key.course, key.run, dict(settings))
    else:
        assert course.display_name == settings['display_name'], 'This course was not created by this preparation.'
    for field in ('catalog_visibility', 'course_visibility', 'invitation_only', 'allow_public_wiki_access'):
        assert getattr(course, field) == settings[field], 'Unexpected course privacy setting: ' + field

    if not (CourseInstructorRole(key).has_user(author) and CourseEnrollment.is_enrolled(author, key)):
        # Studio creates the Mongo course before enrolling the author in SQL.
        # Resume only the empty private run created by this receipt and author.
        assert author.username == 'graviquest_qa_author'
        origin = store.default_modulestore.get_course_index_info(key)
        assert origin and origin['edited_by'] == author.pk, 'The QA author did not create this run.'
        assert not course.children, 'The original private QA run is no longer empty.'
        for role in (CourseInstructorRole(key), CourseStaffRole(key)):
            assert all(member.pk in {author.pk, user.pk} for member in role.users_with_role()), (
                'The QA run has another course team member.'
            )
        add_instructor(key, author, author)
        initialize_permissions(key, author)
        add_organization_course(ensure_organization(key.org), key)
        update_course_discussions_settings(course)
        if default_enable_flexible_peer_openassessments(key):
            course.force_on_flexible_peer_openassessments = True
            store.update_item(course, course.published_by)
        assert CourseInstructorRole(key).has_user(author), 'The QA author does not own this run.'
        assert CourseEnrollment.is_enrolled(author, key), 'The QA author was not enrolled in this run.'

    if not CourseStaffRole(key).has_user(user):
        CourseStaffRole(key).add_users(user)
    assert has_course_author_access(user, key), 'Studio denied the course-scoped bridge role.'
    if app is None:
        app = Application.objects.create(
            user=user,
            name=app_name,
            client_id=config['client_id'],
            client_secret=config['client_secret'],
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_CLIENT_CREDENTIALS,
            skip_authorization=True,
        )
        ApplicationAccess.objects.create(application=app, scopes=sorted(scopes))
print('staging_openedx_prepared')
"""


def checked_run(command, **kwargs):
    return subprocess.run(command, check=True, text=True, **kwargs)


def private_file(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o027:
        raise SystemExit(f'Expected a root-controlled regular file at {path}.')
    return info


def atomic_write(path, data, mode, group=0):
    with NamedTemporaryFile(mode='w', dir=path.parent, delete=False, encoding='utf-8') as stream:
        pending = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            os.fchown(stream.fileno(), 0, group)
            os.fchmod(stream.fileno(), mode)
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)


def expected_config(key, author, existing):
    if RECEIPT.exists() or RECEIPT.is_symlink():
        info = private_file(RECEIPT)
        if stat.S_IMODE(info.st_mode) != 0o600:
            raise SystemExit('The staging bridge receipt must have mode 0600.')
        config = json.loads(RECEIPT.read_text())
        if config['key'] != key or config['author'] != author:
            raise SystemExit('An earlier preparation is bound to another run or QA author.')
    else:
        if existing:
            raise SystemExit('The staging environment already contains bridge settings.')
        config = {
            'key': key, 'author': author,
            'client_id': 'gq-stage-' + secrets.token_hex(16),
            'client_secret': secrets.token_hex(48),
        }
        atomic_write(RECEIPT, json.dumps(config) + '\n', 0o600)
    if (not re.fullmatch(r'gq-stage-[0-9a-f]{32}', config['client_id'])
            or not re.fullmatch(r'[0-9a-f]{96}', config['client_secret'])):
        raise SystemExit('Invalid credentials in the staging bridge receipt.')
    return config


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def verify_bridge(config):
    # The existing Tutor proxy listens on loopback only. These requests exercise
    # native LMS OAuth and Studio permissions without depending on public DNS.
    opener = build_opener(ProxyHandler({}), NoRedirect())
    basic = base64.b64encode(f"{config['client_id']}:{config['client_secret']}".encode()).decode()
    token_request = Request(
        'http://127.0.0.1:8181/oauth2/access_token',
        data=urlencode({'grant_type': 'client_credentials', 'token_type': 'jwt', 'scope': 'read write profile'}).encode(),
        headers={'Host': 'learn.graviquest.com', 'X-Forwarded-Proto': 'https', 'Authorization': f'Basic {basic}'},
    )
    try:
        with opener.open(token_request, timeout=12) as result:
            token = json.load(result)['access_token']
        _, payload, _ = token.split('.')
        claims = json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))
        if (claims.get('preferred_username') != 'gravitas_staging_bridge'
                or claims.get('administrator') is not False or claims.get('superuser') is not False):
            raise SystemExit('Open edX did not return the expected restricted OAuth identity.')
        details_url = 'http://127.0.0.1:8181/api/contentstore/v1/course_details/' + quote(config['key'], safe=':+')
        details_request = Request(details_url, headers={
            'Host': 'studio.graviquest.com', 'X-Forwarded-Proto': 'https', 'Authorization': f'JWT {token}',
        })
        with opener.open(details_request, timeout=12) as result:
            if result.status != 200 or not isinstance(json.load(result), dict):
                raise SystemExit('Studio did not authorize the approved QA course.')
    except (URLError, ValueError, KeyError) as exc:
        status = getattr(exc, 'code', None)
        raise SystemExit(f'Shared Open edX OAuth or Studio verification failed ({status or type(exc).__name__}).') from None


def prepare(author, run, *, resume_oauth=False):
    if os.getuid() != 0 or not __debug__:
        raise SystemExit('Run this command as the authorized root operator with normal Python assertions.')
    if (STAGING / 'created-by').read_text().strip() != 'gravitas-workspace-staging':
        raise SystemExit('The staging host identity did not match.')
    if checked_run(TUTOR + ['config', 'printvalue', 'LOCAL_PROJECT_NAME'], capture_output=True).stdout.strip() != 'gravitas_openedx_local':
        raise SystemExit('The existing production Tutor project did not match.')
    if resume_oauth:
        if not RECEIPT.is_file():
            raise SystemExit('OAuth resume requires the existing root-only staging bridge receipt.')
    else:
        for host in ('learn.graviquest.com', 'studio.graviquest.com'):
            status = checked_run(
                ['curl', '--noproxy', '*', '--silent', '--show-error', '--max-time', '8', '--output', '/dev/null',
                 '--write-out', '%{http_code}', '-H', f'Host: {host}', '-H', 'X-Forwarded-Proto: https',
                 'http://127.0.0.1:8181/heartbeat'],
                capture_output=True,
            ).stdout.strip()
            if status != '200':
                raise SystemExit(f'The Tutor loopback check failed for {host}.')

    lock = '/run/lock/gravitas-workspace-staging.lock'
    with open(lock, 'a', encoding='utf-8') as lockfile:
        fcntl.flock(lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)
        file_info = private_file(RUNTIME)
        current = RUNTIME.read_text()
        if 'DJANGO_SETTINGS_MODULE=gravitas_backend.workspace_staging_settings' not in current.splitlines():
            raise SystemExit('The environment does not use GraviQuest staging settings.')
        existing = {}
        for line in current.splitlines():
            name, _, value = line.partition('=')
            if name in ENV_KEYS:
                if name in existing:
                    raise SystemExit('Duplicate staging Open edX settings.')
                existing[name] = value

        key = f'course-v1:{ORGANIZATION}+{COURSE}+{run}'
        config = expected_config(key, author, existing)
        values = dict(zip(ENV_KEYS, ('1', key, config['client_id'], config['client_secret']), strict=True))
        if existing and existing != values:
            raise SystemExit('Existing staging bridge environment differs from the requested setup.')

        source = f'config = {config!r}\n' + PROVISION
        result = subprocess.run(
            TUTOR + ['local', 'dc', 'exec', '-T', 'cms', './manage.py', 'cms', 'shell',
                     '-c', 'import sys; exec(sys.stdin.read())'],
            input=source, text=True, capture_output=True,
        )
        if result.returncode or 'staging_openedx_prepared' not in result.stdout.splitlines():
            # The operator keeps stdout/stderr private. Exceptions can contain request data.
            atomic_write(STAGING / 'shared-openedx-preparation.log', result.stdout + result.stderr, 0o600)
            raise SystemExit(f'Open edX preparation failed. Review the root-only log at {STAGING}/shared-openedx-preparation.log.')
        verify_bridge(config)
        if not existing:
            settings = ''.join(f'{name}={value}\n' for name, value in values.items())
            atomic_write(RUNTIME, current.rstrip('\n') + '\n' + settings, stat.S_IMODE(file_info.st_mode), file_info.st_gid)

    print(f'Prepared {key}. The protected release applies the staging environment.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qa-author', required=True, help='Existing dedicated Open edX QA author username')
    parser.add_argument('--run', required=True, help='Unique QA run identifier, such as QA20261216')
    parser.add_argument('--resume-oauth', action='store_true', help='Resume preparation from the existing receipt')
    args = parser.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9_.@+-]{1,150}', args.qa_author) or not re.fullmatch(r'QA[A-Za-z0-9_-]{1,50}', args.run):
        parser.error('Supply a valid QA author and a run identifier beginning with QA.')
    prepare(args.qa_author, args.run, resume_oauth=args.resume_oauth)
