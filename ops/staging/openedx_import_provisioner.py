#!/usr/bin/env python3
"""Socket-activated, narrowly scoped private staging course provisioner.

Runs only as the reviewed host operator. No caller-supplied commands, URLs,
organization, author, role, credentials, or filesystem paths are accepted.
"""
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

CONFIG = Path('/etc/gravitas-workspace-staging')
REGISTRY = Path('/var/lib/gravitas-staging-openedx-import-runs')
TUTOR = ['/opt/gravitas-tutor/bin/tutor', '--root=/var/lib/openedx/tutor']
KEY = re.compile(r'course-v1:GraviQuestStaging\+([A-Za-z0-9_-]{1,60})\+Import([a-f0-9]{32})')
LEGACY_KEY = re.compile(r'course-v1:GraviQuestStaging\+OLXAcceptance\+QA[A-Za-z0-9_-]{1,50}')
PRIVATE = {
    'catalog_visibility': 'none', 'course_visibility': 'private',
    'invitation_only': True, 'allow_public_wiki_access': False,
}

# Native Studio provisioning is already used by shared_openedx.py. The only
# extra grants are staff access to the exact newly created private course.
PROGRAM = """
from django.contrib.auth import get_user_model
from opaque_keys.edx.keys import CourseKey
from common.djangoapps.student.models import CourseEnrollment
from common.djangoapps.student.auth import has_course_author_access
from common.djangoapps.student.roles import CourseInstructorRole, CourseStaffRole
from cms.djangoapps.contentstore.views.course import create_new_course
from xmodule.modulestore.django import modulestore

assert __debug__
key = CourseKey.from_string(config['key'])
assert key.org == 'GraviQuestStaging' and (key.run.startswith('Import') or config['action'] == 'verify')
User = get_user_model()
author = User.objects.get(username='graviquest_qa_author', is_active=True)
bridge = User.objects.get(username='gravitas_staging_bridge', is_active=True)
for user in (author, bridge):
    assert not (user.is_staff or user.is_superuser)
assert not bridge.has_usable_password()
assert not (bridge.groups.exists() or bridge.user_permissions.exists())
store = modulestore()
course = store.get_course(key)
if config['action'] == 'provision':
    # Never adopt, replace, or add privileges to an existing course.
    assert course is None and not store.has_course(key, ignore_case=True)
    course = create_new_course(author, key.org, key.course, key.run,
                               {'display_name': config['title'], **config['privacy']})
    assert course is not None
    assert CourseInstructorRole(key).has_user(author)
    assert CourseEnrollment.is_enrolled(author, key)
    for field, value in config['privacy'].items():
        assert getattr(course, field) == value, 'Course privacy check failed'
    CourseStaffRole(key).add_users(bridge)
else:
    assert course is not None and CourseInstructorRole(key).has_user(author)
for field, value in config['privacy'].items():
    assert getattr(course, field) == value, 'Course privacy check failed'
assert CourseStaffRole(key).has_user(bridge) and has_course_author_access(bridge, key)
print('private_staging_course_verified')
"""


def validate(payload):
    if not isinstance(payload, dict) or set(payload) != {'action', 'key', 'title'}:
        raise ValueError('invalid_request')
    action, key, title = payload['action'], payload['key'], payload['title']
    if action not in {'provision', 'verify'} or not isinstance(key, str) or not (KEY.fullmatch(key) or action == 'verify' and LEGACY_KEY.fullmatch(key)):
        raise ValueError('invalid_course_key')
    if not isinstance(title, str) or not 1 <= len(title) <= 240 or any(ord(c) < 32 for c in title):
        raise ValueError('invalid_course_title')
    return {'action': action, 'key': key, 'title': title, 'privacy': PRIVATE}


def check_host(*, require_registry=True):
    if os.getuid() != 0 or not __debug__:
        raise RuntimeError('operator_required')
    if (CONFIG / 'created-by').read_text().strip() != 'gravitas-workspace-staging':
        raise RuntimeError('wrong_host')
    identity = subprocess.run(TUTOR + ['config', 'printvalue', 'LOCAL_PROJECT_NAME'],
                              capture_output=True, text=True, timeout=15, check=True)
    if identity.stdout.strip() != 'gravitas_openedx_local':
        raise RuntimeError('wrong_tutor_project')
    if require_registry:
        info = REGISTRY.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise RuntimeError('unsafe_registry')


def handle(payload):
    config = validate(payload)
    check_host()
    match = KEY.fullmatch(config['key'])
    path = REGISTRY / (match.group(2) + '.json') if match else None
    # A root-owned, exclusive reservation makes duplicate requests fail closed.
    # An interrupted provisioning is an operator reconciliation, not an overwrite.
    if config['action'] == 'provision':
        with path.open('x', encoding='utf-8') as receipt:
            os.fchmod(receipt.fileno(), 0o600)
            json.dump({'key': config['key'], 'state': 'reserved'}, receipt)
            receipt.flush()
            os.fsync(receipt.fileno())
    elif path is not None:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise RuntimeError('unsafe_receipt')
        if json.loads(path.read_text()) != {'key': config['key'], 'state': 'provisioned'}:
            raise RuntimeError('course_not_provisioned')
    else:
        if config['action'] != 'verify' or config['key'] != legacy_key():
            raise RuntimeError('unexpected_legacy_key')
    result = subprocess.run(
        TUTOR + ['local', 'dc', 'exec', '-T', 'cms', './manage.py', 'cms', 'shell',
                 '-c', 'import sys; exec(sys.stdin.read())'],
        input=f'config = {config!r}\n' + PROGRAM, text=True, capture_output=True, timeout=85,
    )
    if result.returncode or 'private_staging_course_verified' not in result.stdout.splitlines():
        # Do not expose provider tracebacks, secrets or unrelated state.
        raise RuntimeError('native_provisioning_not_verified')
    if config['action'] == 'provision':
        # Only successful native provisioning becomes readable by staging.
        with NamedTemporaryFile(mode='w', dir=REGISTRY, delete=False) as receipt:
            pending = Path(receipt.name)
            try:
                json.dump({'key': config['key'], 'state': 'provisioned'}, receipt)
                receipt.flush()
                os.fsync(receipt.fileno())
                os.fchown(receipt.fileno(), 0, REGISTRY.stat().st_gid)
                os.fchmod(receipt.fileno(), 0o640)
                pending.replace(path)
            finally:
                pending.unlink(missing_ok=True)
    return {'ok': True, 'key': config['key']}


# Uses the native Verawood CourseImportTask.generate_name convention. This
# diagnostic intentionally emits only task states, counts and timestamps.
LEGACY_DIAGNOSTIC = """
import json
from django.contrib.auth import get_user_model
from user_tasks.models import UserTaskStatus
from cms.djangoapps.contentstore.tasks import CourseImportTask
bridge = get_user_model().objects.get(username='gravitas_staging_bridge', is_active=True)
assert not (bridge.is_staff or bridge.is_superuser)
probe = 'gq-legacy-diagnostic.tar.gz'
name = CourseImportTask.generate_name({'course_key_string': key, 'archive_name': probe})
assert name == f'Import of {key} from {probe}'
tasks = UserTaskStatus.objects.filter(user=bridge, name__startswith=f'Import of {key} from ')
rows = list(tasks.order_by('-created').values_list('state', 'created')[:100])
active = sum(str(state).lower() not in {'succeeded', 'failed', 'canceled', 'cancelled'}
             for state in tasks.values_list('state', flat=True).iterator())
print('legacy_staging_imports=' + json.dumps({'active': active, 'recent': [
    {'state': state, 'created': created.isoformat()} for state, created in rows]}))
"""


def legacy_key():
    receipt = CONFIG / 'shared-openedx-bridge.json'
    info = receipt.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o600:
        raise RuntimeError('unsafe_bridge_receipt')
    key = json.loads(receipt.read_text())['key']
    if not LEGACY_KEY.fullmatch(key):
        raise RuntimeError('unexpected_legacy_key')
    return key


def inspect_legacy():
    # The existing root-only receipt pins the one previously approved run.
    # Do not expose its OAuth credentials or unrelated Open edX tasks.
    check_host(require_registry=False)
    key = legacy_key()
    result = subprocess.run(
        TUTOR + ['local', 'dc', 'exec', '-T', 'cms', './manage.py', 'cms', 'shell',
                 '-c', 'import sys; exec(sys.stdin.read())'],
        input=f'key = {key!r}\n' + LEGACY_DIAGNOSTIC, text=True, capture_output=True, timeout=85,
    )
    lines = [line for line in result.stdout.splitlines() if line.startswith('legacy_staging_imports=')]
    if result.returncode or len(lines) != 1:
        raise RuntimeError('legacy_status_unverified')
    rows = json.loads(lines[0].partition('=')[2])
    print(lines[0], flush=True)
    if not rows['recent'] or rows['active']:
        raise RuntimeError('legacy_import_requires_reconciliation')


if __name__ == '__main__':
    if sys.argv[1:] == ['--inspect-legacy']:
        try:
            inspect_legacy()
        except (ValueError, KeyError, TypeError, OSError, RuntimeError, subprocess.SubprocessError):
            print('legacy_import_requires_reconciliation', file=sys.stderr)
            sys.exit(1)
        sys.exit(0)
    if sys.argv[1:]:
        sys.exit(2)
    try:
        # A single bounded JSON message; socket access is restricted by systemd.
        line = sys.stdin.buffer.readline(4097)
        if len(line) > 4096 or not line.endswith(b'\n'):
            raise ValueError('invalid_request')
        result = handle(json.loads(line))
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, subprocess.SubprocessError):
        result = {'ok': False, 'error': 'openedx_provisioning_requires_reconciliation'}
    print(json.dumps(result), flush=True)
