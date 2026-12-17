#!/usr/bin/env bash
# Exact staging-only event release. Called only after protected owner approval.
set -euo pipefail
umask 077
mode=$1 expected=$2 candidate=$3 run_id=$4
[[ "$expected" == ab244d8d796e63f4588d99349e1020ebb31dda76 ]]
[[ "$candidate" == 82411c833cfa6455e72e58e0540d31267625b431 && "$run_id" =~ ^[0-9]{1,20}$ ]]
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
prod_action() {
  test "$(systemctl show gravitas-backend -p User --value)" = gravitas
  test "$(systemctl show gravitas-backend -p WorkingDirectory --value)" = /opt/gravitas-backend
  systemd-run --quiet --wait --pipe --collect -p User=gravitas \
    -p EnvironmentFile=/etc/gravitas/backend.env -p WorkingDirectory=/opt/gravitas-backend \
    -p Environment=DJANGO_SETTINGS_MODULE=gravitas_backend.settings -p Environment=PYTHONDONTWRITEBYTECODE=1 \
    /opt/gravitas-backend/.venv/bin/python -c '
import re
import sys

import django
django.setup()
from django.conf import settings
from core import cloud
from core.models import ResearchProject
from core.topic_essay_sources import SOURCE_DIRECTORY

assert settings.PUBLIC_BASE_URL == "https://graviquest.com"
assert settings.TOPIC_01_RESEARCH_PROJECT_ID == 213
action = sys.argv[1]
if action == "provision":
    username = "gq-stage-topic01-reader"
    group = "gq-stage-topic01-readers"
    password = sys.stdin.readline().strip()
    assert re.fullmatch(r"[a-f0-9]{64}", password)
    admin = cloud._admin_auth()
    headers = {"OCS-APIRequest": "true", "Accept": "application/json"}
    base = settings.NEXTCLOUD_INTERNAL_URL
    team, = [folder for folder in cloud.list_team_folders() if folder.get("mount_point") == "GRV-000213"]
    folder_id = int(team["id"])
    endpoint = f"{base}/index.php/apps/groupfolders/folders/{folder_id}/groups"
    if group not in (team.get("groups") or {}):
        cloud.ensure_group(group)
        cloud._ocs_data(cloud._request("POST", endpoint, auth=admin, expected={200},
                                       headers=headers, data={"group": group}), "Could not attach the reader group")
    cloud._ocs_data(cloud._request("POST", f"{endpoint}/{group}", auth=admin, expected={200},
                                   headers=headers, data={"permissions": cloud.NC_PERMISSION_READ}),
                    "Could not restrict reader group permissions")
    result = cloud._request("POST", f"{base}/ocs/v1.php/cloud/users", auth=admin, expected={200, 201},
                            headers=headers, data={"userid": username, "password": password})
    meta = result.json()["ocs"]["meta"]
    if str(meta.get("statuscode")) != "100" and "exist" not in str(meta.get("message", "")).lower():
        raise SystemExit("Unable to create the dedicated staging reader")
    assert set(cloud.user_groups(username)) <= {group}, "The dedicated reader has unexpected group membership"
    cloud.add_user_to_group(username, group)
    print("canonical_reader_group=read_only", flush=True)
else:
    token = sys.argv[2]
    assert re.fullmatch(r"[a-f0-9]{32}", token)
    project = ResearchProject.objects.select_related("owner").get(pk=213, archived=False)
    assert cloud.project_mountpoint(project) == "GRV-000213"
    identity = project.owner.gravitas_nextcloud
    url = cloud._dav_url(identity, f"GRV-000213/{SOURCE_DIRECTORY}/gq-event-probe-{token}.md")
    auth = cloud._auth(identity)
    payload = f"# GraviQuest event fixture {token}\n".encode()
    if action == "write-fixture":
        with cloud._request("PUT", url, auth=auth, expected={201},
                            headers={"If-None-Match": "*", "Content-Type": "text/markdown"},
                            data=payload, allow_redirects=False):
            pass
    elif action == "remove-fixture":
        with cloud._request("GET", url, auth=auth, expected={200, 404}, allow_redirects=False) as response:
            if response.status_code == 404:
                sys.exit(0)
            etag = response.headers["ETag"]
            assert response.content == payload, "Fixture changed; refusing cleanup"
        with cloud._request("DELETE", url, auth=auth, expected={204},
                            headers={"If-Match": etag}, allow_redirects=False):
            pass
    else:
        sys.exit(2)
' "$@"
}
if [[ "$mode" == prepare ]]; then
  "$operator/release.sh" inspect "$expected" "$expected" "$run_id" ops/staging-release-control
elif [[ "$mode" == activate || "$mode" == finish ]]; then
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
  # Provision exactly one dedicated, read-only canonical reader. Persist its
  # secret under the existing staging service permissions for safe retries.
  reader=$(sed -n 's/^GQ_STAGING_SHARED_ESSAY_DAV_USER=//p' "$config/application.env")
  password=$(sed -n 's/^GQ_STAGING_SHARED_ESSAY_DAV_PASSWORD=//p' "$config/application.env")
  if [[ -z "$reader" && -z "$password" ]]; then
    reader=gq-stage-topic01-reader
    password=$(openssl rand -hex 32)
    temp_env=$(mktemp "$config/.application.env.XXXXXX")
    cp --preserve=mode,ownership "$config/application.env" "$temp_env"
    printf '\nGQ_STAGING_SHARED_ESSAY_DAV_USER=%s\nGQ_STAGING_SHARED_ESSAY_DAV_PASSWORD=%s\n' \
      "$reader" "$password" >> "$temp_env"
    mv -T -- "$temp_env" "$config/application.env"
  fi
  [[ "$reader" == gq-stage-topic01-reader && "$password" =~ ^[a-f0-9]{64}$ ]]
  prod_action provision <<< "$password"
  unset password

  # Verify the canonical assets through staging's read-only DAV identity before
  # changing the schema or the live revision.
  systemd-run --quiet --wait --pipe --collect -p "User=$identity" \
    -p "EnvironmentFile=$config/application.env" -p "WorkingDirectory=$source/backend" \
    -p "Environment=PYTHONPATH=$source/backend" -p MemoryMax=512M -p CPUQuota=75% \
    "$runtime/bin/python" -c '
from xml.etree import ElementTree

import django
django.setup()
from django.conf import settings
from django.db import connection
from core.models import TopicEssayPublication, ResearchProject
from core.topic_essay_api import read_essay_markdown
from core.topic_essay_sync import _dav_metadata, _read_asset, _validate_snapshot
from core.topic_essay_sources import shared_nextcloud_read
from core.topic_essay_figures import prepare_asset_markdown

assert settings.SETTINGS_MODULE == "gravitas_backend.workspace_staging_settings"
assert settings.TOPIC_01_RESEARCH_PROJECT_ID == 17
assert connection.settings_dict["NAME"] == "gravitas_workspace_staging"
project = ResearchProject.objects.get(pk=17, archived=False)
rows = dict(TopicEssayPublication.objects.filter(project=project, depth__in=("overview","deep")).values_list("depth","source_path"))
assert rows.keys() == {"overview","deep"}
for depth, path in rows.items():
    with shared_nextcloud_read("PROPFIND", path, expected={207},
                               headers={"Depth": "0", "Content-Type": "application/xml"},
                               data=b"<d:propfind xmlns:d=\"DAV:\" xmlns:oc=\"http://owncloud.org/ns\"><d:prop><oc:permissions/></d:prop></d:propfind>") as response:
        perms = ElementTree.fromstring(response.content).findtext(".//{http://owncloud.org/ns}permissions", "")
        # Nextcloud DavUtil encodes reading as G and sharing as R.
        assert "G" in perms and not set(perms).intersection("RCDKNVW"), (
            f"{depth}: staging DAV permissions are not read-only (flags={perms!r})"
        )
    etag, _ = _dav_metadata(None, project, path)
    with shared_nextcloud_read("GET", path, expected={200}, headers={"If-Match": etag}, stream=True) as response:
        markdown = read_essay_markdown(response)
        assert response.headers["ETag"] == etag
    prepared, _, _, count = prepare_asset_markdown(markdown, lambda rel: _read_asset(None, project, path, rel))
    _validate_snapshot(prepared, depth, count)
    if depth == "overview":
        assert count == 6 and "at least 40% in some groups of journals, fields or countries" in markdown
    print(f"staging_{depth}_canonical_figures={count}", flush=True)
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
  if [[ "$mode" == finish ]]; then
    systemd-run --quiet --wait --pipe --collect -p "User=$identity" \
      -p "EnvironmentFile=$config/application.env" -p "WorkingDirectory=$source/backend" \
      "$runtime/bin/python" -c '
import re

import django
django.setup()
from django.conf import settings
from django.db import connection, transaction
from django.db.models import Q
from core.canonical_models import TopicEssayFileEvent
from core.models import TopicEssayPublication
from core.topic_essay_sources import SOURCE_DIRECTORY, shared_nextcloud_read

assert connection.settings_dict["NAME"] == "gravitas_workspace_staging"
assert settings.TOPIC_01_RESEARCH_PROJECT_ID == 17
with transaction.atomic():
    fixture = TopicEssayPublication.objects.select_for_update().filter(
        pk=3, project_id=17, depth="event-probe",
    ).first()
    if fixture is not None:
        token = re.fullmatch(re.escape(SOURCE_DIRECTORY) + r"/gq-event-probe-([a-f0-9]{32})[.]md",
                             fixture.source_path)
        assert token, "Unexpected fixture path"
        payload = f"# GraviQuest event fixture {token[1]}"
        assert fixture.markdown.strip() == payload and fixture.published_by_id is None
        versions = fixture.versions.select_for_update()
        version, = list(versions)
        assert version.pk == 4 and version.project_id == 17 and version.source_path == fixture.source_path
        assert version.markdown.strip() == payload and version.published_by_id is None
        with shared_nextcloud_read("GET", fixture.source_path, expected={404}, stream=True):
            pass
        path = fixture.source_path
        version.delete()
        fixture.delete()
        TopicEssayFileEvent.objects.filter(project_id=17).filter(
            Q(source_path=path) | Q(target_path=path),
        ).delete()
print("staging_disposable_event_fixture_cleaned", flush=True)
'
    exit
  fi
  # The previous run copied this exact app and configured its staging route.
  # Use Nextcloud's app manager to finish only this installed app's upgrade.
  occ=(docker exec -u www-data gravitas-nextcloud php occ)
  appdir=/var/www/html/custom_apps/gravitascanonical
  local_manifest=$(sha256sum "$source/ops/nextcloud/gravitascanonical/appinfo/info.xml" | cut -c1-64)
  active_manifest=$(docker exec -u www-data gravitas-nextcloud sha256sum "$appdir/appinfo/info.xml" | cut -c1-64)
  [[ "$local_manifest" == "$active_manifest" ]]
  docker exec -i -u www-data -w /var/www/html gravitas-nextcloud php <<'NEXTCLOUD'
<?php
define('OC_CONSOLE', 1);
require '/var/www/html/lib/base.php';

$app = 'gravitascanonical';
$config = \OCP\Server::get(\OCP\IConfig::class);
$apps = \OCP\Server::get(\OCP\App\IAppManager::class);
if ($config->getSystemValue('maintenance', false)
    || $config->getSystemValue('version', '') !== implode('.', \OCP\Util::getVersion())
    || !$apps->isEnabledForAnyone($app)) {
    throw new RuntimeException('Unexpected Nextcloud runtime or app state.');
}
$installed = $apps->getAppInstalledVersions(true)[$app] ?? '';
if (!in_array($installed, ['1.0.0', '1.1.0'], true) || $apps->getAppVersion($app, false) !== '1.1.0') {
    throw new RuntimeException('Unexpected installed or declared GraviQuest bridge version.');
}
if ($apps->isUpgradeRequired($app) && !$apps->upgradeApp($app)) {
    throw new RuntimeException('The GraviQuest bridge app upgrade did not succeed.');
}
if ($config->getAppValue($app, 'installed_version', '') !== '1.1.0') {
    throw new RuntimeException('The GraviQuest bridge upgrade has not been recorded.');
}
echo "canonical_nextcloud_bridge_version=1.1.0\n";
NEXTCLOUD
  "${occ[@]}" status --output=json | python3 -c '
import json, sys
status = json.load(sys.stdin)
assert status["installed"] and not status["maintenance"] and not status["needsDbUpgrade"], status
print("canonical_nextcloud_ready")
'
  "${occ[@]}" config:app:get gravitascanonical essay_event_routes | python3 -c '
import hmac, json, sys
from pathlib import Path
routes = json.load(sys.stdin)["213"]
destination = routes["staging"]
values = [line.partition("=")[2] for line in Path(sys.argv[1]).read_text().splitlines()
          if line.startswith("GRAVITAS_NEXTCLOUD_EVENT_SECRET=")]
assert len(values) == 1 and len(values[0]) == 64
assert destination["url"] == "https://staging.graviquest.com/api/nextcloud/essay-events/"
assert hmac.compare_digest(destination["secret"], values[0])
print("canonical_staging_event_route=verified")
' "$config/application.env"
  systemctl is-active --quiet "$service-essay-event-worker.service"
  systemd-run --quiet --wait --pipe --collect -p "User=$identity" \
    -p "EnvironmentFile=$config/application.env" -p "WorkingDirectory=$source/backend" \
    "$runtime/bin/python" -m django bootstrap_topic_essay_event_sync --timeout 120
  fixture_token=$(openssl rand -hex 16)
  stage_fixture() {
    systemd-run --quiet --wait --pipe --collect -p "User=$identity" \
      -p "EnvironmentFile=$config/application.env" -p "WorkingDirectory=$source/backend" \
      "$runtime/bin/python" -m django verify_topic_essay_event_e2e "$1" "$fixture_token"
  }
  fixture_id=$(stage_fixture prepare)
  [[ "$fixture_id" =~ ^[0-9]+$ ]]
  cleanup_fixture() {
    local status=$?
    prod_action remove-fixture "$fixture_token" || status=1
    stage_fixture cleanup || status=1
    exit "$status"
  }
  trap cleanup_fixture EXIT
  journal_start=$(date -u '+%Y-%m-%d %H:%M:%S UTC')
  prod_action write-fixture "$fixture_token"
  grep -m1 -E "publication=$fixture_id queue=[0-9]+ changed=True" < <(
    timeout 40 journalctl --quiet --no-pager -u "$service-essay-event-worker.service" --since "$journal_start" --follow
  )
  stage_fixture verify
  echo staging_native_event_acceptance_completed
fi
