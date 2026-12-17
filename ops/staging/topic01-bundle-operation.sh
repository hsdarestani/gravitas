#!/usr/bin/env bash
# Called only by the protected staging-control workflow.
set -euo pipefail
umask 077
mode=$1 expected=$2 candidate=$3 run_id=$4
service=gravitas-workspace-staging
config=/etc/$service
state=/var/lib/$service
spool=$state/topic01-private-intake
receipt=$config/topic01-intake-run
[[ "$expected" == db751ff722f495e3b98559ee68a9d660b345e7de ]]
[[ "$candidate" == ab244d8d796e63f4588d99349e1020ebb31dda76 && "$run_id" =~ ^[0-9]{1,20}$ ]]
test "$(id -u)" = 0
test "$(cat "$config/created-by")" = "$service"
test "$(systemctl show "$service" -p User --value)" = gq-workspace-stage
grep -Fxq 'DJANGO_SETTINGS_MODULE=gravitas_backend.workspace_staging_settings' "$config/application.env"
grep -Fxq 'TOPIC_01_RESEARCH_PROJECT_ID=17' "$config/application.env"
if [[ "$mode" == prepare ]]; then
  /usr/local/lib/gravitas-staging/release.sh inspect "$expected" "$expected" "$run_id" ops/staging-release-control
fi
exec 9>/run/lock/$service.lock
flock -n 9
case "$mode" in
 prepare)
  test ! -e "$spool" && test ! -L "$spool"
  test ! -e "$receipt" && test ! -L "$receipt"
  source=/opt/$service/releases/$expected/source
  test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$source/backend"
  test "$(git -C "$source" rev-parse HEAD)" = "$expected"
  test -f "$config/deployments/$expected.json"
  test "$(git ls-remote --exit-code https://github.com/hsdarestani/gravitas.git refs/heads/fix/staging-topic01-editorial-only)" = "$(printf '%s\t%s' "$candidate" refs/heads/fix/staging-topic01-editorial-only)"
  marker="$config/qa-release"
  test ! -L "$marker"
  if test -e "$marker"; then
    test "$(stat -c '%u:%a' "$marker")" = 0:600
    test "$(cat "$marker")" = "$expected"
  else
    temporary=$(mktemp "$config/.qa-release.XXXXXX")
    printf '%s\n' "$expected" > "$temporary"
    mv -T -- "$temporary" "$marker"
  fi
  printf "%s\n" "$run_id" > "$receipt"
  install -d -m 0700 -o gq-workspace-stage -g gq-workspace-stage "$spool"
  echo 'Owner-approved staging slot and private intake ready.'
 ;;
 import)
  test -f "$receipt" && test "$(cat "$receipt")" = "$run_id"
  source=/opt/$service/releases/$candidate/source
  test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$source/backend"
  test "$(git -C "$source" rev-parse HEAD)" = "$candidate"
  test ! -L "$spool" && test -d "$spool"
  test "$(stat -c '%U:%a' "$spool")" = gq-workspace-stage:700
  runtime=$(sed -n 's|^ExecStart=\(/opt/gravitas-workspace-staging/releases/[0-9a-f]\{40\}/venv\)/bin/gunicorn --bind 127\.0\.0\.1:18000 .*|\1|p' "/etc/systemd/system/$service.service")
  [[ "$runtime" =~ ^/opt/gravitas-workspace-staging/releases/[0-9a-f]{40}/venv$ ]]
  bundle="$spool/bundle.zip"
  echo 'Awaiting the approved private ZIP for up to 10 minutes.'
  for n in {1..120}; do
    if test -f "$bundle"; then break; fi
    sleep 5
  done
  test -f "$bundle" && test ! -L "$bundle"
  test "$(stat -c '%U:%a:%s' "$bundle")" = gq-workspace-stage:600:11824592
  printf '%s  %s\n' e409e9c7981c6ac20ca324bf9d4830cb432910bfeb7ed40d2830c8f31f189283 "$bundle" | sha256sum --check --status
  systemd-run --quiet --wait --pipe --collect -p User=gq-workspace-stage \
    -p "EnvironmentFile=$config/application.env" -p "WorkingDirectory=$source/backend" \
    -p "Environment=PYTHONPATH=$source/backend" -p MemoryMax=512M -p CPUQuota=75% \
    -p TimeoutStartSec=600 "$runtime/bin/python" -c '
import hashlib
import django
django.setup()
from django.conf import settings
from django.db import connection
from django.core.management import call_command
from core.models import TopicEssayPublication
from core.topic_essay_sources import SOURCE_PATHS
from core.topic_essay_api import _source_markdown
assert settings.SETTINGS_MODULE == "gravitas_backend.workspace_staging_settings"
assert connection.settings_dict["NAME"] == "gravitas_workspace_staging"
assert settings.TOPIC_01_RESEARCH_PROJECT_ID == 17
rows = {r.depth:r for r in TopicEssayPublication.objects.filter(depth__in=("overview","deep")).select_related("project__owner")}
assert set(rows) == {"overview","deep"}
replacements = {}
for slot,row in rows.items():
    assert row.project_id == 17 and row.source_path == SOURCE_PATHS[slot]
    newest = row.versions.order_by("-number").first()
    assert newest and newest.change_note == "Restore existing public edition to staging"
    assert row.markdown == _source_markdown(row.project,row.project.owner,row.source_path,row.source_etag)
    replacements["replace_"+slot+"_sha"] = hashlib.sha256(row.markdown.encode()).hexdigest()
bundle = "/var/lib/gravitas-workspace-staging/topic01-private-intake/bundle.zip"
call_command("import_staging_topic_01_bundle",bundle,**replacements)
call_command("import_staging_topic_01_bundle",bundle,apply=True,**replacements)
call_command("import_staging_topic_01_bundle",bundle)
print("staging_topic01_bundle_imported")
'
 ;;
 cleanup)
  if ! test -f "$receipt"; then exit 0; fi
  test "$(cat "$receipt")" = "$run_id"
  if test -d "$spool" && test ! -L "$spool"; then
    test "$(stat -c '%U:%a' "$spool")" = gq-workspace-stage:700
    # Delete only the temporary transport file, not any canonical project source.
    rm -f -- "$spool/bundle.zip"
    rmdir -- "$spool"
  fi
  rm -f -- "$receipt"
 ;;
 *) exit 2 ;;
esac
