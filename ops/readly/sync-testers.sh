#!/bin/bash
# Apply only the reviewed, protected Readly allowlist to the existing pilot.
set -Eeuo pipefail
umask 077
bundle="$1"
root=/var/lib/readly-pilot
etc=/etc/readly-pilot
allowlist="$etc/access/github-users"
[[ "$(id -u)" == 0 ]]
[[ "$(cat "$root/created-by")" == readly-pilot-v1 ]]
[[ "$(cat "$etc/created-by")" == readly-pilot-v1 ]]
[[ -f "$allowlist" && ! -L "$allowlist" ]]
port=$(cat "$etc/loopback-port")
[[ "$port" =~ ^1808[1-9]$ ]]
exec 9>/run/lock/readly-pilot.lock
flock -n 9

new_ids=$(cat "$bundle/github-users")
[[ "$new_ids" =~ ^[1-9][0-9]{0,18}(,[1-9][0-9]{0,18}){0,99}$ ]]
if cmp -s "$bundle/github-users" "$allowlist"; then
  echo 'Readly approved tester list already matches.'
  exit 0
fi
previous=$(mktemp "$etc/access/github-users.old.XXXXXX")
new=$(mktemp "$etc/access/github-users.new.XXXXXX")
cp -p "$allowlist" "$previous"
trap 'rm -f -- "$previous" "$new"' EXIT
restore_allowlist() {
  result=$?
  trap - ERR
  if ! mv -fT -- "$previous" "$allowlist"; then
    trap - EXIT
    echo "Readly allowlist restoration failed. Previous list retained at $previous." >&2
    exit "$result"
  fi
  systemctl restart readly-pilot-web.service || echo "Readly restart failed after restoring the list." >&2
  exit "$result"
}
install -o root -g 10001 -m 0640 "$bundle/github-users" "$new"
mv -fT -- "$new" "$allowlist"
trap restore_allowlist ERR
systemctl restart readly-pilot-web.service
for attempt in {1..30}; do
  if curl -fsS --max-time 3 -H 'Host: readly.graviquest.com' \
    "http://127.0.0.1:$port/readyz" >/dev/null; then break; fi
  sleep 2
done
curl -fsS --max-time 5 -H 'Host: readly.graviquest.com' "http://127.0.0.1:$port/readyz"
trap - ERR
echo READLY_TESTERS_SYNCHRONIZED
