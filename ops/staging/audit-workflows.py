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
    PREPARATION: '293ac5231a6949709fd4bac60e1a3bd37951635a80a09e338157ae4dbd1eacba',
    'ops/staging/prepare-support-route.sh': '8163d00b2d0bf468f639ba91060d35dc321e7bcd505efe08a770194f186d9f5e',
    'ops/staging/prepare-workspace-v2.sh': '31be9b4c1a1c70f18e086ab414f4eec0ab78f7b1fad65846ddd38ade84f0f650',
    'ops/staging/workspace-v2-schema.py': '3155a8e67270e1762c5ab5648829c14a43808ddd3440804c877071cdb184a880',
    'ops/staging/repair-workspace-v2-homepage.sh': 'f745e77883bbcb5cc2ba0672f70be619a3a564a62833908307d469ab568cbce4',
    'ops/staging/public_pages.py': 'a783e2bb14ae204eac754ac70a903cf6e0eae2a8c7cc8ae157b0ea39081d038f',
    'ops/staging/release.sh': 'd09b884b7870f7163636e34b9391749c263211080357934468ee516ee38966bd',
}
STAGING_FORUM_PROVISION = '.github/workflows/staging-isolated-discourse.yml'
REVIEWED_STAGING_FORUM_FILES = {
    STAGING_FORUM_PROVISION: '366e56290836ed2984ef93df1e8cc6933ecb708afb8bf1bf1d449d33b8a6dc6d',
    'ops/staging/services/install-isolated-discourse.sh': '475b891245bdeb0f49ad545392b904458394bd543d12e5acdd31bda95d38f11e',
    'ops/staging/services/seed-isolated-discourse.rb': '7a6e7179dd8dc0646e3a4e0c180002b64632cc171356621f886695268d419eb2',
    'ops/staging/services/discourse.py': '130a11df218a387f7025469d072ad779b060410868b59a7e20fac759325be3c1',
    'ops/discourse/render_config.py': 'abe8c39a419bfee465f6aedd8d6248f3775a22cc5f27d904e41977cd6d568cd4',
}
STAGING_ANNOTATION_ACTIVATION = '.github/workflows/staging-annotation-forum.yml'
REVIEWED_STAGING_ANNOTATION_FILES = {
    STAGING_ANNOTATION_ACTIVATION: '9f3cabf06a46fbe39a9d127776137b26b58cb0257db474e5ad4d8a3112559303',
    'ops/staging/services/activate-annotation-forum.sh': 'c1e6bd7acaa94e3189aa7aa468d7536d2383d7ed4c86ad320b49b6a7a1c630af',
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
        elif path == ROOT / STAGING_FORUM_PROVISION and all(
            (ROOT / name).is_file() and sha256((ROOT / name).read_bytes()).hexdigest() == digest
            for name, digest in REVIEWED_STAGING_FORUM_FILES.items()
        ):
            kind = 'reviewed isolated staging forum provisioning'
        elif path == ROOT / STAGING_ANNOTATION_ACTIVATION and all(
            (ROOT / name).is_file() and sha256((ROOT / name).read_bytes()).hexdigest() == digest
            for name, digest in REVIEWED_STAGING_ANNOTATION_FILES.items()
        ):
            kind = 'reviewed isolated staging annotation activation'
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
