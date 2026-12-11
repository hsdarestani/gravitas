#!/usr/bin/env python3
"""Inventory GitHub workflow privileges and fail when a legacy credential path grows."""
from pathlib import Path
from hashlib import sha256
import re
import sys


ROOT = Path(__file__).resolve().parents[2]
BASELINE = Path(__file__).with_name('legacy-production-workflows.txt')
# The separately authorized preparation is pinned to one staging candidate.
# A change to the workflow or any remote script requires another review.
PREPARATION = '.github/workflows/staging-workspace-v2-preparation.yml'
REVIEWED_STAGING_FILES = {
    PREPARATION: '5724121c70dd481460e1817549c0eee93bd0cbffb7d16ca2cea7391f11a95d78',
    'ops/staging/prepare-workspace-v2.sh': '03fe2d8d55960ddd1b7d55147c12c6e0b5d132257a7686b0576577885479ad39',
    'ops/staging/workspace-v2-schema.py': '3155a8e67270e1762c5ab5648829c14a43808ddd3440804c877071cdb184a880',
    'ops/staging/release.sh': '90ce0022183cb955ce0c716343358e29fdf7dc0b25adc8d4211b98280e67104f',
}
LEGACY = re.compile(r'\bsecrets\.(?:DEPLOY_|FORUM_|CLOUDFLARE_|PRODUCTION_)')
EXTERNAL = re.compile(
    r'ssh(?:-keyscan)?\b|\b(?:scp|rsync|docker|cloudflared|curl)\b|'
    r'\b(?:write|deployments):\s*(?:write|true)\b|uses:\s*[^\s]*(?:publish|deploy|upload)'
)


def audit():
    workflows = sorted((ROOT / '.github' / 'workflows').glob('*.y*ml'))
    legacy = set()
    for path in workflows:
        body = path.read_text()
        if path == ROOT / PREPARATION and all(
            (ROOT / name).is_file() and sha256((ROOT / name).read_bytes()).hexdigest() == digest
            for name, digest in REVIEWED_STAGING_FILES.items()
        ):
            kind = 'reviewed one-time staging operator preparation'
        elif LEGACY.search(body):
            legacy.add(path.name)
            kind = 'privileged configuration'
        elif EXTERNAL.search(body):
            kind = 'network or delivery tooling'
        else:
            kind = 'local validation or metadata'
        print(f'{path.name}\t{kind}')
    allowed = {line.strip() for line in BASELINE.read_text().splitlines() if line.strip()}
    new = sorted(legacy - allowed)
    if new:
        print('Unreviewed production credential paths: ' + ', '.join(new), file=sys.stderr)
        return 1
    print(f'{len(workflows)} workflows inventoried; {len(legacy)} with legacy/production-specific credential references.')
    return 0


if __name__ == '__main__':
    raise SystemExit(audit())
