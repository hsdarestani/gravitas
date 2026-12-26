#!/usr/bin/env python3
"""Inventory GitHub workflow privileges and fail when a legacy credential path grows."""
from pathlib import Path
from hashlib import sha256
import re
import sys


ROOT = Path(__file__).resolve().parents[2]
BASELINE = Path(__file__).with_name('legacy-production-workflows.txt')
# Each protected staging window is pinned to one reviewed candidate.
# A change to the workflow or any remote script requires another review.
PREPARATION = '.github/workflows/staging-workspace-v2-preparation.yml'
REVIEWED_STAGING_FILES = {
    'ops/staging/install-shared-scope.py': '0500a8f08863a691f62253ad161a0d13936b3e58eb71a360449aa041867c02ae',
    'ops/staging/inspect-shared.sh': '571e4175073602918d1f97dce9e72376dfab86003b98c638050d07d2a3069e3a',
    'ops/staging/verify-owner-mail.sh': '580a1f480dd452748445327bf2065d80f100274b40eb09a0143f64e2e91a408f',
    'ops/staging/shared_service_inventory.py': 'dc219d9adf5fb321179658015d1dc6c6f36e106d3ae07ebdfa6d8d58f4621db3',
    'ops/staging/site_config.py': '793e4312d884c938d555cf9e02da8275774a8e6b95c8c464738b6fa8b7b46072',
    'ops/staging/services/activate-stage-about-support.sh': '243b8f77335e8ddc7396961354a93d662d859161212d44b3e7bad1b38a2fdb93',
    'ops/staging/services/check-annotation-forum.py': 'e68ef49f117b529024c18beb9e14ae866bbd027103e8238d42d092c671fd5f1b',
    'ops/staging/qa_window.py': 'dc623f9e6676bd19fc7a3d0ca4c20fc0f081e9fc8522931514c3ce9503528a93',
    'ops/staging/services/forum-recovery-ssh.sh': '11c5f9d23d3ff64157f53d965b8efd6bb5e866c15c29cd7a289977b3584d19e9',
    'ops/staging/services/forum-recovery.sh': '59dca78a45aeba5a434ce5063eac2ccf5da991030a28a082eb561f65080842af',
    'ops/staging/services/forum-parity.rb': '356cb9b26ab013a9498d820d9fa72b290e1de610d675a709c425fa883a112bb3',
    'ops/staging/services/forum-recovery-control-public_pages.py': 'c5f46fb4b57d5cc49ee2d2d928d9538f104604dc747aef1e780504f5ad7d33ac',
    'ops/staging/services/forum-recovery-control-site_config.py': 'a32fe75bd9e7dcd69da28f93d3da8bdeda8880eafd23e9807987c37d5f80e69a',
    'ops/staging/services/test_forum_recovery_control.py': 'a5743a6c959f96f09fa6209fbcec697e5225664dd7083cb1833f327340734c35',
    'ops/staging/services/forum-browser-acceptance.mjs': 'cafb7df031e7785f45745d54117588ebab4f99264f23a0889049681d2d038f82',
    'ops/staging/prepare-essay-cover-790.sh': '621b77ecfe5434f8dd20ac6a5ea1ec063075ee2da5c3ffe85e75840ba595f8b5',
    'ops/staging/services/nextcloud-oidc-logout.sh': 'e6d562e38c6e18ff08b3052a4e8e4e4425ad22b1488e1a13ee97c614bb42ebbb',
    PREPARATION: '1401bc9dec97a19b4dd62649b98181b17ae1cdcd225d0ffc84d0a876121f903e',
    'ops/staging/topic01-event-operation.sh': 'af8691e6413f586c45ff81add113d4bdd6499158fd0ed313b02c5ca1b51e030c',
    'ops/staging/topic01-bundle-operation.sh': 'a26a77bb48d2707117506b73a21d3948bd0c9533a79d88bd0ae263c09b16a341',
    'ops/staging/check-topic01-bundle.mjs': '2015990f9f2d0a14c37a13111558ddb859d603e047ae66b8957aa7ff5b01a882',
    'ops/staging/verify-olx-import.py': '0f5dd6973b3cf4cc2c21ca4b3022bc66b0ab13ea48cbf5a6f3e4c28efadb3d5c',
    'ops/staging/rehearse-olx-import.sh': '2966138d35b2c2a9733c597e5fa3ca7716cad7f1346c5943a2c8c3b8ec97019a',
    'ops/staging/prepare-support-route.sh': '8163d00b2d0bf468f639ba91060d35dc321e7bcd505efe08a770194f186d9f5e',
    'ops/staging/prepare-workspace-v2.sh': '31be9b4c1a1c70f18e086ab414f4eec0ab78f7b1fad65846ddd38ade84f0f650',
    'ops/staging/workspace-v2-schema.py': '3155a8e67270e1762c5ab5648829c14a43808ddd3440804c877071cdb184a880',
    'ops/staging/repair-workspace-v2-homepage.sh': 'f745e77883bbcb5cc2ba0672f70be619a3a564a62833908307d469ab568cbce4',
    'ops/staging/public_pages.py': '18cbb3e095dd56f4956dd592be3215a528de4e6e5e0b77e205438d240ce08c46',
    'ops/staging/release.sh': 'd09b884b7870f7163636e34b9391749c263211080357934468ee516ee38966bd',
    'ops/staging/check_target.py': '752609ea1cc502efb9ad8717e6e141514f64bea64efb3ef5723a651cc7623d87',
}
# Owner-only control branch, exact copy-only migration workflow. Any edit must
# be re-reviewed rather than accepted by the legacy credential baseline.
CREDENTIAL_PREPARATION = '.github/workflows/prepare-credential-scopes-once.yml'
CREDENTIAL_PREPARATION_SHA256 = '57cfaa2fcbdb163555d7c55a4ae92e4b8eeb3f91652572b5e60f22c9162ff457'
ROTATION_WORKFLOW = '.github/workflows/rotate-privileged-identities-once.yml'
ROTATION_SHA256 = 'b08d19d1621644107c401f550f89bb964226ea7ea44106d066493a6aa1b12150'
FINAL_CUTOVER = '.github/workflows/install-staging-self-service-once.yml'
FINAL_CUTOVER_SHA256 = '7024e7cf50bbc1bfd9192533ce9018e6db2a6807d2c76906ad980b92d9974229'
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
            kind = 'reviewed staging operator preparation'
        elif path == ROOT / CREDENTIAL_PREPARATION and sha256(path.read_bytes()).hexdigest() == CREDENTIAL_PREPARATION_SHA256:
            kind = 'reviewed owner-only credential scope preparation'
        elif path == ROOT / ROTATION_WORKFLOW and sha256(path.read_bytes()).hexdigest() == ROTATION_SHA256:
            kind = 'reviewed owner-only host credential rotation'
        elif path == ROOT / FINAL_CUTOVER and sha256(path.read_bytes()).hexdigest() == FINAL_CUTOVER_SHA256:
            kind = 'reviewed owner-only final credential cutover and restricted operator installation'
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
