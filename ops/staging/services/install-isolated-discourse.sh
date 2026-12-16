#!/usr/bin/env bash
# Install an isolated staging Discourse on the authorized GraviQuest host.
set -Eeuo pipefail
umask 077
source_root=$(realpath "${1:?stage operations checkout}")
test "$(id -u)" -eq 0
test "$(cat /etc/gravitas-workspace-staging/created-by)" = gravitas-workspace-staging
test "$(systemctl show gravitas-workspace-staging -p User --value)" = gq-workspace-stage
systemctl is-active --quiet docker nginx gravitas-backend gravitas-workspace-staging
exec 8>/run/lock/graviquest-staging-discourse.lock
flock -n 8

host=forum-staging.graviquest.com
name=graviquest-forum-stage
port=18882
network=graviquest-staging-forum
base=/opt/graviquest-staging-discourse
shared=/var/lib/graviquest-staging/discourse
image=/var/lib/graviquest-staging/discourse-stage-volume.ext4
etc=/etc/gravitas-workspace-staging
log=/var/log/graviquest-staging-forum-install.log
unit=/etc/systemd/system/graviquest-staging-forum.service
vhost=/etc/nginx/sites-available/graviquest-forum-staging
enabled=/etc/nginx/sites-enabled/graviquest-forum-staging
acme=/var/www/graviquest-forum-stage-acme
cert=/etc/letsencrypt/live/$host

same_host_health() {
    curl --noproxy '*' -fsS --max-time 12 --resolve graviquest.com:443:127.0.0.1       https://graviquest.com/api/health/ | python3 -c 'import json,sys; assert json.load(sys.stdin)["database"] == "ok"'
    curl --noproxy '*' -fsS --max-time 12 --resolve forum.graviquest.com:443:127.0.0.1       https://forum.graviquest.com/srv/status >/dev/null
}
same_host_health
existing_running=false
if test "$(docker inspect -f '{{.State.Running}}' "$name" 2>/dev/null || true)" = true; then
    existing_running=true
fi
python3 - "$host" "$existing_running" <<'PY'
import os, shutil, socket, sys
from pathlib import Path

def addresses(host):
    return {entry[4][0] for entry in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}

expected = addresses("staging.graviquest.com")
actual = addresses(sys.argv[1])
if not actual or not actual <= expected:
    raise SystemExit("The staging forum DNS does not target the existing staging host.")
resuming_running = sys.argv[2] == "true"
stat = {k: int(v.split()[0]) for k, v in (
    line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines()
) if v.strip().endswith("kB")}
available = stat["MemAvailable"] // 1024
disk_gib = shutil.disk_usage("/var/lib").free // 2**30
docker_gib = shutil.disk_usage("/var/lib/docker").free // 2**30
load = os.getloadavg()[0]
mode = "existing runtime resume" if resuming_running else "capped bootstrap"
print(f"Shared host budget ({mode}): {available} MiB available RAM, {disk_gib} GiB state filesystem free, "
      f"{docker_gib} GiB Docker free, {os.cpu_count()} CPUs, one-minute load {load:.2f}.")
minimum = 2050 if resuming_running else 2500
if available < minimum or min(disk_gib, docker_gib) < 14:
    if resuming_running:
        raise SystemExit("The host lacks headroom to resume the existing capped staging forum runtime.")
    raise SystemExit("The host lacks headroom for the capped bootstrap plus production reserve.")
if load >= (os.cpu_count() or 1) * 0.9:
    raise SystemExit("The host is busy. Retry the bounded staging bootstrap after load subsides.")
PY

for target in "$base" "$shared" "$image" "$vhost" "$etc/forum-stage.env" \
    "$acme" "$acme/.well-known" "$acme/.well-known/acme-challenge"; do
    test ! -L "$target"
done
if test -e "$vhost"; then grep -Fxq '# Managed GraviQuest isolated staging forum' "$vhost"; fi
if test -e "$enabled" || test -L "$enabled"; then test "$(readlink "$enabled")" = "$vhost"; fi
if ! docker inspect "$name" >/dev/null 2>&1; then test -z "$(ss -lntH sport = :$port)"; fi
if docker network inspect "$network" >/dev/null 2>&1; then
    test "$(docker network inspect -f '{{index .Labels "graviquest.scope"}}' "$network")" = staging-forum
else
    docker network create --label graviquest.scope=staging-forum "$network" >/dev/null
fi

install -d -m 0755 /var/lib/graviquest-staging "$shared" "$base"
# Nginx runs unprivileged. Set each public directory explicitly, including
# directories left by an earlier attempt with a private umask.
install -d -m 0755 -o root -g root "$acme" "$acme/.well-known" "$acme/.well-known/acme-challenge"
install -d -m 0700 "$base/private"
if ! test -e "$image"; then
    (set -o noclobber; : > "$image")
    fallocate -l 6G "$image"
    mkfs.ext4 -q -F -L gq-forum-stage "$image"
fi
test "$(stat -c '%u:%a:%s' "$image")" = "0:600:6442450944"
mount_name=$(systemd-escape --path --suffix=mount "$shared")
cat > "/etc/systemd/system/$mount_name" <<UNIT
[Unit]
Description=GraviQuest isolated staging forum storage
[Mount]
What=$image
Where=$shared
Type=ext4
Options=loop,nodev,nosuid
UNIT
systemctl daemon-reload
systemctl start "$mount_name"
mount_source=$(findmnt -rn -o SOURCE --mountpoint "$shared")
test "$(losetup -n -O BACK-FILE "$mount_source")" = "$image"
mountpoint -q "$shared"

if ! test -f "$base/private/connect-secret"; then
    openssl rand -hex 48 > "$base/private/connect-secret"
fi
integration=$shared/graviquest-stage-integration
install -d -m 0700 -o 1000 -g 1000 "$integration"
if ! test -f "$integration/webhook-secret"; then
    openssl rand -hex 48 > "$integration/webhook-secret"
    chown 1000:1000 "$integration/webhook-secret"
fi
install -m 0600 -o 1000 -g 1000 "$source_root/ops/staging/services/seed-isolated-discourse.rb" "$integration/seed.rb"

launcher=$base/launcher
pins=$source_root/ops/discourse/render_config.py
pinned=$(python3 -c 'import runpy,sys; print(runpy.run_path(sys.argv[1])["DOCKER_COMMIT"])' "$pins")
if ! test -d "$launcher/.git"; then
    git init -q "$launcher"
    git -C "$launcher" remote add origin https://github.com/discourse/discourse_docker.git
fi
test "$(git -C "$launcher" remote get-url origin)" = https://github.com/discourse/discourse_docker.git
if ! test "$(git -C "$launcher" rev-parse --verify HEAD 2>/dev/null || true)" = "$pinned"; then
    git -C "$launcher" -c gc.auto=0 fetch --quiet --depth=1 origin "$pinned"
    git -C "$launcher" checkout --quiet --detach "$pinned"
fi
install -d -m 0700 "$launcher/containers"
if ! test -e "$log"; then install -m 0600 /dev/null "$log"; fi

render() {
    python3 - "$source_root" "$base" "$launcher" "$name" "$1" <<'PY'
import json, runpy, sys
from pathlib import Path

source, private, launcher, name, mode = sys.argv[1:]
script = runpy.run_path(str(Path(source) / "ops/staging/services/discourse.py"), run_name="stage_discourse_configuration")
secret = (Path(private) / "private/connect-secret").read_text().strip()
data = script["configuration"](secret)
params = data["params"]
params.update(db_shared_buffers="96MB", db_work_mem="4MB", db_max_connections="35")
data["env"].update(
    UNICORN_WORKERS="1", UNICORN_SIDEKIQS="1", DISCOURSE_SIDEKIQ_CONCURRENCY="1",
    DISCOURSE_DISABLE_EMAILS="yes", DISCOURSE_SKIP_EMAIL_SETUP="1", DISCOURSE_FORCE_HTTPS="true",
    DISCOURSE_SMTP_ADDRESS="127.0.0.1",
    DISCOURSE_ENABLE_CORS="true", DISCOURSE_CORS_ORIGIN="https://staging.graviquest.com",
    GQ_STAGE_FORUM="1",
)
memory = "2g" if mode == "bootstrap" else "1550m"
data["docker_args"] = (
    f"--network=graviquest-staging-forum --memory={memory} --memory-swap={memory} "
    "--cpus=1 --pids-limit=384 --log-opt max-size=5m --log-opt max-file=2 "
    "--label=graviquest.scope=staging-forum"
)
Path(launcher, "containers", name + ".yml").write_text(json.dumps(data))
PY
}

if ! docker inspect "$name" >/dev/null 2>&1; then
    cd "$launcher"
    if ! docker image inspect "local_discourse/$name" >/dev/null 2>&1; then
        render bootstrap
        if ! ./launcher bootstrap "$name" >> "$log" 2>&1; then
            echo "Staging Discourse bootstrap failed. Inspect the root-only stage installation log." >&2
            exit 1
        fi
    fi
    render runtime
    if ! ./launcher start "$name" >> "$log" 2>&1; then
        echo "Staging Discourse startup failed. Inspect the root-only stage installation log." >&2
        exit 1
    fi
fi
test "$(docker inspect -f '{{index .Config.Labels "graviquest.scope"}}' "$name")" = staging-forum
test "$(docker inspect -f '{{range $p,$bindings := .HostConfig.PortBindings}}{{range $bindings}}{{.HostIp}}:{{.HostPort}}{{end}}{{end}}' "$name")" = "127.0.0.1:$port"
test "$(docker inspect -f '{{.HostConfig.Memory}}' "$name")" -eq 1625292800
docker update --restart=no "$name" >/dev/null
cat > "$unit" <<UNIT
[Unit]
Description=GraviQuest isolated staging Discourse
Requires=docker.service $mount_name
After=docker.service $mount_name
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/bin/docker start $name
ExecStop=/usr/bin/docker stop --time 20 $name
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable graviquest-staging-forum.service >/dev/null
if test "$(docker inspect -f '{{.State.Running}}' "$name")" != true; then systemctl start graviquest-staging-forum.service; fi

ready=false
for attempt in {1..36}; do
    if curl --noproxy '*' -fsS --max-time 5 -H "Host: $host" -H 'X-Forwarded-Proto: https'       "http://127.0.0.1:$port/srv/status" >/dev/null 2>&1; then ready=true; break; fi
    sleep 5
done
test "$ready" = true
seed_log=$(mktemp "$base/private/seed.XXXXXX")
if ! docker exec -u discourse -w /var/www/discourse "$name" bundle exec rails runner \
    /shared/graviquest-stage-integration/seed.rb > "$seed_log" 2>&1; then
    sed -nE 's/^.*\(([A-Z][A-Za-z0-9_:]{1,90})\)$/Staging seed exception: \1/p; /^Staging seed step: [a-z-]+$/p' "$seed_log" | tail -10 >&2
    exit 1
fi
test -s "$integration/annotation-api-key"
test -s "$integration/logout-api-key"

nginx_checkpoint=$(mktemp -d "$base/private/ingress.XXXXXX")
if test -f "$vhost"; then cp -a "$vhost" "$nginx_checkpoint/vhost"; fi
if test -L "$enabled"; then touch "$nginx_checkpoint/enabled"; fi
restore_ingress() {
    local rc=$?
    if test "$rc" -ne 0; then
        if test -f "$nginx_checkpoint/vhost"; then
            cp -a "$nginx_checkpoint/vhost" "$vhost"
        else
            rm -f -- "$vhost"
        fi
        if test ! -f "$nginx_checkpoint/enabled"; then rm -f -- "$enabled"; fi
        nginx -t && systemctl reload nginx
        same_host_health || true
    fi
}
trap restore_ingress EXIT
verify_acme_webroot() (
    local attempt probe path origin_status public_status
    probe=$(mktemp "$acme/.well-known/acme-challenge/gq-preflight.XXXXXXXX")
    trap 'rm -f -- "$probe"' EXIT
    printf '%s\n' "$(basename "$probe")" > "$probe"
    chmod 0644 "$probe"
    path="/.well-known/acme-challenge/${probe##*/}"
    origin_status=''
    for attempt in {1..20}; do
        if origin_status=$(curl --noproxy '*' -fsS --max-time 5 --resolve "$host:80:127.0.0.1" \
               "http://$host$path" 2>/dev/null) && [[ "$origin_status" == "${probe##*/}" ]]; then
            break
        fi
        sleep 0.5
    done
    if [[ "$origin_status" != "${probe##*/}" ]]; then
        echo "The staging Nginx worker could not serve the ACME webroot probe." >&2
        return 1
    fi
    public_status=''
    for attempt in {1..20}; do
        if public_status=$(curl --noproxy '*' -fsS --max-time 8 "http://$host$path" 2>/dev/null) &&
           [[ "$public_status" == "${probe##*/}" ]]; then
            break
        fi
        sleep 0.5
    done
    if [[ "$public_status" != "${probe##*/}" ]]; then
        echo "The staging ACME webroot probe did not resolve through public DNS." >&2
        return 1
    fi
    echo "The staging ACME webroot is readable through local and public HTTP."
)
if ! test -f "$cert/fullchain.pem"; then
    cat > "$vhost" <<NGINX
# Managed GraviQuest isolated staging forum
server {
    listen 80;
    server_name $host;
    location ^~ /.well-known/acme-challenge/ { root $acme; }
    location / { return 503; }
}
NGINX
    ln -sfn "$vhost" "$enabled"
    nginx -t
    systemctl reload nginx
    verify_acme_webroot
    # Certbot's webroot files must be readable by the Nginx worker. Its
    # account directories and private keys retain Certbot's own permissions.
    (umask 022; certbot certonly --webroot -w "$acme" -d "$host" --non-interactive --keep-until-expiring)
fi
test -s "$cert/fullchain.pem"
test -s "$cert/privkey.pem"
cat > "$vhost" <<'NGINX'
# Managed GraviQuest isolated staging forum
server {
    listen 80;
    server_name forum-staging.graviquest.com;
    location ^~ /.well-known/acme-challenge/ { root /var/www/graviquest-forum-stage-acme; }
    location / { return 301 https://forum-staging.graviquest.com$request_uri; }
}
server {
    listen 443 ssl;
    server_name forum-staging.graviquest.com;
    ssl_certificate /etc/letsencrypt/live/forum-staging.graviquest.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/forum-staging.graviquest.com/privkey.pem;
    include /etc/letsencrypt/options-ssl-nginx.conf;
    add_header X-Robots-Tag "noindex, nofollow" always;
    add_header X-Content-Type-Options nosniff always;
    client_max_body_size 2m;
    location / {
        proxy_pass http://127.0.0.1:18882;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto https;
        proxy_read_timeout 60s;
    }
}
NGINX
ln -sfn "$vhost" "$enabled"
nginx -t
systemctl reload nginx
https_ready=false
for attempt in {1..20}; do
    if curl --noproxy '*' -fsS --max-time 5 --resolve "$host:443:127.0.0.1" "https://$host/site.json" >/dev/null 2>&1; then
        https_ready=true
        break
    fi
    sleep 0.5
done
test "$https_ready" = true
same_host_health
trap - EXIT

python3 - "$etc" "$base" "$integration" <<'PY'
import os
from pathlib import Path
import tempfile
import sys

config, base, native = map(Path, sys.argv[1:])
values = {
    "GQ_STAGING_FORUM_URL": "https://forum-staging.graviquest.com",
    "GQ_STAGING_DISCOURSE_CONNECT_SECRET": (base / "private/connect-secret").read_text().strip(),
    "GQ_STAGING_ANNOTATION_FORUM_API_KEY": (native / "annotation-api-key").read_text().strip(),
    "GQ_STAGING_DISCOURSE_LOGOUT_API_KEY": (native / "logout-api-key").read_text().strip(),
    "GQ_STAGING_DISCOURSE_API_USERNAME": "system",
    "GQ_STAGING_ANNOTATION_FORUM_WEBHOOK_SECRET": (native / "webhook-secret").read_text().strip(),
}
with tempfile.NamedTemporaryFile(mode="w", dir=config, delete=False) as handle:
    try:
        for key, value in values.items():
            if not value or any(char.isspace() for char in value):
                raise ValueError(f"Invalid staged forum parameter {key}")
            handle.write(f"{key}={value}\n")
        handle.flush()
        os.fsync(handle.fileno())
        os.replace(handle.name, config / "forum-stage.env")
    finally:
        Path(handle.name).unlink(missing_ok=True)
PY
echo "Isolated staging forum HTTPS, local resource limits, independent secrets, and production health verified."
