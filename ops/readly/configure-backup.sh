#!/bin/bash
set -Eeuo pipefail
umask 077
bundle="$1"
[[ "$(id -u)" == 0 ]]
[[ "$(cat /var/lib/readly-pilot/created-by)" == readly-pilot-v1 ]]
[[ "$(cat /etc/readly-pilot/created-by)" == readly-pilot-v1 ]]
etc=/etc/readly-pilot
bin=/opt/readly-pilot
# Fail if any configuration already exists; credentials never overwrite on retry.
for p in "$etc/backup-recipient" "$etc/delivery.json" "$bin" /etc/systemd/system/readly-pilot-backup.service /etc/systemd/system/readly-pilot-health.service /etc/systemd/system/readly-pilot-alert.service; do
  [[ ! -e "$p" && ! -L "$p" ]]
done
printf '%s  %s\n' 63d2f666efd5456eff86c956449ecb322f2b6eb6c5a5af4714ebb318650867cd "$bundle/age.tar.gz" | sha256sum -c -
install -d -m 0700 "$bin"
tar -xOzf "$bundle/age.tar.gz" age/age > "$bin/age"
chmod 0700 "$bin/age"
install -m 0600 "$bundle/backup.py" "$bin/backup.py"
install -m 0700 "$bundle/health.sh" "$bin/health.sh"
install -m 0600 "$bundle/backup-recipient" "$etc/backup-recipient"
install -m 0600 "$bundle/delivery.json" "$etc/delivery.json"
for op in backup health; do
  if [[ "$op" == backup ]]; then
    command="/usr/bin/python3 $bin/backup.py capture"
    schedule="OnCalendar=*-*-* 00/4:20:00 UTC"
    timeout=3600
  else
    command="/bin/bash $bin/health.sh"
    schedule="OnBootSec=2min
OnUnitActiveSec=5min"
    timeout=60
  fi
  cat > "/etc/systemd/system/readly-pilot-$op.service" <<EOF
[Unit]
Description=Readly pilot $op
After=readly-pilot-db.service readly-pilot-web.service
OnFailure=readly-pilot-alert.service
[Service]
Type=oneshot
ExecStart=$command
TimeoutStartSec=$timeout
Nice=10
IOSchedulingClass=best-effort
IOSchedulingPriority=6
EOF
  cat > "/etc/systemd/system/readly-pilot-$op.timer" <<EOF
[Unit]
Description=Readly pilot $op schedule
[Timer]
$schedule
Persistent=true
[Install]
WantedBy=timers.target
EOF
done
cat >/etc/systemd/system/readly-pilot-alert.service <<EOF
[Unit]
Description=Readly pilot independent backup or health failure notification
[Service]
Type=oneshot
ExecStart=/usr/bin/python3 $bin/backup.py alert
TimeoutStartSec=150
EOF
systemctl daemon-reload
systemctl start readly-pilot-backup.service
python3 "$bin/backup.py" verify
systemctl enable --now readly-pilot-backup.timer readly-pilot-health.timer
systemctl start readly-pilot-health.service
echo READLY_BACKUP_AND_MONITOR_CONFIGURED
