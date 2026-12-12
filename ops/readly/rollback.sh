#!/bin/bash
# First-release rollback only: remove Readly ingress and stop its writer.
# Preserve all data, backup material and existing GraviQuest services.
set -euo pipefail
[[ "$(cat /var/lib/readly-pilot/created-by)" == readly-pilot-v1 ]]
[[ "$(cat /etc/readly-pilot/created-by)" == readly-pilot-v1 ]]
exec 9>/run/lock/readly-pilot.lock
flock -n 9
enabled=/etc/nginx/sites-enabled/readly-pilot
available=/etc/nginx/sites-available/readly-pilot
if [[ -L "$enabled" ]]; then
  [[ "$(readlink "$enabled")" == "$available" ]]
  grep -Fxq '# managed by Readly Phase 3' "$available"
  rm "$enabled"
  if ! nginx -t; then ln -s "$available" "$enabled"; exit 1; fi
  systemctl reload nginx
fi
rm -f /etc/readly-pilot/active
systemctl disable --now readly-pilot-health.timer
if [[ -f /etc/systemd/system/readly-pilot-backup.timer ]]; then
  systemctl disable --now readly-pilot-backup.timer
fi
systemctl disable --now readly-pilot-web.service readly-pilot-db.service
for url in https://graviquest.com/ https://graviquest.com/api/health/ https://forum.graviquest.com/srv/status; do
  curl -fsS --max-time 10 -o /dev/null "$url"
done
echo READLY_ROLLED_BACK_DATA_RETAINED
