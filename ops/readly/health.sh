#!/bin/bash
set -euo pipefail
root=/var/lib/readly-pilot
etc=/etc/readly-pilot
[[ "$(cat "$root/created-by")" == readly-pilot-v1 ]]
[[ "$(cat "$etc/created-by")" == readly-pilot-v1 ]]
mountpoint -q "$root/data"
# Avoid probing midway through a Readly infrastructure change.
exec 9>/run/lock/readly-pilot.lock
flock -n 9 || exit 0
port=$(cat "$etc/loopback-port")
[[ "$port" =~ ^1808[1-9]$ ]]
systemctl is-active --quiet readly-pilot-db.service
systemctl is-active --quiet readly-pilot-web.service
systemctl is-active --quiet readly-pilot-health.timer
systemctl is-active --quiet certbot.timer
curl -fsS --max-time 8 -H 'Host: readly.graviquest.com' "http://127.0.0.1:$port/healthz"
curl -fsS --max-time 8 -H 'Host: readly.graviquest.com' "http://127.0.0.1:$port/readyz"
docker exec readly-pilot-db pg_isready -h 127.0.0.1 -U readly_admin -d postgres
docker inspect -f '{{.HostConfig.Memory}} {{.HostConfig.MemorySwap}} {{.HostConfig.NanoCpus}} {{.State.OOMKilled}}' readly-pilot-web | grep -Fx '536870912 536870912 1000000000 false'
docker inspect -f '{{.HostConfig.Memory}} {{.HostConfig.MemorySwap}} {{.HostConfig.NanoCpus}} {{.State.OOMKilled}}' readly-pilot-db | grep -Fx '402653184 402653184 500000000 false'
docker stats --no-stream --format '{{.Name}} {{.CPUPerc}} {{.MemUsage}}' readly-pilot-web readly-pilot-db
df -h --output=target,size,used,avail,pcent "$root/data" "$root"
awk '/^(MemTotal|MemAvailable|SwapTotal|SwapFree):/ {print}' /proc/meminfo
(( $(df --output=avail -B1 "$root/data" | tail -1) > 536870912 ))
(( $(df --output=avail -B1 "$root" | tail -1) > 20 * 1024**3 ))
awk '/^SwapFree:/ {if($2 < 786432) exit 1}' /proc/meminfo
if [[ -e "$etc/active" ]]; then
  curl -fsS --max-time 8 https://readly.graviquest.com/healthz
  openssl x509 -in /etc/letsencrypt/live/readly.graviquest.com/fullchain.pem -noout -enddate -checkend 1209600
  if [[ -f /var/log/nginx/readly-pilot-access.log ]]; then
    # Bounded recent request error sample; do not log document paths or IPs.
    tail -n 200 /var/log/nginx/readly-pilot-access.log | awk '$9 ~ /^5[0-9][0-9]$/ {n++} END{print "recent_5xx=" n+0; if(n>20) exit 1}'
  fi
fi
echo READLY_HEALTH_OK
