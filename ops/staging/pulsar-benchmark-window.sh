#!/usr/bin/env bash
# Authorized staging-only benchmark limit; no permanent environment edits.
set -euo pipefail
mode="${1:?open or close}"
case "$mode" in open|close) ;; *) exit 2 ;; esac
[[ "$SSH_HOST" =~ ^[A-Za-z0-9][A-Za-z0-9.-]+$ && -n "$SSH_KEY" ]]
port="${SSH_PORT:-22}"
login="${SSH_USER:-deploy}"
[[ "$port" =~ ^[0-9]{1,5}$ && "$port" -le 65535 ]]
[[ "$login" =~ ^[a-z_][a-z0-9_-]*$ ]]
umask 077
credentials=$(mktemp -d)
trap 'rm -rf -- "$credentials"' EXIT
printf '%s\n' "$SSH_KEY" > "$credentials/key"
unset SSH_KEY
host_entry="$SSH_HOST"
if [[ "$port" != 22 ]]; then host_entry="[$SSH_HOST]:$port"; fi
printf '%s ssh-ed25519 %s\n' "$host_entry" 'AAAAC3NzaC1lZDI1NTE5AAAAIKgaTvt1v6gcdOnT06+zsSBX/O9FQPG6uYGD6A9B2LKv' > "$credentials/known_hosts"
opts=(-F /dev/null -i "$credentials/key" -p "$port" -o UserKnownHostsFile="$credentials/known_hosts" -o StrictHostKeyChecking=yes -o BatchMode=yes -o IdentitiesOnly=yes -o IdentityAgent=none -o ConnectTimeout=10)
if ! ssh "${opts[@]}" "$login@$SSH_HOST" true 2>/dev/null; then login=root; fi
remote_command="sudo -n bash -s -- $mode"
if [[ "$login" == root ]]; then remote_command="bash -s -- $mode"; fi
ssh "${opts[@]}" "$login@$SSH_HOST" "$remote_command" <<'REMOTE'
set -euo pipefail
umask 077
mode="$1"
expected=12f89a0b3c2a74bfa628edb4ad83650f20d6799f
service=gravitas-workspace-staging
config="/etc/$service"
state="/var/lib/$service"
file="$state/pulsar-public-budget.json"
live="/opt/$service/releases/$expected/source/backend"
identity=gq-workspace-stage
dir="/run/systemd/system/$service.service.d"
drop="$dir/99-pulsar-benchmark-12f89a0.conf"
envfile="/run/$service-pulsar-benchmark-12f89a0.env"
restore="/run/$service-pulsar-benchmark-12f89a0-restore.sh"
unit="$service-pulsar-benchmark-12f89a0-revert"
test "$(id -u)" -eq 0
test "$(cat "$config/created-by")" = "$service"
test "$(systemctl show "$service" -p FragmentPath --value)" = "/etc/systemd/system/$service.service"
test "$(systemctl show "$service" -p User --value)" = "$identity"
test "$(systemctl show "$service" -p ProtectSystem --value)" = strict
exec 9>"/run/lock/$service.lock"
flock -w 30 9
status() {
  local pid
  pid=$(systemctl show "$service" -p MainPID --value)
  python3 - "$file" "$pid" "$1" <<'PY'
import fcntl,json,pathlib,sys
from datetime import datetime,timezone
file,pid,expected=sys.argv[1:]
binding=pathlib.Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
assert b"DJANGO_SETTINGS_MODULE=gravitas_backend.workspace_staging_settings" in binding
prefix=b"GQ_STAGING_PULSAR_DAILY_CALLS="
limit=int(next(item[len(prefix):] for item in binding if item.startswith(prefix)))
assert limit==int(expected), ("Unexpected live limit",limit)
with open(file) as f:
    fcntl.flock(f,fcntl.LOCK_SH)
    data=json.load(f)
day=datetime.now(timezone.utc).strftime("%Y-%m-%d")
print("BENCH_BUDGET "+json.dumps(dict(limit=limit,daily=data.get("daily",0) if data.get("day")==day else 0,day=day)))
PY
}
health() {
  for i in $(seq 1 20); do
    if curl --noproxy '*' -fsS --max-time 4 --resolve staging.graviquest.com:443:127.0.0.1 \
      https://staging.graviquest.com/api/health/ 2>/dev/null | python3 -c 'import json,sys; d=json.load(sys.stdin); assert (d["status"],d["database"])==("ok","ok")' 2>/dev/null; then return 0; fi
    sleep 2
  done
  return 1
}
if [[ "$mode" == close ]]; then
  # Restore only our own temporary override; do not touch the persistent env or budget.
  if [[ -f "$restore" && ! -L "$restore" ]]; then
    bash "$restore"
    systemctl stop "$unit.timer" 2>/dev/null || true
    rm -f -- "$restore"
  fi
  test ! -e "$drop" && test ! -L "$drop"
  status 20
  health
  echo BENCH_RESTORE=verified
  exit
fi
test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$live"
test "$(git -C "$live" rev-parse HEAD)" = "$expected"
test "$(realpath "$state")" = "$state"
test -f "$file" && test ! -L "$file"
test "$(stat -c '%u:%a' "$file")" = "$(id -u "$identity"):600"
runtime=$(sed -n 's|^ExecStart=\(/opt/gravitas-workspace-staging/releases/[0-9a-f]\{40\}/venv\)/bin/gunicorn --bind 127\.0\.0\.1:18000 .*|\1|p' "/etc/systemd/system/$service.service")
[[ "$runtime" =~ ^/opt/gravitas-workspace-staging/releases/[0-9a-f]{40}/venv$ ]]
test -x "$runtime/bin/python"
systemd-run --quiet --wait --pipe --collect --unit "$service-benchmark-retrieval-12f89a0" \
  -p User="$identity" -p "EnvironmentFile=$config/application.env" -p "WorkingDirectory=$live" \
  -p MemoryMax=512M -p CPUQuota=75% /bin/bash -eu -c 'export PYTHONPATH="$PWD"; "$1" /usr/local/lib/gravitas-staging/check_target.py; "$1" -m django evaluate_pulsar_public' stage "$runtime/bin/python" |
python3 -c 'import json,sys; d=json.load(sys.stdin); rows=d.pop("cases"); d["source_audit"]=[{k:x.get(k) for k in ("id","expected_source","expected_source_rank")} for x in rows if "expected_source" in x]; print("RETRIEVAL "+json.dumps(d,ensure_ascii=False))'
status 20
for p in "$drop" "$envfile" "$restore"; do test ! -e "$p" && test ! -L "$p"; done
test ! -L "$dir"
install -d -o root -g root -m 0755 "$dir"
cat > "$restore" <<'RESTORE'
#!/bin/bash
set -euo pipefail
service=gravitas-workspace-staging
drop="/run/systemd/system/$service.service.d/99-pulsar-benchmark-12f89a0.conf"
envfile="/run/$service-pulsar-benchmark-12f89a0.env"
test "$(cat "/etc/$service/created-by")" = "$service"
test "$(systemctl show "$service" -p FragmentPath --value)" = "/etc/systemd/system/$service.service"
test ! -L "$drop" && test ! -L "$envfile"
if [[ -f "$drop" ]]; then
  test "$(cat "$drop")" = "$(printf '[Service]\nEnvironmentFile=%s' "$envfile")"
  rm -- "$drop"
  rm -f -- "$envfile"
  systemctl daemon-reload
  systemctl restart "$service"
else
  rm -f -- "$envfile"
fi
RESTORE
chmod 0700 "$restore"
# A host-local one-shot rollback is installed BEFORE enabling the temporary limit.
systemd-run --quiet --on-active=20m --unit="$unit" /bin/bash "$restore"
cleanup_failure() { bash "$restore" || true; }
trap cleanup_failure ERR
printf 'GQ_STAGING_PULSAR_DAILY_CALLS=100\n' > "$envfile"
chmod 0600 "$envfile"
printf '[Service]\nEnvironmentFile=%s\n' "$envfile" > "$drop"
chmod 0644 "$drop"
systemctl daemon-reload
systemctl restart "$service"
health
status 100
test "$(systemctl show "$service" -p ProtectSystem --value)" = strict
systemctl show "$service" -p ReadWritePaths --value | tr ' ' '\n' | grep -Fxq "$file"
trap - ERR
echo BENCH_WINDOW=enabled
REMOTE
