#!/usr/bin/env bash
# Exact staging-only event release. Called only after protected owner approval.
set -euo pipefail
umask 077
mode=$1 expected=$2 candidate=$3 run_id=$4
[[ "$expected" == ab244d8d796e63f4588d99349e1020ebb31dda76 ]]
[[ "$candidate" == 684c50fe104f83a18b0261d5a7bebe51eab51f8b && "$run_id" =~ ^[0-9]{1,20}$ ]]
service=gravitas-workspace-staging
config=/etc/$service
state=/var/lib/$service
identity=gq-workspace-stage
source=/opt/$service/releases/$candidate/source
previous=/opt/$service/releases/$expected/source
operator=/usr/local/lib/gravitas-staging
unit=/etc/systemd/system/$service.service
postgres=$service-postgres
test "$(id -u)" = 0
test "$(cat "$config/created-by")" = "$service"
test "$(systemctl show "$service" -p User --value)" = "$identity"
test "$(systemctl show "$service" -p FragmentPath --value)" = "$unit"
grep -Fxq 'DJANGO_SETTINGS_MODULE=gravitas_backend.workspace_staging_settings' "$config/application.env"
grep -Fxq 'TOPIC_01_RESEARCH_PROJECT_ID=17' "$config/application.env"
if [[ "$mode" == prepare ]]; then
  "$operator/release.sh" inspect "$expected" "$expected" "$run_id" ops/staging-release-control
elif [[ "$mode" == activate ]]; then
  "$operator/release.sh" inspect "$candidate" "$candidate" "$run_id" ops/staging-release-control
else exit 2
fi
exec 9>/run/lock/$service.lock
flock -n 9
runtime=$(sed -n 's|^ExecStart=\(/opt/gravitas-workspace-staging/releases/[0-9a-f]\{40\}/venv\)/bin/gunicorn --bind 127\.0\.0\.1:18000 .*|\1|p' "$unit")
[[ "$runtime" =~ ^/opt/gravitas-workspace-staging/releases/[0-9a-f]{40}/venv$ ]]
test -x "$runtime/bin/python"
test "$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql"}}{{.Source}}{{end}}{{end}}' "$postgres")" = "$state/postgres"
test "$(docker inspect --format '{{(index (index .NetworkSettings.Ports "5432/tcp") 0).HostIp}}:{{(index (index .NetworkSettings.Ports "5432/tcp") 0).HostPort}}' "$postgres")" = '127.0.0.1:15432'
if [[ "$mode" == prepare ]]; then
  test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$previous/backend"
  test "$(git -C "$previous" rev-parse HEAD)" = "$expected"
  test -f "$config/deployments/$expected.json"
  install -d -m 0755 -o root -g root "$(dirname "$source")"
  test ! -L "$source"
  if [ ! -e "$source/.git" ]; then
    git init -q "$source"
    git -C "$source" fetch --no-tags --depth=1 https://github.com/hsdarestani/gravitas.git "$candidate"
    git -C "$source" checkout --detach -q FETCH_HEAD
  fi
  test "$(git -C "$source" rev-parse HEAD)" = "$candidate"
  git -C "$source" diff --quiet HEAD --
  if git -C "$source" ls-tree -r HEAD | awk '$1 == 120000 || $1 == 160000 {invalid = 1} END {exit !invalid}'; then exit 1; fi
  chmod -R a+rX "$source"
  cmp -s "$previous/backend/requirements.txt" "$source/backend/requirements.txt"
  # Check that both canonical sources and every referenced asset are readable before publication.
  # Explicit old columns avoid requiring the new migration during source checks.
  systemd-run --quiet --wait --pipe --collect -p "User=$identity" \
    -p "EnvironmentFile=$config/application.env" -p "WorkingDirectory=$source/backend" \
    -p "Environment=PYTHONPATH=$source/backend" -p MemoryMax=512M -p CPUQuota=75% \
    "$runtime/bin/python" -c '
import django
django.setup()
from django.conf import settings
from django.db import connection
from core import nextcloud_bridge
from core.models import TopicEssayPublication, ResearchProject
from core.topic_essay_api import _source_markdown
from core.topic_essay_sync import _dav_metadata, _read_asset, _validate_snapshot
from core.topic_essay_figures import prepare_asset_markdown
assert settings.SETTINGS_MODULE == "gravitas_backend.workspace_staging_settings"
assert settings.TOPIC_01_RESEARCH_PROJECT_ID == 17
assert connection.settings_dict["NAME"] == "gravitas_workspace_staging"
project = ResearchProject.objects.select_related("owner").get(pk=17, archived=False)
identity = nextcloud_bridge.ensure_user(project.owner)
rows = list(TopicEssayPublication.objects.filter(project=project, depth__in=("overview","deep")).values_list("depth","source_path"))
assert {d for d,p in rows} == {"overview","deep"}
for depth,path in rows:
    etag,_ = _dav_metadata(identity,project,path)
    markdown = _source_markdown(project,project.owner,path,etag)
    assert markdown, "Canonical staging Markdown is missing"
    prepared,manifest,media,count = prepare_asset_markdown(markdown,lambda rel: _read_asset(identity,project,path,rel))
    _validate_snapshot(prepared,depth,count)
    expected_figures = 6 if depth == "overview" else 4
    if count != expected_figures:
        raise SystemExit(f"staging_{depth}_expected_figures={expected_figures}; actual={count}; approved editorial source bundle must first be placed in GRV-000017")
    print(f"staging_{depth}_canonical_figures={count}",flush=True)
'
  # Additive migration only, against the isolated database. Back up before applying.
  backup_root=/var/backups/$service
  install -d -m 0700 -o root -g root "$backup_root"
  backup=$(mktemp -d "$backup_root/topic01-events-$run_id.XXXXXX")
  docker exec "$postgres" nice -n 15 pg_dump --lock-wait-timeout=5000 -U postgres -Fc gravitas_workspace_staging > "$backup/database.dump"
  test -s "$backup/database.dump"
  docker exec -i "$postgres" pg_restore --list < "$backup/database.dump" > "$backup/database.contents"
  grep -q 'TABLE public django_migrations' "$backup/database.contents"
  sha256sum "$backup/database.dump" > "$backup/SHA256SUMS"
  echo staging_schema_backup=verified
  systemd-run --quiet --wait --pipe --collect -p "User=$identity" \
    -p "EnvironmentFile=$config/application.env" -p "WorkingDirectory=$source/backend" \
    -p "Environment=PYTHONPATH=$source/backend" -p MemoryMax=512M -p CPUQuota=75% \
    "$runtime/bin/python" -c '
import django
django.setup()
from django.db import connection,migrations
from django.db.migrations.executor import MigrationExecutor
from django.core.management import call_command
with connection.cursor() as c:
    c.execute("SELECT current_database(), current_user, pg_is_in_recovery()")
    assert c.fetchone() == ("gravitas_workspace_staging","gravitas_workspace_staging",False)
executor = MigrationExecutor(connection)
plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
expected = ("core","0144_topic_essay_event_sync")
assert [(m.app_label,m.name) for m,b in plan] == ([] if expected in executor.loader.applied_migrations else [expected])
assert all(not b and all(isinstance(op,(migrations.AddField,migrations.CreateModel)) for op in m.operations) for m,b in plan)
call_command("migrate",interactive=False,verbosity=1)
call_command("migrate",check=True,interactive=False)
print("staging_event_migration=verified",flush=True)
'
  # Test currently active release still reads the database before the ordinary switch.
  curl --noproxy '*' -fsS --max-time 8 --resolve staging.graviquest.com:443:127.0.0.1 https://staging.graviquest.com/api/topics/answer-that-looked-right/essays/ |
    python3 -c 'import json,sys; d=json.load(sys.stdin); assert all(d["essays"][key]["html"] for key in ("overview","deep"))'
  marker=$config/qa-release
  test ! -L "$marker"
  if test -e "$marker"; then
    test "$(stat -c '%u:%a' "$marker")" = 0:600
    test "$(cat "$marker")" = "$expected"
  else
    temporary=$(mktemp "$config/.qa-release.XXXXXX")
    printf '%s\n' "$expected" > "$temporary"
    mv -T -- "$temporary" "$marker"
  fi
  echo staging_event_release_prepared
else
  test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$source/backend"
  test "$(git -C "$source" rev-parse HEAD)" = "$candidate"
  git -C "$source" diff --quiet HEAD --
  bash "$source/ops/nextcloud/install-canonical-staging.sh" "$source"
  echo staging_native_event_acceptance_completed
fi
