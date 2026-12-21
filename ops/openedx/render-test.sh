#!/bin/bash
# Render disposable Tutor settings only. No Docker invocation or live configuration.
set -euo pipefail
umask 077
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
export TUTOR_ROOT="$scratch/root" TUTOR_PLUGINS_ROOT="$scratch/plugins"
mkdir -p "$TUTOR_ROOT" "$TUTOR_PLUGINS_ROOT"
cp "$(dirname "$0")/gq_identity.py" "$TUTOR_PLUGINS_ROOT/"
tutor --version | grep -Fx 'tutor, version 22.0.2'
tutor config save --set LMS_HOST=learn.graviquest.com --set CMS_HOST=studio.graviquest.com --set ENABLE_HTTPS=true >/dev/null
tutor plugins enable indigo mfe gq_identity >/dev/null
tutor config save --append 'MOUNTS=lms,lms-worker,lms-job:/etc/gravitas/lms-identity:/openedx/gq-identity' >/dev/null
python - "$TUTOR_ROOT/env" <<'PY'
import sys, yaml
from pathlib import Path
root = Path(sys.argv[1])
settings = (root/'apps/openedx/settings/lms/production.py').read_text()
compile(settings, 'production.py', 'exec')
assert 'graviquest_identity.configure(globals()' in settings
assert 'graviquest_identity' not in (root/'apps/openedx/settings/cms/production.py').read_text()
assert yaml.safe_load((root/'apps/openedx/config/lms.env.yml').read_text())['FEATURES']['ENABLE_THIRD_PARTY_AUTH']
seen = []
for path in (root/'local').glob('docker-compose*.yml'):
    for name, cfg in yaml.safe_load(path.read_text())['services'].items():
        if any('/openedx/gq-identity' in str(v) for v in cfg.get('volumes', [])):
            seen.append(name)
assert sorted(seen) == ['lms', 'lms-job', 'lms-worker'], seen
print('Isolated Tutor render and service mounts OK')
PY
