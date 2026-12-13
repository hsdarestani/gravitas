#!/usr/bin/env bash
# Invoked once by the approved stage-only rollout.
set -euo pipefail
umask 077
expected=$1
run=$2
base_digest=$3
new_digest=$4
route_patch=$5
[[ "$expected" == 5e4b8b7c7b37a462dacf5fa6c3008d29c3c13b0d && "$run" =~ ^[1-9][0-9]{0,19}$ ]]
[[ "$base_digest" =~ ^[a-f0-9]{64}$ && "$new_digest" =~ ^[a-f0-9]{64}$ ]]
[[ "$route_patch" =~ ^[A-Za-z0-9+/=]+$ ]]
service=gravitas-workspace-staging
config=/etc/$service
source=/opt/$service/releases/$expected/source
marker=$config/qa-release
helper=/usr/local/lib/gravitas-staging/site_config.py
test "$(id -u)" -eq 0
test "$(cat "$config/created-by")" = "$service"
/usr/local/lib/gravitas-staging/release.sh inspect "$expected" "$expected" "$run" ops/staging-release-control
exec 9>"/run/lock/$service.lock"
flock -n 9
test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$source/backend"
test "$(git -C "$source" rev-parse HEAD)" = "$expected"
test -f "$helper" && test ! -L "$helper"
test "$(stat -c '%u:%a' "$helper")" = 0:644
test ! -L "$marker"
if test -e "$marker"; then
  test "$(stat -c '%u:%a' "$marker")" = 0:600
  test "$(cat "$marker")" = "$expected"
fi

temporary=$(mktemp -d)
trap 'rm -rf -- "$temporary"' EXIT
live_digest=$(sha256sum "$helper" | cut -d ' ' -f1)
if test "$live_digest" != "$new_digest"; then
  test "$live_digest" = "$base_digest"
  cp "$helper" "$temporary/site_config.py"
  printf '%s' "$route_patch" | base64 -d | patch --batch --fuzz=0 "$temporary/site_config.py"
  test "$(sha256sum "$temporary/site_config.py" | cut -d ' ' -f1)" = "$new_digest"
  candidate=$(mktemp "${helper}.XXXXXX")
  trap 'rm -rf -- "$temporary"; rm -f -- "$candidate"' EXIT
  install -m 0644 "$temporary/site_config.py" "$candidate"
  mv -T -- "$candidate" "$helper"
fi
if ! test -e "$marker"; then
  pending=$(mktemp "$config/.qa-release.XXXXXX")
  printf '%s\n' "$expected" > "$pending"
  mv -T -- "$pending" "$marker"
fi
printf 'Support route prepared and staging QA marker renewed for %s.\n' "$expected"
