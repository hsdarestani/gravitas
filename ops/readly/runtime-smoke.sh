#!/bin/bash
# Disposable CI only; never points at a production host or shared database.
set -Eeuo pipefail
umask 077
bundle="$1"
id="readly-ci-${GITHUB_RUN_ID:-$$}"
net="$id-net"
db="$id-db"
web="$id-web"
scratch=$(mktemp -d)
cleanup() {
  result=$?
  if (( result != 0 )); then
    # All data in this runner is synthetic. Inspect state and startup diagnostics.
    docker inspect -f '{{.State.Status}} {{.State.ExitCode}} {{.State.OOMKilled}} {{json .NetworkSettings.Ports}}' "$web" "$db" || true
    docker logs --tail 80 "$web" || true
    docker logs --tail 40 "$db" || true
  fi
  docker rm -v -f "$web" "$db" >/dev/null 2>&1 || true
  docker network rm "$net" >/dev/null 2>&1 || true
  sudo rm -rf "$scratch"
}
trap cleanup EXIT
image=readly-web:readly-web-v0.3.0
docker load -i "$bundle/release/readly-web-image.tar"
pg_image=$(cat "$bundle/postgres-image")
[[ "$pg_image" =~ ^postgres@sha256:[a-f0-9]{64}$ ]]
docker network create --driver bridge "$net"
pw=$(openssl rand -hex 32)
admin=$(openssl rand -hex 32)
operator=$(openssl rand -hex 32)
printf 'POSTGRES_USER=readly_admin\nPOSTGRES_PASSWORD=%s\nPOSTGRES_DB=postgres\n' "$admin" > "$scratch/db.env"
pg_uid=$(docker run --rm --network none --entrypoint id "$pg_image" -u postgres)
pg_gid=$(docker run --rm --network none --entrypoint id "$pg_image" -g postgres)
sudo install -d -m 0700 -o "$pg_uid" -g "$pg_gid" "$scratch/postgres"
docker run -d --name "$db" --network "$net" --env-file "$scratch/db.env" \
  --user "$pg_uid:$pg_gid" --cap-drop ALL --security-opt no-new-privileges \
  --mount "type=bind,src=$scratch/postgres,dst=/var/lib/postgresql" --env PGDATA=/var/lib/postgresql/18/docker \
  --memory 384m --memory-swap 384m --cpus .5 --pids-limit 96 "$pg_image" \
  -c max_connections=12 -c shared_buffers=48MB -c work_mem=2MB >/dev/null
for i in {1..45}; do docker exec "$db" pg_isready -h 127.0.0.1 -U readly_admin -d postgres >/dev/null 2>&1 && break; sleep 2; done
docker exec "$db" pg_isready -h 127.0.0.1 -U readly_admin -d postgres
printf "CREATE ROLE readly_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE CONNECTION LIMIT 5 PASSWORD '%s'; CREATE DATABASE readly OWNER readly_app CONNECTION LIMIT 5;\n" "$pw" |
  sed 's/; /;\n/g' | docker exec -i "$db" psql -Xq -v ON_ERROR_STOP=1 -U readly_admin -d postgres
sudo install -d -m 0700 -o 10001 -g 10001 "$scratch/documents"
printf 'READLY_ENV=production\nREADLY_ORIGIN=https://readly.graviquest.com\nREADLY_WORKERS=1\nREADLY_SECRET_KEY=%s\nREADLY_ADMIN_PASSWORD=%s\nREADLY_DATABASE_URL=postgresql+psycopg://readly_app:%s@%s/readly\n' \
  "$(openssl rand -hex 32)" "$operator" "$pw" "$db" > "$scratch/web.env"
docker run -d --name "$web" --network "$net" --read-only --init --cap-drop ALL \
  --security-opt no-new-privileges --memory 512m --memory-swap 512m --cpus 1 --pids-limit 128 \
  --tmpfs /tmp:rw,noexec,nosuid,nodev,size=64m --env-file "$scratch/web.env" \
  --publish 127.0.0.1:18081:8080 --mount "type=bind,src=$scratch/documents,dst=/var/lib/readly" "$image" >/dev/null
for i in {1..45}; do curl --max-time 5 -fsS -H 'Host: readly.graviquest.com' http://127.0.0.1:18081/readyz >/dev/null 2>&1 && break; sleep 2; done
curl --max-time 5 -fsS -H 'Host: readly.graviquest.com' http://127.0.0.1:18081/readyz
test "$(curl --max-time 5 -sS -o /dev/null -w '%{http_code}' -H 'Host: readly.graviquest.com' http://127.0.0.1:18081/api/v1/library)" = 401
test "$(curl --max-time 5 -sS -o /dev/null -w '%{http_code}' -H 'Host: wrong.invalid' http://127.0.0.1:18081/readyz)" = 400
SYNTHETIC_OPERATOR_PASSWORD="$operator" python3 ops/readly/runtime-api-smoke.py "$web"
docker restart "$web" >/dev/null
for i in {1..45}; do curl --max-time 5 -fsS -H 'Host: readly.graviquest.com' http://127.0.0.1:18081/readyz >/dev/null 2>&1 && break; sleep 2; done
curl --max-time 5 -fsS -H 'Host: readly.graviquest.com' http://127.0.0.1:18081/readyz
docker inspect -f '{{.HostConfig.Memory}} {{.HostConfig.MemorySwap}} {{.HostConfig.NanoCpus}} {{.State.OOMKilled}}' "$web" | grep -Fx '536870912 536870912 1000000000 false'
echo READLY_DISPOSABLE_RUNTIME_VERIFIED
