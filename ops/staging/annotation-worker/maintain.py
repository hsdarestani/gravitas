"""Owner-reviewed Staging worker maintenance. Run from a root-only bundle."""
import fcntl
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
WEB = 'gravitas-workspace-staging.service'
WORKER = 'gravitas-staging-annotation-forum.service'
SYSTEM = Path('/etc/systemd/system')
UNIT = SYSTEM / WORKER
RUNNER = Path('/usr/local/lib/gravitas-staging/annotation-forum-runner')
WANTS = SYSTEM / (WEB + '.wants') / WORKER
BASE = '/opt/gravitas-workspace-staging/releases/'
SHA = '[0-9a-f]{40}'


def require(ok, label):
    if not ok:
        raise RuntimeError(label)


def run(*args):
    return subprocess.check_output(args, text=True, timeout=60).strip()


def show(unit, key):
    return run('systemctl', 'show', unit, '-p', key, '--value')


def trusted(path):
    for p in (path, *path.parents):
        require(not p.is_symlink() and p.stat().st_uid == 0 and not p.stat().st_mode & 0o022,
                'unsafe path ' + str(p))


def classify(body):
    if body == (HERE / 'worker.service').read_text():
        return 'dynamic'
    legacy = (HERE / 'legacy').read_text()
    pattern = re.escape(legacy).replace('SOURCE', SHA).replace('RUNTIME', SHA)
    return 'pinned' if re.fullmatch(pattern, body) else 'unknown'


def process(unit, expected_python=None):
    pid = show(unit, 'MainPID')
    if not pid.isdecimal() or int(pid) < 1:
        return '', '', []
    proc = Path('/proc') / pid
    cwd = os.readlink(proc / 'cwd')
    argv = (proc / 'cmdline').read_bytes().decode().rstrip(chr(0)).split(chr(0))
    if expected_python:
        require(os.path.samefile(proc / 'exe', expected_python), 'running Python executable mismatch')
        print('worker_pid', pid, 'python', expected_python, 'executable', os.readlink(proc / 'exe'), flush=True)
    require(show(unit, 'MainPID') == pid, 'process changed during observation')
    return pid, cwd, argv


def observed():
    for unit in (WEB, WORKER):
        for key in ('FragmentPath', 'DropInPaths', 'PartOf', 'UnitFileState', 'User', 'WorkingDirectory', 'ActiveState',
                    'SubState', 'Result', 'ConditionResult', 'MainPID', 'NRestarts', 'NeedDaemonReload'):
            print(unit, key, repr(show(unit, key)), flush=True)
    pid, cwd, args = process(WORKER)
    print('worker_process_cwd', repr(cwd), 'watch', '--watch' in args, flush=True)


def check_worker(cwd, runtime):
    pid, actual, argv = process(WORKER, runtime + '/bin/python')
    require(pid and actual == cwd and argv == [
        runtime + '/bin/python', '-m', 'django', 'process_annotation_forum', '--watch',
        '--expected-origin=https://staging.graviquest.com'], 'worker source, runtime or command mismatch')
    require(show(WORKER, 'SubState') == 'running' and show(WORKER, 'ActiveState') == 'active',
            'worker is not running')
    return pid


def install(source, target, mode):
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as out:
        out.write(source.read_bytes())
        os.fchmod(out.fileno(), mode)
    os.replace(out.name, target)


def maintain(mode, revision):
    observed()
    for unit in (WEB, WORKER):
        require(show(unit, 'FragmentPath') == str(SYSTEM / unit), 'unexpected unit location')
        trusted(SYSTEM / unit)
        require(show(unit, 'User') == 'gq-workspace-stage' and show(unit, 'NeedDaemonReload') == 'no',
                'unexpected identity or pending reload')
    kind = classify(UNIT.read_text())
    print('worker_definition', kind, flush=True)
    cwd = BASE + revision + '/source/backend'
    require(show(WEB, 'WorkingDirectory') == cwd and process(WEB)[1] == cwd
            and show(WEB, 'ActiveState') == 'active', 'web revision drift')
    require(run('git', '-C', str(Path(cwd).parent), 'rev-parse', 'HEAD') == revision, 'source HEAD drift')
    runtimes = re.findall(r'^ExecStart=(' + BASE + SHA + r'/venv)/bin/gunicorn --bind 127\.0\.0\.1:18000 ',
                          (SYSTEM / WEB).read_text(), re.M)
    require(len(runtimes) == 1, 'unexpected web runtime')
    runtime = runtimes[0]
    print('expected_source', cwd, 'expected_runtime', runtime, flush=True)
    require(runtime + '/bin/gunicorn' in show(WEB, 'ExecStart'), 'effective runtime drift')
    if mode == 'inspect':
        check_worker(cwd, runtime)
        return
    require(kind != 'unknown' and not show(WORKER, 'DropInPaths') and not show(WEB, 'DropInPaths'),
            'unreviewed unit or overrides')
    trusted(RUNNER.parent)
    if os.path.lexists(RUNNER):
        trusted(RUNNER)
        require(RUNNER.read_bytes() == (HERE / 'runner').read_bytes() and os.access(RUNNER, os.X_OK),
                'unreviewed launcher')
    if WANTS.parent.exists():
        trusted(WANTS.parent)
    linked = os.path.lexists(WANTS)
    require(not linked or (WANTS.is_symlink() and WANTS.resolve() == UNIT), 'unexpected dependency')
    require(show(WORKER, 'UnitFileState') == 'enabled', 'worker intentionally disabled or masked')
    if mode == 'verify':
        require(linked and kind == 'dynamic' and RUNNER.exists(), 'migration incomplete')
        verify(cwd, runtime)
        return
    active = show(WORKER, 'ActiveState')
    require(active in ('active', 'inactive', 'failed'), 'worker transitioning')
    backup = Path(tempfile.mkdtemp(prefix='staging-annotation-', dir='/var/backups'))
    print('backup', backup, 'prior_state', active, 'prior_link', linked, flush=True)
    shutil.copy2(UNIT, backup / WORKER)
    new_runner = not RUNNER.exists()
    print('prior_runner', not new_runner, flush=True)
    try:
        if new_runner:
            install(HERE / 'runner', RUNNER, 0o755)
        if kind == 'pinned':
            install(HERE / 'worker.service', UNIT, 0o644)
        if not linked:
            WANTS.parent.mkdir(mode=0o755, exist_ok=True)
            WANTS.symlink_to(UNIT)
        run('systemctl', 'daemon-reload')
        run('systemctl', 'restart', WORKER)
        time.sleep(2)
        verify(cwd, runtime)
    except BaseException:
        if not linked:
            WANTS.unlink(missing_ok=True)
        install(backup / WORKER, UNIT, (backup / WORKER).stat().st_mode & 0o777)
        if new_runner:
            RUNNER.unlink(missing_ok=True)
        run('systemctl', 'daemon-reload')
        run('systemctl', 'restart' if active == 'active' else 'stop', WORKER)
        raise


def verify(cwd, runtime):
    for unit, key, dependency in [(WEB, 'Wants', WORKER), (WORKER, 'PartOf', WEB), (WORKER, 'After', WEB)]:
        require(dependency in show(unit, key).split(), 'missing ' + key)
    pid = check_worker(cwd, runtime)
    time.sleep(7)
    require(check_worker(cwd, runtime) == pid and process(WEB)[1] == cwd, 'unstable service')
    print('verified', cwd, runtime, pid)


if __name__ == '__main__':
    action, sha = sys.argv[1:]
    require(action in ('inspect', 'apply', 'verify') and re.fullmatch(SHA, sha), 'invalid arguments')
    require(os.getuid() == 0 and Path('/etc/gravitas-workspace-staging/created-by').read_text().strip()
            == WEB[:-8], 'wrong host')
    trusted(HERE)
    with open('/run/lock/gravitas-workspace-staging.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        maintain(action, sha)
