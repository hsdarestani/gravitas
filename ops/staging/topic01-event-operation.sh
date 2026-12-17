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
if [[ "$mode" == verify-source ]]; then
  # The failed acceptance fetched this exact candidate before its source check.
  "$operator/release.sh" inspect "$expected" "$expected" "$run_id" ops/staging-release-control
  test "$(git -C "$source" rev-parse HEAD)" = "$candidate"
  git -C "$source" diff --quiet HEAD -- backend/core/topic_essay_figures.py
  test "$(systemctl show gravitas-backend -p User --value)" = gravitas
  test "$(systemctl show gravitas-backend -p WorkingDirectory --value)" = /opt/gravitas-backend
  systemd-run --quiet --wait --pipe --collect -p User=gravitas \
    -p EnvironmentFile=/etc/gravitas/backend.env -p WorkingDirectory=/opt/gravitas-backend \
    -p Environment=DJANGO_SETTINGS_MODULE=gravitas_backend.settings -p Environment=PYTHONDONTWRITEBYTECODE=1 \
    /opt/gravitas-backend/.venv/bin/python - "$source/backend/core/topic_essay_figures.py" <<'PYTHON'
import importlib.util
import sys
from pathlib import PurePosixPath

import django
django.setup()
from django.conf import settings
from django.db import connection, transaction
from core import cloud
from core.models import ResearchProject, TopicEssayPublication
from core.topic_essay_api import read_essay_markdown

assert settings.TOPIC_01_RESEARCH_PROJECT_ID == 213
assert settings.PUBLIC_BASE_URL == "https://graviquest.com"
with transaction.atomic():
    with connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION READ ONLY")
    project = ResearchProject.objects.select_related("owner").get(pk=213, archived=False)
    assert cloud.project_mountpoint(project) == "GRV-000213"
    identity = project.owner.gravitas_nextcloud
    rows = dict(TopicEssayPublication.objects.filter(project=project).values_list("depth", "source_path"))
assert {"overview", "deep"} <= rows.keys(), "Canonical publication bindings are missing"
auth = cloud._auth(identity)

spec = importlib.util.spec_from_file_location("reviewed_essay_figures", sys.argv[1])
figures = importlib.util.module_from_spec(spec)
spec.loader.exec_module(figures)
source_directory = "02_Working/Research/notes/Challenges_of_AI_in_Research"

def read_source(path, limit, handler):
    relative = PurePosixPath(path)
    assert str(relative) == path and ".." not in relative.parts
    assert path.startswith(source_directory + "/")
    url = cloud._dav_url(identity, f"GRV-000213/{path}")
    with cloud._request("GET", url, auth=auth, expected={200},
                        allow_redirects=False, stream=True) as response:
        etag = response.headers.get("ETag")
        assert etag, "Canonical DAV response did not supply an ETag"
        assert int(response.headers.get("Content-Length", "0")) <= limit
        return handler(response), etag

def read_image(response):
    payload = bytearray()
    for chunk in response.iter_content(chunk_size=65536):
        payload.extend(chunk)
        assert len(payload) <= figures.MAX_JPEG
    return bytes(payload)

errors = []
for slot, path in sorted(rows.items()):
    markdown, _etag = read_source(path, 8 * 1024 * 1024, read_essay_markdown)
    assert markdown.strip(), f"{slot}: empty Markdown"
    parent = PurePosixPath(path).parent
    _prepared, manifest, media, count = figures.prepare_asset_markdown(
        markdown, lambda asset: read_source(str(parent / asset), figures.MAX_JPEG, read_image))
    print(f"canonical_slot={slot} figures={count} svg_assets={len(manifest) - len(media)} jpg_assets={len(media)}",
          flush=True)
    expected_figures = {"overview": 6, "deep": 4}.get(slot)
    if expected_figures is not None and count != expected_figures:
        errors.append(f"{slot}: expected {expected_figures} figures, found {count}")
    if slot == "overview" and "at least 40% in some groups of journals, fields or countries" not in markdown:
        errors.append("overview: updated editorial wording is missing")
if errors:
    raise SystemExit("; ".join(errors))
print("canonical_GRV-000213_preflight=verified", flush=True)
PYTHON
  exit
fi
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
