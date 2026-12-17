#!/usr/bin/env bash
# Exact staging-only event release. Called only after protected owner approval.
set -euo pipefail
umask 077
mode=$1 expected=$2 candidate=$3 run_id=$4
[[ "$expected" == f2fe8181b90a10f9088f453985f7d670763ac6e2 ]]
[[ "$candidate" == d463cbadc136acd929fff0f3964b5a897b865632 && "$run_id" =~ ^[0-9]{1,20}$ ]]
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
    rendered = _validate_snapshot(prepared, depth, count)
    if depth == "deep":
        assert count == 4 and not rendered.lstrip().startswith("<pre>")
    if depth == "overview":
        assert count == 6 and "at least 40% in some groups of journals, fields or countries" in markdown
    print(f"staging_{depth}_canonical_figures={count}", flush=True)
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
  worker=$service-essay-event-worker.service
  file=/etc/systemd/system/$worker
  test "$(systemctl show "$worker" -p FragmentPath --value)" = "$file"
  test "$(systemctl show "$worker" -p User --value)" = "$identity"
  cwd=$(systemctl show "$worker" -p WorkingDirectory --value)
  [[ "$cwd" == "/opt/$service/releases/82411c833cfa6455e72e58e0540d31267625b431/source/backend" || "$cwd" == "$previous/backend" || "$cwd" == "$source/backend" ]]
  echo "staging_worker_before=$cwd"
  template=$source/ops/systemd/gravitas-topic-essay-event-worker-staging.service
  echo "cf162f8a149fee11fe2a8c2ed091ce5e551403a59c2a79f2f10efbbcc0d639f2  $template" | sha256sum -c -
  tmp=$(mktemp -d)
  trap 'rm -rf -- "$tmp"' EXIT
  cp "$file" "$tmp/old"
  sed -e "s|RELEASE_SHA|$candidate|g" -e "s|RUNTIME_VENV|$runtime|g" "$template" > "$tmp/$worker"
  install -m 0644 "$tmp/$worker" "$file"
  if ! systemctl daemon-reload || ! systemctl restart "$worker" ||
     ! systemctl is-active --quiet "$worker" ||
     ! test "$(systemctl show "$worker" -p WorkingDirectory --value)" = "$source/backend"; then
    install -m 0644 "$tmp/old" "$file"
    systemctl daemon-reload
    systemctl restart "$worker"
    exit 1
  fi
  echo "staging_worker_revision=$candidate"
  systemd-run --quiet --wait --pipe --collect -p "User=$identity" \
    -p "EnvironmentFile=$config/application.env" -p "WorkingDirectory=$source/backend" \
    "$runtime/bin/python" -m django bootstrap_topic_essay_event_sync --timeout 120
  systemd-run --quiet --wait --pipe --collect -p "User=$identity" \
    -p "EnvironmentFile=$config/application.env" -p "WorkingDirectory=$source/backend" \
    "$runtime/bin/python" -c '
import django, hashlib, os, tempfile, requests
from pathlib import Path
django.setup()
from django.conf import settings
from django.db import connection, transaction
from core.models import ContentItem
assert settings.SETTINGS_MODULE == "gravitas_backend.workspace_staging_settings"
assert connection.settings_dict["NAME"] == "gravitas_workspace_staging"
root = Path(settings.TOPIC_MEDIA_ROOT)
covers = [
    ("e74c9d2bc7dd4285bb6809458321a938.jpg", "e8a68ca35367fe8c98a3ec26eec06605df8f2aa766ca74405a2f7677258748fd"),
    ("83280d6934d94b6287574cc03df13dcf.jpg", "01d7fc686944cdb5ef6fded8f951399e3b1681a50fa758f165ab24b32b5bc89f"),
]
for name, digest in covers:
    dest = root / name
    if not dest.exists():
        r = requests.get("https://graviquest.com/api/content/media/" + name + "/", timeout=20, allow_redirects=False)
        assert r.status_code == 200 and hashlib.sha256(r.content).hexdigest() == digest
        with tempfile.NamedTemporaryFile(dir=root) as tmp:
            tmp.write(r.content)
            tmp.flush()
            os.chmod(tmp.name, 0o644)
            os.link(tmp.name, dest)
    assert not dest.is_symlink() and hashlib.sha256(dest.read_bytes()).hexdigest() == digest
with transaction.atomic():
    item = ContentItem.objects.select_for_update().get(slug="answer-that-looked-right", kind="topic")
    slots = item.topic_data["essay_covers"]
    assert len(slots) == 2
    for slot, (name, _) in zip(slots, covers):
        if not slot.get("image_url"):
            slot["image_url"] = "/api/content/media/" + name + "/"
    item.save(update_fields=["topic_data"])
'
fi
