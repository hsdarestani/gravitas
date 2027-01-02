#!/usr/bin/env bash
# Called only by the existing owner-reviewed shared-host installer.
set -Eeuo pipefail
umask 077
# Parse the complete SSH input before invoking tools that can consume stdin.
enable_talk() {
trap 'echo "Staging Talk setup failed at line $LINENO" >&2' ERR
run=$1
[[ "$run" =~ ^[0-9]{1,20}$ ]]
live=2ead50d656c1de07f38f5dba4ef30909f6f657aa
live_run=53267152700
test "$(id -u)" = 0
service=gravitas-workspace-staging
operator=/usr/local/lib/gravitas-staging
config=/etc/$service
state=/var/lib/$service
base=/opt/$service
previous=$base/releases/$live/source
unit=/etc/systemd/system/$service.service
for dir in "$operator" "$config" "$base" "$state"; do
  test "$(realpath "$dir")" = "$dir"
  test "$(stat -c %u "$dir")" = 0
  perm=$(stat -c %a "$dir")
  (( (8#$perm & 0022) == 0 ))
done
exec 9>/run/lock/gravitas-workspace-staging.lock
flock -w 30 9
test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$previous/backend"
test "$(systemctl show "$service" -p User --value)" = gq-workspace-stage
test "$(git -C "$previous" rev-parse HEAD)" = "$live"
test "$(readlink -f "$base/public-current")" = "$previous"
test ! -L "$config/qa-hold" && test ! -e "$config/qa-hold" || { echo qa_hold_active; exit 1; }
marker=$config/qa-release
test ! -L "$marker" && test ! -e "$marker" || exit 1
systemctl is-active --quiet "$service"
python3 -I - "$config/deployments/$live.json" "$config/deployments/run-$live_run.json" "$state/release.json" "$live" "$live_run" <<'PY'
import json, sys
from pathlib import Path
live, run = sys.argv[-2:]
receipts = []
for name in sys.argv[1:-2]:
    f = Path(name)
    if f.resolve() != f or not f.is_file() or f.stat().st_uid or f.stat().st_mode & 0o022:
        raise SystemExit('Unsafe receipt')
    d = json.loads(f.read_text())
    receipts.append(d)
    if (d['status'], d['revision'], str(d['run_id']), d['ref'], d['operation']) != (
            'healthy', live, run, 'release/consolidated-staging', 'deploy'):
        raise SystemExit('Stale healthy receipt')
if any(r != receipts[0] for r in receipts):
    raise SystemExit('Conflicting Staging receipts')
print('verified_staging_receipts=' + run)
PY
runtime=$(sed -n 's|^ExecStart=\(/opt/gravitas-workspace-staging/releases/[0-9a-f]\{40\}/venv\)/bin/gunicorn .*|\1|p' "$unit")
[[ "$runtime" =~ ^/opt/gravitas-workspace-staging/releases/[0-9a-f]{40}/venv$ ]]
cloud=$service-nextcloud
test "$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/var/www/html"}}{{.Source}}{{end}}{{end}}' "$cloud")" = "$state/nextcloud"
test "$(realpath "$state/nextcloud")" = "$state/nextcloud"
test "$(docker port "$cloud" 80/tcp)" = 127.0.0.1:18081
db=$service-postgres
test "$(docker port "$db" 5432/tcp)" = 127.0.0.1:15432
test "$(realpath "$state/postgres")" = "$state/postgres"
test "$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql"}}{{.Source}}{{end}}{{end}}' "$db")" = "$state/postgres"
# Refuse a host-network container or a second app/config/data mount outside Staging.
docker inspect --format '{{json .Mounts}}' "$cloud" | python3 -I -c '
import json,sys
root="/var/lib/gravitas-workspace-staging/nextcloud"
if any(m["Destination"].startswith("/var/www/html/") and not m["Source"].startswith(root+"/")
       for m in json.load(sys.stdin)): sys.exit("non-Staging mount")'
test "$(docker inspect -f '{{.HostConfig.NetworkMode}}' "$cloud")" != host
occ() { docker exec -u www-data "$cloud" php occ "$@" 2>/dev/null; }
test "$(occ config:system:get dbtype)" = pgsql
test "$(occ config:system:get dbname)" = workspace_staging_nextcloud
test "$(occ config:system:get dbuser)" = workspace_staging_nextcloud
test "$(occ config:system:get datadirectory)" = /var/www/html/data
dbhost=$(occ config:system:get dbhost)
ip=$(docker exec -u www-data "$cloud" php -r 'echo gethostbyname(explode(":", $argv[1])[0]);' "$dbhost")
[[ "$ip" =~ ^[0-9.]+$ ]]
docker inspect -f '{{range .NetworkSettings.Networks}}{{println .IPAddress}}{{end}}' "$db" | grep -Fxq "$ip"
test "$(docker exec "$db" psql -XqtA -U postgres -d postgres -v ON_ERROR_STOP=1 -c "
  SELECT count(*) FROM pg_database d JOIN pg_roles r ON d.datdba=r.oid
  WHERE (d.datname,d.datname=r.rolname,r.rolsuper) IN
      (('gravitas_workspace_staging',true,false),('workspace_staging_nextcloud',true,false));")" = 2
echo staging_mounts_ports_and_databases_verified
health() {
  test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$previous/backend"
  test "$(readlink -f "$base/public-current")" = "$previous"
  curl --noproxy '*' -fsS --max-time 10 --resolve staging.graviquest.com:443:127.0.0.1 https://staging.graviquest.com/api/health/ |
    python3 -I -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d.get("status")==d.get("database")=="ok" else 1)'
  occ status --output=json | python3 -I -c '
import json, sys
d=json.load(sys.stdin)
if not (d["installed"] and not d["maintenance"] and not d["needsDbUpgrade"]
        and d["version"]=="34.0.5.1"): sys.exit("Nextcloud state changed")
print("nextcloud_core=34.0.5.1")'
}
resources() {
  awk '$1=="MemAvailable:" {print "available_kib=" $2; ok=($2>=2560000)} END{exit !ok}' /proc/meminfo
  awk '{print "one_minute_load=" $1; exit ($1 >= 2.5)}' /proc/loadavg
  for dest in "$state" /var/backups; do
    df -Pk "$dest" | awk 'NR==2 {print "disk_free_kib=" $4; exit ($4<20971520)}'
  done
  docker stats --no-stream --format 'staging_cloud_cpu={{.CPUPerc}} staging_cloud_memory={{.MemUsage}}' "$cloud"
  docker exec "$cloud" sh -ec '
    used=$(cat /sys/fs/cgroup/memory.current)
    cache=$(grep "^inactive_file " /sys/fs/cgroup/memory.stat | cut -d" " -f2)
    cap=$(cat /sys/fs/cgroup/memory.max)
    case "$cap" in max|"") exit 1;; esac
    free=$((cap-used+cache))
    echo "cloud_headroom_bytes=$free"
    test "$free" -ge 134217728'
  test "$(docker inspect -f '{{.State.OOMKilled}}:{{.RestartCount}}' "$cloud")" = "false:$restarts"
}
restarts=$(docker inspect -f '{{.RestartCount}}' "$cloud")
health
resources
# No custom store, pre-existing Talk files, disabled installation or forced compatibility.
store=$(occ config:system:get appstoreurl --default-value=https://apps.nextcloud.com/api/v1)
test "$store" = https://apps.nextcloud.com/api/v1
occ app:list --output=json | python3 -I -c '
import json, sys
d=json.load(sys.stdin)
if "spreed" in d["enabled"] or "spreed" in d["disabled"]: sys.exit("Talk already present")'
docker exec "$cloud" sh -ec 'for d in apps custom_apps; do test ! -e "$d/spreed" && test ! -L "$d/spreed"; done'
archive=/var/backups/$service
test "$(realpath "$archive")" = "$archive"
test "$(stat -c %u:%a "$archive")" = 0:700
backup=$(mktemp -d "$archive/talk-$run.XXXXXXXX")
occ app:list --output=json > "$backup/apps.json"
for database in workspace_staging_nextcloud gravitas_workspace_staging; do
  docker exec "$db" nice -n 15 pg_dump --lock-wait-timeout=4000 -U postgres -Fc "$database" > "$backup/$database.dump"
  docker exec -i "$db" pg_restore --exit-on-error --file=/dev/null < "$backup/$database.dump"
done
snapshot_kib=$(du -sk --apparent-size "$state/nextcloud/data" "$state/nextcloud/config" "$state/nextcloud/custom_apps" | awk '{n+=$1} END{print n}')
test "$(df -Pk "$backup" | awk 'NR==2 {print $4}')" -gt "$((snapshot_kib + 20971520))"
ionice -c 3 nice -n 15 tar -czf "$backup/cloud.tar.gz" --one-file-system \
  --exclude='./data/nextcloud.log*' --exclude='./data/audit.log*' --exclude='./data/updater.log*' \
  -C "$state/nextcloud" ./config ./data ./custom_apps
tar -tzf "$backup/cloud.tar.gz" > "$backup/contents"
grep -Fxq './config/config.php' "$backup/contents"
(cd "$backup"; sha256sum *.dump cloud.tar.gz apps.json > SHA256SUMS; sha256sum -c --quiet SHA256SUMS)
echo "verified_root_backup=$backup"
test ! -e "$marker" && test ! -L "$marker" && test ! -e "$config/qa-hold" && test ! -L "$config/qa-hold"
health
# Failure containment never removes Talk data or restores over concurrent writes.
rollback() {
  rc=$?
  trap - EXIT
  if ((rc != 0)); then
    echo 'Rolling back Staging Talk enablement only'
    occ app:disable spreed >/dev/null || echo 'Review Staging enablement manually'
    health || echo 'Staging health requires review'
  fi
  exit "$rc"
}
trap rollback EXIT
occ app:install --keep-disabled spreed > "$backup/install.log"
docker exec -u www-data "$cloud" php -r '
  $a=simplexml_load_file("/var/www/html/custom_apps/spreed/appinfo/info.xml");
  if (!$a || (string)$a->id !== "spreed" || !preg_match("/^24[.][0-9]+[.][0-9]+$/D",(string)$a->version)) exit(1);
  echo "official_talk_version=".$a->version.PHP_EOL;'
occ integrity:check-app spreed > "$backup/integrity.log"
echo signed_staging_talk_integrity_verified
occ app:enable spreed > "$backup/enable.log"
occ app:list --output=json > "$backup/after.json"
python3 -I - "$backup" <<'PY'
import json,re,sys
from pathlib import Path
p=Path(sys.argv[1])
before=json.loads((p/'apps.json').read_text())
after=json.loads((p/'after.json').read_text())
version=after['enabled'].pop('spreed')
if not re.fullmatch(r'24\.\d+\.\d+',version) or before!=after:
    sys.exit('unexpected application inventory difference')
print('enabled_spreed='+version)
PY
health
resources
# Feed only test credentials over the SSH input stream to the unprivileged process.
# The reviewed QA module is embedded by the runner, never loaded out of the checkout as root.
qa=$(cat <<'QA_PY'
__QA_PYTHON__
QA_PY
)
systemd-run --quiet --wait --pipe --collect -p User=gq-workspace-stage \
  -p "EnvironmentFile=$config/application.env" -p "WorkingDirectory=$previous/backend" \
  -p "Environment=PYTHONPATH=$previous/backend" -p MemoryMax=512M -p CPUQuota=75% \
  -p NoNewPrivileges=yes -p ProtectSystem=strict -p PrivateTmp=yes \
  "$runtime/bin/python" -B -u -c "$qa" "$run" 2>/dev/null
health
resources
trap - EXIT
echo "staging_talk_verified=$live"
}
enable_talk "$@"
