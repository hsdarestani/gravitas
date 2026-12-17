"""Client for the staging-only, host-owned private course provisioner."""
import json
import os
import re
import socket
import stat
from pathlib import Path

from django.conf import settings

KEY = re.compile(r'course-v1:GraviQuestStaging\+([A-Za-z0-9_-]{1,60})\+Import([a-f0-9]{32})')
SOCKET = Path('/run/gravitas-staging-openedx-import.sock')
REGISTRY = Path('/etc/gravitas-workspace-staging/openedx-import-runs')


def available():
    if not getattr(settings, 'GRAVIQUEST_STAGING', False):
        return False
    try:
        info = SOCKET.lstat()
        return stat.S_ISSOCK(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o007
    except OSError:
        return False


def approved(key):
    if not getattr(settings, 'GRAVIQUEST_STAGING', False) or not isinstance(key, str):
        return False
    match = KEY.fullmatch(key)
    if not match:
        return False
    try:
        directory = REGISTRY.lstat()
        if not stat.S_ISDIR(directory.st_mode) or directory.st_uid != 0 or directory.st_mode & 0o022:
            return False
        path = REGISTRY / (match.group(2) + '.json')
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
                return False
            return json.loads(stream.read(4096)) == {'key': key, 'state': 'provisioned'}
    except (OSError, ValueError):
        return False


def call(action, key, title):
    from .openedx_bridge import OpenEdXError
    legacy_verify = action == 'verify' and key in getattr(settings, 'OPENEDX_STAGING_COURSE_KEYS', ())
    if not available() or not (KEY.fullmatch(key) or legacy_verify):
        raise OpenEdXError('openedx_provisioner_unavailable')
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(110)
            conn.connect(str(SOCKET))
            conn.sendall(json.dumps({'action': action, 'key': key, 'title': title}).encode() + b'\n')
            with conn.makefile('rb') as response:
                result = json.loads(response.readline(4097))
        if result != {'ok': True, 'key': key} or not (approved(key) or legacy_verify):
            raise ValueError('unverified')
    except (OSError, ValueError, TypeError) as exc:
        raise OpenEdXError('openedx_provisioning_requires_reconciliation') from exc
