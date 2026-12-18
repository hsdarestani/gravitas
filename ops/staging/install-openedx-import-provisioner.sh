#!/usr/bin/env bash
# Execute only from the reviewed candidate with the protected staging operator.
set -euo pipefail
test "$(id -u)" = 0
test "$(cat /etc/gravitas-workspace-staging/created-by)" = gravitas-workspace-staging
test "$(/opt/gravitas-tutor/bin/tutor --root=/var/lib/openedx/tutor config printvalue LOCAL_PROJECT_NAME)" = gravitas_openedx_local
cd "$(dirname "$0")"
id gq-workspace-stage >/dev/null
# Read-only investigation is mandatory before enabling any new submissions.
/usr/bin/python3 -I openedx_import_provisioner.py --inspect-legacy
test -d /usr/local/lib/gravitas-staging
# Move only the scoped receipts. Keep /etc and its secrets private.
old=/etc/gravitas-workspace-staging/openedx-import-runs
registry=/var/lib/gravitas-staging-openedx-import-runs
test ! -L "$old" && test ! -L "$registry" || exit 1
if test -e "$old"; then
    test ! -e "$registry"
    test "$(stat -c '%U:%G:%a' "$old")" = root:gq-workspace-stage:750
    test "$(stat -c %d "$old")" = "$(stat -c %d /var/lib)"
    mv -T "$old" "$registry"
fi
install -d -o root -g gq-workspace-stage -m 0750 "$registry"
install -o root -g root -m 0755 openedx_import_provisioner.py /usr/local/lib/gravitas-staging/openedx-import-provisioner.py
cat >/etc/systemd/system/gravitas-staging-openedx-import.socket <<'UNIT'
[Unit]
Description=Private GraviQuest staging Open edX course provisioning
[Socket]
ListenStream=/run/gravitas-staging-openedx-import.sock
SocketUser=root
SocketGroup=gq-workspace-stage
SocketMode=0660
Accept=yes
MaxConnections=1
RemoveOnStop=yes
[Install]
WantedBy=sockets.target
UNIT
cat >/etc/systemd/system/gravitas-staging-openedx-import@.service <<'UNIT'
[Unit]
Description=Verify or provision one private GraviQuest staging Open edX course
[Service]
Type=exec
User=root
Group=root
UMask=0077
StandardInput=socket
StandardOutput=socket
StandardError=journal
ExecStart=/usr/bin/python3 -I /usr/local/lib/gravitas-staging/openedx-import-provisioner.py
RuntimeMaxSec=110
NoNewPrivileges=yes
PrivateTmp=yes
UNIT
install -o root -g root -m 0755 openedx-import-worker.sh /usr/local/lib/gravitas-staging/openedx-import-worker.sh
cat >/etc/systemd/system/gravitas-staging-openedx-queue.service <<'UNIT'
[Unit]
Description=Process private OLX import queue for GraviQuest staging
After=gravitas-workspace-staging.service gravitas-staging-openedx-import.socket
[Service]
Type=oneshot
User=gq-workspace-stage
Group=gq-workspace-stage
EnvironmentFile=/etc/gravitas-workspace-staging/application.env
ExecStart=/usr/local/lib/gravitas-staging/openedx-import-worker.sh
TimeoutStartSec=5min
MemoryMax=384M
CPUQuota=50%
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=yes
UNIT
cat >/etc/systemd/system/gravitas-staging-openedx-queue.timer <<'UNIT'
[Unit]
Description=Advance private staging OLX imports
[Timer]
OnBootSec=8s
OnUnitInactiveSec=8s
AccuracySec=1s
[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl enable --now gravitas-staging-openedx-import.socket gravitas-staging-openedx-queue.timer
systemctl is-active --quiet gravitas-staging-openedx-import.socket
systemctl is-active --quiet gravitas-staging-openedx-queue.timer
