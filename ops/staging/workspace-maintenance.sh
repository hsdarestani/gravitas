#!/usr/bin/env bash
# The installed release dispatcher calls this with its staging lock held.
set -euo pipefail
umask 077
mode=$1 revision=$2 run=$3 backend=$4 python=$5
service=gravitas-workspace-staging
worker=$service-team-folders
config=/etc/$service
state=/var/lib/$service
installed=/usr/local/lib/gravitas-staging
cloud=$service-nextcloud
db=$service-postgres
domain=staging.graviquest.com
test "$(id -u)" = 0
test "$(cat "$config/created-by")" = "$service"
test "$(readlink /proc/self/fd/9)" = /run/lock/gravitas-workspace-staging.lock
flock -n 9
[[ "$revision" =~ ^[0-9a-f]{40}$ && "$run" =~ ^[1-9][0-9]{0,19}$ ]]
test "$backend" = "/opt/$service/releases/$revision/source/backend"
test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$backend"
test "$(git -C "$backend" rev-parse HEAD)" = "$revision"
[[ "$python" =~ ^/opt/gravitas-workspace-staging/releases/[0-9a-f]{40}/venv/bin/python$ ]]
test "$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/var/www/html"}}{{.Source}}{{end}}{{end}}' "$cloud")" = "$state/nextcloud"
test "$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql"}}{{.Source}}{{end}}{{end}}' "$db")" = "$state/postgres"
case "$mode" in cleanup-inventory|cleanup-apply) ;; *) exit 2 ;; esac

install -d -m 0700 -o root -g root "$config/maintenance"
report=$(mktemp -d "$config/maintenance/$run-XXXXXX")
printf 'staging_report=%s\n' "$report"
exec 2>"$report/errors.log"

django() {
  systemd-run --quiet --wait --pipe --collect -p User=gq-workspace-stage \
    -p "EnvironmentFile=$config/application.env" -p "WorkingDirectory=$backend" \
    -p "Environment=PYTHONPATH=$backend" -p MemoryMax=384M -p CPUQuota=50% -p TimeoutStartSec=12min \
    "$python" "$installed/$1.py" "${@:2}"
}
inventory() {
  django workspace-cleanup-inventory > "$report/$1-django.json"
  docker exec -i "$db" psql -XqtA -U postgres -d workspace_staging_nextcloud -v ON_ERROR_STOP=1 > "$report/$1-nextcloud.txt" <<'SQL'
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout = '15s';
SELECT format('SELECT %L, count(*) FROM %I.%I;', tablename, schemaname, tablename)
FROM pg_tables WHERE schemaname = 'public' AND left(tablename, 3) = 'oc_' ORDER BY tablename
\gexec
COMMIT;
SQL
}
health() {
  local route
  for route in /api/health/ /nextcloud/status.php; do
    curl --noproxy '*' -fsS --max-time 8 --resolve "$domain:443:127.0.0.1" "https://$domain$route" |
      python3 -c 'import json,sys; d=json.load(sys.stdin); assert (d.get("status")==d.get("database")=="ok") if sys.argv[1]=="/api/health/" else (d.get("installed") is True and d.get("maintenance") is False)' "$route"
  done
}
health
inventory before
if [ "$mode" = cleanup-inventory ]; then
  if [ -f "$config/cleanup-candidates.json" ]; then
    test ! -L "$config/cleanup-candidates.json"
    test "$(stat -c '%u:%a' "$config/cleanup-candidates.json")" = '0:600'
    django workspace-cleanup-apply inspect "$revision" < "$config/cleanup-candidates.json" > "$report/review.json"
  fi
  printf 'staging_live_revision=%s\n' "$revision"
  exit 0
fi

marker=$config/qa-release
manifest=$config/cleanup-manifest.json
for file in "$marker" "$manifest"; do
  test -f "$file" && test ! -L "$file"
  test "$(stat -c '%u:%a' "$file")" = '0:600'
done
test "$(cat "$marker")" = "$revision"
install -m 0600 "$manifest" "$report/manifest.json"
worker_active=0 cloud_paused=0 app_stopped=0
if systemctl is-active --quiet "$worker.timer"; then worker_active=1; fi
resume() {
  local code=$?
  trap - EXIT
  if [ "$cloud_paused" = 1 ]; then docker unpause "$cloud" >/dev/null || code=1; fi
  if [ "$app_stopped" = 1 ]; then systemctl start "$service" || code=1; fi
  if [ "$worker_active" = 1 ]; then systemctl start "$worker.timer" || code=1; fi
  exit "$code"
}
trap resume EXIT
trap 'exit 143' TERM HUP INT
systemctl stop "$worker.timer" "$worker.service"
app_stopped=1
systemctl stop "$service"
inventory before
django workspace-cleanup-apply validate "$revision" < "$report/manifest.json" > "$report/validated.json"
docker pause "$cloud" >/dev/null
cloud_paused=1
"$installed/host-maintenance.sh" cleanup-checkpoint "$revision" > "$report/checkpoint.log"
docker unpause "$cloud" >/dev/null
cloud_paused=0
grep -Ex 'staging_checkpoint=[0-9]{8}T[0-9]{6}-[a-f0-9]{40}' "$report/checkpoint.log"
mv -T -- "$marker" "$report/consumed-qa-release"
django workspace-cleanup-apply apply "$revision" < "$report/manifest.json" > "$report/deletion.json"
inventory after
systemctl start "$service"
app_stopped=0
if [ "$worker_active" = 1 ]; then systemctl start "$worker.timer"; worker_active=0; fi
health
printf 'staging_live_revision=%s\n' "$revision"
