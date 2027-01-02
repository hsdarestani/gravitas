#!/usr/bin/env bash
# Called only by the existing owner-reviewed shared-host installer.
set -Eeuo pipefail
umask 077
# Parse the complete SSH input before invoking tools that can consume stdin.
prepare_calendar() {
trap 'echo "Managed Staging preparation failed at line $LINENO" >&2' ERR
live=d2cf5c7a3ec49a9613eab4f8343321cdf7b0c303
live_run=53151101337
candidate=265601981dafa568fd3057599d55a2af1bc7a442
test "$(id -u)" = 0
service=gravitas-workspace-staging
operator=/usr/local/lib/gravitas-staging
config=/etc/$service
state=/var/lib/$service
base=/opt/$service
previous=$base/releases/$live/source
unit=/etc/systemd/system/$service.service
for dir in "$operator" "$config" "$base"; do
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
work=$(mktemp -d "$base/.managed.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
git init -q "$work/repo"
git -C "$work/repo" fetch --no-tags --depth=1 https://github.com/hsdarestani/gravitas.git "$candidate"
test "$(git -C "$work/repo" rev-parse FETCH_HEAD)" = "$candidate"
if git -C "$work/repo" ls-tree -r FETCH_HEAD | awk '$1 == 120000 || $1 == 160000 {bad=1} END{exit !bad}'; then exit 1; fi
git -C "$work/repo" archive FETCH_HEAD backend | tar -xf - -C "$work"
cmp "$previous/backend/requirements.txt" "$work/backend/requirements.txt"
runtime=$(sed -n 's|^ExecStart=\(/opt/gravitas-workspace-staging/releases/[0-9a-f]\{40\}/venv\)/bin/gunicorn .*|\1|p' "$unit")
[[ "$runtime" =~ ^/opt/gravitas-workspace-staging/releases/[0-9a-f]{40}/venv$ ]]
chmod 0711 "$work"
chmod -R a+rX "$work/backend"
echo "1892dd615c8cc14ee75a7b797cb3464d4fcd608b1fe3281c7183d8b2b632a579  $work/backend/core/migrations/0155_studio_shared_calendars.py" | sha256sum -c
cat > "$work/prepare_calendar.py" <<'PYTHON'
import sys

import django
from django.conf import settings
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor

django.setup()
db = connection.settings_dict
if (not settings.GRAVIQUEST_STAGING or settings.MIGRATION_MODULES.get('core') != 'core.staging_migrations'
        or (db['NAME'], db['USER'], db['HOST'], str(db['PORT'])) !=
        ('gravitas_workspace_staging', 'gravitas_workspace_staging', '127.0.0.1', '15432')):
    raise SystemExit('Unexpected migration target')
with transaction.atomic():
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL lock_timeout = '4s'")
        cursor.execute("SET LOCAL statement_timeout = '60s'")
        executor = MigrationExecutor(connection)
        executor.loader.check_consistent_history(connection)
        targets = executor.loader.graph.leaf_nodes()
        plan = executor.migration_plan(targets)
        steps = [(m.app_label, m.name, reverse) for m, reverse in plan]
        print('Staging migration plan', steps, flush=True)
        if steps != [('core', '0155_studio_shared_calendars', False)] or not plan[0][0].atomic:
            raise SystemExit('Expected only the forward calendar migration')
        if sys.argv[1] == 'apply':
            executor.migrate(targets, plan=plan)
            # Old Staging processes omit this column on insert until the code switch.
            cursor.execute("ALTER TABLE core_workspaceprofile ALTER COLUMN studio_calendars SET DEFAULT '[]'::jsonb")
            cursor.execute("SELECT count(*) FROM core_workspaceprofile WHERE studio_calendars IS DISTINCT FROM '[]'::jsonb")
            if cursor.fetchone()[0]:
                raise SystemExit('Unexpected calendar data, rolling back')
PYTHON
chmod 0644 "$work/prepare_calendar.py"
stage_python() {
  systemd-run --quiet --wait --pipe --collect -p User=gq-workspace-stage \
    -p "EnvironmentFile=$config/application.env" -p "WorkingDirectory=$work/backend" \
    -p "Environment=PYTHONPATH=$work/backend" -p MemoryMax=512M -p CPUQuota=75% \
    -p NoNewPrivileges=yes -p ProtectSystem=strict -p PrivateTmp=yes "$runtime/bin/python" "$@"
}
stage_python "$operator/check_target.py"
stage_python "$work/prepare_calendar.py" plan
db=$service-postgres
test "$(docker inspect --format '{{(index (index .NetworkSettings.Ports "5432/tcp") 0).HostIp}}:{{(index (index .NetworkSettings.Ports "5432/tcp") 0).HostPort}}' "$db")" = '127.0.0.1:15432'
test "$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql"}}{{.Source}}{{end}}{{end}}' "$db")" = "$state/postgres"
archive=/var/backups/$service
test ! -L "$archive"
install -d -m 0700 -o root -g root "$archive"
backup=$(mktemp -d "$archive/calendar-0155.XXXXXXXX")
docker exec "$db" nice -n 15 pg_dump --lock-wait-timeout=4000 -U postgres -Fc gravitas_workspace_staging > "$backup/stage.dump"
docker exec -i "$db" pg_restore --list < "$backup/stage.dump" > "$backup/contents"
grep -q 'TABLE DATA public django_migrations ' "$backup/contents"
docker exec -i "$db" pg_restore --exit-on-error --file=/dev/null < "$backup/stage.dump"
(cd "$backup" && sha256sum stage.dump > SHA256SUMS && sha256sum -c SHA256SUMS)
echo "staging_backup=$backup"
test ! -L "$config/qa-hold" && test ! -e "$config/qa-hold" || exit 1
test ! -L "$marker" && test ! -e "$marker" || exit 1
test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$previous/backend"
stage_python "$work/prepare_calendar.py" apply
stage_python -m django migrate --check
curl --noproxy '*' -fsS --max-time 10 --resolve staging.graviquest.com:443:127.0.0.1 https://staging.graviquest.com/api/health/ |
  python3 -I -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d.get("status")==d.get("database")=="ok" else 1)'
echo "staging_schema_prepared=$candidate"
}
prepare_calendar </dev/null
