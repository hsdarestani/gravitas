#!/usr/bin/env bash
# Run only through the protected shared-host Staging maintenance workflow.
set -Eeuo pipefail
umask 077

bundle=$(cd -- "$(dirname -- "$0")" && pwd)
revision=${1:?Expected live Staging revision}
manifest_b64=${2:?Expected reviewed integration manifest}
[[ "$revision" =~ ^[0-9a-f]{40}$ && "$manifest_b64" =~ ^[A-Za-z0-9+/=]+$ ]]
test "$(id -u)" -eq 0

service=gravitas-workspace-staging
base=/opt/$service
source=$base/releases/$revision/source
config=/etc/$service
operator=/usr/local/lib/gravitas-staging
site=/etc/nginx/sites-available/$service
pointer=$base/public-current

test "$(cat "$config/created-by")" = "$service"
test "$(systemctl show "$service" -p FragmentPath --value)" = "/etc/systemd/system/$service.service"
test "$(systemctl show "$service" -p User --value)" = gq-workspace-stage
test "$(readlink "/etc/nginx/sites-enabled/$service")" = "$site"
test -f "$site" && test ! -L "$site"
grep -Fxq '# Managed by Workspace V2 staging operations' "$site"
exec 9>/run/lock/gravitas-workspace-staging.lock
flock -w 30 9
test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$source/backend"
test "$(git -C "$source" rev-parse HEAD)" = "$revision"
test -f "$config/deployments/$revision.json" && test ! -L "$config/deployments/$revision.json"
python3 -I - "$revision" "$config/deployments/$revision.json" /var/lib/gravitas-workspace-staging/release.json <<'PY'
import json
from pathlib import Path
import sys
for file in sys.argv[2:]:
    path = Path(file)
    assert not path.is_symlink() and path.stat().st_uid == 0
    data = json.loads(path.read_text())
    assert data["revision"] == sys.argv[1] and data["status"] == "healthy"
PY

test ! -e "$pointer" && test ! -L "$pointer"
test ! -e "$operator/isolated-ingress.py" && test ! -L "$operator/isolated-ingress.py"
printf '%s  %s\n' \
  d09b884b7870f7163636e34b9391749c263211080357934468ee516ee38966bd "$operator/release.sh" \
  e9adacb49454d6b0d7b0b3d1122e1d0cf9777fd6a658a782498c47e399790572 "$operator/integration-release.sh" \
  2593f8b9452a98ebd1ccd4249ab412c1378f27515a2ff7464ce9a8831d7bfdef "$operator/integration-gate.py" | sha256sum --check --status

# Keep the original root-owned release and rollback tools available until
# after the exact working revision, health and static content have verified.
backup=$(mktemp -d "$config/ingress-orchestration.XXXXXXXX")
changed=false
atomic_install() {
  local temp
  temp=$(mktemp "${2}.XXXXXXXX")
  install -m "$3" -o root -g root "$1" "$temp"
  mv -fT "$temp" "$2"
}
finish() {
  local result=$?
  trap - EXIT
  if [ "$result" -ne 0 ] && [ "$changed" = true ]; then
    set +e
    atomic_install "$backup/release.sh" "$operator/release.sh" 0755
    atomic_install "$backup/integration-release.sh" "$operator/integration-release.sh" 0755
    atomic_install "$backup/integration-gate.py" "$operator/integration-gate.py" 0644
    atomic_install "$backup/integration-workflow-blob" "$config/integration-workflow-blob" 0600
    atomic_install "$backup/integration-protected-tree.json" "$config/integration-protected-tree.json" 0600
    atomic_install "$backup/site" "$site" 0644
    nginx -t && systemctl reload nginx
    # Leave an inert pointer during a failed Nginx recovery. There may still
    # be live workers serving the pointer path until the original config loads.
    if [ "$?" -eq 0 ]; then rm -f -- "$pointer" "$operator/isolated-ingress.py"; fi
    echo "Staging ingress setup failed. Original files retained in $backup." >&2
  fi
  exit "$result"
}
trap finish EXIT
trap 'exit 143' HUP TERM
trap 'exit 130' INT
for file in release.sh integration-release.sh integration-gate.py; do
  test -f "$operator/$file" && test ! -L "$operator/$file"
  cp -p "$operator/$file" "$backup/$file"
  patch --batch --forward --fuzz=0 -o "$backup/new-$file" "$backup/$file" "$bundle/${file%.*}.patch"
done
cp -p "$site" "$backup/site"
for marker in integration-workflow-blob integration-protected-tree.json; do
  test -f "$config/$marker" && test ! -L "$config/$marker"
  test "$(stat -c '%u:%a' "$config/$marker")" = '0:600'
  cp -p "$config/$marker" "$backup/$marker"
done
bash -n "$backup/new-release.sh"
bash -n "$backup/new-integration-release.sh"
python3 -m py_compile "$backup/new-integration-gate.py" "$bundle/ingress.py"
printf '%s' "$manifest_b64" | base64 --decode > "$backup/manifest.json"
python3 -I - "$backup" <<'PY'
import json
from pathlib import Path
import re
import sys
root = Path(sys.argv[1])
data = json.loads((root / "manifest.json").read_text())
assert set(data) == {"workflow", "paths"}
assert set(data["paths"]) == {".github", "ops", "backend/requirements.txt",
                             "backend/gravitas_backend/workspace_staging_settings.py",
                             "scripts/test-prelaunch-public-browser.cjs"}
assert re.fullmatch(r"[a-f0-9]{40}", data["workflow"])
assert all(re.fullmatch(r"[a-f0-9]{40}", value) for value in data["paths"].values())
(root / "new-workflow-blob").write_text(data["workflow"] + "\n")
(root / "new-protected-tree").write_text(json.dumps(data["paths"], sort_keys=True) + "\n")
PY

public() {
  curl --noproxy '*' -fsS --max-time 10 --resolve "$1:443:127.0.0.1" "https://$1$2"
}
verify_health() {
  public "$1" /api/health/ | python3 -c 'import json,sys; d=json.load(sys.stdin); assert (d["status"],d["database"]) == ("ok","ok")'
}
verify_health staging.graviquest.com
verify_health graviquest.com
public staging.graviquest.com /site > "$backup/public-before"
python3 -I "$bundle/ingress.py" normalize "$backup/site" "$backup/new-site" "$source"
# The unchanged candidate must remain publishable by the installed route
# generator. Refuse to migrate a vhost requiring a separate routing repair.
python3 "$operator/site_config.py" "$backup/site" "$backup/re-rendered-site" "$source" "$source"
python3 -I "$bundle/ingress.py" normalize "$backup/re-rendered-site" "$backup/normalized-render" "$source"
cmp "$backup/new-site" "$backup/normalized-render"

# The same lock is held by releases, rollbacks and cross-environment SSO.
# Confirm a second opener cannot enter this critical section.
if flock -n /run/lock/gravitas-workspace-staging.lock true 9>&-; then
  echo 'Staging host lock is not exclusive.' >&2
  exit 1
fi

changed=true
python3 -I "$bundle/ingress.py" point "$source"
atomic_install "$backup/new-site" "$site" 0644
nginx -t
systemctl reload nginx
verify_health staging.graviquest.com
verify_health graviquest.com
public staging.graviquest.com /site > "$backup/public-after"
cmp "$backup/public-before" "$backup/public-after"
python3 -I "$bundle/ingress.py" verify "$site" "$source"
atomic_install "$bundle/ingress.py" "$operator/isolated-ingress.py" 0644
atomic_install "$backup/new-release.sh" "$operator/release.sh" 0755
atomic_install "$backup/new-integration-release.sh" "$operator/integration-release.sh" 0755
atomic_install "$backup/new-integration-gate.py" "$operator/integration-gate.py" 0644
atomic_install "$backup/new-workflow-blob" "$config/integration-workflow-blob" 0600
atomic_install "$backup/new-protected-tree" "$config/integration-protected-tree.json" 0600
echo "Staging ingress configured for $revision. Same static HTML, healthy Staging and Production, and competing Staging lock acquisition denied."
echo "Root-only rollback files: $backup"
