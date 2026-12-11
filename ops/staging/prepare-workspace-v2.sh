#!/usr/bin/env bash
# This protected operator action stages files and applies additive SQL. The ordinary release job switches services.
set -euo pipefail
umask 077
run_id=${1:?Expected the protected Actions run ID}
bundle=${2:?Expected the reviewed workflow bundle}
[[ "$run_id" =~ ^[1-9][0-9]{0,19}$ ]]
candidate=7ee9aa05efc2e73f197fc8cdcefe6bf074a1c58b
current=e1755b78bbdf287004d83393a27a318b5825d89c
service=gravitas-workspace-staging
identity=gq-workspace-stage
config=/etc/$service
base=/opt/$service
state=/var/lib/$service
previous=$base/releases/$current/source/backend
prepared=$base/releases/$candidate
source=$prepared/source
runtime=$prepared/venv
operator=/usr/local/lib/gravitas-staging
old_release_digest=e104a9e46bc5c68f814d7561c679463eb86d70cd5c0b1b79e9c26561daa97372
unit=/etc/systemd/system/$service.service
marker=$config/qa-release
postgres=$service-postgres

test "$(id -u)" = 0
test "$(cat "$config/created-by")" = "$service"
test "$(systemctl show "$service" -p FragmentPath --value)" = "$unit"
test "$(systemctl show "$service" -p User --value)" = "$identity"
test "$(readlink "/etc/nginx/sites-enabled/$service")" = "/etc/nginx/sites-available/$service"
systemctl is-active --quiet "$service"
"$operator/release.sh" inspect "$current" "$current" "$run_id" ops/staging-release-control

exec 9>"/run/lock/$service.lock"
flock -n 9
test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$previous"
test "$(git -C "$previous" rev-parse HEAD)" = "$current"
old_runtime=$(sed -n 's|^ExecStart=\(/opt/gravitas-workspace-staging/releases/[0-9a-f]\{40\}/venv\)/bin/gunicorn --bind 127\.0\.0\.1:18000 .*|\1|p' "$unit")
[[ "$old_runtime" =~ ^/opt/gravitas-workspace-staging/releases/[0-9a-f]{40}/venv$ ]]
test -d "$old_runtime" && test ! -L "$old_runtime" && test "$(stat -c '%u' "$old_runtime")" = 0
old_runtime_permissions=$(stat -c '%a' "$old_runtime")
(( (8#$old_runtime_permissions & 0022) == 0 ))
test -x "$old_runtime/bin/python" && test -x "$old_runtime/bin/gunicorn"
test ! -L "$marker"
if [ -e "$marker" ]; then
  test -f "$marker" && test "$(stat -c '%u:%a' "$marker")" = '0:600'
  test "$(cat "$marker")" = "$current"
fi
installed_digest=$(sha256sum "$operator/release.sh" | cut -d' ' -f1)
new_release_digest=$(sha256sum "$bundle/release.sh" | cut -d' ' -f1)
[[ "$installed_digest" == "$old_release_digest" || "$installed_digest" == "$new_release_digest" ]]
test "$(stat -c '%u:%a' "$operator/release.sh")" = '0:755'

test "$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql"}}{{.Source}}{{end}}{{end}}' "$postgres")" = "$state/postgres"
test "$(docker inspect --format '{{(index (index .NetworkSettings.Ports "5432/tcp") 0).HostIp}}:{{(index (index .NetworkSettings.Ports "5432/tcp") 0).HostPort}}' "$postgres")" = '127.0.0.1:15432'

install -d -m 0755 -o root -g root "$prepared"
test ! -L "$prepared" && test ! -L "$source" && test ! -L "$runtime"
if [ ! -e "$source/.git" ]; then
  git init -q "$source"
  git -C "$source" fetch --no-tags --depth=1 https://github.com/hsdarestani/gravitas.git "$candidate"
  git -C "$source" checkout --detach -q FETCH_HEAD
fi
test "$(git -C "$source" rev-parse HEAD)" = "$candidate"
git -C "$source" diff --quiet HEAD --
if git -C "$source" ls-tree -r HEAD | awk '$1 == 120000 || $1 == 160000 {invalid = 1} END {exit !invalid}'; then
  echo 'Candidate contains unsupported symlinks or submodules' >&2
  exit 1
fi
chmod -R a+rX "$source"
install -m 0644 -o root -g root "$bundle/workspace-v2-schema.py" "$prepared/verify-schema.py"
runtime_group=$(id -gn "$identity")
if [ ! -e "$runtime" ]; then
  install -d -m 0750 -o "$identity" -g "$runtime_group" "$runtime"
fi
test -d "$runtime" && test "$(realpath -e "$runtime")" = "$runtime"
mount_targets=$(findmnt -rn -o TARGET)
if awk -v path="$runtime" '$0 == path || index($0, path "/") == 1 { found = 1 } END { exit !found }' <<< "$mount_targets"; then
  echo 'Unexpected mount inside the candidate runtime' >&2
  exit 1
fi
runtime_owner=$(stat -c %u "$runtime")
[[ "$runtime_owner" == 0 || "$runtime_owner" == "$(id -u "$identity")" ]]
if [ "$runtime_owner" != 0 ]; then
  # Apply a runtime-specific umask in this subprocess. The operator's private
  # backup, receipt and credential permissions are inherited elsewhere.
  runuser -u "$identity" -- /bin/bash -eu -c '
    umask 027
    if [ ! -x "$1/bin/python" ]; then
      "$2" -m venv --copies "$1"
    fi
    "$1/bin/python" -m pip --disable-pip-version-check --quiet install --only-binary=:all: -r "$3"
  ' staging "$runtime" "$old_runtime/bin/python" "$source/backend/requirements.txt"
fi

# Also normalize a root-owned venv from an interrupted preparation. Do not
# follow venv symlinks or change anything outside this one candidate directory.
test -f "$runtime/bin/python" && test ! -L "$runtime/bin/python"
find -P "$runtime" -xdev -exec chown -h -- "root:$runtime_group" {} +
find -P "$runtime" -xdev -type d -exec chmod 0750 {} +
find -P "$runtime" -xdev -type f -exec chmod u+rw,u-s,g+rX,g-w,g-s,o-rwx {} +

namei -l "$runtime/bin/python"
test -z "$(find -P "$runtime" -xdev \( -type d -o -type f \) \( ! -user root -o -perm /6022 \) -print -quit)"
for path in "$runtime" "$runtime/bin" "$runtime/bin/python" "$runtime/bin/gunicorn"; do
  runuser -u "$identity" -- test -x "$path"
  runuser -u "$identity" -- test ! -w "$path"
done
runuser -u "$identity" -- "$runtime/bin/python" -m pip --disable-pip-version-check check
runuser -u "$identity" -- "$runtime/bin/python" -c 'import icalendar, openpyxl, gunicorn'
printf 'staging_runtime_permissions=owner_root_service_read_execute\n'

# Reuse Django's stage target guard for every schema operation. No production service is queried.
schema() {
  systemd-run --quiet --wait --pipe --collect -p "User=$identity" \
    -p "EnvironmentFile=$config/application.env" -p "WorkingDirectory=$source/backend" \
    -p MemoryMax=512M -p CPUQuota=75% /bin/bash -eu -c '
      export PYTHONPATH="$PWD"
      "$1" "$2"
      "$1" "$3" "$4"
    ' staging "$runtime/bin/python" "$operator/check_target.py" "$prepared/verify-schema.py" "$1"
}
schema_state=$(schema plan)
printf '%s\n' "$schema_state"
backup_root=/var/backups/$service
install -d -m 0700 -o root -g root "$backup_root"
backup=$(mktemp -d "$backup_root/workspace-v2-$run_id.XXXXXX")
if ! grep -Fxq 'staging_reviewed_migration_plan=already_applied' <<< "$schema_state"; then
  docker exec "$postgres" nice -n 15 pg_dump --lock-wait-timeout=5000 -U postgres -Fc gravitas_workspace_staging > "$backup/database.dump"
  test -s "$backup/database.dump"
  docker exec -i "$postgres" pg_restore --list < "$backup/database.dump" > "$backup/database.contents"
  grep -q 'TABLE public django_migrations' "$backup/database.contents"
  sha256sum "$backup/database.dump" > "$backup/SHA256SUMS"
  printf 'staging_schema_backup=verified\n'
  schema apply
  schema plan
fi

root_receipt() {
  local target=$1 requirement=$2 python_home=$3 pending
  pending=$(mktemp "$(dirname "$target")/.receipt.XXXXXX")
  printf '%s %s\n' "$(sha256sum "$requirement" | cut -d' ' -f1)" "$python_home" > "$pending"
  install -m 0600 -o root -g root "$pending" "$target.new"
  mv -T -- "$target.new" "$target"
  rm -f -- "$pending"
}
install -d -m 0700 -o root -g root "$config/prepared-runtimes"
root_receipt "$config/prepared-runtimes/$current" "$previous/requirements.txt" "$old_runtime"
root_receipt "$config/prepared-runtimes/$candidate" "$source/backend/requirements.txt" "$runtime"
cp -- "$operator/release.sh" "$backup/operator-release.sh"
install -m 0755 -o root -g root "$bundle/release.sh" "$operator/release.sh.$run_id"
mv -T -- "$operator/release.sh.$run_id" "$operator/release.sh"

test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$previous"
curl --noproxy '*' -fsS --max-time 8 --resolve staging.graviquest.com:443:127.0.0.1 \
  https://staging.graviquest.com/api/health/ | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["status"] == d["database"] == "ok"'
if [ ! -e "$marker" ]; then
  pending=$(mktemp "$config/.qa-release.XXXXXX")
  printf '%s\n' "$current" > "$pending"
  chmod 0600 "$pending"
  mv -T -- "$pending" "$marker"
fi
test "$(cat "$marker")" = "$current"
printf 'staging_prepared_revision=%s\nstaging_qa_released_revision=%s\n' "$candidate" "$current"
