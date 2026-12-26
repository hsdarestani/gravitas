#!/usr/bin/env bash
# One-time, administrator-only install from a reviewed immutable checkout.
# This does not open a QA window, deploy an application, or change legacy keys.
set -euo pipefail
umask 077
test "$(id -u)" -eq 0
test "$#" = 1
pub=$1
src=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
root=$(cd -- "$src/../../.." && pwd -P)
destination=/usr/local/lib/gravitas-staging
config=/etc/gravitas-workspace-staging
identity=gq-stage-integrate
home_dir=/var/lib/gravitas-staging-integrate
test -z "$(git -C "$root" status --porcelain --untracked-files=all)"
test "$(cat "$config/created-by")" = gravitas-workspace-staging
test "$(systemctl show gravitas-workspace-staging.service -p FragmentPath --value)" = "/etc/systemd/system/gravitas-workspace-staging.service"
test "$(systemctl show gravitas-workspace-staging.service -p User --value)" = gq-workspace-stage
test -x /usr/sbin/visudo
exec 9>/run/lock/gravitas-workspace-staging.lock
flock -n 9
test ! -e "$config/qa-hold" && test ! -L "$config/qa-hold"
test ! -e "$config/qa-release" && test ! -L "$config/qa-release"
printf '%s  %s\n' d09b884b7870f7163636e34b9391749c263211080357934468ee516ee38966bd "$destination/release.sh" | sha256sum -c
test ! -L "$destination" && test ! -L "$config"
test "$(stat -c '%u' "$destination")" = 0 && test "$(stat -c '%u' "$config")" = 0
public_key=$(cat -- "$pub")
[[ "$public_key" != *$'\n'* && "$public_key" != *$'\r'* ]]
[[ "$public_key" =~ ^ssh-ed25519[[:blank:]][A-Za-z0-9+/=]+([[:blank:]][[:print:]]*)?$ ]]
ssh-keygen -l -f "$pub" >/dev/null
# Require a distinct key, not the existing administrative or manual staging key.
if grep -Fq "$(awk '{print $2}' <<<"$public_key")" /var/lib/gravitas-staging-operator/.ssh/authorized_keys; then
  echo 'Use a distinct integration key' >&2; exit 1
fi
temp=$(mktemp -d)
trap 'rm -rf -- "$temp"' EXIT
cp "$destination/release.sh" "$temp/release.sh"
patch --batch --forward --fuzz=0 -o "$temp/integration-release.sh" "$temp/release.sh" "$src/release.patch"
bash -n "$temp/integration-release.sh"
test -f "$root/.github/workflows/staging-self-service.yml"
git hash-object "$root/.github/workflows/staging-self-service.yml" > "$temp/workflow-blob"
[[ "$(cat "$temp/workflow-blob")" =~ ^[0-9a-f]{40}$ ]]
# Register immutable objects for the whole workflow and operations directories.
python3 -I - "$root" > "$temp/protected-tree.json" <<'PY'
import json, subprocess, sys
root = sys.argv[1]
paths = (".github", "ops", "backend/requirements.txt",
         "backend/gravitas_backend/workspace_staging_settings.py",
         "scripts/test-prelaunch-public-browser.cjs")
print(json.dumps({path: subprocess.check_output(
    ["git", "-C", root, "rev-parse", "HEAD:" + path], text=True).strip()
    for path in paths}))
PY
printf '%s ALL=(root) NOPASSWD: %s/integration-release.sh\n' "$identity" "$destination" > "$temp/sudoers"
/usr/sbin/visudo -cf "$temp/sudoers" >/dev/null
if ! getent passwd "$identity" >/dev/null; then
  useradd --system --user-group --home-dir "$home_dir" --no-create-home --shell /bin/sh "$identity"
fi
test "$(getent passwd "$identity" | cut -d: -f6-7)" = "$home_dir:/bin/sh"
passwd -l "$identity" >/dev/null
test "$(id -Gn "$identity")" = "$identity"
install -d -m 0755 -o root -g root "$home_dir" "$home_dir/.ssh"
install -m 0755 -o root -g root "$temp/integration-release.sh" "$destination/integration-release.sh"
install -m 0755 -o root -g root "$src/ssh-command" "$destination/integration-ssh-command"
install -m 0644 -o root -g root "$src/gate.py" "$destination/integration-gate.py"
install -m 0600 -o root -g root "$temp/workflow-blob" "$config/integration-workflow-blob"
install -m 0600 -o root -g root "$temp/protected-tree.json" "$config/integration-protected-tree.json"
install -m 0440 -o root -g root "$temp/sudoers" /etc/sudoers.d/gq-stage-integrate
printf 'restrict,command="%s/integration-ssh-command" %s\n' "$destination" "$public_key" > "$temp/authorized_keys"
install -m 0644 -o root -g root "$temp/authorized_keys" "$home_dir/.ssh/authorized_keys"
echo "Installed restricted staging integration operator; legacy approval/rollback operator unchanged."
