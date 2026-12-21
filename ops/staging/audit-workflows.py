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
    'ops/staging/site_config.py': '793e4312d884c938d555cf9e02da8275774a8e6b95c8c464738b6fa8b7b46072',
    'ops/staging/services/activate-stage-about-support.sh': 'e9171c5025d3959b5248ce522878feb296b40f16b84035bbe14ed370b308cf31',
    'ops/staging/services/check-annotation-forum.py': '70394aa8fed1b8b04b57c3a68d9b06682f8a292d39332cd32b7402e9e260c043',
    'ops/staging/services/activate-annotation-forum.sh': '3d56060e8a8cf468d8d47bdf133f573fc27675a6b55a495023a94a1619b56078',
    PREPARATION: '8d046386077af28f711311bb94e95209a6685fb86105f57a01ab054d61a2cae4',
    'ops/staging/verify-owner-mail.sh': '580a1f480dd452748445327bf2065d80f100274b40eb09a0143f64e2e91a408f',
    'ops/staging/inspect-shared.sh': '571e4175073602918d1f97dce9e72376dfab86003b98c638050d07d2a3069e3a',
    'ops/staging/topic01-event-operation.sh': 'af8691e6413f586c45ff81add113d4bdd6499158fd0ed313b02c5ca1b51e030c',
    'ops/staging/topic01-bundle-operation.sh': 'a26a77bb48d2707117506b73a21d3948bd0c9533a79d88bd0ae263c09b16a341',
    'ops/staging/check-topic01-bundle.mjs': '2015990f9f2d0a14c37a13111558ddb859d603e047ae66b8957aa7ff5b01a882',
    'ops/staging/verify-olx-import.py': '0f5dd6973b3cf4cc2c21ca4b3022bc66b0ab13ea48cbf5a6f3e4c28efadb3d5c',
    'ops/staging/rehearse-olx-import.sh': '2966138d35b2c2a9733c597e5fa3ca7716cad7f1346c5943a2c8c3b8ec97019a',
    'ops/staging/prepare-support-route.sh': '8163d00b2d0bf468f639ba91060d35dc321e7bcd505efe08a770194f186d9f5e',
    'ops/staging/prepare-workspace-v2.sh': '31be9b4c1a1c70f18e086ab414f4eec0ab78f7b1fad65846ddd38ade84f0f650',
    'ops/staging/workspace-v2-schema.py': '3155a8e67270e1762c5ab5648829c14a43808ddd3440804c877071cdb184a880',
    'ops/staging/repair-workspace-v2-homepage.sh': 'f745e77883bbcb5cc2ba0672f70be619a3a564a62833908307d469ab568cbce4',
    'ops/staging/public_pages.py': 'a783e2bb14ae204eac754ac70a903cf6e0eae2a8c7cc8ae157b0ea39081d038f',
    'ops/staging/release.sh': 'd09b884b7870f7163636e34b9391749c263211080357934468ee516ee38966bd',
    'ops/staging/check_target.py': 'd33e468c38c99d3f31134a2580126716e3e0a0b0365df7fd3d1931745c4cce0c',
}
STAGING_FORUM_PROVISION = '.github/workflows/staging-isolated-discourse.yml'
REVIEWED_STAGING_FORUM_FILES = {
    STAGING_FORUM_PROVISION: '221ae780b4dc0f8f5546388b64a0a390939f99c2211bcbbff6bbf55ba46de7cd',
    'ops/staging/services/install-isolated-discourse.sh': 'c879f8c48d8142d7230f8f9584f0f5810ee2db68f7d46b21a0b648694737296c',
    'ops/staging/services/seed-isolated-discourse.rb': 'aa8c651918f5f0c926d80c04f0beba555a04f3d0e341336931eb7097b92f40b7',
    'ops/staging/services/discourse.py': '130a11df218a387f7025469d072ad779b060410868b59a7e20fac759325be3c1',
    'ops/discourse/render_config.py': 'abe8c39a419bfee465f6aedd8d6248f3775a22cc5f27d904e41977cd6d568cd4',
}
STAGING_ANNOTATION_ACTIVATION = '.github/workflows/staging-annotation-forum.yml'
REVIEWED_STAGING_ANNOTATION_FILES = {
    STAGING_ANNOTATION_ACTIVATION: 'f7a3c1d155aaf8d8823da538d0f150861ff9ed44f424537c6dbf22897c8a6014',
    'ops/staging/services/activate-annotation-forum.sh': '3d56060e8a8cf468d8d47bdf133f573fc27675a6b55a495023a94a1619b56078',
    'ops/staging/services/check-annotation-forum.py': '70394aa8fed1b8b04b57c3a68d9b06682f8a292d39332cd32b7402e9e260c043',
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
