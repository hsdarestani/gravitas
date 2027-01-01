#!/bin/bash
# Report bounded, aggregate Readly telemetry in the public Actions log.
set -euo pipefail

access=/var/log/nginx/readly-pilot-access.log
errors=/var/log/nginx/readly-pilot-error.log
if [[ -f "$access" ]]; then
  tail -n 1000 "$access" | awk '
    $9 ~ /^[1-5][0-9][0-9]$/ {
      total++
      if ($9 != 429 && $9 !~ /^5/) next
      path = $7
      if (path == "/api/v1/library") group = "library"
      else if (path == "/api/v1/config") group = "preferences"
      else if (path ~ /^\/api\//) group = "api"
      else if (path ~ /^\/(static\/|vendor\/|editor\/)/) group = "asset"
      else if (path ~ /^\/login(\/|$)/) group = "auth"
      else group = "other"
      source = "unknown"
      for (i=11; i<=NF; i++) {
        if ($i == "upstream=" $9) source = "upstream"
        if ($i == "rate=REJECTED") source = "nginx-request-limit"
        if ($i == "connections=REJECTED") source = "nginx-concurrency-limit"
      }
      counts[$9 " " group " " source]++
    }
    END {
      print "readly_access_sample_requests=" total+0
      for (key in counts) print "readly_access_errors " key " " counts[key]
    }'
fi
if [[ -f "$errors" ]]; then
  tail -n 1000 "$errors" | awk '
    /limiting requests,/ && /zone "readly_pilot_request"/ {
      if ($0 ~ /request: "[A-Z]+ \/api\/v1\/library[ ?]/) library++
      else if ($0 ~ /request: "[A-Z]+ \/api\/v1\/config[ ?]/) config++
      requests++
    }
    /limiting requests,/ && /zone "readly_pilot_assets"/ {assets++}
    /limiting connections/ && /zone "readly_pilot_.*conn"/ {connections++}
    END {
      printf "readly_nginx_rejections requests=%d library=%d preferences=%d assets=%d connections=%d\n",
        requests, library, config, assets, connections
    }'
fi
docker logs --since 30m --tail 2000 readly-pilot-web 2>&1 | awk '
  /"event": "request.completed"/ && match($0, /"status": [1-5][0-9][0-9]/) {
    status = substr($0, RSTART + 10, 3)
    total++
    if (status == "429" || status ~ /^5/) counts[status]++
  }
  END {
    print "readly_upstream_sample_requests=" total+0
    for (status in counts) print "readly_upstream_errors " status " " counts[status]
  }'
