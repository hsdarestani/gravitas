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
# Measure the real Nextcloud archive input and the two databases before writing anything.
# The backup filesystem must hold the Nextcloud archive, both database dumps, an
# isolated restore of both databases, and a 25% growth reserve plus 2 GiB slack.
nextcloud_archive_input=$(du -scx -B1 \
  --exclude="$state/nextcloud/data/nextcloud.log*" \
  --exclude="$state/nextcloud/data/audit.log*" \
  --exclude="$state/nextcloud/data/updater.log*" \
  "$state/nextcloud/data" "$state/nextcloud/config" | awk 'END {print $1}')
[[ "$nextcloud_archive_input" =~ ^[0-9]+$ ]]
database_bytes=$(docker exec "$db" psql -XqtA -U postgres -d postgres -v ON_ERROR_STOP=1 -c \
  "SELECT COALESCE(sum(pg_database_size(datname)),0) FROM pg_database WHERE datname IN ('gravitas_workspace_staging','workspace_staging_nextcloud');")
[[ "$database_bytes" =~ ^[0-9]+$ ]]
install -d -m 0700 -o root -g root "$backup"
backup_available=$(df -PB1 "$backup" | awk 'NR==2 {print $4}')
[[ "$backup_available" =~ ^[0-9]+$ ]]
reserve_bytes=$((2 * 1024 * 1024 * 1024))
growth_numerator=125
growth_denominator=100
required_backup_bytes=$(( (nextcloud_archive_input + 2 * database_bytes) * growth_numerator / growth_denominator + reserve_bytes ))
max_archive_input=$(( (backup_available - 2 * database_bytes - reserve_bytes) * growth_denominator / growth_numerator ))
printf 'nextcloud_archive_input_bytes=%s\\n' "$nextcloud_archive_input"
printf 'staging_databases_bytes=%s\\n' "$database_bytes"
printf 'backup_available_bytes=%s\\n' "$backup_available"
printf 'backup_required_with_25pct_growth_and_2GiB_reserve_bytes=%s\\n' "$required_backup_bytes"
printf 'nextcloud_archive_safe_limit_bytes=%s\\n' "$max_archive_input"
if (( max_archive_input <= 0 || nextcloud_archive_input > max_archive_input )); then
  echo 'Insufficient backup filesystem headroom for the measured Nextcloud archive, database dumps, isolated restore and growth reserve. No checkpoint or migration was attempted.' >&2
  exit 1
fi
if (( backup_available < required_backup_bytes )); then
  echo 'Insufficient free backup capacity for the measured archive and isolated database restore with required headroom. No checkpoint or migration was attempted.' >&2
  exit 1
fi

install -d -m 0700 -o root -g root "$backup"
test "$(stat -c '%u:%a' "$backup")" = '0:700'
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
