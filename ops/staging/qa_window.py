"""Protected staging preparation. No service changes or application execution."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

SERVICE = 'gravitas-workspace-staging'
OPERATOR = Path('/usr/local/lib/gravitas-staging/release.sh')
DIGEST = 'd09b884b7870f7163636e34b9391749c263211080357934468ee516ee38966bd'


def require(condition, reason):
    if not condition:
        raise SystemExit('staging QA window: ' + reason)


def verify_marker(marker, expected, uid=0):
    info = marker.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == uid and
            stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1,
            'unsafe marker type, links, owner or permissions')
    require(marker.read_bytes() in (expected.encode(), (expected + '\n').encode()),
            'marker belongs to another revision')


def prepare(config, expected, candidate, run, uid=0):
    marker = config / 'qa-release'
    require(not os.path.lexists(config / 'qa-hold'), 'QA hold present')
    existed = os.path.lexists(marker)
    print('staging_qa_marker_before_release=' + ('present' if existed else 'absent'), flush=True)
    if existed:
        verify_marker(marker, expected, uid)
    receipt = config / ('qa-window-' + run + '.json')
    with receipt.open('x') as out:
        json.dump(dict(expected=expected, candidate=candidate, run=run, existing=existed,
                       reviewer='hsdarestani'), out)
        out.flush()
        os.fsync(out.fileno())
    if not existed:
        with tempfile.NamedTemporaryFile(dir=config) as tmp:
            tmp.write((expected + '\n').encode())
            tmp.flush()
            os.fsync(tmp.fileno())
            os.link(tmp.name, marker)
    verify_marker(marker, expected, uid)
    print(f'staging_qa_window={run} from={expected} to={candidate}', flush=True)


def main(expected, candidate, run):
    require(all(re.fullmatch('[a-f0-9]{40}', s) for s in (expected, candidate))
            and expected != candidate and re.fullmatch('[1-9][0-9]{0,19}', run), 'invalid request')
    os.umask(0o077)
    config = Path('/etc') / SERVICE
    require(os.geteuid() == 0 and config.resolve() == config and config.stat().st_uid == 0
            and not config.stat().st_mode & 0o022 and (config / 'created-by').read_text().strip() == SERVICE,
            'unexpected staging configuration')
    require(OPERATOR.resolve() == OPERATOR and OPERATOR.stat().st_uid == 0 and
            stat.S_IMODE(OPERATOR.stat().st_mode) == 0o755, 'unsafe operator')
    digest = hashlib.sha256(OPERATOR.read_bytes()).hexdigest()
    print('installed_staging_operator_sha256=' + digest, flush=True)
    require(digest == DIGEST, 'installed release.sh differs from reviewed operator')
    subprocess.run([OPERATOR, 'inspect', expected, expected, run, 'ops/staging-release-control'], check=True)
    with open('/run/lock/' + SERVICE + '.lock', 'r') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        active = subprocess.check_output(['systemctl', 'show', SERVICE, '-p', 'WorkingDirectory', '--value'], text=True)
        source = Path('/opt') / SERVICE / 'releases' / expected / 'source'
        require(active.strip() == str(source / 'backend') and source.resolve() == source, 'active release changed')
        require(subprocess.check_output(['git', '-C', source, 'rev-parse', 'HEAD'], text=True).strip() == expected,
                'active checkout mismatch')
        require((config / 'deployments' / (expected + '.json')).is_file(), 'missing rollback receipt')
        prepare(config, expected, candidate, run)


if __name__ == '__main__':
    main(*sys.argv[1:])
