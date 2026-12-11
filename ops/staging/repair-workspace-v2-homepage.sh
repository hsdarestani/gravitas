#!/usr/bin/env bash
set -euo pipefail
umask 077
run_id=${1:?Expected the protected Actions run ID}
bundle=${2:?Expected the reviewed workflow bundle}
[[ "$run_id" =~ ^[1-9][0-9]{0,19}$ ]]
current=e1755b78bbdf287004d83393a27a318b5825d89c
candidate=7ee9aa05efc2e73f197fc8cdcefe6bf074a1c58b
service=gravitas-workspace-staging
config=/etc/$service
base=/opt/$service/releases
operator=/usr/local/lib/gravitas-staging
live=$base/$current/source
staged=$base/$candidate/source

test "$(id -u)" = 0
test "$(cat "$config/created-by")" = "$service"
test "$(systemctl show "$service" -p FragmentPath --value)" = "/etc/systemd/system/$service.service"
test "$(systemctl show "$service" -p User --value)" = gq-workspace-stage
systemctl is-active --quiet "$service"
"$operator/release.sh" inspect "$current" "$current" "$run_id" ops/staging-release-control

exec 9>"/run/lock/$service.lock"
flock -n 9
test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$live/backend"
test "$(git -C "$live" rev-parse HEAD)" = "$current"
test "$(git -C "$staged" rev-parse HEAD)" = "$candidate"
marker=$config/qa-release
receipt=$config/prepared-runtimes/$candidate
for file in "$marker" "$receipt"; do
  test -f "$file" && test ! -L "$file" && test "$(stat -c '%u:%a' "$file")" = '0:600'
done
test "$(cat "$marker")" = "$current"
read -r digest runtime extra < "$receipt"
test -z "$extra" && test "$runtime" = "$base/$candidate/venv"
test "$digest" = "$(sha256sum "$staged/backend/requirements.txt" | cut -d' ' -f1)"

for spec in 'release.sh df63da7fff9a3a2be5d75b5fee1cc42704cfb00e505eb4fb828b879677ac75df 0755' \
            'public_pages.py e8e14db31e576c1756f28a5ab3dbc28409fa88241dd3d52db6cb4d0ea291b250 0644'; do
  read -r file previous mode <<< "$spec"
  test -f "$operator/$file" && test ! -L "$operator/$file"
  test "$(stat -c '%u:%a' "$operator/$file")" = "0:${mode#0}"
  installed=$(sha256sum "$operator/$file" | cut -d' ' -f1)
  proposed=$(sha256sum "$bundle/$file" | cut -d' ' -f1)
  [[ "$installed" == "$previous" || "$installed" == "$proposed" ]]
done
curl --noproxy '*' -fsS --max-time 8 --resolve staging.graviquest.com:443:127.0.0.1 \
  https://staging.graviquest.com/site |
  python3 "$bundle/public_pages.py" --verify-homepage "$live/.staging-public/index.html"

backup=$(mktemp -d "$config/homepage-verifier-$run_id.XXXXXX")
cp -- "$operator/release.sh" "$operator/public_pages.py" "$backup/"
# Install the backwards-compatible helper before the dispatcher starts using it.
install -m 0644 -o root -g root "$bundle/public_pages.py" "$operator/public_pages.py.$run_id"
mv -T -- "$operator/public_pages.py.$run_id" "$operator/public_pages.py"
install -m 0755 -o root -g root "$bundle/release.sh" "$operator/release.sh.$run_id"
mv -T -- "$operator/release.sh.$run_id" "$operator/release.sh"
printf 'staging_homepage_verifier=verified_and_installed\nstaging_live_revision=%s\nstaging_prepared_revision=%s\n' "$current" "$candidate"
