"""One-use authorization for the managed operator. Called under the Staging lock."""
import json
import os
from pathlib import Path
import re
import stat
import sys
import urllib.request

REPO = 'hsdarestani/gravitas'
WORKFLOW = '.github/workflows/platform-staging.yml'
CONFIG = Path('/etc/gravitas-workspace-staging')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def github(path):
    url = f'https://api.github.com/repos/{REPO}/{path}'
    request = urllib.request.Request(url, headers={'User-Agent': 'gravitas-staging-managed'})
    with urllib.request.urlopen(request, timeout=12) as result:
        require(result.geturl() == url, 'unexpected API redirect')
        return json.load(result)


def verify(revision, expected, run_id, ref, workflow_blob, get=github):
    require(all(re.fullmatch('[a-f0-9]{40}', s) for s in (revision, expected, workflow_blob))
            and re.fullmatch('[1-9][0-9]{0,19}', run_id)
            and re.fullmatch('[A-Za-z0-9][A-Za-z0-9._/-]{0,119}', ref), 'invalid selector')
    path = 'actions/runs/' + run_id
    run = get(path)
    actor = run['actor']['login']
    require(str(run['id']) == run_id and run['event'] == 'workflow_dispatch'
            and run['head_branch'] == 'main' and run['path'] == WORKFLOW
            and run['repository']['full_name'] == run['head_repository']['full_name'] == REPO
            and run['status'] == 'in_progress' and run['run_attempt'] == 1
            and actor == run['triggering_actor']['login'] and actor in ('hsdarestani', 'kiaa-raad'),
            'unauthorized managed run')
    main = get('branches/main')['commit']['sha']
    require(main == run['head_sha'] and get('contents/' + WORKFLOW + '?ref=' + main)['sha'] == workflow_blob,
            'stale or unregistered managed workflow')
    # Only the pinned environment-gated stage job can acquire this name and
    # reach in_progress after select checked the exact CI run and reviewer.
    jobs = get(path + '/jobs?per_page=100')
    require(jobs['total_count'] == len(jobs['jobs']), 'incomplete jobs')
    select = [j for j in jobs['jobs'] if j['name'] == 'select']
    prefix = f'stage deploy {revision} {expected} {ref} '
    stage = [j for j in jobs['jobs'] if j['name'].startswith(prefix)]
    require(len(select) == len(stage) == 1 and select[0]['conclusion'] == 'success'
            and select[0]['status'] == 'completed' and stage[0]['status'] == 'in_progress'
            and select[0]['head_sha'] == stage[0]['head_sha'] == main, 'wrong or unapproved stage job')
    ci_id = stage[0]['name'][len(prefix):]
    require(re.fullmatch('[1-9][0-9]{0,19}', ci_id), 'invalid CI run')
    ci = get('actions/runs/' + ci_id)
    require(ci['head_sha'] == revision and ci['path'] == '.github/workflows/platform-ci.yml'
            and ci['repository']['full_name'] == ci['head_repository']['full_name'] == REPO
            and ci['status'] == 'completed' and ci['conclusion'] == 'success', 'invalid candidate evidence')
    return dict(actor=actor, run=run_id, main=main, ci=ci_id, revision=revision, expected=expected, ref=ref)


def clean(config):
    for name in ('qa-hold', 'qa-release'):
        require(not os.path.lexists(config / name), 'existing ' + name + ' requires review')


def create(path, data):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def issue(config, record):
    clean(config)
    ledger = config / 'managed-runs'
    ledger.mkdir(mode=0o700, exist_ok=True)
    require(ledger.resolve() == ledger and ledger.stat().st_uid == os.geteuid()
            and stat.S_IMODE(ledger.stat().st_mode) == 0o700, 'unsafe audit directory')
    create(ledger / record['run'], (json.dumps(record, sort_keys=True) + '\n').encode())
    fd = os.open(ledger, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    clean(config)
    create(config / 'qa-release', (record['expected'] + '\n').encode())


def main(revision, expected, run_id, ref, blob):
    require(os.geteuid() == os.getegid() == 0 and os.environ.get('SUDO_USER') == 'gq-stage-deploy',
            'wrong managed identity')
    require(CONFIG.resolve() == CONFIG and CONFIG.stat().st_uid == 0 and not CONFIG.stat().st_mode & 0o022,
            'unsafe staging config')
    clean(CONFIG)
    for path in (CONFIG / 'deployments' / (expected + '.json'), Path('/var/lib/gravitas-workspace-staging/release.json')):
        require(path.is_file() and not path.is_symlink() and path.stat().st_uid == 0
                and not path.stat().st_mode & 0o022, 'unsafe release receipt')
        receipt = json.loads(path.read_text())
        require(receipt['status'] == 'healthy' and receipt['revision'] == expected, 'wrong active receipt')
    record = verify(revision, expected, run_id, ref, blob)
    issue(CONFIG, record)
    print('managed_staging_authorization=' + run_id)


if __name__ == '__main__':
    try:
        main(*sys.argv[1:])
    except (ValueError, KeyError, TypeError, OSError) as exc:
        raise SystemExit('Managed Staging denied: ' + str(exc)) from None
