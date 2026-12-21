"""Install only a previously authorized private Forum binding. Never provision production accounts."""
import base64
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

KEY = 'GQ_SHARED_TEST_FORUM_KEY'
HOOK = 'GQ_SHARED_TEST_FORUM_WEBHOOK'
CATEGORIES = 'GQ_SHARED_TEST_CATEGORIES'
ENABLED = 'GQ_SHARED_TEST_FORUM_ENABLED'
SERVICE = 'gravitas-workspace-staging'
REVISION = '5db27cf80ee95c6776cac9fdf5e75749cc6f6b4e'


def validate(values):
    if set(values) != {KEY, HOOK, CATEGORIES}:
        raise SystemExit('Unexpected shared Forum configuration fields')
    for key in (KEY, HOOK, CATEGORIES):
        if not values[key]:
            raise SystemExit('Missing workspace-staging secret ' + key)
    if any(not re.fullmatch(r'[A-Za-z0-9._~+/=-]{32,256}', values[k]) for k in (KEY, HOOK)):
        raise SystemExit('Invalid restricted API key or webhook secret format')
    if values[KEY] == values[HOOK]:
        raise SystemExit('Independent webhook and API credentials required')
    if not re.fullmatch(r'2/essay=[1-9][0-9]{0,8}', values[CATEGORIES]):
        raise SystemExit('Only a private category for topic 2, section essay is allowed during acceptance')


def private_file(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_uid != 0 or stat.S_IMODE(path.stat().st_mode) != 0o600:
        raise SystemExit('Expected regular root-owned 0600 file: ' + path.name)


def install(data):
    config = Path('/etc') / SERVICE
    if os.geteuid() or config.is_symlink() or config.stat().st_uid or config.stat().st_mode & 0o022:
        raise SystemExit('Unsafe staging configuration directory')
    if (config/'created-by').read_text().strip() != SERVICE:
        raise SystemExit('Staging marker mismatch')
    with open('/run/lock/' + SERVICE + '.lock', 'r') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        active = subprocess.check_output(['systemctl', 'show', SERVICE, '-p', 'WorkingDirectory', '--value'], text=True)
        if active.strip() != f'/opt/{SERVICE}/releases/{REVISION}/source/backend':
            raise SystemExit('Staging release changed')
        window = config/'qa-release'
        # The restricted deploy consumes this marker after every successful switch.
        # Renew it under the same staging lock only for the approved live revision.
        if not window.is_symlink() and not window.exists():
            with tempfile.NamedTemporaryFile(mode='w', dir=config) as tmp:
                tmp.write(REVISION + '\n')
                tmp.flush()
                os.fsync(tmp.fileno())
                os.link(tmp.name, window)
        private_file(window)
        if window.read_text().strip() != REVISION:
            raise SystemExit('No matching staging QA release window')
        target = config/'shared-test-forum.env'
        if target.is_symlink() or target.exists():
            private_file(target)
            lines = target.read_text().splitlines()
            if len(lines) != 4 or any('=' not in line for line in lines):
                raise SystemExit('Invalid existing scope file')
            existing = dict(line.split('=', 1) for line in lines)
            if existing.pop(ENABLED, None) != '1':
                raise SystemExit('The existing bridge is disabled')
            validate(existing)
            if any(data.values()) and existing != data:
                raise SystemExit('Refusing to overwrite existing Forum bindings')
            print('Existing protected configuration retained')
            return
        if not any(data.values()):
            print('::warning::Private Forum scope unavailable. Deploy application only. Event 117 remains held.')
            return
        validate(data)
        with tempfile.NamedTemporaryFile(mode='w', dir=config) as tmp:
            for field in (KEY, HOOK, CATEGORIES):
                tmp.write(field + '=' + data[field] + '\n')
            tmp.write(ENABLED + '=1\n')
            tmp.flush()
            os.fsync(tmp.fileno())
            os.link(tmp.name, target)
        private_file(target)
        print('Installed protected staging scope. Native privacy and actor validation still required.')


if __name__ == '__main__':
    install(json.loads(base64.b64decode('SCOPE_B64', validate=True)))
