#!/bin/bash
# Enable or refresh the isolated Readly vhost.
set -Eeuo pipefail
umask 077
mode=${1:-activate}
[[ $# -le 1 && ( "$mode" == activate || "$mode" == --refresh ) ]]
root=/var/lib/readly-pilot
etc=/etc/readly-pilot
[[ "$(id -u)" == 0 ]]
[[ "$(cat "$root/created-by")" == readly-pilot-v1 ]]
[[ "$(cat "$etc/created-by")" == readly-pilot-v1 ]]
exec 9>/run/lock/readly-pilot.lock
flock -n 9
port=$(cat "$etc/loopback-port")
[[ "$port" =~ ^1808[1-9]$ ]]
[[ "$(docker port readly-pilot-web 8080/tcp)" == "127.0.0.1:$port" ]]
systemctl is-active --quiet readly-pilot-health.timer
systemctl is-active --quiet certbot.timer
curl -fsS --max-time 5 -H 'Host: readly.graviquest.com' "http://127.0.0.1:$port/readyz"
# Only activate a provisioned application with sign-in for named testers.
login_page=$(curl -fsS --max-time 5 -H 'Host: readly.graviquest.com' "http://127.0.0.1:$port/login")
grep -Fq 'action="/login/github/start"' <<< "$login_page"
available=/etc/nginx/sites-available/readly-pilot
enabled=/etc/nginx/sites-enabled/readly-pilot
if [[ "$mode" == --refresh ]]; then
  [[ -f "$etc/active" && -f "$available" && ! -L "$available" ]]
  [[ -L "$enabled" && "$(readlink "$enabled")" == "$available" ]]
  grep -Fxq '# managed by Readly Phase 3' "$available"
  # Capture the previous traffic sample before the verification requests.
  bash "$(dirname "$0")/ingress-report.sh"
else
  [[ ! -e "$available" && ! -L "$available" && ! -L "$enabled" && ! -e "$enabled" ]]
fi
domain=readly.graviquest.com
cert=/etc/letsencrypt/live/$domain
# Keep the already issued lineage. Validate the leaf, chain and hostname before
# publishing a route, without requesting or replacing a certificate.
openssl verify -verify_hostname "$domain" -untrusted "$cert/chain.pem" "$cert/cert.pem"
openssl x509 -in "$cert/cert.pem" -noout -checkend 1209600
expected_cert=$(openssl x509 -in "$cert/cert.pem" -noout -sha256 -fingerprint)
echo "Readly issued leaf: $expected_cert"

if [[ "$mode" == --refresh ]]; then
  # Retain exactly the active Readly listener topology.
  listen_directives=$(awk '/^    listen .* ssl;$/ {print}' "$available")
  grep -Fxq '    listen 443 ssl;' <<< "$listen_directives"
else
  # Only read effective directives. Leave other vhosts and defaults alone.
  configuration=$(nginx -T 2>/dev/null)
  if awk -v domain="$domain" '
  /^[[:space:]]*#/ {next}
  {sub(/#.*/, "")}
  $1 == "server_name" {in_names=1}
  in_names {
    for (i=1; i<=NF; i++) {
      name=$i
      gsub(/["\047;]/, "", name)
      if (tolower(name)==domain) found=1
    }
    if ($0 ~ /;/) in_names=0
  }
  END {exit !found}
' <<< "$configuration"; then
    echo 'Existing Readly vhost conflict; explicit review required' >&2
    exit 1
  fi
fi

mapfile -t public_v4 < <(getent ahostsv4 "$domain" | awk '{print $1}' | sort -u)
mapfile -t public_v6 < <(getent -s dns hosts "$domain" | awk '$1 ~ /:/ && $1 !~ /^::ffff:/ {print $1}' | sort -u)
printf 'Readly DNS addresses: %d IPv4, %d IPv6\n' "${#public_v4[@]}" "${#public_v6[@]}"
[[ ${#public_v4[@]} -gt 0 || ${#public_v6[@]} -gt 0 ]]
for family in -4 -6; do
  printf 'Existing TCP 443 socket addresses (%s):\n' "$family"
  ss "$family" -H -ltn '( sport = :443 )' | awk '{print $4}'
done

# An address-specific listener takes precedence over a wildcard listener. Join
# existing TCP SSL groups for loopback and the public DNS addresses if present.
if [[ "$mode" == activate ]]; then
  declared_tls=$(awk '
  /^[[:space:]]*#/ {next}
  $1=="listen" {
    sub(/#.*/, "")
    if ($0 !~ /[[:space:]]ssl([[:space:];]|$)/ || $0 ~ /[[:space:]]quic([[:space:];]|$)/) next
    address=$2
    sub(/;$/, "", address)
    print address
  }
' <<< "$configuration")
  listen_directives='    listen 443 ssl;'
  declare -A readly_listens=()
  add_existing_listener() {
    local socket=$1
    if grep -Fqx -- "$socket" <<< "$declared_tls" && [[ -z "${readly_listens[$socket]:-}" ]]; then
      listen_directives+=$'\n'"    listen $socket ssl;"
      readly_listens[$socket]=1
    fi
  }
  for address in 127.0.0.1 "${public_v4[@]}"; do
    # The wildcard IPv4 group is already in the template.
    [[ "$address" != 0.0.0.0 ]] || continue
    add_existing_listener "$address:443"
  done
  if ((${#public_v6[@]})); then
    listen_directives+=$'\n''    listen [::]:443 ssl;'
    readly_listens['[::]:443']=1
  fi
  add_existing_listener '[::]:443'
  add_existing_listener '[::1]:443'
  for address in "${public_v6[@]}"; do
    add_existing_listener "[$address]:443"
  done
fi
printf 'Readly HTTPS listeners:\n%s\n' "$listen_directives"

# Capture the pre-change loopback SNI result without trusting a mismatched peer.
old_sni=$(timeout 6 openssl s_client -connect 127.0.0.1:443 -servername "$domain" \
  -verify_hostname "$domain" -verify_return_error -brief </dev/null 2>&1 || :)
printf 'Loopback SNI before activation:\n'
awk '/depth=0 |subject=|Peer certificate:|Verification:|verify error:|connect:errno=/ {print}' <<< "$old_sni"
nginx -t
service_urls=(https://graviquest.com/ https://graviquest.com/api/health/
  https://graviquest.com/workspace/ https://cloud.graviquest.com/status.php
  https://forum.graviquest.com/srv/status)
service_status() {
  for url in "${service_urls[@]}"; do
    status=$(curl -fsSL --max-redirs 5 --max-time 10 -o /dev/null -w '%{http_code}' "$url") || return
    printf '%s %s\n' "$url" "$status"
  done
}
baseline=$(service_status)
printf 'Public service baseline:\n%s\n' "$baseline"
if [[ "$mode" == activate ]]; then install -d -m 0755 /var/www/readly-pilot-acme; fi
work=$(mktemp -d /etc/nginx/sites-available/.readly-route.XXXXXX)
trap 'rm -rf -- "$work"' EXIT
if [[ "$mode" == --refresh ]]; then cp -p "$available" "$work/previous"; fi
rollback_route() {
  code=$?
  [[ "$BASHPID" == "$$" ]] || return "$code"
  trap - ERR
  set +e
  if [[ "$mode" == --refresh ]]; then
    mv -f -- "$work/previous" "$available"
  else
    if [[ -L "$enabled" && "$(readlink "$enabled")" == "$available" ]]; then rm "$enabled"; fi
    if grep -Fxq '# managed by Readly Phase 3' "$available"; then rm "$available"; fi
  fi
  if nginx -t && systemctl reload nginx; then
    echo 'Restored the Readly ingress state from before this operation.' >&2
  else
    echo 'Readly ingress rollback needs operator attention.' >&2
  fi
  exit "$code"
}
trap rollback_route ERR
# Install just the final Readly vhost and reload once. Keep the existing ACME webroot.
awk -v port="$port" -v listeners="$listen_directives" '
  /^    @READLY_TLS_LISTENERS@$/ {print listeners; next}
  {gsub(/@READLY_PORT@/, port); print}
' > "$work/next" <<'NG'
# managed by Readly Phase 3
limit_req_zone $binary_remote_addr zone=readly_pilot_request:10m rate=10r/s;
limit_req_zone $binary_remote_addr zone=readly_pilot_login:1m rate=10r/m;
limit_req_zone $binary_remote_addr zone=readly_pilot_assets:2m rate=40r/s;
limit_conn_zone $binary_remote_addr zone=readly_pilot_conn:1m;
limit_conn_zone $binary_remote_addr zone=readly_pilot_asset_conn:1m;
# Keep request paths and status codes for monitoring without OAuth query parameters.
log_format readly_pilot '$remote_addr - - [$time_local] "$request_method $uri $server_protocol" $status $body_bytes_sent'
                       ' upstream=$upstream_status rate=$limit_req_status connections=$limit_conn_status';
server {
    listen 80;
    server_name readly.graviquest.com;
    location ^~ /.well-known/acme-challenge/ { root /var/www/readly-pilot-acme; }
    location / { return 301 https://readly.graviquest.com$request_uri; }
}
server {
    @READLY_TLS_LISTENERS@
    server_name readly.graviquest.com;
    ssl_certificate /etc/letsencrypt/live/readly.graviquest.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/readly.graviquest.com/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    if ($http_host != "readly.graviquest.com") { return 400; }
    client_max_body_size 16m;
    client_body_timeout 15s;
    client_header_timeout 15s;
    proxy_connect_timeout 5s;
    proxy_send_timeout 45s;
    proxy_read_timeout 50s;
    limit_req zone=readly_pilot_request burst=30 delay=15;
    limit_req_status 429;
    limit_conn readly_pilot_conn 16;
    limit_conn_status 429;
    error_page 429 = @readly_busy;
    access_log /var/log/nginx/readly-pilot-access.log readly_pilot;
    error_log /var/log/nginx/readly-pilot-error.log warn;
    location @readly_busy {
        default_type application/json;
        add_header Cache-Control no-store always;
        add_header Strict-Transport-Security max-age=31536000 always;
        add_header X-Content-Type-Options nosniff always;
        add_header Retry-After 2 always;
        return 429 '{"error":"Readly is busy. Wait a moment and try again."}';
    }
    location @readly_login_busy {
        default_type application/json;
        add_header Cache-Control no-store always;
        add_header Strict-Transport-Security max-age=31536000 always;
        add_header X-Content-Type-Options nosniff always;
        add_header Retry-After 6 always;
        return 429 '{"error":"Too many sign-in requests. Wait a moment and try again."}';
    }
    # Public liveness is a minimal, non-sensitive endpoint for off-host monitoring.
    location = /healthz {
        proxy_pass http://127.0.0.1:@READLY_PORT@;
        proxy_set_header Host readly.graviquest.com;
        proxy_hide_header Server;
    }
    location = /readyz {
        allow 127.0.0.1;
        allow ::1;
        deny all;
        proxy_pass http://127.0.0.1:@READLY_PORT@;
        proxy_set_header Host readly.graviquest.com;
    }
    location ~ ^/login(?:/(?:github|oidc)/(?:start|callback))?$ {
        # Nginx error messages may include the raw callback query.
        error_log /dev/null crit;
        limit_req zone=readly_pilot_login burst=5 nodelay;
        limit_conn readly_pilot_conn 8;
        error_page 429 = @readly_login_busy;
        proxy_pass http://127.0.0.1:@READLY_PORT@;
        proxy_set_header Host readly.graviquest.com;
        proxy_set_header X-Forwarded-Proto https;
    }
    location ~ ^/(?:static/|vendor/katex/dist/|editor/editor\.js$) {
        limit_req zone=readly_pilot_assets burst=120 nodelay;
        limit_conn readly_pilot_asset_conn 32;
        proxy_pass http://127.0.0.1:@READLY_PORT@;
        proxy_set_header Host readly.graviquest.com;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header X-Forwarded-For "";
    }
    location / {
        proxy_pass http://127.0.0.1:@READLY_PORT@;
        proxy_set_header Host readly.graviquest.com;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header X-Forwarded-For "";
    }
}
NG
mv -f -- "$work/next" "$available"
if [[ "$mode" == activate ]]; then ln -s "$available" "$enabled"; fi
if nginx_result=$(nginx -t 2>&1); then
  printf '%s\n' "$nginx_result"
else
  printf '%s\n' "$nginx_result" >&2
  false
fi
if grep -Fq "conflicting server name \"$domain\"" <<< "$nginx_result"; then
  echo 'Nginx ignored the Readly server name because it conflicts with another vhost.' >&2
  false
fi
systemctl reload nginx

# A reload requests new workers asynchronously. Do not send an unverified
# request or declare failure only because the old worker is still serving.
wait_verified_https() {
  local label=$1 expected=$2 detail attempt
  shift 2
  for attempt in {1..12}; do
    if detail=$(curl -fsS --noproxy '*' --connect-timeout 2 --max-time 4 "$@" 2>&1) &&
      grep -Fq -- "$expected" <<< "$detail"; then
      printf '%s: %s\n' "$label" "$detail"
      return 0
    fi
    sleep 1
  done
  printf '%s failed: %s\n' "$label" "$detail" >&2
  return 1
}
wait_verified_https 'Readly verified loopback SNI and readiness' '"status":"ready"' \
  --resolve "$domain:443:127.0.0.1" "https://$domain/readyz"
peer_certificate=$(timeout 8 openssl s_client -connect 127.0.0.1:443 -servername "$domain" \
  -verify_hostname "$domain" -verify_return_error -showcerts </dev/null)
served_cert=$(openssl x509 -noout -sha256 -fingerprint <<< "$peer_certificate")
[[ "$served_cert" == "$expected_cert" ]]
printf 'Readly leaf actually served on loopback: %s\n' "$served_cert"
if ((${#public_v4[@]})); then
  wait_verified_https 'Readly public IPv4 HTTPS' '"status":"ok"' -4 "https://$domain/healthz"
fi
if ((${#public_v6[@]})); then
  wait_verified_https 'Readly public IPv6 HTTPS' '"status":"ok"' -6 "https://$domain/healthz"
fi
after=$(service_status)
printf 'Public services after Readly reload:\n%s\n' "$after"
[[ "$after" == "$baseline" ]]
test "$(curl -sS --noproxy '*' -o /dev/null -w '%{http_code}' --max-time 5 \
  --resolve "$domain:443:127.0.0.1" "https://$domain/api/v1/library")" = 401
# Verify the session attributes without writing cookie values to logs.
curl -fsS --noproxy '*' --max-time 10 --resolve "$domain:443:127.0.0.1" -D - -o /dev/null "https://$domain/login" |
  awk 'tolower($0) ~ /^set-cookie: __host-readly=/ {
    cookie=tolower($0)
    if (cookie ~ /; secure/ && cookie ~ /; httponly/ && cookie ~ /; samesite=strict/ &&
        cookie ~ /; path=\/([;[:space:]]|$)/ && cookie !~ /; domain=/) verified=1
  } END { exit !verified }'
if [[ "$mode" == activate ]]; then
  [[ ! -e /etc/letsencrypt/renewal-hooks/deploy/readly-pilot ]]
  certbot renew --dry-run --cert-name readly.graviquest.com --non-interactive
  cat > /etc/letsencrypt/renewal-hooks/deploy/readly-pilot <<'HOOK'
#!/bin/sh
case " ${RENEWED_DOMAINS:-} " in
  *" readly.graviquest.com "*) nginx -t && systemctl reload nginx ;;
esac
HOOK
  chmod 0755 /etc/letsencrypt/renewal-hooks/deploy/readly-pilot
  touch "$etc/active"
else
  bash "$(dirname "$0")/ingress-report.sh"
fi
trap - ERR
printf 'READLY_PILOT_INGRESS_ACTIVE mode=%s\n' "$mode"
