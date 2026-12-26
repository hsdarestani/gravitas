#!/usr/bin/env bash
# Called only from the owner-approved managed Staging window for PR 790.
set -Eeuo pipefail
umask 077
phase=identity
trap 'rc=$?; echo "Staging cover preparation failed at $phase line $LINENO ($rc)" >&2; exit "$rc"' ERR
run=${1:?run}
current=${2:?current}
candidate=${3:?candidate}
[[ $run =~ ^[1-9][0-9]{0,19}$ ]]
test "$current" = 1ed3b49c13d556732c50f9e5ce47cca652e1b678
test "$candidate" = 2903795371f217b07803324a16de196d0158bd0f
test "$(id -u)" = 0
service=gravitas-workspace-staging
identity=gq-workspace-stage
config=/etc/$service
operator=/usr/local/lib/gravitas-staging
unit=/etc/systemd/system/$service.service
root=/opt/$service/releases
live=$root/$current/source/backend
pg=$service-postgres
db=gravitas_workspace_staging
test "$(cat "$config/created-by")" = "$service"
test "$(systemctl show "$service" -p FragmentPath --value)" = "$unit"
test "$(systemctl show "$service" -p User --value)" = "$identity"
systemctl is-active --quiet "$service"
test "$(stat -c '%u:%a' "$operator/release.sh")" = 0:755
echo "d09b884b7870f7163636e34b9391749c263211080357934468ee516ee38966bd  $operator/release.sh" | sha256sum -c -
echo "d582e04d80893dd47b78289b6d6a3a77c6447f70a077a3b782552bad0f3c384c  $operator/site_config.py" | sha256sum -c -
"$operator/release.sh" inspect "$current" "$current" "$run" ops/staging-release-control
phase=slot
exec 9>"/run/lock/$service.lock"
flock -n 9
test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$live"
test "$(git -C "$live" rev-parse HEAD)" = "$current"
test -f "$config/deployments/$current.json"
for marker in "$config/qa-hold" "$config/qa-release"; do
  test ! -e "$marker" && test ! -L "$marker" || { echo 'Staging QA slot occupied'; exit 1; }
done
runtime=$(sed -n 's|^ExecStart=\(/opt/gravitas-workspace-staging/releases/[0-9a-f]\{40\}/venv\)/bin/gunicorn --bind 127\.0\.0\.1:18000 .*|\1|p' "$unit")
[[ "$runtime" =~ ^/opt/gravitas-workspace-staging/releases/[0-9a-f]{40}/venv$ ]]
test "$(realpath "$runtime")" = "$runtime"
test "$(stat -c %u "$runtime")" = 0
(( (8#$(stat -c %a "$runtime") & 0022) == 0 ))
test -x "$runtime/bin/python"
phase=database-target
test "$(docker port "$pg" 5432/tcp)" = 127.0.0.1:15432
size=$(docker exec -u postgres "$pg" psql -X -U postgres -At -d "$db" -c 'SELECT pg_database_size(current_database())')
[[ $size =~ ^[0-9]+$ ]]
backups=/var/backups/$service
test "$(realpath -m "$backups")" = "$backups"
if [[ ! -e "$backups" ]]; then install -d -m 0700 "$backups"; fi
test "$(stat -c %u "$backups")" = 0
(( (8#$(stat -c %a "$backups") & 0022) == 0 ))
python3 -I -c 'import shutil,sys
if shutil.disk_usage(sys.argv[1]).free <= int(sys.argv[2])*2+4*1024**3:
    raise SystemExit("Insufficient Staging backup space")' "$backups" "$size"
phase=checkout
work=$(mktemp -d "$root/.cover-790.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
git init -q "$work"
git -C "$work" fetch -q --no-tags --depth=1 https://github.com/hsdarestani/gravitas.git "$candidate"
test "$(git -C "$work" rev-parse FETCH_HEAD)" = "$candidate"
test "$(git -C "$work" rev-parse 'FETCH_HEAD^{tree}')" = 09309931bd3d7164fbe420d2687d43d692b4eb2a
git -C "$work" ls-tree -r FETCH_HEAD | awk '$1 == 120000 || $1 == 160000 {bad=1} END {exit bad}'
git -C "$work" checkout -q --detach FETCH_HEAD
cmp "$live/requirements.txt" "$work/backend/requirements.txt"
echo "60d1ad96ccb83700299f95d5a132b331b52c9d2e6f17f2da6023bf2ef157b945  $work/backend/core/migrations/0149_essay_cover_snapshot.py" | sha256sum -c -
chmod 0755 "$work"
chmod -R a+rX "$work/backend"
schema() {
  systemd-run --quiet --wait --pipe --collect -p "User=$identity" \
    -p "EnvironmentFile=$config/application.env" -p "WorkingDirectory=$work/backend" \
    -p MemoryMax=512M -p CPUQuota=75% -p NoNewPrivileges=yes -p ProtectSystem=strict \
    -p PrivateTmp=yes -p TimeoutStartSec=180 /bin/bash -eu -c '
      export PYTHONPATH="$PWD" PYTHONDONTWRITEBYTECODE=1
      "$1" "$2" </dev/null
      exec "$1" - "$3"
    ' staging "$runtime/bin/python" "$operator/check_target.py" "$1" <<'PY'
import sys
import django
from django.conf import settings
from django.db import connection, migrations, models, transaction
from django.db.migrations.executor import MigrationExecutor

django.setup()
db = 'gravitas_workspace_staging'
target = ('core', '0149_essay_cover_snapshot')
previous = ('core', '0148_studio_v9')
phase = sys.argv[1]
if phase not in ('plan', 'apply', 'verify'):
    raise SystemExit('Unknown schema operation')
if (not settings.GRAVIQUEST_STAGING or settings.PUBLIC_BASE_URL != 'https://staging.graviquest.com'
        or connection.vendor != 'postgresql' or connection.settings_dict['HOST'] != '127.0.0.1'
        or str(connection.settings_dict['PORT']) != '15432'):
    raise SystemExit('Unexpected database target')
with transaction.atomic():
    with connection.cursor() as c:
        c.execute('SELECT current_database(), current_user, pg_is_in_recovery()')
        if c.fetchone() != (db, db, False):
            raise SystemExit('Unexpected database identity')
        c.execute("SET LOCAL lock_timeout = '4s'")
        c.execute("SET LOCAL statement_timeout = '30s'")
    executor = MigrationExecutor(connection)
    executor.loader.check_consistent_history(connection)
    plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
    applied = executor.loader.applied_migrations
    if previous not in applied:
        raise SystemExit('Missing baseline migration')
    complete = target in applied
    if [(m.app_label, m.name, reverse) for m, reverse in plan] != (
            [] if complete else [('core', target[1], False)]):
        raise SystemExit('Unexpected staging migration plan')
    if not complete:
        migration = plan[0][0]
        op, = migration.operations
        if not (migration.dependencies == [previous] and type(op) is migrations.AddField
                and op.model_name == 'topicessayversion' and op.name == 'cover_snapshot'
                and type(op.field) is models.JSONField and op.field.null and not op.field.has_default()):
            raise SystemExit('Unexpected operation')
        if phase == 'verify':
            raise SystemExit('Migration missing after preparation')
        if phase == 'apply':
            executor.migrate([target], plan=plan)
            complete = True
    if complete:
        with connection.cursor() as c:
            c.execute("""SELECT data_type, is_nullable, column_default FROM information_schema.columns
                         WHERE table_schema='public' AND table_name='core_topicessayversion'
                         AND column_name='cover_snapshot'""")
            if c.fetchone() != ('jsonb', 'YES', None):
                raise SystemExit('Unexpected cover schema')
        for revision in (previous, target):
            model = executor.loader.project_state([revision]).apps.get_model('core', 'TopicEssayVersion')
            list(model.objects.all()[:1])
print('staging_cover_schema=' + ('verified' if complete else 'pending'))
PY
}
phase=plan
result=$(schema plan)
printf '%s\n' "$result"
if grep -Fxq 'staging_cover_schema=pending' <<<"$result"; then
  phase=backup
  store=$(mktemp -d "$backups/cover-790-$run.XXXXXXXX")
  docker exec -u postgres "$pg" pg_dump --lock-wait-timeout=5000 -U postgres -Fc "$db" > "$store/database.dump"
  test -s "$store/database.dump"
  docker exec -i -u postgres "$pg" pg_restore --list < "$store/database.dump" > "$store/contents"
  grep -q 'TABLE public core_topicessayversion ' "$store/contents"
  grep -q 'TABLE public django_migrations ' "$store/contents"
  docker exec -i -u postgres "$pg" pg_restore --exit-on-error --file=/dev/null < "$store/database.dump"
  (cd "$store"; sha256sum database.dump > SHA256SUMS; sha256sum -c SHA256SUMS)
  echo "Verified Staging database backup $store"
  phase=migration
  schema apply
else
  grep -Fxq 'staging_cover_schema=verified' <<<"$result"
fi
phase=verification
schema verify | grep -Fx 'staging_cover_schema=verified'
echo "Staging schema ready for $candidate"
