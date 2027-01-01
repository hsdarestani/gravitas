#!/usr/bin/env bash
# Called only by the existing owner-reviewed shared-host installer.
set -Eeuo pipefail
umask 077
trap 'echo "Managed Staging preparation failed at line $LINENO" >&2' ERR
bundle=$(cd "$(dirname "$0")" && pwd)
live=${1:?}
blob=${2:?}
candidate=881b369f555bf1e07d7d08067c1afd82f3d266c5
live_run=${3:?}
[[ "$live" =~ ^[a-f0-9]{40}$ && "$live_run" =~ ^[1-9][0-9]{0,18}$ && "$blob" =~ ^[0-9a-f]{40}$ ]]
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
test ! -L "$operator/release.sh"
echo "16874e3fb34d269d3686e198ad8c15108be9440e37c85639cd2742a821ba940a  $operator/release.sh" | sha256sum -c
# Execute the actual installed prefix (including lock, ingress and live checks)
# in inspect mode. Print only a line number on failure, never shell arguments.
bash -c 'trap "echo operator_prefix_failed_at_line=\$LINENO >&2" ERR; source "$1" inspect "$2" "$2" "$3" pr/890' -- "$operator/release.sh" "$live" "$live_run"
exec 9>/run/lock/gravitas-workspace-staging.lock
flock -w 30 9
test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$previous/backend"
test "$(systemctl show "$service" -p User --value)" = gq-workspace-stage
test "$(git -C "$previous" rev-parse HEAD)" = "$live"
test "$(readlink -f "$base/public-current")" = "$previous"
test ! -L "$config/qa-hold" && test ! -e "$config/qa-hold" || { echo qa_hold_active; exit 1; }
marker=$config/qa-release
if [ -L "$marker" ]; then echo qa_release_symlink; exit 1
elif [ ! -e "$marker" ]; then echo 'failed_predicate=test -f /etc/gravitas-workspace-staging/qa-release (absent)'
elif [ ! -f "$marker" ]; then echo qa_release_not_regular; exit 1
elif [ "$(stat -c '%u:%a' "$marker")" != 0:600 ]; then echo qa_release_owner_or_mode_mismatch; exit 1
elif [ "$(cat "$marker")" != "$live" ]; then echo qa_release_wrong_revision; exit 1
else echo 'Existing release window is valid. Do not overwrite it.'; exit 1
fi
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
patch --batch --forward --fuzz=0 -o "$work/release.sh" "$operator/release.sh" "$bundle/window.patch"
sed -i "s/WORKFLOW_BLOB/$blob/" "$work/release.sh"
bash -n "$work/release.sh"
test ! -e "$operator/window.py" && test ! -L "$operator/window.py" || exit 1
# Exact, additive PR 890 prerequisite. Never invoke candidate code as root.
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
install -m 0644 "$bundle/idea_migrations.py" "$work/idea_migrations.py"
stage_python() {
  systemd-run --quiet --wait --pipe --collect -p User=gq-workspace-stage \
    -p "EnvironmentFile=$config/application.env" -p "WorkingDirectory=$work/backend" \
    -p "Environment=PYTHONPATH=$work/backend" -p MemoryMax=512M -p CPUQuota=75% \
    -p NoNewPrivileges=yes -p ProtectSystem=strict -p PrivateTmp=yes "$runtime/bin/python" "$@"
}
stage_python "$operator/check_target.py"
stage_python -m django check
stage_python "$work/idea_migrations.py" plan
db=$service-postgres
test "$(docker inspect --format '{{(index (index .NetworkSettings.Ports "5432/tcp") 0).HostIp}}:{{(index (index .NetworkSettings.Ports "5432/tcp") 0).HostPort}}' "$db")" = '127.0.0.1:15432'
test "$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql"}}{{.Source}}{{end}}{{end}}' "$db")" = "$state/postgres"
archive=/var/backups/$service
test ! -L "$archive"
install -d -m 0700 -o root -g root "$archive"
backup=$(mktemp -d "$archive/idea-890.XXXXXXXX")
cp -p "$operator/release.sh" "$backup/release.sh"
docker exec "$db" nice -n 15 pg_dump --lock-wait-timeout=4000 -U postgres -Fc gravitas_workspace_staging > "$backup/stage.dump"
docker exec -i "$db" pg_restore --list < "$backup/stage.dump" > "$backup/contents"
grep -q 'TABLE DATA public django_migrations ' "$backup/contents"
docker exec -i "$db" pg_restore --exit-on-error --file=/dev/null < "$backup/stage.dump"
(cd "$backup" && sha256sum stage.dump release.sh > SHA256SUMS && sha256sum -c SHA256SUMS)
echo "staging_backup=$backup"
stage_python "$work/idea_migrations.py" apply
stage_python -m django migrate --check
test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$previous/backend"
test ! -e "$marker" && test ! -L "$marker" || exit 1
test ! -e "$config/qa-hold" && test ! -L "$config/qa-hold" || exit 1
install -m 0755 -o root -g root "$work/release.sh" "$operator/.release-890.new"
install -m 0644 -o root -g root "$bundle/window.py" "$operator/window.py"
mv -fT "$operator/.release-890.new" "$operator/release.sh"
echo "managed_window_installed=$blob staging_unchanged=$live"
