#!/usr/bin/env bash
set -euo pipefail

BACKEND_PATH="${1:-/opt/gravitas-backend}"
ENV_FILE=/etc/gravitas/backend.env
NC_CONTAINER="${NC_CONTAINER:-gravitas-nextcloud}"
NC_DB_CONTAINER="${NC_DB_CONTAINER:-gravitas-nextcloud-db}"
NC_NETWORK="${NC_NETWORK:-gravitas-nextcloud}"
IDENTITY_LOCK=/run/gravitas-nextcloud-identity.lock

if [ ! -x "$BACKEND_PATH/.venv/bin/django-admin" ]; then
  echo "Gravitas backend virtualenv is not ready at $BACKEND_PATH" >&2
  exit 1
fi
if [ ! -r "$ENV_FILE" ]; then
  echo "Gravitas backend environment is missing: $ENV_FILE" >&2
  exit 1
fi

# Never let the old two-minute timer race credential repair. A stale identity
# firing one more Basic-auth request while provisioning is resetting accounts
# can immediately rebuild the private-gateway throttle we are trying to clear.
systemctl stop gravitas-nextcloud-mirror.timer >/dev/null 2>&1 || true
systemctl stop gravitas-nextcloud-mirror.service >/dev/null 2>&1 || true
systemctl stop gravitas-nextcloud-notes-mirror.timer >/dev/null 2>&1 || true
systemctl stop gravitas-nextcloud-notes-mirror.service >/dev/null 2>&1 || true
systemctl stop gravitas-studio-idea-sync.timer >/dev/null 2>&1 || true
systemctl stop gravitas-studio-idea-sync.service >/dev/null 2>&1 || true

# Nextcloud's brute-force protection records the address that reaches Apache.
# With Docker port publishing that address is not guaranteed to equal the
# gateway of the user-defined Nextcloud network: it can be another Docker
# bridge gateway or a host/private address. Resetting only NC_NETWORK therefore
# left a stale private source in production and the credential repair hit 429
# again after the first recreated accounts.
#
# Build the candidate set from loopback, host addresses, every Docker gateway,
# and — most importantly — the addresses Nextcloud itself has persisted in its
# brute-force table. Filter the set to local/private/link-local addresses before
# calling OCC so public-client protection is never weakened.
internal_bruteforce_addresses() {
  {
    printf '%s\n' 127.0.0.1 ::1
    hostname -I 2>/dev/null | tr ' ' '\n' || true
    docker network ls -q 2>/dev/null | while IFS= read -r network_id; do
      [ -n "$network_id" ] || continue
      docker network inspect "$network_id" \
        --format '{{range .IPAM.Config}}{{if .Gateway}}{{.Gateway}}{{"\n"}}{{end}}{{end}}' \
        2>/dev/null || true
    done
    docker exec "$NC_DB_CONTAINER" psql -U nextcloud -d nextcloud -Atc \
      "SELECT DISTINCT ip FROM oc_bruteforce_attempts WHERE ip IS NOT NULL AND ip <> '';" \
      2>/dev/null || true
  } | python3 -c '
import ipaddress
import sys

seen = set()
for raw in sys.stdin:
    value = raw.strip().strip("[]")
    if not value:
        continue
    # Nextcloud stores normal textual addresses; tolerate an IPv6 zone suffix
    # if an OS ever supplies one in a host-interface candidate.
    value = value.split("%", 1)[0]
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        continue
    if not (address.is_private or address.is_loopback or address.is_link_local):
        continue
    normalized = str(address)
    if normalized in seen:
        continue
    seen.add(normalized)
    print(normalized)
'
}

reset_internal_bruteforce() {
  local ip=""
  local count=0
  while IFS= read -r ip; do
    [ -n "$ip" ] || continue
    docker exec -u www-data "$NC_CONTAINER" php occ security:bruteforce:reset "$ip" >/dev/null 2>&1 || true
    count=$((count + 1))
  done < <(internal_bruteforce_addresses)
  echo "Cleared Nextcloud brute-force state for $count trusted internal address(es)."
}

reset_internal_bruteforce

# Nextcloud 34 independently rate-limits the authenticated Provisioning API
# editUser action to 50 requests per 600 seconds. Gravitas legitimately
# re-asserts one managed password per identity during a production repair, so a
# damaged population plus bounded retries can exhaust that route even when every
# credential is correct and brute-force state is empty. Use Nextcloud's supported
# route-specific override for this scripted action instead of disabling global
# rate limiting or weakening anonymous/public protections. 200/600 is enough for
# several complete Gravitas repair passes while remaining bounded to logged-in
# calls to provisioning_api.users.edituser.
docker exec -u www-data "$NC_CONTAINER" php occ config:system:set \
  ratelimit_overwrite provisioning_api.users.edituser user limit \
  --type=integer --value=200 >/dev/null
docker exec -u www-data "$NC_CONTAINER" php occ config:system:set \
  ratelimit_overwrite provisioning_api.users.edituser user period \
  --type=integer --value=600 >/dev/null

docker exec -u www-data "$NC_CONTAINER" php occ config:system:get \
  ratelimit_overwrite provisioning_api.users.edituser user limit | grep -qx '200'
docker exec -u www-data "$NC_CONTAINER" php occ config:system:get \
  ratelimit_overwrite provisioning_api.users.edituser user period | grep -qx '600'
echo "Configured bounded Nextcloud editUser rate limit for Gravitas repair automation (200/600s)."

cat > /etc/systemd/system/gravitas-nextcloud-credential-repair.service <<EOF
[Unit]
Description=Repair Gravitas-managed Nextcloud identity credentials
After=network-online.target gravitas-backend.service docker.service
Wants=network-online.target
Requires=gravitas-backend.service docker.service

[Service]
Type=oneshot
User=gravitas
Group=gravitas
WorkingDirectory=$BACKEND_PATH
EnvironmentFile=$ENV_FILE
Environment=DJANGO_SETTINGS_MODULE=gravitas_backend.settings
Environment=PYTHONPATH=$BACKEND_PATH
ExecStart=$BACKEND_PATH/.venv/bin/django-admin repair_nextcloud_identity_credentials
Nice=5
EOF

cat > /etc/systemd/system/gravitas-nextcloud-mirror.service <<EOF
[Unit]
Description=Reconcile GraviQuest execution tasks with Nextcloud Deck
After=network-online.target gravitas-backend.service docker.service
Wants=network-online.target
Requires=gravitas-backend.service docker.service

[Service]
Type=oneshot
User=gravitas
Group=gravitas
WorkingDirectory=$BACKEND_PATH
EnvironmentFile=$ENV_FILE
Environment=DJANGO_SETTINGS_MODULE=gravitas_backend.settings
Environment=PYTHONPATH=$BACKEND_PATH
ExecStart=/usr/bin/flock -w 300 $IDENTITY_LOCK $BACKEND_PATH/.venv/bin/django-admin reconcile_nextcloud_native --deck-only
Nice=5
EOF

cat > /etc/systemd/system/gravitas-nextcloud-notes-mirror.service <<EOF
[Unit]
Description=Reconcile GraviQuest notes with Nextcloud Notes
After=network-online.target gravitas-backend.service docker.service
Wants=network-online.target
Requires=gravitas-backend.service docker.service

[Service]
Type=oneshot
User=gravitas
Group=gravitas
WorkingDirectory=$BACKEND_PATH
EnvironmentFile=$ENV_FILE
Environment=DJANGO_SETTINGS_MODULE=gravitas_backend.settings
Environment=PYTHONPATH=$BACKEND_PATH
ExecStart=/usr/bin/flock -w 300 $IDENTITY_LOCK $BACKEND_PATH/.venv/bin/django-admin reconcile_nextcloud_native --notes-only
Nice=10
EOF

# Notes have persistent remote conflicts, which require user resolution.
# Do not rerun 46 failing note operations every two minutes and block Deck
# reconciliation behind them. Keep independent, visible Notes failures.
cat > /etc/systemd/system/gravitas-nextcloud-notes-mirror.timer <<'EOF'
[Unit]
Description=Periodic independent GraviQuest Nextcloud Notes reconciliation

[Timer]
OnBootSec=5min
OnUnitActiveSec=15min
AccuracySec=30s
Persistent=false

[Install]
WantedBy=timers.target
EOF

# Idea Bank changes are processed from a durable transactional outbox. This
# lightweight worker never scans all Notes and only handles changed objects.
cat > /etc/systemd/system/gravitas-studio-idea-sync.service <<EOF
[Unit]
Description=Process GraviQuest Idea Bank synchronization outbox
After=network-online.target gravitas-backend.service docker.service
Wants=network-online.target
Requires=gravitas-backend.service docker.service

[Service]
Type=oneshot
User=gravitas
Group=gravitas
WorkingDirectory=$BACKEND_PATH
EnvironmentFile=$ENV_FILE
Environment=DJANGO_SETTINGS_MODULE=gravitas_backend.settings
Environment=PYTHONPATH=$BACKEND_PATH
ExecStart=/usr/bin/flock -w 300 $IDENTITY_LOCK $BACKEND_PATH/.venv/bin/django-admin process_studio_idea_sync --limit 50
Nice=10
EOF

cat > /etc/systemd/system/gravitas-studio-idea-sync.timer <<'EOF'
[Unit]
Description=Durable event-driven GraviQuest Idea Bank worker

[Timer]
OnBootSec=10s
OnUnitActiveSec=5s
AccuracySec=1s
Persistent=true

[Install]
WantedBy=timers.target
EOF

cat > /etc/systemd/system/gravitas-nextcloud-mirror.timer <<'EOF'
[Unit]
Description=Keep GraviQuest execution tasks mirrored with Nextcloud Deck

[Timer]
OnBootSec=45s
OnUnitActiveSec=2min
AccuracySec=15s
Persistent=true

[Install]
WantedBy=timers.target
EOF

# Operating production E2E is a workflow_run descendant of Auth, so GitHub's
# workflow chaining depth can prevent a fourth workflow_run cleanup from ever
# being scheduled. Keep that cleanup on the host instead of relying on another
# Actions hop. The janitor only targets strict Operating E2E identities older
# than five minutes, never real users or a test that has just registered.
#
# Reconciliation and deletion share one flock instead of stopping each other's
# systemd units. A verification-triggered mirror run therefore waits for cleanup
# (or vice versa) and can never be canceled by the janitor.
cat > /usr/local/sbin/gravitas-operating-e2e-janitor <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

exec /usr/bin/flock -w 300 /run/gravitas-nextcloud-identity.lock \
  /usr/sbin/runuser -u gravitas -- bash -c '
    set -a
    . /etc/gravitas/backend.env
    set +a
    export DJANGO_SETTINGS_MODULE=gravitas_backend.settings
    export PYTHONPATH=/opt/gravitas-backend
    cd /opt/gravitas-backend
    exec .venv/bin/django-admin cleanup_production_e2e_users --scope operating --min-age-minutes 5
  '
EOF
chmod 750 /usr/local/sbin/gravitas-operating-e2e-janitor

cat > /etc/systemd/system/gravitas-operating-e2e-janitor.service <<'EOF'
[Unit]
Description=Remove stale Gravitas Operating production E2E accounts
After=network-online.target gravitas-backend.service docker.service
Wants=network-online.target
Requires=gravitas-backend.service docker.service

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/gravitas-operating-e2e-janitor
Nice=10
EOF

cat > /etc/systemd/system/gravitas-operating-e2e-janitor.timer <<'EOF'
[Unit]
Description=Periodically remove stale Gravitas Operating production E2E accounts

[Timer]
OnBootSec=2min
OnUnitActiveSec=2min
AccuracySec=15s
Persistent=true

[Install]
WantedBy=timers.target
EOF

systemctl daemon-reload

# Legacy identities may contain a valid decryptable secret that no longer
# matches the password in Nextcloud. Re-assert every managed identity while the
# timer is stopped, before any per-user Notes/DAV authentication is attempted.
# A second bounded attempt is useful when the first pass repairs/recreates
# enough identities to expose a pre-existing throttle entry that was not visible
# before the pass started. Each pass is idempotent and we clear only trusted
# internal addresses between attempts.
repair_ok=0
for attempt in 1 2 3; do
  systemctl reset-failed gravitas-nextcloud-credential-repair.service >/dev/null 2>&1 || true
  reset_internal_bruteforce
  if systemctl start gravitas-nextcloud-credential-repair.service; then
    repair_ok=1
    break
  fi
  echo "Gravitas Nextcloud credential repair attempt $attempt failed; clearing trusted internal throttle state before retry." >&2
  reset_internal_bruteforce
  sleep "$attempt"
done

if [ "$repair_ok" -ne 1 ]; then
  echo "Gravitas Nextcloud identity credential repair failed after bounded recovery attempts." >&2
  systemctl --no-pager --full status gravitas-nextcloud-credential-repair.service >&2 || true
  journalctl -u gravitas-nextcloud-credential-repair.service -n 120 --no-pager >&2 || true
  exit 1
fi

# The credential repair used only managed credentials, but clear internal
# brute-force state once more so historical attempts cannot affect the first
# repaired per-user request.
reset_internal_bruteforce

# Remove any stale Operating E2E account left by an earlier workflow chain while
# reconciliation is already quiesced. This also proves the age-gated command on
# every Nextcloud installation/repair before its periodic timer takes over.
/usr/bin/flock -w 300 "$IDENTITY_LOCK" /usr/sbin/runuser -u gravitas -- bash -c '
  set -a
  . /etc/gravitas/backend.env
  set +a
  export DJANGO_SETTINGS_MODULE=gravitas_backend.settings
  export PYTHONPATH=/opt/gravitas-backend
  cd /opt/gravitas-backend
  exec .venv/bin/django-admin cleanup_production_e2e_users --scope operating --min-age-minutes 5
'

systemctl enable --now gravitas-operating-e2e-janitor.timer
systemctl enable --now gravitas-nextcloud-mirror.timer
systemctl enable --now gravitas-nextcloud-notes-mirror.timer
systemctl enable --now gravitas-studio-idea-sync.timer
systemctl reset-failed gravitas-nextcloud-mirror.service >/dev/null 2>&1 || true

# Reconcile once now as part of deploy. Keep infrastructure provisioning
# recoverable, but make a failure immediately diagnosable in the Actions log;
# the dedicated verification step later in the workflow remains the hard gate.
if ! systemctl start gravitas-nextcloud-mirror.service; then
  echo "Initial Gravitas ↔ Nextcloud reconciliation failed; timer will retry." >&2
  systemctl --no-pager --full status gravitas-nextcloud-mirror.service >&2 || true
  journalctl -u gravitas-nextcloud-mirror.service -n 80 --no-pager >&2 || true
fi
systemctl is-enabled gravitas-nextcloud-mirror.timer >/dev/null
systemctl is-active gravitas-nextcloud-mirror.timer >/dev/null
systemctl is-enabled gravitas-nextcloud-notes-mirror.timer >/dev/null
systemctl is-active gravitas-nextcloud-notes-mirror.timer >/dev/null
systemctl is-enabled gravitas-studio-idea-sync.timer >/dev/null
systemctl is-active gravitas-studio-idea-sync.timer >/dev/null
systemctl is-enabled gravitas-operating-e2e-janitor.timer >/dev/null
systemctl is-active gravitas-operating-e2e-janitor.timer >/dev/null

echo "Gravitas Deck mirror installed (2 minute cadence); Notes reconciles independently every 15 minutes; Idea Bank outbox worker processes changed objects every 5 seconds."
echo "Gravitas Operating E2E janitor installed (2 minute cadence, 5 minute age guard, shared identity lock)."
