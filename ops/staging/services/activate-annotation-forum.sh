#!/usr/bin/env bash
# Prepare additive staging-only schema and activate the isolated annotation consumer.
set -Eeuo pipefail
umask 077
mode=${1:?operation}
previous=${2:?previous stage revision}
revision=${3:?candidate revision}
run_id=${4:?workflow run}
[[ "$previous" =~ ^[0-9a-f]{40}$ && "$revision" =~ ^[0-9a-f]{40}$ && "$run_id" =~ ^[0-9]{1,20}$ ]]
[[ "$mode" == prepare || "$mode" == activate || "$mode" == verify ]]
test "$(id -u)" -eq 0
service=gravitas-workspace-staging
identity=gq-workspace-stage
root=/opt/$service
config=/etc/$service
candidate=$root/releases/$revision/source
forum=graviquest-forum-stage
forum_env=$config/forum-stage.env
source_url=https://github.com/hsdarestani/gravitas.git
test "$(cat "$config/created-by")" = "$service"
test "$(systemctl show "$service" -p User --value)" = "$identity"
test -f "$forum_env" && test ! -L "$forum_env" && test "$(stat -c '%u:%a' "$forum_env")" = '0:600'
test "$(docker inspect -f '{{index .Config.Labels "graviquest.scope"}}' "$forum")" = staging-forum
curl --noproxy '*' -fsS --max-time 12 --resolve forum-staging.graviquest.com:443:127.0.0.1 \
    https://forum-staging.graviquest.com/site.json >/dev/null
unit=$(systemctl show "$service" -p FragmentPath --value)
test "$unit" = "/etc/systemd/system/$service.service"
runtime=$(sed -n 's|^ExecStart=\(/opt/gravitas-workspace-staging/releases/[0-9a-f]\{40\}/venv\)/bin/gunicorn --bind 127\.0\.0\.1:18000 .*|\1|p' "$unit")
[[ "$runtime" =~ ^/opt/gravitas-workspace-staging/releases/[0-9a-f]{40}/venv$ ]]
test -x "$runtime/bin/python"
if [[ "$mode" == verify ]]; then
    test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$candidate/backend"
    test "$(git -C "$candidate" rev-parse HEAD)" = "$revision"
    fixture=${5:?reviewed stage smoke program}
    test -f "$fixture" && test ! -L "$fixture"
    code=$(cat "$fixture")
    systemd-run --wait --pipe --collect -p "User=$identity" -p "WorkingDirectory=$candidate/backend" \
      -p "EnvironmentFile=$config/application.env" -p "EnvironmentFile=$config/annotation-stage.env" \
      "$runtime/bin/python" -m django shell --command "$code"
    exit
fi

exec 9>"/run/lock/$service.lock"
flock -n 9

if [[ "$mode" == prepare ]]; then
    test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$root/releases/$previous/source/backend"
    test "$(git -C "$root/releases/$previous/source" rev-parse HEAD)" = "$previous"
    target_ref=refs/heads/feat/copy-studio-v9
    if [[ "$revision" == dbfdf57d9fb87bb653ccef2761542de4bfc6ff0a ]]; then
        target_ref=refs/heads/release/consolidated-staging
    fi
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
    # Append stage-only feature values to a separate private EnvironmentFile.
    # The existing application.env and all production files are untouched.
    env_tmp=$(mktemp "$config/.annotation-stage.XXXXXX")
    "$runtime/bin/python" - "$forum_env" "$env_tmp" <<'PY'
from pathlib import Path
import sys
source, target = map(Path, sys.argv[1:])
values = dict(line.split('=', 1) for line in source.read_text().splitlines() if line)
assert values['GQ_STAGING_FORUM_URL'] == 'https://forum-staging.graviquest.com'
assert values['GQ_STAGING_ANNOTATION_FORUM_API_KEY'] != values['GQ_STAGING_DISCOURSE_LOGOUT_API_KEY']
assert len(values['GQ_STAGING_ANNOTATION_FORUM_WEBHOOK_SECRET']) >= 32
values['GQ_STAGING_ANNOTATION_FORUM_ENABLED'] = '1'
assert all(value and not any(char.isspace() for char in value) for value in values.values())
target.write_text(''.join(f'{key}={value}\n' for key, value in values.items()))
PY
    mv -T -- "$env_tmp" "$config/annotation-stage.env"
    migration=$(cat <<'PY'
from django.conf import settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

assert settings.PUBLIC_BASE_URL == 'https://staging.graviquest.com'
assert settings.DATABASES['default']['PORT'] in (15432, '15432')
executor = MigrationExecutor(connection)
assert ('core', '0147_merge_annotation_forum_staging_olx') in executor.loader.applied_migrations
assert not executor.migration_plan(executor.loader.graph.leaf_nodes())
PY
)
    systemd-run --wait --pipe --collect -p "User=$identity" -p "WorkingDirectory=$candidate/backend" \
      -p "EnvironmentFile=$config/application.env" -p "EnvironmentFile=$config/annotation-stage.env" \
      "$runtime/bin/python" -m django shell --command "$migration"
    install -d -m 0755 "/etc/systemd/system/$service.service.d"
    cat > "/etc/systemd/system/$service.service.d/annotation-forum.conf" <<UNIT
[Service]
EnvironmentFile=$config/annotation-stage.env
UNIT
    systemctl daemon-reload
    marker=$config/qa-release
    test ! -L "$marker"
    if test -e "$marker"; then
        test "$(stat -c '%u:%a' "$marker")" = 0:600
        test "$(cat "$marker")" = "$previous"
    else
        pending=$(mktemp "$config/.qa-release.XXXXXX")
        printf '%s\n' "$previous" > "$pending"
        mv -T -- "$pending" "$marker"
    fi
    echo "Verified isolated additive staging migrations and recorded the approved QA window."
    exit 0
fi

test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$candidate/backend"
test "$(git -C "$candidate" rev-parse HEAD)" = "$revision"
curl --noproxy '*' -fsS --max-time 15 --resolve staging.graviquest.com:443:127.0.0.1 \
  https://staging.graviquest.com/api/forum/config/ | python3 -c \
  'import json,sys; r=json.load(sys.stdin); assert r["ok"] and r["url"]=="https://forum-staging.graviquest.com"'

# Complete the native first-installation gate only for the isolated container.
# This uses the bootstrap identity already configured in discourse.py, without
# enabling local sign-in, exposing credentials, or granting any real member admin.
setup=$(cat <<'RUBY'
abort "Wrong Discourse site" unless Discourse.base_url == "https://forum-staging.graviquest.com"
abort "Wrong identity provider" unless SiteSetting.enable_discourse_connect &&
  SiteSetting.discourse_connect_url == "https://staging.graviquest.com/api/forum/sso/" &&
  !SiteSetting.enable_local_logins && !SiteSetting.enable_local_logins_via_email &&
  !SiteSetting.enable_local_logins_via_code
if SiteSetting.has_login_hint?
  email = "forum-admin@example.test"
  abort "Unexpected staging developer identity" unless GlobalSetting.developer_emails.split(",").map(&:strip) == [email]
  abort "Existing active native administrator needs individual review" if User.where(admin: true, active: true).where("id > 0").exists?
  abort "Existing bootstrap identity needs individual review" if User.find_by_email(email) ||
    User.exists?(username: "gq_stage_bootstrap")
  user = User.new(email: email, username: "gq_stage_bootstrap",
                  name: "GraviQuest staging bootstrap", password: SecureRandom.hex(32))
  user.save!
  user.active = true
  user.save!
  user.grant_admin!
  user.change_trust_level!(1) if user.trust_level < 1
  user.email_tokens.update_all confirmed: true
  user.activate
  abort "Native installation remains incomplete" if SiteSetting.has_login_hint?
end
abort "Unexpected external login provider" if SiteSetting.enable_discourse_id
puts "Native staging installation and host-only SSO settings verified."
RUBY
)
docker exec -u discourse -w /var/www/discourse "$forum" bundle exec rails runner "$setup"
# Verify the real homepage, not only the API which is available during setup.
page=$(curl --noproxy '*' -fsS --max-time 15 --resolve forum-staging.graviquest.com:443:127.0.0.1 \
    --write-out 'HTTP_STATUS_%{http_code}' https://forum-staging.graviquest.com/)
[[ "${page##*HTTP_STATUS_}" == 200 && "$page" != *"Congratulations, you installed Discourse"* && "$page" != *"setup cannot continue"* ]]

plug=/var/www/discourse/plugins/graviquest-annotation-webhooks/plugin.rb
expected=$(sha256sum "$candidate/ops/discourse/annotation-webhooks-plugin.rb" | cut -d' ' -f1)
actual=$(docker exec "$forum" sha256sum "$plug" 2>/dev/null | cut -d' ' -f1 || true)
if [[ "$actual" != "$expected" ]]; then
    docker exec -u root "$forum" mkdir -p "$(dirname "$plug")"
    docker cp "$candidate/ops/discourse/annotation-webhooks-plugin.rb" "$forum:$plug"
    docker exec "$forum" ruby -c "$plug"
    docker restart "$forum" >/dev/null
    for attempt in {1..30}; do
        if curl --noproxy '*' -fsS --max-time 5 --resolve forum-staging.graviquest.com:443:127.0.0.1 \
          https://forum-staging.graviquest.com/site.json >/dev/null 2>&1; then break; fi
        sleep 4
    done
    curl --noproxy '*' -fsS --max-time 10 --resolve forum-staging.graviquest.com:443:127.0.0.1 \
      https://forum-staging.graviquest.com/site.json >/dev/null
fi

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
EnvironmentFile=$config/annotation-stage.env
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
docker exec -u discourse -w /var/www/discourse "$forum" bundle exec rails runner \
  'abort unless Discourse.base_url == "https://forum-staging.graviquest.com"; hook=WebHook.find_by!(payload_url: "https://staging.graviquest.com/api/forum/annotation-webhook/"); abort unless hook.verify_certificate
   liked = WebHookEventType.find_by!(name: "post_liked")
   hook.web_hook_event_types << liked unless hook.web_hook_event_types.exists?(id: liked.id)
   hook.update!(active: true)
   abort unless WebHook.active_web_hooks("post_liked").exists?(id: hook.id)'
echo "Staging annotation worker and native signed webhook are active."
