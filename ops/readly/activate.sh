#!/bin/bash
# Enable only the Readly vhost, after delivery and independently verified restore.
set -Eeuo pipefail
umask 077
root=/var/lib/readly-pilot
etc=/etc/readly-pilot
bundle="$1"
[[ "$(id -u)" == 0 ]]
[[ "$(cat "$root/created-by")" == readly-pilot-v1 ]]
[[ "$(cat "$etc/created-by")" == readly-pilot-v1 ]]
exec 9>/run/lock/readly-pilot.lock
flock -n 9
digest=$(cat "$bundle/restore-confirmed-sha256")
[[ "$digest" =~ ^[a-f0-9]{64}$ ]]
# The owner must confirm the actual decrypted, isolated restoration of a
# delivered archive (not just successful capture or a manifest check).
python3 - "$digest" "$root/backups" <<'PY'
import hashlib,json,pathlib,sys
digest, directory = sys.argv[1],pathlib.Path(sys.argv[2])
for p in directory.glob("readly-production_*.tar.age"):
    receipt=p.with_suffix(".receipt.json")
    if receipt.is_file():
        r=json.loads(receipt.read_text())
        if r.get("complete") and r.get("manifest_receipt",0)>0 and r["sha256"]==digest:
            with p.open("rb") as f:
                if hashlib.file_digest(f,"sha256").hexdigest()==digest: break
else: raise SystemExit("No delivered archive matches independent restore confirmation")
PY
python3 /opt/readly-pilot/backup.py verify
systemctl is-active --quiet readly-pilot-backup.timer
systemctl is-active --quiet readly-pilot-health.timer
systemctl is-active --quiet certbot.timer
curl -fsS --max-time 5 -H 'Host: readly.graviquest.com' http://127.0.0.1:18081/readyz
# Explicit CIDR allowlist, including IPv4/IPv6. Don't accept universal or private
# proxy networks that would expose the app to all public visitors.
python3 - "$bundle/pilot-cidrs" "$etc/allow.conf" <<'PY'
import ipaddress,pathlib,sys
infile,out=map(pathlib.Path,sys.argv[1:])
networks=[ipaddress.ip_network(x.strip(),strict=True) for x in infile.read_text().replace(",","\n").splitlines() if x.strip()]
if not 1 <= len(networks) <= 20 or any(not n.is_global or n.prefixlen < (24 if n.version==4 else 56) for n in networks):
    raise SystemExit("Configure explicit authorized public pilot CIDRs (at most /24 or /56)")
out.write_text("allow 127.0.0.1;\nallow ::1;\n"+"".join(f"allow {n};\n" for n in networks)+"deny all;\n")
PY
available=/etc/nginx/sites-available/readly-pilot
enabled=/etc/nginx/sites-enabled/readly-pilot
[[ ! -e "$available" && ! -L "$enabled" && ! -e "$enabled" ]]
# Existing virtual hosts must not be silently replaced.
if nginx -T 2>/dev/null | grep -E '^[[:space:]]*server_name[[:space:]]' | grep -Fq 'readly.graviquest.com'; then
  echo 'Existing Readly vhost conflict; explicit review required' >&2
  exit 1
fi
nginx -t
for url in https://graviquest.com/ https://graviquest.com/api/health/ https://forum.graviquest.com/srv/status; do
  curl -fsS --max-time 10 -o /dev/null "$url"
done
install -d -m 0755 "$root/acme" # root parent remains inaccessible; ACME webroot below is separately exposed.
install -d -m 0755 /var/www/readly-pilot-acme
rollback_route() {
  code=$?
  trap - ERR
  set +e
  # Never remove another application's vhost.
  if [[ -L "$enabled" && "$(readlink "$enabled")" == "$available" ]]; then rm "$enabled"; fi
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
nginx -t && systemctl reload nginx
certbot certonly --webroot -w /var/www/readly-pilot-acme -d readly.graviquest.com --non-interactive --keep-until-expiring
cert=/etc/letsencrypt/live/readly.graviquest.com
openssl x509 -in "$cert/fullchain.pem" -noout -checkhost readly.graviquest.com
openssl x509 -in "$cert/fullchain.pem" -noout -checkend 1209600
cat > "$available" <<'NG'
# managed by Readly Phase 3
limit_req_zone $binary_remote_addr zone=readly_pilot_request:10m rate=10r/s;
limit_req_zone $binary_remote_addr zone=readly_pilot_login:1m rate=10r/m;
limit_conn_zone $binary_remote_addr zone=readly_pilot_conn:1m;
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
    access_log /var/log/nginx/readly-pilot-access.log combined;
    error_log /var/log/nginx/readly-pilot-error.log warn;
    # Public liveness is a minimal, non-sensitive endpoint for off-host monitoring.
    location = /healthz {
        proxy_pass http://127.0.0.1:18081;
        proxy_set_header Host readly.graviquest.com;
        proxy_hide_header Server;
    }
    location = /login {
        include /etc/readly-pilot/allow.conf;
        limit_req zone=readly_pilot_login burst=5 nodelay;
        proxy_pass http://127.0.0.1:18081;
        proxy_set_header Host readly.graviquest.com;
        proxy_set_header X-Forwarded-Proto https;
    }
    location / {
        include /etc/readly-pilot/allow.conf;
        proxy_pass http://127.0.0.1:18081;
        proxy_set_header Host readly.graviquest.com;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header X-Forwarded-For "";
    }
}
NG
# nginx workers only need to read the allowlist at reload (root master).
nginx -t && systemctl reload nginx
for url in https://graviquest.com/ https://graviquest.com/api/health/ https://forum.graviquest.com/srv/status; do
  curl -fsS --max-time 10 -o /dev/null "$url"
done
curl -fsS --max-time 10 --resolve readly.graviquest.com:443:127.0.0.1 https://readly.graviquest.com/readyz
curl -fsS --max-time 10 https://readly.graviquest.com/healthz
test "$(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 --resolve readly.graviquest.com:443:127.0.0.1 https://readly.graviquest.com/api/v1/library)" = 401
[[ ! -e /etc/letsencrypt/renewal-hooks/deploy/readly-pilot ]]
cat > /etc/letsencrypt/renewal-hooks/deploy/readly-pilot <<'HOOK'
#!/bin/sh
case " ${RENEWED_DOMAINS:-} " in
  *" readly.graviquest.com "*) nginx -t && systemctl reload nginx ;;
esac
HOOK
chmod 0755 /etc/letsencrypt/renewal-hooks/deploy/readly-pilot
printf '%s\n' "$digest" > "$etc/restore-confirmed-sha256"
touch "$etc/active"
trap - ERR
echo READLY_PILOT_INGRESS_ACTIVE
