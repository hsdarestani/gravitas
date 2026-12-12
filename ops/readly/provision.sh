#!/bin/bash
# Run only as root over the pinned, approved Readly infrastructure workflow.
# The first deployment is deliberately not exposed on the Internet.
set -Eeuo pipefail
umask 077
root=/var/lib/readly-pilot
etc=/etc/readly-pilot
bin=/opt/readly-pilot
label=io.graviquest.owner=readly-pilot
bundle="$1"
run_id="$2"
[[ "$(id -u)" == 0 && "$run_id" =~ ^[1-9][0-9]{0,19}$ ]]
exec 9>/run/lock/readly-pilot.lock
flock -n 9
python3 "$bundle/verify-release.py" verify "$bundle/release" "$run_id"
[[ $(uname -m) == x86_64 ]]
awk '/^MemAvailable:/ { if ($2 < 3145728) exit 1; found=1 } END {if (!found) exit 1}' /proc/meminfo
awk '/^SwapFree:/ { if ($2 < 1048576) exit 1; found=1 } END {if (!found) exit 1}' /proc/meminfo
awk '/^full / {split($2,x,"="); if (x[2] > 0.1) exit 1; found=1} END{if(!found) exit 1}' /proc/pressure/memory
(( $(df --output=avail -B1 /var/lib | tail -1) > 45 * 1024**3 ))
# Refuse to adopt or overwrite any existing storage, container, service or route.
for p in "$root" "$etc" "$bin" /etc/systemd/system/readly-pilot-health.service /etc/systemd/system/readly-pilot-health.timer /etc/systemd/system/readly-pilot-db.service /etc/systemd/system/readly-pilot-web.service /etc/nginx/sites-available/readly-pilot /etc/nginx/sites-enabled/readly-pilot /etc/systemd/system/readly-pilot-backup.timer; do
  [[ ! -e "$p" && ! -L "$p" ]]
done
for n in readly-pilot-web readly-pilot-db; do
  if docker container inspect "$n" >/dev/null 2>&1; then echo "container collision" >&2; exit 1; fi
done
if docker network inspect readly-pilot >/dev/null 2>&1; then echo "network collision" >&2; exit 1; fi
# Select a private port solely from the Readly candidate range. Leave existing
# listeners alone and fail before creating storage if the range is exhausted.
listeners=$(ss -H -ltn | awk '{print $4}')
port=
for candidate in {18081..18089}; do
  if ! grep -Eq ":${candidate}$" <<< "$listeners"; then
    port=$candidate
    break
  fi
done
[[ -n "$port" ]] || { echo "No Readly loopback port available" >&2; exit 1; }
# Inspect baseline without logging unrelated service configuration.
baseline=$(mktemp)
trap 'rm -f "$baseline"' EXIT
docker ps --format '{{.Names}}' | sort > "$baseline"
for url in https://graviquest.com/ https://graviquest.com/api/health/ https://forum.graviquest.com/srv/status; do
  curl -fsS --max-time 10 -o /dev/null "$url"
done
# Only create owned paths after all admission checks.
install -d -m 0700 "$root" "$etc"
printf 'readly-pilot-v1\n' > "$root/created-by"
printf 'readly-pilot-v1\n' > "$etc/created-by"
# Fail visibly and stop only our own services on any error. Never erase files.
cleanup_failed() {
  failure=$?
  trap - ERR
  set +e
  systemctl disable --now readly-pilot-health.timer readly-pilot-web.service readly-pilot-db.service >/dev/null 2>&1
  echo "Readly provisioning failed; Readly data retained for review; no existing service changed." >&2
  exit "$failure"
}
trap cleanup_failed ERR
install -d -m 0700 "$bin"
install -m 0700 "$bundle/health.sh" "$bin/health.sh"
printf '%s\n' "$port" > "$etc/loopback-port"
# Hard byte ceiling on both documents and database, including sidecars, drafts,
# archives and generated exports. No expansion of another service's filesystem.
fallocate -l 10G "$root/storage.ext4"
mkfs.ext4 -q -m 0 -F "$root/storage.ext4"
install -d -m 0700 "$root/data"
unit=$(systemd-escape --path --suffix=mount "$root/data")
[[ ! -e "/etc/systemd/system/$unit" ]]
cat > "/etc/systemd/system/$unit" <<EOF
[Unit]
Description=Readly dedicated 10 GiB persistent storage
[Mount]
What=$root/storage.ext4
Where=$root/data
Type=ext4
Options=loop,nodev,nosuid,noexec
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now "$unit"
mountpoint -q "$root/data"
[[ $(findmnt -n -o FSTYPE --target "$root/data") == ext4 ]]
(( $(df --output=size -B1 "$root/data" | tail -1) < 11 * 1024**3 ))
install -d -m 0700 -o 10001 -g 10001 "$root/data/documents"
# Resolve the official PostgreSQL tag on the CI runner; require its reviewed
# immutable digest here, not a mutable host-side tag.
pg_image=$(cat "$bundle/postgres-image")
[[ "$pg_image" =~ ^postgres@sha256:[0-9a-f]{64}$ ]]
docker pull "$pg_image"
pg_uid=$(docker run --rm --network none --entrypoint id "$pg_image" -u postgres)
pg_gid=$(docker run --rm --network none --entrypoint id "$pg_image" -g postgres)
[[ "$pg_uid" =~ ^[1-9][0-9]{0,5}$ && "$pg_gid" =~ ^[1-9][0-9]{0,5}$ ]]
install -d -m 0700 -o "$pg_uid" -g "$pg_gid" "$root/data/postgres"
# Secret material is transferred in a private archive, not on the command line
# or through GitHub workflow artifacts.
python3 - "$bundle" "$etc" <<'PY'
import pathlib, re, secrets, sys
bundle, etc = map(pathlib.Path, sys.argv[1:])
password = (bundle / "operator-password").read_text()
if not re.fullmatch(r"[A-Za-z0-9_-]{24,128}", password):
    raise SystemExit("Configure a distinct random 24+ character URL-safe operator password")
conn = secrets.token_hex(32)
admin = secrets.token_hex(32)
(etc/"web.env").write_text(
    "READLY_ENV=production\nREADLY_ORIGIN=https://readly.graviquest.com\n"
    "READLY_BIND=0.0.0.0:8080\nREADLY_DATA_DIR=/var/lib/readly\n"
    "READLY_VENDOR_DIR=/opt/readly/vendor\nREADLY_WORKERS=1\n"
    "READLY_MAX_UPLOAD_BYTES=16777216\nREADLY_MAX_DOCUMENT_BYTES=2097152\n"
    f"READLY_SECRET_KEY={secrets.token_hex(32)}\nREADLY_ADMIN_PASSWORD={password}\n"
    f"READLY_DATABASE_URL=postgresql+psycopg://readly_app:{conn}@readly-pilot-db/readly\n"
    + (bundle/"oidc.env").read_text())
(etc/"db.env").write_text(f"POSTGRES_USER=readly_admin\nPOSTGRES_PASSWORD={admin}\nPOSTGRES_DB=postgres\n")
(etc/"init.sql").write_text(
    "CREATE ROLE readly_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT "
    f"NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 5 PASSWORD '{conn}';\n"
    "CREATE DATABASE readly OWNER readly_app CONNECTION LIMIT 5;\n"
    "REVOKE CONNECT ON DATABASE postgres FROM PUBLIC;\n"
    "REVOKE CONNECT ON DATABASE template1 FROM PUBLIC;\n"
    "REVOKE CONNECT ON DATABASE readly FROM PUBLIC;\n"
    "GRANT CONNECT ON DATABASE readly TO readly_app;\n"
    "ALTER ROLE readly_app SET statement_timeout TO '40s';\n")
PY
# Dedicated bridge; no other services attach and no database port is published.
# Readly application ingress is published only on host loopback.
docker network create --driver bridge --label "$label" readly-pilot
docker create --name readly-pilot-db --label "$label" --network readly-pilot \
  --user "$pg_uid:$pg_gid" --cap-drop ALL --security-opt no-new-privileges \
  --memory 384m --memory-swap 384m --cpus .5 --pids-limit 96 \
  --log-driver json-file --log-opt max-size=5m --log-opt max-file=2 \
  --restart=no --shm-size 64m --env-file "$etc/db.env" \
  --mount "type=bind,src=$root/data/postgres,dst=/var/lib/postgresql" \
  --env PGDATA=/var/lib/postgresql/18/docker \
  "$pg_image" -c max_connections=12 -c shared_buffers=48MB -c work_mem=2MB -c maintenance_work_mem=32MB
docker load -i "$bundle/release/readly-web-image.tar"
image=readly-web:readly-web-v0.3.0
cfg=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["config_digest"])' "$bundle/release/readly-web-release.json")
docker image inspect "$image" --format '{{json .Config.Labels}}' | python3 -c 'import json,sys; assert json.load(sys.stdin)["org.opencontainers.image.revision"]=="98e808fb80ce140c8ff1566099920c808bba960c"'
loaded=$(mktemp --suffix=.tar "$root/loaded.XXXXXX")
docker save -o "$loaded" "$image"
python3 - "$loaded" "$cfg" <<'PY'
import hashlib,json,sys,tarfile
with tarfile.open(sys.argv[1]) as t:
    records=json.load(t.extractfile("manifest.json"))
    assert len(records)==1
    assert "sha256:"+hashlib.file_digest(t.extractfile(records[0]["Config"]),"sha256").hexdigest()==sys.argv[2]
PY
rm "$loaded"
docker create --name readly-pilot-web --label "$label" --network readly-pilot \
  --user 10001:10001 --read-only --cap-drop ALL --security-opt no-new-privileges \
  --memory 512m --memory-swap 512m --cpus 1 --pids-limit 128 \
  --log-driver json-file --log-opt max-size=5m --log-opt max-file=3 \
  --restart=no --init --tmpfs /tmp:rw,noexec,nosuid,nodev,size=64m \
  --env-file "$etc/web.env" --publish "127.0.0.1:$port:8080" \
  --mount "type=bind,src=$root/data/documents,dst=/var/lib/readly" \
  "$image"
for role in db web; do
  service="readly-pilot-$role"
  dependencies=""
  if [[ "$role" == web ]]; then dependencies="Requires=readly-pilot-db.service
After=readly-pilot-db.service"; fi
  cat > "/etc/systemd/system/$service.service" <<EOF
[Unit]
Description=Readly pilot $role
Requires=docker.service $unit
After=docker.service $unit
StartLimitIntervalSec=180
StartLimitBurst=4
$dependencies
[Service]
Type=simple
ExecStartPre=/usr/bin/mountpoint -q $root/data
ExecStart=/usr/bin/docker start -a $service
ExecStop=/usr/bin/docker stop -t 35 $service
TimeoutStopSec=45
Restart=always
RestartSec=5
[Install]
WantedBy=multi-user.target
EOF
done
# Five-minute host monitoring needs no backup credentials or delivery service.
cat > /etc/systemd/system/readly-pilot-health.service <<'EOF'
[Unit]
Description=Readly pilot health checks
After=readly-pilot-db.service readly-pilot-web.service
[Service]
Type=oneshot
ExecStart=/bin/bash /opt/readly-pilot/health.sh
TimeoutStartSec=60
Nice=10
EOF
cat > /etc/systemd/system/readly-pilot-health.timer <<'EOF'
[Unit]
Description=Readly pilot health schedule
[Timer]
OnActiveSec=1min
OnUnitActiveSec=5min
[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now readly-pilot-db.service
for try in {1..60}; do
  if docker exec readly-pilot-db pg_isready -h 127.0.0.1 -U readly_admin -d postgres >/dev/null 2>&1; then break; fi
  sleep 2
done
docker exec readly-pilot-db pg_isready -h 127.0.0.1 -U readly_admin -d postgres
docker exec -i readly-pilot-db psql -X -q -v ON_ERROR_STOP=1 -U readly_admin -d postgres < "$etc/init.sql" >/dev/null
rm "$etc/init.sql"
systemctl enable --now readly-pilot-web.service
for try in {1..45}; do
  if curl -fsS --max-time 3 -H 'Host: readly.graviquest.com' "http://127.0.0.1:$port/readyz" >/dev/null; then break; fi
  sleep 2
done
curl -fsS --max-time 5 -H 'Host: readly.graviquest.com' "http://127.0.0.1:$port/healthz"
curl -fsS --max-time 5 -H 'Host: readly.graviquest.com' "http://127.0.0.1:$port/readyz"
test "$(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 -H 'Host: unexpected.invalid' "http://127.0.0.1:$port/readyz")" = 400
test "$(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 -H 'Host: readly.graviquest.com' "http://127.0.0.1:$port/api/v1/library")" = 401
# Check the actual container can reach compatible discovery without printing its settings.
docker exec -i readly-pilot-web python - <<'PYTHON'
from readly.webapp.oidc import OpenID
from readly.webapp.settings import Settings

settings = Settings.from_env()
provider = OpenID(settings.oidc_issuer, settings.oidc_client_id, settings.oidc_client_secret,
                  settings.origin + "/login/oidc/callback")
try:
    metadata = provider.discovery()
    compatible = ("S256" in metadata.get("code_challenge_methods_supported", [])
                  and "RS256" in metadata.get("id_token_signing_alg_values_supported", [])
                  and "client_secret_post" in metadata.get("token_endpoint_auth_methods_supported", []))
except Exception:
    compatible = False
if not compatible:
    raise SystemExit("Readly's issuer discovery is unavailable or missing a required OIDC capability")
print("READLY_OIDC_DISCOVERY_VERIFIED")
PYTHON
[[ "$(docker exec readly-pilot-db psql -XqAt -U readly_admin -d postgres -c "SELECT rolconnlimit=5 AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole FROM pg_roles WHERE rolname='readly_app'")" == t ]]
# Persist identifiers for rollback and signed-off activation, not credentials.
cp "$bundle/release/readly-web-release.json" "$etc/release.json"
cp "$bundle/release/SHA256SUMS" "$etc/release-SHA256SUMS"
printf '%s\n' "$pg_image" > "$etc/postgres-image"
docker ps --format '{{.Names}}' | sort > "$baseline.after"
comm -23 "$baseline" "$baseline.after" | grep -q . && { rm -f "$baseline.after"; false; }
rm -f "$baseline.after"
for url in https://graviquest.com/ https://graviquest.com/api/health/ https://forum.graviquest.com/srv/status; do
  curl -fsS --max-time 10 -o /dev/null "$url"
done
systemctl enable --now readly-pilot-health.timer
systemctl is-active --quiet readly-pilot-health.timer
flock -u 9
systemctl start readly-pilot-health.service
trap - ERR
echo 'READLY_PROVISIONED_PRIVATE_ONLY'
