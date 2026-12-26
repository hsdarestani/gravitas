#!/usr/bin/env bash
# Apply the Staging provider options only after the approved application release.
set -euo pipefail
umask 077

revision=${1:?Expected deployed Staging revision}
run_id=${2:?Expected protected release run ID}
[[ "$revision" =~ ^[0-9a-f]{40}$ && "$run_id" =~ ^[1-9][0-9]{0,19}$ ]]
service=gravitas-workspace-staging
config=/etc/$service
app_env=$config/application.env
unit_dir=/etc/systemd/system
worker=$service-nextcloud-logout
launcher=/usr/local/lib/gravitas-staging/nextcloud-oidc-logout-worker.sh
origin=https://staging.graviquest.com
issuer=$origin/api/oidc
endpoint=$issuer/end-session/
post_logout=$origin/nextcloud/
cloud=$service-nextcloud
provider=gravitas-staging

test "$(id -u)" -eq 0
test "$(cat "$config/created-by")" = "$service"
/usr/local/lib/gravitas-staging/release.sh inspect "$revision" "$revision" "$run_id" ops/staging-release-control
exec 9>"/run/lock/$service.lock"
flock -xn 9
test "$(systemctl show "$service" -p WorkingDirectory --value)" = "/opt/$service/releases/$revision/source/backend"
jq -e --arg revision "$revision" --arg run "$run_id" '
  .revision == $revision and (.run_id | tostring) == $run and .status == "healthy"
' "/var/lib/$service/release.json" >/dev/null
test -f "$app_env" && test ! -L "$app_env"
grep -Fxq 'DJANGO_SETTINGS_MODULE=gravitas_backend.workspace_staging_settings' "$app_env"
test "$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/var/www/html"}}{{.Source}}{{end}}{{end}}' "$cloud")" \
  = "/var/lib/$service/nextcloud"

occ() { docker exec -u www-data "$cloud" php /var/www/html/occ "$@"; }
occ app:list --enabled --output=json | jq -e '.enabled.user_oidc == "8.13.0"' >/dev/null
case "$(occ config:system:get user_oidc single_logout 2>/dev/null || true)" in
  ''|true|1) ;;
  *) echo 'The isolated Nextcloud provider has single logout disabled.' >&2; exit 1 ;;
esac
options() {
  occ user_oidc:provider "$provider" --output=json | jq -ce --arg issuer "$issuer" '
    select(.identifier == "gravitas-staging" and .clientId == "gravitas-nextcloud-staging"
      and .discoveryEndpoint == ($issuer + "/.well-known/openid-configuration")) |
    {hint: (if .settings.sendIdTokenHint == true then "1" else "0" end),
     endpoint: (.endSessionEndpoint // ""), target: (.postLogoutUri // "")}'
}
previous=$(options)
jq -e --arg url "$endpoint" --arg target "$post_logout" '
  (.endpoint == "" or .endpoint == $url) and (.target == "" or .target == $target)
' <<< "$previous" >/dev/null

backup=$(mktemp -d "$config/nextcloud-logout-$run_id.XXXXXX")
cp -p -- "$app_env" "$backup/application.env"
printf '%s\n' "$previous" > "$backup/provider-options.json"
cat > "$backup/launcher" <<'WORKER'
#!/usr/bin/env bash
set -euo pipefail
service=gravitas-workspace-staging
source=$(systemctl show "$service" -p WorkingDirectory --value)
[[ "$source" =~ ^/opt/gravitas-workspace-staging/releases/[a-f0-9]{40}/source/backend$ ]]
runtime=$(sed -n 's|^ExecStart=\(/opt/gravitas-workspace-staging/releases/[0-9a-f]\{40\}/venv\)/bin/gunicorn .*|\1|p' "/etc/systemd/system/$service.service")
[[ "$runtime" =~ ^/opt/gravitas-workspace-staging/releases/[a-f0-9]{40}/venv$ ]]
cd "$source"
# A managed rollback may select a revision before the command existed.
test -f core/management/commands/process_nextcloud_logouts.py || exit 0
exec "$runtime/bin/python" -m django process_nextcloud_logouts
WORKER
cat > "$backup/service" <<UNIT
[Unit]
Description=Retry isolated Staging Nextcloud logout
After=$service.service

[Service]
Type=oneshot
User=gq-workspace-stage
Group=gq-workspace-stage
EnvironmentFile=$app_env
ExecStart=/bin/bash $launcher
TimeoutStartSec=120s
MemoryMax=192M
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=yes
UNIT
cat > "$backup/timer" <<UNIT
[Unit]
Description=Schedule isolated Staging Nextcloud logout retries

[Timer]
OnActiveSec=15s
OnUnitInactiveSec=15s
AccuracySec=1s

[Install]
WantedBy=timers.target
UNIT
for entry in launcher service timer; do
  case "$entry" in
    launcher) dest=$launcher ;;
    *) dest=$unit_dir/$worker.$entry ;;
  esac
  test ! -L "$dest"
  if [ -e "$dest" ]; then
    cmp -s "$backup/$entry" "$dest"
    touch "$backup/had-$entry"
  fi
done
systemctl is-enabled --quiet "$worker.timer" && touch "$backup/enabled" || true
systemctl is-active --quiet "$worker.timer" && touch "$backup/active" || true

restore() {
  local status=$?
  local failed=0
  trap - EXIT
  if [ "$status" -eq 0 ]; then return; fi
  set +e
  systemctl stop "$worker.timer" "$worker.service"
  if [ ! -e "$backup/enabled" ]; then systemctl disable "$worker.timer"; fi
  [ -e "$backup/had-service" ] || rm -f -- "$unit_dir/$worker.service"
  [ -e "$backup/had-timer" ] || rm -f -- "$unit_dir/$worker.timer"
  [ -e "$backup/had-launcher" ] || rm -f -- "$launcher"
  occ user_oidc:provider "$provider" \
    --send-id-token-hint="$(jq -r .hint <<< "$previous")" \
    --endsessionendpointuri="$(jq -r .endpoint <<< "$previous")" \
    --postlogouturi="$(jq -r .target <<< "$previous")" || failed=1
  cp -p -- "$backup/application.env" "$backup/restore.env" &&
    mv -T -- "$backup/restore.env" "$app_env" || failed=1
  systemctl daemon-reload && systemctl restart "$service" || failed=1
  if [ -e "$backup/active" ]; then systemctl start "$worker.timer" || failed=1; fi
  if [ "$failed" -ne 0 ]; then echo 'Staging Nextcloud logout configuration rollback needs operator review.' >&2; fi
  exit "$status"
}
trap restore EXIT

cp -p -- "$app_env" "$backup/next.env"
sed -i '/^GQ_STAGING_NEXTCLOUD_OIDC_LOGOUT_ENABLED=/d' "$backup/next.env"
printf '%s\n' 'GQ_STAGING_NEXTCLOUD_OIDC_LOGOUT_ENABLED=1' >> "$backup/next.env"
mv -T -- "$backup/next.env" "$app_env"
systemctl restart "$service"
public() {
  curl --noproxy '*' -fsS --max-time 8 --resolve staging.graviquest.com:443:127.0.0.1 "$origin$1"
}
discovery_ready() {
  public /api/oidc/.well-known/openid-configuration | jq -e --arg issuer "$issuer" --arg url "$endpoint" '
    .issuer == $issuer and .end_session_endpoint == $url and .backchannel_logout_session_supported == true
  ' >/dev/null
}
for attempt in {1..15}; do
  if discovery_ready 2>/dev/null; then break; fi
  sleep 1
done
discovery_ready
occ user_oidc:provider "$provider" --send-id-token-hint=1 --endsessionendpointuri="$endpoint" --postlogouturi="$post_logout"
options | jq -e --arg url "$endpoint" --arg target "$post_logout" '
  .hint == "1" and .endpoint == $url and .target == $target
' >/dev/null
install -m 0755 "$backup/launcher" "$launcher"
install -m 0644 "$backup/service" "$unit_dir/$worker.service"
install -m 0644 "$backup/timer" "$unit_dir/$worker.timer"
systemctl daemon-reload
systemctl enable --now "$worker.timer"
systemctl is-active --quiet "$worker.timer"
public /nextcloud/status.php | jq -e '.installed and (.maintenance | not)' >/dev/null
echo "staging_nextcloud_logout_configured=$revision"
