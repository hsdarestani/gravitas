#!/usr/bin/env bash
# Prepare additive staging-only schema and align the shared Forum consumer.
set -Eeuo pipefail
umask 077
mode=${1:?operation}
previous=${2:?previous stage revision}
revision=${3:?candidate revision}
run_id=${4:?workflow run}
[[ "$previous" =~ ^[0-9a-f]{40}$ && "$revision" =~ ^[0-9a-f]{40}$ && "$run_id" =~ ^[0-9]{1,20}$ ]]
[[ "$mode" == prepare || "$mode" == activate ]]
test "$(id -u)" -eq 0
service=gravitas-workspace-staging
identity=gq-workspace-stage
root=/opt/$service
config=/etc/$service
candidate=$root/releases/$revision/source
forum_env=$config/shared-test-forum.env
source_url=https://github.com/hsdarestani/gravitas.git
test "$(cat "$config/created-by")" = "$service"
test "$(systemctl show "$service" -p User --value)" = "$identity"
forum_args=()
if [[ -e "$forum_env" || -L "$forum_env" ]]; then
forum_args=(-p "EnvironmentFile=$forum_env")
test -f "$forum_env" && test ! -L "$forum_env" && test "$(stat -c '%u:%a' "$forum_env")" = '0:600'
# Do not install credentials or configure the production Forum from staging.
python3 - "$forum_env" <<'PY'
from pathlib import Path
import sys
lines = Path(sys.argv[1]).read_text().splitlines()
allowed = {'GQ_SHARED_TEST_FORUM_KEY', 'GQ_SHARED_TEST_FORUM_WEBHOOK', 'GQ_SHARED_TEST_CATEGORIES',
           'GQ_SHARED_TEST_FORUM_ENABLED'}
assert len(lines) == len(allowed) and all('=' in line for line in lines)
values = dict(line.split('=', 1) for line in lines)
assert set(values) == allowed and values['GQ_SHARED_TEST_FORUM_ENABLED'] == '1'
assert all(values.values())
PY
fi
curl -fsS --max-time 12 https://forum.graviquest.com/site.json >/dev/null
unit=$(systemctl show "$service" -p FragmentPath --value)
test "$unit" = "/etc/systemd/system/$service.service"
runtime=$(sed -n 's|^ExecStart=\(/opt/gravitas-workspace-staging/releases/[0-9a-f]\{40\}/venv\)/bin/gunicorn --bind 127\.0\.0\.1:18000 .*|\1|p' "$unit")
[[ "$runtime" =~ ^/opt/gravitas-workspace-staging/releases/[0-9a-f]{40}/venv$ ]]
test -x "$runtime/bin/python"
exec 9>"/run/lock/$service.lock"
flock -n 9

if [[ "$mode" == prepare ]]; then
    test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$root/releases/$previous/source/backend"
    test "$(git -C "$root/releases/$previous/source" rev-parse HEAD)" = "$previous"
    marker=$config/qa-release
    test -f "$marker" && test ! -L "$marker" && test "$(stat -c '%u:%a' "$marker")" = 0:600
    test "$(cat "$marker")" = "$previous"
    target_ref=refs/heads/fix/shared-services-cutover
    test "$(git ls-remote --exit-code "$source_url" "$target_ref")" = \
      "$(printf '%s\t%s' "$revision" "$target_ref")"
    install -d -m 0755 "$candidate"
    test ! -L "$candidate"
    if ! test -d "$candidate/.git"; then
        git -C "$candidate" init -q
        git -C "$candidate" fetch --quiet --no-tags --depth=1 "$source_url" "$revision"
        git -C "$candidate" checkout --quiet --detach FETCH_HEAD
        chmod -R a+rX "$candidate"
    fi
    test "$(git -C "$candidate" rev-parse HEAD)" = "$revision"
    test -z "$(git -C "$candidate" status --porcelain --untracked-files=no)"
    cmp -s "$root/releases/$previous/source/backend/requirements.txt" "$candidate/backend/requirements.txt"
    postgres=$service-postgres
    test "$(docker inspect --format '{{(index (index .NetworkSettings.Ports "5432/tcp") 0).HostIp}}:{{(index (index .NetworkSettings.Ports "5432/tcp") 0).HostPort}}' "$postgres")" = '127.0.0.1:15432'
    store=/var/backups/gravitas-workspace-staging/annotation-forum
    install -d -m 0700 "$store"
    checkpoint="$store/$run_id.dump"
    if ! test -f "$checkpoint"; then
        pending=$(mktemp "$store/_pending.XXXXXX")
        docker exec -u postgres "$postgres" pg_dump -U postgres -Fc gravitas_workspace_staging > "$pending"
        docker exec -i -u postgres "$postgres" pg_restore --list < "$pending" >/dev/null
        mv -T -- "$pending" "$checkpoint"
    fi
    migration=$(cat <<'PY'
from django.conf import settings
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor
from core.annotation_forum import enabled, content_target
from core.annotation_forum_worker import Forum, _test_category
from core.models import Comment
from core.annotation_forum_models import AnnotationForumEvent, AnnotationForumPost
assert settings.PUBLIC_BASE_URL == 'https://staging.graviquest.com' and settings.GRAVITAS_FORUM_URL == 'https://forum.graviquest.com'
assert enabled() == settings.GRAVITAS_ANNOTATION_FORUM_ENABLED
db = connection.settings_dict
assert (db['NAME'],db['USER'],db['HOST'],str(db['PORT'])) == ('gravitas_workspace_staging','gravitas_workspace_staging','127.0.0.1','15432')
item = Comment.objects.get(pk=11, content_key='answer-that-looked-right-essay-1-annotations', parent=None, status='published')
import hashlib
fingerprint = chr(0).join((item.author.first_name or item.author.get_username(), item.anchor.get('quote', ''), item.body))
assert hashlib.sha256(fingerprint.encode()).hexdigest() == '277f35348762b998ede1e6dd5317a207056b15e787c31016d6b77f41739dae32'
assert item.anchor.get('level') == 'researcher'
topic, section = content_target(item.content_key)
if enabled():
    api = Forum()
    try:
        if api.actor(item.author_id) != 'gq_staging_bridge':
            raise SystemExit('Unexpected author binding for staging annotation 11')
        category = _test_category(api, topic, section)
        if api.request('GET', f'/c/{category}/show.json', public=True, missing=True) is not None:
            raise SystemExit('The shared category must deny anonymous access.')
        if api.request('GET', '/t/external_id/gq-staging-annotation-11.json', missing=True, redirect=True):
            raise SystemExit('Reconcile an existing shared topic before activation.')
        actor = api.request('GET', '/session/current.json')['current_user']
        assert actor['username'] == 'gq_staging_bridge' and not actor['admin'] and not actor['moderator']
    finally:
        api.close()
else:
    assert not settings.GRAVITAS_ANNOTATION_FORUM_API_KEY and not settings.GRAVITAS_TEST_CATEGORIES
    print('Private Forum publishing disabled. No retry.')
assert not AnnotationForumPost.objects.filter(comment_id=11).exists(), 'Reconcile the legacy mapping first'
assert not AnnotationForumEvent.objects.filter(key='post:11', publication_started_at__isnull=False).exists(), 'Review previous native submission first'
assert not AnnotationForumEvent.objects.filter(finished_at=None).exclude(key='post:11').exists(), 'Resolve prior deliveries first'
with transaction.atomic():
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL lock_timeout = '4s'")
        executor = MigrationExecutor(connection)
        plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
        assert [(m.app_label, m.name, reverse) for m, reverse in plan] in ([], [('core', '0149_shared_test_forum_destination', False)])
        if plan:
            executor.migrate([('core', '0149_shared_test_forum_destination')], plan=plan)
        # Keep inserts from the previous release compatible during rollback.
        cursor.execute('ALTER TABLE core_annotationforumpost ALTER COLUMN shared_test SET DEFAULT false')
PY
)
    stage_python() {
        systemd-run --wait --pipe --collect -p "User=$identity" -p "WorkingDirectory=$candidate/backend" \
          -p "EnvironmentFile=$config/application.env" "${forum_args[@]}" \
          "$runtime/bin/python" -m django "$@"
    }
    stage_python shell --command "$migration"
    stage_python migrate --check
    if (( ! ${#forum_args[@]} )); then
        test ! -e "/etc/systemd/system/$service.service.d/annotation-forum.conf"
        exit 0
    fi
    install -d -m 0755 "/etc/systemd/system/$service.service.d"
    cat > "/etc/systemd/system/$service.service.d/annotation-forum.conf" <<UNIT
[Service]
EnvironmentFile=$forum_env
UNIT
    systemctl daemon-reload
    echo "Verified additive migration under the existing QA release window."
    exit 0
fi

test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$candidate/backend"
test "$(git -C "$candidate" rev-parse HEAD)" = "$revision"
curl --noproxy '*' -fsS --max-time 15 --resolve staging.graviquest.com:443:127.0.0.1 \
  https://staging.graviquest.com/api/forum/config/ | python3 -c \
  'import json,sys; r=json.load(sys.stdin); assert r["ok"] and r["url"]=="https://forum.graviquest.com"'

(
  worker=$service-essay-event-worker.service
  file=/etc/systemd/system/$worker
  test "$(systemctl show "$worker" -p FragmentPath --value)" = "$file"
  test "$(systemctl show "$worker" -p User --value)" = "$identity"
  cwd=$(systemctl show "$worker" -p WorkingDirectory --value)
  [[ "$cwd" == "$root/releases/7d38907166e16a9be2332ccc61642b22bb604456/source/backend" || "$cwd" == "$root/releases/$previous/source/backend" || "$cwd" == "$candidate/backend" ]]
  echo "staging_worker_before=$cwd"
  template=$candidate/ops/systemd/gravitas-topic-essay-event-worker-staging.service
  echo "cf162f8a149fee11fe2a8c2ed091ce5e551403a59c2a79f2f10efbbcc0d639f2  $template" | sha256sum -c -
  tmp=$(mktemp -d)
  trap 'rm -rf -- "$tmp"' EXIT
  cp "$file" "$tmp/old"
  sed -e "s|RELEASE_SHA|$revision|g" -e "s|RUNTIME_VENV|$runtime|g" "$template" > "$tmp/$worker"
  install -m 0644 "$tmp/$worker" "$file"
  if ! systemctl daemon-reload || ! systemctl restart "$worker" ||
     ! systemctl is-active --quiet "$worker" ||
     ! test "$(systemctl show "$worker" -p WorkingDirectory --value)" = "$candidate/backend"; then
    install -m 0644 "$tmp/old" "$file"
    systemctl daemon-reload
    systemctl restart "$worker"
    exit 1
  fi
  echo "staging_worker_revision=$revision"
)
worker=gravitas-staging-annotation-forum
if (( ! ${#forum_args[@]} )); then
    # Retain the former unit for rollback. Its old release cannot publish new events.
    systemctl stop "$worker.service"
    test "$(systemctl show "$worker.service" -p ActiveState --value)" = inactive
    echo "Old private worker stopped. Shared delivery pending protected scope."
    exit 0
fi
cat > "/etc/systemd/system/$worker.service" <<UNIT
[Unit]
Description=GraviQuest staging-only annotation synchronization worker
After=$service.service network-online.target
PartOf=$service.service

[Service]
User=$identity
Group=$identity
WorkingDirectory=$candidate/backend
EnvironmentFile=$config/application.env
EnvironmentFile=$forum_env
ExecCondition=/usr/bin/bash -c 'test "\$(systemctl show $service -p WorkingDirectory --value)" = "$candidate/backend"'
ExecStart=$runtime/bin/python -m django process_annotation_forum --watch --expected-origin=https://staging.graviquest.com
Restart=on-failure
RestartSec=10
CPUQuota=30%
MemoryMax=300M
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable "$worker.service"
systemctl restart "$worker.service"
systemctl is-active --quiet "$worker.service"
echo "Shared Forum worker started. Publication verification follows."
