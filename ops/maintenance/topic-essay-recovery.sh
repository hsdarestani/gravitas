#!/usr/bin/env bash
set -euo pipefail
umask 077
selection=${1:-auto}
case "$selection" in auto|16|17) ;; *) exit 2 ;; esac
service=gravitas-workspace-staging
cfg="/etc/$service"
unit="/etc/systemd/system/$service.service"
revision=db751ff722f495e3b98559ee68a9d660b345e7de
backend="/opt/$service/releases/$revision/source/backend"
test "$(id -u)" = 0
test "$(cat "$cfg/created-by")" = "$service"
test "$(systemctl show "$service" -p FragmentPath --value)" = "$unit"
test "$(systemctl show "$service" -p User --value)" = gq-workspace-stage
test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$backend"
test "$(git -C "$backend" rev-parse HEAD)" = "$revision"
grep -Fxq 'DJANGO_SETTINGS_MODULE=gravitas_backend.workspace_staging_settings' "$cfg/application.env"
systemctl is-active --quiet "$service"
exec 9>/run/lock/gravitas-workspace-staging.lock
flock -n 9
runtime=$(sed -n 's|^ExecStart=\(/opt/gravitas-workspace-staging/releases/[0-9a-f]\{40\}/venv\)/bin/gunicorn --bind 127\.0\.0\.1:18000 .*|\1|p' "$unit")
[[ "$runtime" =~ ^/opt/gravitas-workspace-staging/releases/[0-9a-f]{40}/venv$ ]]
test "$(systemctl show gravitas-backend.service -p User --value)" = gravitas
test "$(systemctl show gravitas-backend.service -p WorkingDirectory --value)" = /opt/gravitas-backend
test -f /etc/gravitas/backend.env
work=$(mktemp -d "$cfg/topic-essay-recovery.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
helper=$(cat topic-essay-recovery.py)
# Production database enforced read-only at connection. No content logs or
# production app restart. Save only two already-public Markdown snapshots.
printf '%s\n' 'Exporting two approved publications using a read-only production connection.' >&2
systemd-run --quiet --wait --pipe --collect -p User=gravitas \
  -p EnvironmentFile=/etc/gravitas/backend.env -p WorkingDirectory=/opt/gravitas-backend \
  -p 'Environment=DJANGO_SETTINGS_MODULE=gravitas_backend.settings' \
  --setenv=PGOPTIONS=-cdefault_transaction_read_only=on \
  -p Environment=PYTHONPATH=/opt/gravitas-backend \
  -p MemoryMax=384M -p CPUQuota=50% -p TimeoutStartSec=90 \
  /opt/gravitas-backend/.venv/bin/python -c "$helper" export > "$work/publications.json"
test -s "$work/publications.json"
printf '%s\n' 'Validating the existing staging mapping and publication sources.' >&2
systemd-run --quiet --wait --pipe --collect -p User=gq-workspace-stage \
  -p "EnvironmentFile=$cfg/application.env" -p "WorkingDirectory=$backend" \
  -p "Environment=PYTHONPATH=$backend" -p MemoryMax=512M -p CPUQuota=50% \
  -p TimeoutStartSec=600 "$runtime/bin/python" -c "$helper" recover "$selection" < "$work/publications.json" | tee "$work/staging.log"
project=$(sed -n 's/^staging_project_id=\(1[67]\)$/\1/p' "$work/staging.log")
[[ "$project" =~ ^1[67]$ ]]
grep -Eq '^staging_essay_publications=2 restored_sources=[0-2]$' "$work/staging.log"
# Retain a root-only copy of staging configuration before updating exactly
# the single project ID. The original owner, mode and other settings persist.
backup="$cfg/application.env.before-topic-essays"
if [ ! -e "$backup" ]; then cp -a -- "$cfg/application.env" "$backup"; fi
python3 - "$cfg/application.env" "$project" <<'PY'
import os, re, stat, sys, tempfile
from pathlib import Path
p, project = Path(sys.argv[1]), sys.argv[2]
assert not p.is_symlink() and p.is_file()
original = p.read_text()
lines = re.findall(r'^TOPIC_01_RESEARCH_PROJECT_ID=(.*)$', original, re.M)
assert len(lines) <= 1 and (not lines or lines[0] in ('213', '16', '17'))
if lines:
    assert lines[0] in ('213', project), 'Different explicit stage mapping'
    updated = re.sub(r'^TOPIC_01_RESEARCH_PROJECT_ID=.*$', 'TOPIC_01_RESEARCH_PROJECT_ID='+project, original, flags=re.M)
else:
    updated = original.rstrip('\n')+'\nTOPIC_01_RESEARCH_PROJECT_ID='+project+'\n'
st = p.stat()
fd, tmp = tempfile.mkstemp(dir=p.parent)
with os.fdopen(fd, 'w') as f:
    f.write(updated)
    f.flush()
    os.fsync(f.fileno())
    os.fchmod(f.fileno(), stat.S_IMODE(st.st_mode))
    os.fchown(f.fileno(), st.st_uid, st.st_gid)
os.replace(tmp,p)
PY
systemctl restart "$service"
for n in {1..20}; do
  if curl -fsS --max-time 10 https://staging.graviquest.com/api/topics/answer-that-looked-right/essays/ > "$work/rendered.json" &&
    python3 -c 'import json,sys; e=json.load(open(sys.argv[1]))["essays"]; assert all(e.get(s,{}).get("html") for s in ("overview","deep"))' "$work/rendered.json"; then
    echo 'Staging public API contains both original Essays.'
    exit 0
  fi
  sleep 2
done
# This does not roll back successfully restored data; restore only the pre-run
# configuration if stage service health has regressed.
if ! systemctl is-active --quiet "$service"; then
  cp -a -- "$backup" "$cfg/application.env"
  systemctl restart "$service"
fi
exit 1
