#!/bin/bash
# Enable the isolated Readly vhost after private readiness and monitoring checks.
set -Eeuo pipefail
umask 077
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
[[ ! -e "$available" && ! -L "$enabled" && ! -e "$enabled" ]]
# Existing virtual hosts must not be silently replaced.
configuration=$(nginx -T 2>/dev/null)
if awk '$1 == "server_name" && /[[:space:]]readly[.]graviquest[.]com([[:space:];]|$)/ {found=1} END {exit !found}' <<< "$configuration"; then
  echo 'Existing Readly vhost conflict; explicit review required' >&2
  exit 1
fi
nginx -t
for url in https://graviquest.com/ https://graviquest.com/api/health/ https://forum.graviquest.com/srv/status; do
  curl -fsS --max-time 10 -o /dev/null "$url"
done
install -d -m 0755 /var/www/readly-pilot-acme
rollback_route() {
  code=$?
  trap - ERR
  set +e
  # Never remove another application's vhost.
  if [[ -L "$enabled" && "$(readlink "$enabled")" == "$available" ]]; then rm "$enabled"; fi
  if grep -Fxq '# managed by Readly Phase 3' "$available"; then rm "$available"; fi
  nginx -t && systemctl reload nginx
  echo 'Readly ingress not activated; Readly-only data and files preserved.' >&2
  exit "$code"
}
trap rollback_route ERR
cat > "$available" <<'NG'
# managed by Readly Phase 3
server {
    listen 80;
    server_name readly.graviquest.com;
    location ^~ /.well-known/acme-challenge/ { root /var/www/readly-pilot-acme; }
    location / { return 404; }
}
NG
ln -s "$available" "$enabled"
nginx -t
systemctl reload nginx
certbot certonly --webroot -w /var/www/readly-pilot-acme -d readly.graviquest.com --non-interactive --keep-until-expiring
cert=/etc/letsencrypt/live/readly.graviquest.com
openssl x509 -in "$cert/fullchain.pem" -noout -checkhost readly.graviquest.com
openssl x509 -in "$cert/fullchain.pem" -noout -checkend 1209600
sed "s/@READLY_PORT@/$port/g" > "$available" <<'NG'
# managed by Readly Phase 3
limit_req_zone $binary_remote_addr zone=readly_pilot_request:10m rate=10r/s;
limit_req_zone $binary_remote_addr zone=readly_pilot_login:1m rate=10r/m;
limit_conn_zone $binary_remote_addr zone=readly_pilot_conn:1m;
# Keep request paths and status codes for monitoring without OAuth query parameters.
log_format readly_pilot '$remote_addr - - [$time_local] "$request_method $uri $server_protocol" $status $body_bytes_sent';
server {
    listen 80;
    server_name readly.graviquest.com;
    location ^~ /.well-known/acme-challenge/ { root /var/www/readly-pilot-acme; }
    location / { return 301 https://readly.graviquest.com$request_uri; }
}
server {
    listen 443 ssl;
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
    limit_req zone=readly_pilot_request burst=30 nodelay;
    limit_req_status 429;
    limit_conn readly_pilot_conn 8;
    access_log /var/log/nginx/readly-pilot-access.log readly_pilot;
    error_log /var/log/nginx/readly-pilot-error.log warn;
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
        proxy_pass http://127.0.0.1:@READLY_PORT@;
        proxy_set_header Host readly.graviquest.com;
        proxy_set_header X-Forwarded-Proto https;
    }
    location / {
        proxy_pass http://127.0.0.1:@READLY_PORT@;
        proxy_set_header Host readly.graviquest.com;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header X-Forwarded-For "";
    }
}
NG
# nginx workers only need to read the allowlist at reload (root master).
nginx -t
systemctl reload nginx
for url in https://graviquest.com/ https://graviquest.com/api/health/ https://forum.graviquest.com/srv/status; do
  curl -fsS --max-time 10 -o /dev/null "$url"
done
curl -fsS --max-time 10 --resolve readly.graviquest.com:443:127.0.0.1 https://readly.graviquest.com/readyz
curl -fsS --max-time 10 https://readly.graviquest.com/healthz
test "$(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 --resolve readly.graviquest.com:443:127.0.0.1 https://readly.graviquest.com/api/v1/library)" = 401
# Verify the session attributes without writing cookie values to logs.
curl -fsS --max-time 10 --resolve readly.graviquest.com:443:127.0.0.1 -D - -o /dev/null https://readly.graviquest.com/login |
  awk 'tolower($0) ~ /^set-cookie: __host-readly=/ {
    cookie=tolower($0)
    if (cookie ~ /; secure/ && cookie ~ /; httponly/ && cookie ~ /; samesite=strict/ &&
        cookie ~ /; path=\/([;[:space:]]|$)/ && cookie !~ /; domain=/) verified=1
  } END { exit !verified }'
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
trap - ERR
echo READLY_PILOT_INGRESS_ACTIVE
