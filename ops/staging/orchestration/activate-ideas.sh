#!/usr/bin/env bash
# The protected staging installer supplies the expected live SHA. No production mode.
set -Eeuo pipefail
umask 077
revision=${1:?}
blob=${2:?}
case "$revision" in
  881b369f555bf1e07d7d08067c1afd82f3d266c5) pr=890; ci=52246155276 ;;
  ad6ff2c8a4f6a09cfc0ab65d683d1b6bdb3d2784) pr=908; ci=52509593936 ;;
  d32892b3dffba0b22765ed07630efdbd4f0ba7cd) pr=912; ci=52576413317 ;;
  1e8ff95dc78db88abacaa3532ee5958561f1a931) pr=920; ci=52634327914 ;;
  dd8acc9f277cf56b1cca9a356fa7151bff877dd8) pr=932; ci=52701315859 ;;
  91cfd8904d4ab579751d7962e6379e6b3d1a6d91) pr=939; ci=52792379510 ;;
  4a42b1f2cfbdf3185a425b22498212edb047ce80) pr=951; ci=53041898519 ;;
  9b0b32ffc2a8a06b71a66b141d7c2ed3b8350012) pr=951; ci=53045663408 ;;
  *) exit 1 ;;
esac
[[ "$blob" =~ ^[0-9a-f]{40}$ ]]
deployment=${3:-}
if [[ "$pr" = 912 || "$pr" = 920 || "$pr" = 932 || "$pr" = 939 || "$pr" = 951 ]]; then
  [[ "$deployment" =~ ^[1-9][0-9]{0,18}$ ]]
fi
test "$(id -u)" = 0
service=gravitas-workspace-staging
config=/etc/$service
state=/var/lib/$service
source=/opt/$service/releases/$revision/source
backend=$source/backend
cloud=$service-nextcloud
worker=$service-idea-outbox
unit=/etc/systemd/system
app=/var/www/html/custom_apps/gravitascanonical
bundle=$(cd "$(dirname "$0")" && pwd)
exec 8>/run/lock/gravitas-workspace-staging.lock
flock -w 30 8
check_live() {
  test "$(cat "$config/created-by")" = "$service"
  test "$(systemctl show "$service" -p User --value)" = gq-workspace-stage
  test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$backend"
  test "$(readlink -f "/opt/$service/public-current")" = "$source"
  test "$(git -C "$source" rev-parse HEAD)" = "$revision"
  test -x /usr/local/lib/gravitas-staging/release.sh
  grep -Fq " $blob" /usr/local/lib/gravitas-staging/release.sh
  systemctl is-active --quiet "$service"
  test ! -e "$config/qa-hold" && test ! -L "$config/qa-hold" || exit 1
  test ! -e "$config/qa-release" && test ! -L "$config/qa-release" || exit 1
  python3 -I - "$config" "$state" "$revision" "$pr" "$ci" "$deployment" <<'PY'
import json, re, sys
from pathlib import Path
config, state, rev, pr, ci, deployment = sys.argv[1:]
def read(path):
    if path.resolve() != path or path.stat().st_uid or path.stat().st_mode & 0o022:
        raise SystemExit('Unsafe receipt')
    return json.loads(path.read_text())
if pr == '951' and deployment != {'4a42b1f2cfbdf3185a425b22498212edb047ce80': '53042500062', '9b0b32ffc2a8a06b71a66b141d7c2ed3b8350012': '53046113962'}.get(rev):
    raise SystemExit('Wrong deployment for 951')
ref = rev if pr == '951' else 'pr/'+pr
r = read(Path(state)/'release.json')
if (r['status'], r['revision'], r['ref'], r['operation']) != ('healthy',rev,ref,'deploy'):
    raise SystemExit('Wrong release')
if not re.fullmatch('[1-9][0-9]{0,19}',str(r['run_id'])):
    raise SystemExit('Invalid run')
if read(Path(config)/'deployments'/(rev+'.json')) != r:
    raise SystemExit('Different receipt')
if pr in ('912', '920', '932', '939', '951') and str(r['run_id']) != deployment:
    raise SystemExit('Wrong deployment run')
record = read(Path(config)/'managed-runs'/str(r['run_id']))
if (record['revision'],record['ci'],record['ref']) != (rev,ci,ref):
    raise SystemExit('Missing exact authorization')
PY
}
check_live
if [[ "$pr" = 951 ]]; then
  # Only emit fixed diagnostic labels and numeric source lines, never journal text.
  trace_since='24 hours ago'
  if [[ "$revision" = 9b0b32ffc2a8a06b71a66b141d7c2ed3b8350012 ]]; then trace_since='2026-12-31 22:09:36 UTC'; fi
  journalctl -u "$service" --since "$trace_since" -n 30000 -o cat --no-pager |
    python3 -I -c '
import re, sys
frames = []
last = None
for line in sys.stdin:
    if "Traceback (most recent call last)" in line:
        frames = []
    m = re.search(r"/core/(workspace_studio_projects|operating_models|execution_history|task_dates|space_signals)\.py\x22, line (\d{1,6}), in (\w+)", line)
    if m and (frames or m[3] in ("studio_template", "_apply_workflow_replacement")):
        frames.append((m[1], m[2]))
    error = re.search(r"\b(IntegrityError|ProgrammingError|DataError|OperationalError|NotSupportedError|AttributeError|TypeError|ValueError|ValidationError|FieldError|RuntimeError|NameError|KeyError|IndexError):", line)
    if frames and error:
        last = (frames[-4:], error[1])
        frames = []
print("staging_template_trace", last or "unavailable")' || echo staging_template_trace_unavailable
  if [[ "$(systemctl show "$worker" -p WorkingDirectory --value)" = "$backend" ]]; then
    echo worker_before=current
  else
    echo worker_before=other
  fi
fi
test "$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/var/www/html"}}{{.Source}}{{end}}{{end}}' "$cloud")" = "$state/nextcloud"
test "$(realpath "$state/nextcloud")" = "$state/nextcloud"
runtime=$(sed -n 's|^ExecStart=\(/opt/gravitas-workspace-staging/releases/[0-9a-f]\{40\}/venv\)/bin/gunicorn .*|\1|p' "$unit/$service.service")
[[ "$runtime" =~ ^/opt/gravitas-workspace-staging/releases/[0-9a-f]{40}/venv$ ]]
archive=/var/backups/$service
test "$(realpath "$archive")" = "$archive"
test "$(stat -c '%u:%a' "$archive")" = 0:700
verified=false
for item in "$archive"/idea-890.*; do
  if [[ -d "$item" && ! -L "$item" && -f "$item/SHA256SUMS" ]] && (cd "$item" && sha256sum --quiet -c SHA256SUMS); then verified=true; break; fi
done
test "$verified" = true
occ() { docker exec -u www-data "$cloud" php occ "$@"; }
occ status --output=json | python3 -c 'import json,sys; d=json.load(sys.stdin);sys.exit(not(d["installed"] and not d["maintenance"] and not d["needsDbUpgrade"]))'
occ app:list --output=json | python3 -c 'import json,sys;sys.exit("notes" not in json.load(sys.stdin)["enabled"])'
work=$(mktemp -d "/opt/$service/.ideas.XXXXXXXX")
backup=$(mktemp -d "$archive/notes-$pr.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
chmod 0711 "$work"
# Extract only tracked, pinned files. Do not source scripts from the mutable checkout.
git -C "$source" archive "$revision" ops/nextcloud/gravitascanonical ops/nextcloud/install-canonical.sh | tar -xf - -C "$work"
install -m 0644 "$bundle/idea_metrics.py" "$work/idea_metrics.py"
stage_python() {
  systemd-run --quiet --wait --pipe --collect -p User=gq-workspace-stage \
    -p "EnvironmentFile=$config/application.env" -p "WorkingDirectory=$backend" \
    -p "Environment=PYTHONPATH=$backend" -p MemoryMax=512M -p CPUQuota=75% \
    -p NoNewPrivileges=yes -p ProtectSystem=strict -p PrivateTmp=yes "$runtime/bin/python" "$@"
}
stage_python /usr/local/lib/gravitas-staging/check_target.py
stage_python -m django migrate --check
grep -Eq '^GRAVITAS_NEXTCLOUD_EVENT_SECRET=[0-9a-f]{64}$' "$config/application.env" || { echo 'Missing isolated event signing configuration'; exit 1; }
for suffix in service timer; do
  test ! -L "$unit/$worker.$suffix"
  if test -f "$unit/$worker.$suffix"; then
    grep -Exq '# Managed Staging PR (890|908|912|920|932|939|951)' "$unit/$worker.$suffix"
    cp -p "$unit/$worker.$suffix" "$backup/$suffix"
  fi
done
# Preserve the existing bridge. Refuse an unrelated or unreviewed app upgrade.
if docker exec "$cloud" test -d "$app"; then
  docker exec "$cloud" test ! -L "$app"
  docker exec "$cloud" tar -C "$app" -cf - . > "$backup/bridge.tar"
  # Pre-listener installations have neither Application.php nor the essay
  # worker. Check the complete, backed-up tree before allowing ANY upgrade.
  python3 -I - "$backup/bridge.tar" "$pr" <<'BRIDGE'
import hashlib
from pathlib import PurePosixPath
import sys
import tarfile

# SHA-256 of sorted 'sha256sum  relative-path\n' lines for each reviewed
# ops/nextcloud/gravitascanonical tree. Never extract the live archive.
reviewed = {
    '9ec3c4e4802818a68f19a51895d79dab1fd7e7c87dd97d118da0ec34e7005a6e': 'b227f1eca4',
    '84a7a4cdea0c403231a159fee31c2c150f72d930cf6f56304d1fbc2691100294': 'a6a261c74f',
    '3a2c75271220f4c25ac607b2f7e8b94712888261a921573ba315a36ddbff8479': 'ef97668d62',
    '0fef3a55fd958ec0a6eada3f9869877cb567c3e150590eea673c43e0c94a26a9': '881b369f55',
}
files = {}
with tarfile.open(sys.argv[1], 'r:') as archive:
    for member in archive:
        path = PurePosixPath(member.name)
        if path.is_absolute() or '..' in path.parts:
            raise SystemExit('Unsafe bridge path')
        if member.isdir():
            continue
        name = path.as_posix()
        if (not member.isfile() or name in files or member.size > 1048576
                or not name.isascii() or not name.isprintable()):
            raise SystemExit('Unexpected bridge entry')
        files[name] = hashlib.sha256(archive.extractfile(member).read()).hexdigest()
manifest = ''.join(f'{files[name]}  {name}\n' for name in sorted(files))
digest = hashlib.sha256(manifest.encode('ascii')).hexdigest()
if digest not in reviewed:
    raise SystemExit(f'Unreviewed Nextcloud bridge manifest {digest}. No change.')
if len(sys.argv) > 2 and sys.argv[2] in ('908', '912', '920', '932', '939', '951') and reviewed[digest] != '881b369f55':
    raise SystemExit('Rebinding needs the exact previously activated listener')
print('staging_bridge_source=' + reviewed[digest])
BRIDGE
fi
occ config:list gravitascanonical --private --output=json | python3 -c '
import json,sys
app = json.load(sys.stdin).get("apps",{}).get("gravitascanonical", {})
keys = {"service_user","studio_idea_environment","studio_idea_event_routes"}
print(json.dumps({key: value for key, value in app.items() if key in keys}))' > "$backup/app.json"
python3 -I - "$backup/app.json" <<'PY'
import json,sys
app = json.load(open(sys.argv[1]))
if app.get('studio_idea_environment','staging') != 'staging':
    raise SystemExit('Unexpected Notes destination')
if 'studio_idea_event_routes' in app and set(json.loads(app['studio_idea_event_routes'])) != {'staging'}:
    raise SystemExit('Unexpected Notes route')
PY
# Exercise the exact staging environment, commands, query and container PHP
# before copying any bridge files or changing the installed app version.
stage_python -m django process_studio_idea_sync --help >/dev/null
stage_python "$work/idea_metrics.py" "$(date +%s)" >/dev/null
for script in "$work"/ops/nextcloud/gravitascanonical/{appinfo/*.php,lib/*/*.php}; do
  docker exec -i -u www-data "$cloud" php -l < "$script" >/dev/null
done
bash -n "$work/ops/nextcloud/install-canonical.sh"
grep -q '^GQ_STAGING_NEXTCLOUD_ADMIN_USER=.' "$config/application.env"
echo "staging_bridge_backup=$backup"
cat > "$work/service" <<UNIT
# Managed Staging PR $pr
[Unit]
Description=Recover pending Work Studio Idea Bank events on Staging
After=$service.service
Requisite=$service.service
[Service]
Type=oneshot
User=gq-workspace-stage
WorkingDirectory=$backend
EnvironmentFile=$config/application.env
ExecCondition=/usr/bin/test /opt/$service/public-current -ef $source
ExecStart=$runtime/bin/python -m django process_studio_idea_sync --limit 25
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=yes
NoNewPrivileges=yes
MemoryMax=384M
CPUQuota=50%
Nice=10
UNIT
cat > "$work/timer" <<UNIT
# Managed Staging PR $pr
[Unit]
Description=Bounded Staging Idea Bank retry pass
[Timer]
OnActiveSec=15s
OnUnitInactiveSec=30s
AccuracySec=2s
[Install]
WantedBy=timers.target
UNIT
check_live
# Invoke only the candidate's isolated Staging installer, never mirror.sh.
if [[ "$pr" = 890 ]]; then
  bash "$work/ops/nextcloud/install-canonical.sh" staging-ideas
else
  test -s "$backup/bridge.tar" && test -s "$backup/service" && test -s "$backup/timer" || exit 1
  systemctl is-enabled --quiet "$worker.timer"
  systemctl is-active --quiet "$worker.timer"
  occ app:list --output=json | python3 -c 'import json,sys;sys.exit("gravitascanonical" not in json.load(sys.stdin)["enabled"])'
fi
test "$(occ config:app:get gravitascanonical studio_idea_environment)" = staging
occ config:app:get gravitascanonical studio_idea_event_routes | python3 -c '
import json, sys
routes=json.load(sys.stdin)
if set(routes)!={"staging"} or routes["staging"]["url"]!="https://staging.graviquest.com/api/nextcloud/idea-events/":
    raise SystemExit("Incorrect Notes target")'
if [[ "$pr" = 908 || "$pr" = 912 || "$pr" = 920 || "$pr" = 932 || "$pr" = 939 || "$pr" = 951 ]]; then
  # Never interrupt an in-flight recovery. The old condition already blocks
  # new executions from the previous release directory.
  systemctl stop "$worker.timer"
  trap 'install -m 0644 "$backup/service" "$unit/$worker.service"; install -m 0644 "$backup/timer" "$unit/$worker.timer"; systemctl daemon-reload; systemctl start "$worker.timer"' ERR
  test "$(systemctl show "$worker" -p ActiveState --value)" = inactive
fi
install -m 0644 "$work/service" "$unit/$worker.service"
install -m 0644 "$work/timer" "$unit/$worker.timer"
systemctl daemon-reload
systemctl enable --now "$worker.timer"
systemctl is-active --quiet "$worker.timer"
if [[ "$pr" = 908 || "$pr" = 912 || "$pr" = 920 || "$pr" = 932 || "$pr" = 939 || "$pr" = 951 ]]; then
  test "$(systemctl show "$worker" -p WorkingDirectory --value)" = "$backend"
  if [[ "$pr" = 912 || "$pr" = 920 || "$pr" = 932 || "$pr" = 939 || "$pr" = 951 ]]; then
    test "$(systemctl show "$worker" -p User --value)" = gq-workspace-stage
    test "$(systemctl show "$worker" -p FragmentPath --value)" = "$unit/$worker.service"
    test -z "$(systemctl show "$worker" -p DropInPaths --value)"
    test -z "$(systemctl show "$worker.timer" -p DropInPaths --value)"
    cmp "$work/service" "$unit/$worker.service"
    cmp "$work/timer" "$unit/$worker.timer"
  fi
  trap - ERR
fi
if [[ "$pr" = 912 || "$pr" = 920 || "$pr" = 932 || "$pr" = 939 || "$pr" = 951 ]]; then
  stage_python "$work/idea_metrics.py" --qa-receipt
  # Only public registration flags are logged. Never print provider JSON.
  occ user_oidc:provider gravitas-staging --output=json | python3 -I -c '
import json,sys
row=json.load(sys.stdin)
issuer="https://staging.graviquest.com/api/oidc"
valid=(row.get("identifier")=="gravitas-staging" and row.get("clientId")=="gravitas-nextcloud-staging"
       and row.get("discoveryEndpoint")==issuer+"/.well-known/openid-configuration")
print("staging_nextcloud_provider_matches="+str(valid).lower())
print("staging_nextcloud_logout_configured="+str(valid and row.get("settings",{}).get("sendIdTokenHint") is True
      and row.get("endSessionEndpoint")==issuer+"/end-session/"
      and row.get("postLogoutUri") in ("https://staging.graviquest.com/nextcloud/","https://staging.graviquest.com/nextcloud")).lower())' ||
    echo staging_nextcloud_provider_inspection=unavailable
fi
if [[ "$pr" = 951 ]]; then before_start=$(systemctl show "$worker" -p ExecMainStartTimestampMonotonic --value); fi
start=$(date +%s)
echo "staging_ideas_ready=$revision sample_start=$start"
for sample in {1..13}; do
  check_live
  date -u '+observed=%FT%TZ'
  systemctl show "$service" "$worker" -p Id -p CPUUsageNSec -p MemoryCurrent -p MemoryPeak
  docker stats --no-stream --format 'staging_cloud_cpu={{.CPUPerc}} staging_cloud_memory={{.MemUsage}}' "$cloud"
  if [[ "$sample" != 13 ]]; then sleep 13; fi
done
stage_python "$work/idea_metrics.py" "$start"
docker logs --since "$start" "$cloud" 2>&1 | awk '
  /"(GET|POST|PUT|DELETE|PATCH) [^ ]+ HTTP\//{access++}
  /"(GET|POST|PUT|DELETE|PATCH) [^ ]*\/apps\/notes\/api\//{n++}
  END{print "staging_notes_api_log_entries=" (access ? n+0 : "unavailable")}'
systemctl show "$worker" -p Result -p ExecMainStatus -p ExecMainStartTimestampMonotonic
test "$(systemctl show "$worker" -p ExecMainStartTimestampMonotonic --value)" -gt 0
test "$(systemctl show "$worker" -p Result --value)" = success
if [[ "$pr" = 951 ]]; then
  check_live
  test "$(systemctl show "$worker" -p ExecMainStatus --value)" = 0
  test "$(systemctl show "$worker" -p ExecMainStartTimestampMonotonic --value)" -gt "$before_start"
fi
systemctl is-active --quiet "$worker.timer"
if [[ "$pr" = 920 || "$pr" = 932 || "$pr" = 939 ]]; then
  check_live
  # Read-only diagnostics after successful worker verification. No Tutor launch or credential changes.
  stage_python "$work/idea_metrics.py" --inventory-920 2>/dev/null || echo staging_acceptance_inventory=unavailable
fi
