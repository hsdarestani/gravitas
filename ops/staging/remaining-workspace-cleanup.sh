#!/usr/bin/env bash
set -euo pipefail
umask 077
revision=e1755b78bbdf287004d83393a27a318b5825d89c
run=$1
[[ "$run" =~ ^[1-9][0-9]{0,19}$ ]]
source_dir=$2
service=gravitas-workspace-staging
config=/etc/$service
installed=/usr/local/lib/gravitas-staging
unit=/etc/systemd/system/$service.service
backend=/opt/$service/releases/$revision/source/backend
selection=$config/maintenance/one-time-cleanup-495/selection.json
test "$(id -u)" -eq 0
test "$(cat "$config/created-by")" = "$service"
test "$(systemctl show "$service" -p FragmentPath --value)" = "$unit"
test "$(systemctl show "$service" -p User --value)" = gq-workspace-stage
test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$backend"
test "$(git -C "$backend" rev-parse HEAD)" = "$revision"
systemctl is-active --quiet "$service"
grep -Fxq 'DJANGO_SETTINGS_MODULE=gravitas_backend.workspace_staging_settings' "$config/application.env"
exec 9>/run/lock/gravitas-workspace-staging.lock
flock -n 9
shopt -s nullglob
prior_runs=("$config"/maintenance/48554191927-*)
test "${#prior_runs[@]}" -eq 1
prior=${prior_runs[0]}
test -d "$prior" && test ! -L "$prior"
test "$(stat -c '%u:%a' "$prior")" = 0:700
for file in "$selection" "$prior/manifest.json" "$prior/deletion.json" "$prior/consumed-qa-release"; do
  test -f "$file" && test ! -L "$file"
  test "$(stat -c '%u:%a' "$file")" = 0:600
done
# Require the preceding successful deletion receipt. This batch does not
# replay the committed task and checklist cleanup.
previous_runs=("$config"/maintenance/48609486096-*)
test "${#previous_runs[@]}" -eq 1
previous=${previous_runs[0]}
test -d "$previous" && test ! -L "$previous"
test "$(stat -c '%u:%a' "$previous")" = 0:700
for file in "$previous/project-retirement.json" "$previous/consumed-qa-release"; do
  test -f "$file" && test ! -L "$file"
  test "$(stat -c '%u:%a' "$file")" = 0:600
done
test "$(cat "$previous/consumed-qa-release")" = "$revision"
python3 - "$previous/project-retirement.json" <<'PYRECEIPT'
import json, sys
with open(sys.argv[1]) as source:
    result = json.load(source)
assert result['retired_projects'] == result['retired_fixture_tasks'] == result['legacy_team_folders_preserved'] == 1
PYRECEIPT
diagnose() {
  python3 "$source_dir/remaining-workspace-cleanup.py" diagnose "$1" "$2"
}
cmp -s "$selection" "$prior/manifest.json"
test "$(cat "$prior/consumed-qa-release")" = "$revision"
python3 - "$prior/deletion.json" <<'PYRESULT'
import json, sys
data = json.load(open(sys.argv[1]))
assert data['deleted'] == 116 and data['verified_native_paths'] == 80
PYRESULT
runtime=$(sed -n 's|^ExecStart=\(/opt/gravitas-workspace-staging/releases/[0-9a-f]\{40\}/venv\)/bin/gunicorn --bind 127\.0\.0\.1:18000 .*|\1|p' "$unit")
[[ "$runtime" =~ ^/opt/gravitas-workspace-staging/releases/[0-9a-f]{40}/venv$ ]]
test "$(git hash-object "$installed/host-maintenance.sh")" = c498dd807a0ebf40b0e716e80cb885d3d88745f8
test "$(git hash-object "$installed/workspace-maintenance.sh")" = 4bc77e18c6df9359f35a10f0f812326051b1f01b
report=$(mktemp -d "$config/maintenance/remaining-$run-XXXXXX")
python3 - "$installed" "$report" <<'PY'
from pathlib import Path
import sys

installed, report = map(Path, sys.argv[1:])
def copy_with_change(name, old, new):
    source = (installed / name).read_text()
    assert source.count(old) == 1
    path = report / name
    path.write_text(source.replace(old, new))
    path.chmod(0o700)

copy_with_change('host-maintenance.sh', 'test "$nextcloud_data" -le 536870912', r'''if [ "$operation" = cleanup-checkpoint ]; then
    # Budget for a full archive using the larger of logical and allocated sizes.
    cloud_tree="$state/nextcloud"
    allocated=$(du -s -x -B1 "$cloud_tree/data" "$cloud_tree/config" | awk '{sum += $1} END {printf "%.0f\n", sum}')
    apparent=$(du --apparent-size -s -x -B1 "$cloud_tree/data" "$cloud_tree/config" | awk '{sum += $1} END {printf "%.0f\n", sum}')
    bytes=$(( allocated > apparent ? allocated : apparent ))
    backup_fs=$backup
    if [ ! -d "$backup_fs" ]; then backup_fs=/var/backups; fi
    available=$(df -PB1 "$backup_fs" | awk 'NR==2 {print $4}')
    reserve=$((16 * 1024 * 1024 * 1024))
    printf 'staging_checkpoint_nextcloud_bytes=%s\n' "$bytes"
    if (( bytes > 8 * 1024 * 1024 * 1024 || available < reserve + 2 * bytes )); then
        echo 'Staging checkpoint storage budget exceeded.' >&2
        exit 1
    fi
else
    test "$nextcloud_data" -le 536870912
fi''')
copy_with_change('workspace-maintenance.sh', '"$installed/host-maintenance.sh" cleanup-checkpoint',
                 f'"{report}/host-maintenance.sh" cleanup-checkpoint')

# Service startup can transiently return HTTP 502 after the checkpoint.
path = report / 'workspace-maintenance.sh'
source = path.read_text()
final_check = '\nhealth\nprintf '
assert source.count(final_check) == 1
assertion = ' "$route"' + '\n  done\n}'
assert source.count(assertion) == 1
source = source.replace(assertion, assertion.replace('"$route"', '"$route" || return 1'))
validate = 'django workspace-cleanup-apply validate "$revision" < "$report/manifest.json" > "$report/validated.json"'
apply = 'django workspace-cleanup-apply apply "$revision" < "$report/manifest.json" > "$report/deletion.json"'
assert source.count(validate) == source.count(apply) == 1
source = source.replace(validate, '''record_count=$(python3 -c 'import json,sys; print(len(json.load(open(sys.argv[1]))["records"]))' "$report/manifest.json")
area_count=$(python3 -c 'import json,sys; print(len(json.load(open(sys.argv[1]))["area_plan"]))' "$report/manifest.json")
project_count=$(python3 -c 'import json,sys; print(len(json.load(open(sys.argv[1]))["retirement_plan"]))' "$report/manifest.json")
if (( record_count > 0 )); then
  ''' + validate + '''
else
  printf '%s\n' '{"reviewed_rows":0,"verified_native_paths":0}' > "$report/validated.json"
fi''')
source = source.replace(apply, '''if (( record_count > 0 )); then
  ''' + apply + '''
else
  printf '%s\n' '{"deleted":0,"models":{},"verified_native_paths":0}' > "$report/deletion.json"
fi
if (( project_count > 0 )); then
  bash "''' + str(report / 'execute-placements.sh') + '''" retire-projects > "$report/project-retirement.json"
fi
if (( area_count > 0 )); then
  bash "''' + str(report / 'execute-placements.sh') + '''" apply-areas > "$report/area-deletion.json"
fi''')
path.write_text(source.replace(final_check, '\nfor attempt in {1..20}; do\n'
    '  if health; then break; fi\n'
    '  test "$attempt" -lt 20\n'
    '  sleep 1\n'
    'done\nprintf ', 1))
PY
worker=$service-team-folders
test "$(systemctl show "$worker.timer" -p FragmentPath --value)" = "/etc/systemd/system/$worker.timer"
test "$(systemctl show "$worker.service" -p User --value)" = gq-workspace-stage
test "$(systemctl show "$worker.service" -p WorkingDirectory --value)" = "$backend"
systemctl is-active --quiet "$worker.timer"
resume_worker=false
owns_manifest=false
owns_marker=false
manifest=$config/cleanup-manifest.json
marker=$config/qa-release
finish() {
  local code=$?
  if "$owns_manifest"; then rm -f -- "$manifest" || code=1; fi
  if "$owns_marker"; then rm -f -- "$marker" || code=1; fi
  if "$resume_worker"; then systemctl start "$worker.timer" || code=1; fi
  exit "$code"
}
trap finish EXIT
trap 'exit 143' TERM HUP INT
# Keep the snapshot stable against queue worker retries until the dispatcher
# stops the application and rechecks every selected row under lock.
resume_worker=true
systemctl stop "$worker.timer" "$worker.service"
build_and_run() {
  local mode=$1 timeout=5min
  if [[ "$mode" == retire-projects ]]; then timeout=12min; fi
  {
    python3 - "$selection" "$report/selection.json" "$mode" <<'PYINPUT'
import json, sys
with open(sys.argv[1]) as source:
    print('prior_manifest = ' + repr(json.load(source)))
if sys.argv[3] in ('verify', 'apply-areas', 'retire-projects'):
    with open(sys.argv[2]) as source:
        print('applied_manifest = ' + repr(json.load(source)))
PYINPUT
    test -r "$source_dir/remaining-workspace-cleanup.py" &&
      cat "$source_dir/remaining-workspace-cleanup.py"
  } | systemd-run --quiet --wait --pipe --collect -p User=gq-workspace-stage     -p "EnvironmentFile=$config/application.env" -p "WorkingDirectory=$backend"     -p "Environment=PYTHONPATH=$backend" -p MemoryMax=384M -p CPUQuota=50%     -p TimeoutStartSec="$timeout" "$runtime/bin/python" - "$mode" "$revision"
}
exec 2>"$report/errors.log"
echo 'Selecting canonical projects from confirmed fixture producers.'
if build_and_run select-retirement > "$report/selection.json" 2>"$report/selector.log"; then
  # Only encrypted project identity/creation evidence leaves the protected host.
  cat > "$report/evidence-public.pem" <<'EVIDENCE_KEY'
-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAlU0En11hnVZxMjplPfKl
TUVixFRbt8ngQykAMwd5QMJp4r7go2fnlWqYjHZNnxkzTu5hXKP9trGnls3WpH/7
Nlti/XQn5T+C2kIuFEXGl/zvEotrf7N2E69acJw3gmZIoWCi1YiTyVLey3Sa9Og7
EZVWapHqT08dfgmp0H3L2yyBbZb4p/kFlCu0EWcMHojJSzPcPieW4hYXcUKd4dit
lBBnYQRBv5Icoe1tS0ZJVJInFeDMT1RsECR7uIUsAP2U+gQAPjtdGpBcp7+7ciND
uEaksetDcb6+mfcT/ZN65AGXq3k+nShF35eA+JzsmkzP7W8RLrBI86HnkHsfM9aR
nvyIgJmDx/YDKwcgp42jIalwfxZGp0Q78lpnfGCGMCMqwgxeNTIa0J8wyQVcIPQt
+ryhPhVehtRkqPlGAgiKPVV1IBucDaDL2TChksd9bgDsRJgsPr2oLI40kSA0R49M
+h9c7mwC6etYwPnu/YS1xDLirD48X6vNx7rnoA2QuyCVAgMBAAE=
-----END PUBLIC KEY-----
EVIDENCE_KEY
  python3 - "$report/selection.json" "$report/evidence-public.pem" <<'PYEVIDENCE'
import base64, json, subprocess, sys
with open(sys.argv[1]) as source:
    manifest = json.load(source)
print(json.dumps(manifest['eligibility']))
data = json.dumps(manifest['linked_project_provenance'], ensure_ascii=False).encode()
parts = [data[offset:offset + 250] for offset in range(0, len(data), 250)]
for index, part in enumerate(parts, 1):
    encrypted = subprocess.check_output(
        ['openssl', 'pkeyutl', '-encrypt', '-pubin', '-inkey', sys.argv[2],
         '-pkeyopt', 'rsa_padding_mode:oaep', '-pkeyopt', 'rsa_oaep_md:sha256',
         '-pkeyopt', 'rsa_mgf1_md:sha256'],
        input=part,
    )
    print(f'staging_linked_project_enc={index}/{len(parts)}:{base64.b64encode(encrypted).decode()}')
PYEVIDENCE
else
  status=$?
  diagnose select "$report/selector.log"
  exit "$status"
fi
read -r rows areas projects < <(python3 - "$report/selection.json" <<'PYPLAN'
import json, sys
with open(sys.argv[1]) as source:
    plan = json.load(source)
print(len(plan['records']), len(plan['area_plan']), len(plan['retirement_plan']))
PYPLAN
)
if (( rows > 0 || areas > 0 || projects > 0 )); then
  {
    for name in selection source_dir report config backend runtime revision; do
      printf '%s=%q\n' "$name" "${!name}"
    done
    declare -f build_and_run
    echo 'set -euo pipefail'
    echo 'build_and_run "$1"'
  } > "$report/execute-placements.sh"
  chmod 0700 "$report/execute-placements.sh"
  ln -- "$report/selection.json" "$manifest"
  owns_manifest=true
  if [[ ! -e "$marker" && ! -L "$marker" ]]; then
    (set -o noclobber; printf '%s\n' "$revision" > "$marker")
    owns_marker=true
  fi
  status=0
  "$report/workspace-maintenance.sh" cleanup-apply "$revision" "$run" "$backend" "$runtime/bin/python"     > "$report/operator.log" 2>&1 || status=$?
  applied=$(sed -n 's/^staging_report=//p' "$report/operator.log")
  [[ "$applied" =~ ^/etc/gravitas-workspace-staging/maintenance/[0-9]+-[A-Za-z0-9]+$ ]]
  if [[ -s "$applied/deletion.json" ]]; then
    python3 - "$applied/deletion.json" <<'PYCOUNTS'
import json, sys
from pathlib import Path
data = json.loads(Path(sys.argv[1]).read_text())
print(json.dumps({key: data[key] for key in ('deleted', 'models', 'verified_native_paths')}))
PYCOUNTS
  fi
  if (( status != 0 )); then
    printf 'staging_apply_exit=%s\n' "$status"
    if [[ -f "$applied/errors.log" ]]; then diagnose apply "$applied/errors.log"; fi
    if [[ -s "$applied/checkpoint.log" ]]; then
      grep -E '^stage_snapshot_and_archive_ok$|^isolated_restore_container_started$' "$applied/checkpoint.log" || true
    fi
    exit "$status"
  fi
  test -s "$applied/deletion.json"
  if (( projects > 0 )); then
    test -s "$applied/project-retirement.json"
    cat "$applied/project-retirement.json"
  fi
  if (( areas > 0 )); then
    test -s "$applied/area-deletion.json"
    cat "$applied/area-deletion.json"
  fi
fi
systemctl start "$worker.timer"
resume_worker=false
systemctl start "$worker.service"
test "$(systemctl show "$worker.service" -p Result --value)" = success
for route in /api/health/ /nextcloud/status.php; do
  curl --noproxy '*' -fsS --max-time 8 --resolve staging.graviquest.com:443:127.0.0.1     "https://staging.graviquest.com$route" |
    python3 -c 'import json,sys; d=json.load(sys.stdin); assert (d.get("status")==d.get("database")=="ok") if sys.argv[1]=="/api/health/" else (d.get("installed") is True and d.get("maintenance") is False)' "$route"
done
echo 'staging_application_nextcloud_and_worker=healthy'
python3 -c 'import json,sys; print(json.dumps({"remaining_candidates":json.load(open(sys.argv[1]))["remaining"]}))' "$report/selection.json"
printf 'staging_live_revision=%s\n' "$revision"
if build_and_run verify 2>"$report/verification.log"; then
  echo 'Staging deletion and queue verification completed.'
else
  status=$?
  diagnose verify "$report/verification.log"
  exit "$status"
fi
