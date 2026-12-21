"""Read-only inventory for the protected operator. Never return credentials or user data."""
import json
from pathlib import Path
import subprocess

STAGE = 'graviquest-forum-stage'
SHARED = '/var/lib/graviquest-staging/discourse'
NETWORK = 'graviquest-staging-forum'
TUTOR = 'graviquest_stage_openedx'


def read(*args):
    return subprocess.check_output(args, text=True, timeout=30).strip()


def overlap(a, b):
    a, b = Path(a).resolve(), Path(b).resolve()
    return a.is_relative_to(b) or b.is_relative_to(a)


def assess(containers):
    stage = [c for c in containers if c['Name'] == '/' + STAGE]
    result = {'forum_candidate': False, 'duplicate_tutor_candidates': [],
              'requires_review': ['DNS and TLS consumers', 'host units and sockets', 'external databases',
                                  'production traffic', 'file and mount owners', 'shared image references']}
    for row in containers:
        labels = row['Config']['Labels'] or {}
        if labels.get('com.docker.compose.project') == TUTOR:
            result['duplicate_tutor_candidates'].append(row['Name'])
    if len(stage) != 1:
        return result
    row, = stage
    labels = row['Config']['Labels'] or {}
    mounts = row['Mounts']
    others = [c for c in containers if c is not row]
    result['forum_candidate'] = bool(
        labels.get('graviquest.scope') == 'staging-forum'
        and 'DISCOURSE_HOSTNAME=forum-staging.graviquest.com' in row['Config']['Env']
        and set(row['NetworkSettings']['Networks']) == {NETWORK}
        and any(m['Source'] == SHARED and m['Destination'] == '/shared' for m in mounts)
        and all(m['Type'] == 'bind' and Path(m['Source']).resolve().is_relative_to(SHARED) for m in mounts)
        and all(NETWORK not in c['NetworkSettings']['Networks'] for c in others)
        and not any(overlap(m['Source'], SHARED) for c in others for m in c['Mounts'] if m.get('Source'))
    )
    return result


def main():
    ids = read('docker', 'ps', '-aq', '--no-trunc').split()
    if not ids:
        raise SystemExit('Container inventory unavailable')
    rows = json.loads(read('docker', 'inspect', *ids))
    if {r['Id'] for r in rows} != set(ids):
        raise SystemExit('Incomplete container inventory')
    report = assess(rows)
    if report['forum_candidate']:
        report['sample'] = json.loads(read('docker', 'stats', '--no-stream', '--format', '{{json .}}', STAGE))
        report['disk_allocated_bytes'] = int(read('du', '-B1', '--',
            '/var/lib/graviquest-staging/discourse-stage-volume.ext4').split()[0])
    print(json.dumps(report, sort_keys=True))


if __name__ == '__main__':
    main()
