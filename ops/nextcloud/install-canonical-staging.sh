#!/usr/bin/env bash
set -euo pipefail
umask 077

SOURCE=${1:?Pass the immutable staging release source directory}
APP="$SOURCE/ops/nextcloud/gravitascanonical"
CONFIG=/etc/gravitas-workspace-staging/application.env
CONTAINER=gravitas-workspace-staging-nextcloud

test "$(id -u)" -eq 0
test -f "$APP/appinfo/info.xml"
test -f "$CONFIG"
test "$(cat /etc/gravitas-workspace-staging/created-by)" = gravitas-workspace-staging
set -a
. "$CONFIG"
set +a

[[ "${TOPIC_01_RESEARCH_PROJECT_ID:-}" =~ ^(16|17)$ ]]
test -n "${GQ_STAGING_NEXTCLOUD_ADMIN_USER:-}"

if ! grep -Eq '^GRAVITAS_NEXTCLOUD_EVENT_SECRET=[0-9a-f]{64}
  event_secret="$(openssl rand -hex 32)"
  printf 'GRAVITAS_NEXTCLOUD_EVENT_SECRET=%s\n' "$event_secret" >> "$CONFIG"
  unset event_secret
  chown root:gq-workspace-stage "$CONFIG"
  chmod 640 "$CONFIG"
fi
set -a
. "$CONFIG"
set +a
[[ "${GRAVITAS_NEXTCLOUD_EVENT_SECRET}" =~ ^[0-9a-f]{64}$ ]]

docker inspect "$CONTAINER" >/dev/null
docker exec -u www-data "$CONTAINER" php occ status --output=json |
  python3 -c 'import json,sys; v=json.load(sys.stdin)["version"]; assert v.startswith("34."), f"Unexpected Nextcloud version: {v}"'

docker exec "$CONTAINER" mkdir -p /var/www/html/custom_apps/gravitascanonical
docker cp "$APP/." "$CONTAINER:/var/www/html/custom_apps/gravitascanonical/"
docker exec "$CONTAINER" chown -R www-data:www-data /var/www/html/custom_apps/gravitascanonical
docker exec -u www-data "$CONTAINER" php -l /var/www/html/custom_apps/gravitascanonical/lib/AppInfo/Application.php
docker exec -u www-data "$CONTAINER" php -l /var/www/html/custom_apps/gravitascanonical/lib/Listener/EssayFileEventListener.php
docker exec -u www-data "$CONTAINER" php -l /var/www/html/custom_apps/gravitascanonical/lib/BackgroundJob/RetryEssayEventDelivery.php
docker exec -u www-data "$CONTAINER" php occ app:enable gravitascanonical
docker exec -u www-data "$CONTAINER" php occ config:app:set gravitascanonical service_user --value="$GQ_STAGING_NEXTCLOUD_ADMIN_USER" >/dev/null

endpoint=https://staging.graviquest.com/api/nextcloud/essay-events/
routes="$(python3 - "$TOPIC_01_RESEARCH_PROJECT_ID" "$endpoint" "$GRAVITAS_NEXTCLOUD_EVENT_SECRET" <<'PY'
import json, sys
project, endpoint, secret = sys.argv[1:]
print(json.dumps({project: {'url': endpoint, 'secret': secret}}, separators=(',', ':')))
PY
)"
docker exec -u www-data "$CONTAINER" php occ config:app:set gravitascanonical essay_event_routes --value="$routes" >/dev/null
unset GRAVITAS_NEXTCLOUD_EVENT_SECRET routes event_secret
 "$CONFIG"; then
  event_secret="$(openssl rand -hex 32)"
  printf 'GRAVITAS_NEXTCLOUD_EVENT_SECRET=%s\n' "$event_secret" >> "$CONFIG"
  unset event_secret
  chown root:gq-workspace-stage "$CONFIG"
  chmod 640 "$CONFIG"
fi
set -a
. "$CONFIG"
set +a
test "${#GRAVITAS_NEXTCLOUD_EVENT_SECRET}" -eq 64

docker inspect "$CONTAINER" >/dev/null
docker exec -u www-data "$CONTAINER" php occ status --output=json |
  python3 -c 'import json,sys; v=json.load(sys.stdin)["version"]; assert v.startswith("34."), f"Unexpected Nextcloud version: {v}"'

docker exec "$CONTAINER" mkdir -p /var/www/html/custom_apps/gravitascanonical
docker cp "$APP/." "$CONTAINER:/var/www/html/custom_apps/gravitascanonical/"
docker exec "$CONTAINER" chown -R www-data:www-data /var/www/html/custom_apps/gravitascanonical
docker exec -u www-data "$CONTAINER" php -l /var/www/html/custom_apps/gravitascanonical/lib/AppInfo/Application.php
docker exec -u www-data "$CONTAINER" php -l /var/www/html/custom_apps/gravitascanonical/lib/Listener/EssayFileEventListener.php
docker exec -u www-data "$CONTAINER" php -l /var/www/html/custom_apps/gravitascanonical/lib/BackgroundJob/RetryEssayEventDelivery.php
docker exec -u www-data "$CONTAINER" php occ app:enable gravitascanonical
docker exec -u www-data "$CONTAINER" php occ config:app:set gravitascanonical service_user --value="$GQ_STAGING_NEXTCLOUD_ADMIN_USER" >/dev/null

endpoint=https://staging.graviquest.com/api/nextcloud/essay-events/
routes="$(python3 - "$TOPIC_01_RESEARCH_PROJECT_ID" "$endpoint" "$GRAVITAS_NEXTCLOUD_EVENT_SECRET" <<'PY'
import json, sys
project, endpoint, secret = sys.argv[1:]
print(json.dumps({project: {'url': endpoint, 'secret': secret}}, separators=(',', ':')))
PY
)"
docker exec -u www-data "$CONTAINER" php occ config:app:set gravitascanonical essay_event_routes --value="$routes" >/dev/null
unset GRAVITAS_NEXTCLOUD_EVENT_SECRET routes event_secret
