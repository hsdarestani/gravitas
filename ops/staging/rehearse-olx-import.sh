#!/usr/bin/env bash
# The existing infrastructure operator may run this without moving the QA slot.
set -euo pipefail
umask 077
service=gravitas-workspace-staging
config=/etc/$service
state=/var/lib/$service
backup=/var/backups/$service
db=$service-postgres
cloud=$service-nextcloud
unit=/etc/systemd/system/$service.service
vhost=/etc/nginx/sites-available/$service
domain=staging.graviquest.com
operation=rehearse
expected=${1:?expected staging revision}
sql=${2:?reviewed migration SQL}
[[ "$expected" =~ ^[a-f0-9]{40}$ ]]
test -f "$sql"
test "$(stat -c '%u:%a' "$sql")" = 0:600

test "$(id -u)" = 0
test "$(cat "$config/created-by")" = "$service"
test "$(systemctl show "$service" -p FragmentPath --value)" = "$unit"
test "$(readlink "/etc/nginx/sites-enabled/$service")" = "$vhost"
grep -Fq "server_name $domain;" "$vhost"
active_revision() {
  local backend
  backend=$(systemctl show "$service" -p WorkingDirectory --value)
  [[ "$backend" =~ ^/opt/gravitas-workspace-staging/releases/([a-f0-9]{40})/source/backend$ ]]
  printf '%s\n' "${BASH_REMATCH[1]}"
}
health() {
  local host=$1 port=443
  curl --noproxy '*' -fsS --max-time 8 --resolve "$host:$port:127.0.0.1" "https://$host/api/health/" |
    python3 -c 'import json,sys; health=json.load(sys.stdin); assert health["status"] == health["database"] == "ok"'
}
revision=$(active_revision)
test "$revision" = "$expected"
health "$domain"
printf 'staging_revision=%s\n' "$revision"

# Fail before writing if the live staging release changes or the resources are busy.
echo staging_backup_preflight
test "$(readlink /proc/self/fd/9)" = /run/lock/gravitas-workspace-staging.lock
flock -n 9
test "$revision" = "$(active_revision)"
awk '$1 == "MemAvailable:" {exit ($2 < 2560000)}' /proc/meminfo
awk '{exit ($1 >= 2.5)}' /proc/loadavg
test "$(df -Pk "$state" | awk 'NR==2 {print $4}')" -ge 20971520
test "$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql"}}{{.Source}}{{end}}{{end}}' "$db")" = "$state/postgres"
test "$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/var/www/html"}}{{.Source}}{{end}}{{end}}' "$cloud")" = "$state/nextcloud"
test ! -L "$state/nextcloud"
test "$(docker inspect --format '{{(index (index .NetworkSettings.Ports "5432/tcp") 0).HostIp}}:{{(index (index .NetworkSettings.Ports "5432/tcp") 0).HostPort}}' "$db")" = '127.0.0.1:15432'
proof=$(docker exec "$db" psql -XqtA -U postgres -d postgres -v ON_ERROR_STOP=1 -c "
  SELECT count(*) FROM pg_database d JOIN pg_roles r ON d.datdba=r.oid
  WHERE (d.datname,d.datname=r.rolname,r.rolsuper) IN
      (('gravitas_workspace_staging',true,false),('workspace_staging_nextcloud',true,false));")
test "$proof" = 2
echo staging_mounts_and_db_roles_verified
nextcloud_archive_input=$(du -scx -B1 \
  --exclude="$state/nextcloud/data/nextcloud.log*" \
  --exclude="$state/nextcloud/data/audit.log*" \
  --exclude="$state/nextcloud/data/updater.log*" \
  "$state/nextcloud/data" "$state/nextcloud/config" | awk 'END {print $1}')
[[ "$nextcloud_archive_input" =~ ^[0-9]+$ ]]
install -d -m 0700 -o root -g root "$backup"
test "$(stat -c '%u:%a' "$backup")" = '0:700'
printf 'staging_nextcloud_input_bytes=%s\n' "$nextcloud_archive_input"
if [ "$nextcloud_archive_input" -gt 536870912 ]; then
  # Only the protected large-checkpoint operation may exceed the small QA limit.
  test "${3:-}" = approved-large-checkpoint
  test "$nextcloud_archive_input" -le 8589934592
  # Budget for archive padding, both databases, scratch restores and the existing 20 GiB floor.
  db_bytes=$(docker exec "$db" psql -XqtA -U postgres -d postgres -v ON_ERROR_STOP=1 -c \
    "SELECT pg_database_size('gravitas_workspace_staging') + pg_database_size('workspace_staging_nextcloud')")
  [[ "$db_bytes" =~ ^[0-9]+$ ]]
  available=$(df -PB1 "$backup" | awk 'NR==2 {print $4}')
  [[ "$available" =~ ^[0-9]+$ ]]
  required=$((21474836480 + 2 * nextcloud_archive_input + 4 * db_bytes))
  printf 'staging_checkpoint_available=%s required=%s\n' "$available" "$required"
  test "$available" -ge "$required"
fi

pending=$(mktemp -d "$backup/.rehearsal-XXXXXX")
restore=$service-restore-$(date +%s)
started=0
cleanup() {
  local status=$?
  if [ "$started" = 1 ]; then docker rm -f "$restore" >/dev/null 2>&1 || true; fi
  if [ -d "$pending" ]; then rm -rf -- "$pending"; fi
  exit "$status"
}
trap cleanup EXIT
cloud_catalog() {
  docker exec "$db" psql -XqtA -U postgres -d workspace_staging_nextcloud -v ON_ERROR_STOP=1 -c "
    SELECT md5(coalesce(string_agg(md5(row::text), '' ORDER BY fileid), '')) FROM oc_filecache row;
    SELECT md5(coalesce(string_agg(md5(row::text), '' ORDER BY id), '')) FROM oc_share row;"
}
start_catalog=$(cloud_catalog)
for database in gravitas_workspace_staging workspace_staging_nextcloud; do
  docker exec "$db" nice -n 15 pg_dump --lock-wait-timeout=4000 -U postgres -Fc "$database" > "$pending/$database.dump"
  docker exec -i "$db" pg_restore --list < "$pending/$database.dump" > "$pending/$database.contents"
done
ionice -c 3 nice -n 15 tar -czf "$pending/nextcloud-files.tar.gz" --one-file-system   --exclude='./data/nextcloud.log*' --exclude='./data/audit.log*' --exclude='./data/updater.log*'   -C "$state/nextcloud" ./data ./config
test "$start_catalog" = "$(cloud_catalog)" || { echo 'Nextcloud catalog changed during the snapshot. Retry when file QA is idle.' >&2; exit 1; }
tar -tzf "$pending/nextcloud-files.tar.gz" > "$pending/nextcloud-files.contents"
if [ "$operation" = cleanup-checkpoint ]; then
  media=()
  for directory in core-uploads topic-media lms-media; do
    test ! -L "$state/$directory"
    if [ -e "$state/$directory" ]; then
      test -d "$state/$directory"
      media+=("$directory")
    fi
  done
  if [ "${#media[@]}" -gt 0 ]; then
    tar -czf "$pending/staging-media.tar.gz" --one-file-system -C "$state" "${media[@]}"
    tar -dzf "$pending/staging-media.tar.gz" -C "$state"
  fi
  tar -dzf "$pending/nextcloud-files.tar.gz" -C "$state/nextcloud"
fi
(
  cd "$pending"
  sha256sum -- *.dump *.tar.gz > SHA256SUMS
  sha256sum --check --quiet SHA256SUMS
)
test -s "$pending/nextcloud-files.contents"
echo stage_snapshot_and_archive_ok
install -m 0600 "$unit" "$pending/staging.service"
install -m 0600 "$vhost" "$pending/nginx.conf"
for suffix in service timer; do
  install -m 0600 "/etc/systemd/system/$service-team-folders.$suffix" "$pending/team-folders.$suffix"
done
printf '%s\n' "$revision" > "$pending/revision"

# Same image as live staging. No published ports, network, external credentials,
# production mounts or persistent files. Restore solely into this container.
image=$(docker inspect --format '{{.Image}}' "$db")
[[ "$image" =~ ^sha256:[a-f0-9]{64}$ ]]
postgres_uid=$(docker exec "$db" id -u postgres)
postgres_gid=$(docker exec "$db" id -g postgres)
[[ "$postgres_uid" =~ ^[0-9]+$ && "$postgres_gid" =~ ^[0-9]+$ ]]
install -d -m 0700 -o "$postgres_uid" -g "$postgres_gid" "$pending/restore"
docker run --detach --name "$restore" --network none --memory 288m --cpus 0.4 --pids-limit 48   --tmpfs /run/postgresql:rw,nosuid,size=16m   --mount "type=bind,source=$pending/restore,target=/scratch"   --env PGDATA=/scratch/pg --env POSTGRES_HOST_AUTH_METHOD=trust "$image"   postgres -c listen_addresses= -c shared_buffers=24MB -c max_connections=8 >/dev/null
started=1
ready=0
for try in {1..40}; do
  if [ "$(docker inspect -f '{{.State.Running}}' "$restore")" != true ]; then break; fi
  if [ "$(docker exec "$restore" cat /proc/1/comm 2>/dev/null)" = postgres ] &&
    docker exec "$restore" psql -XqtA -U postgres -d postgres -c 'SELECT 1' 2>/dev/null | grep -Fxq 1; then
    ready=1
    break
  fi
  sleep 1
done
if [ "$ready" = 0 ]; then
  docker logs --tail 12 "$restore"
  exit 1
fi
echo isolated_restore_container_started
for database in gravitas_workspace_staging workspace_staging_nextcloud; do
  docker exec "$restore" createdb -U postgres "$database"
  docker exec -i "$restore" pg_restore -U postgres --exit-on-error --no-owner --no-acl -d "$database" < "$pending/$database.dump"
done
docker exec "$restore" psql -XqtA -U postgres -d gravitas_workspace_staging -c   "SELECT (to_regclass('django_migrations') IS NOT NULL) AND (to_regclass('auth_user') IS NOT NULL)" | grep -Fxq t
docker exec "$restore" psql -XqtA -U postgres -d workspace_staging_nextcloud -c   "SELECT (to_regclass('oc_filecache') IS NOT NULL) AND (to_regclass('oc_appconfig') IS NOT NULL)" | grep -Fxq t
# Prove the exact additive migration against the isolated restored staging DB.
docker exec -i "$restore" psql -Xq -v ON_ERROR_STOP=1 -U postgres -d gravitas_workspace_staging < "$sql"
docker exec "$restore" psql -XqtA -U postgres -d gravitas_workspace_staging -c "
    SELECT to_regclass('core_stagingolximport') IS NOT NULL
       AND to_regclass('core_annotationforumpost') IS NOT NULL
       AND to_regclass('core_annotationforumvote') IS NOT NULL
       AND to_regclass('core_course') IS NOT NULL
       AND to_regclass('django_migrations') IS NOT NULL" | grep -Fxq t
test "$(df -Pk "$backup" | awk 'NR==2 {print $4}')" -ge 20971520
echo staging_coordinated_additive_migrations_rehearsed
docker rm -f "$restore" >/dev/null
started=0
rm -rf -- "$pending/restore"
test "$revision" = "$(active_revision)"
if [ "$operation" != cleanup-checkpoint ]; then
  health "$domain"
fi
checkpoint="$backup/$(date -u '+%Y%m%dT%H%M%S')-$revision"
mv -T -- "$pending" "$checkpoint"
printf 'staging_checkpoint=%s\n' "${checkpoint##*/}"
echo 'Staging PostgreSQL and Nextcloud catalog restored in an isolated disposable container.'
echo 'Staging files archive and host recovery checkpoint verified.'
