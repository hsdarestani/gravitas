#!/usr/bin/env bash
set -euo pipefail
SOURCE="$(cd "$(dirname "$0")" && pwd)/gravitascanonical"
test -f "$SOURCE/lib/Controller/AclController.php"
set -a
. /etc/gravitas/backend.env
set +a
test -n "$NEXTCLOUD_ADMIN_USER"
docker exec gravitas-nextcloud mkdir -p /var/www/html/custom_apps/gravitascanonical
docker cp "$SOURCE/." gravitas-nextcloud:/var/www/html/custom_apps/gravitascanonical/
docker exec gravitas-nextcloud chown -R www-data:www-data /var/www/html/custom_apps/gravitascanonical
docker exec -u www-data gravitas-nextcloud php -l /var/www/html/custom_apps/gravitascanonical/lib/Controller/AclController.php
docker exec -u www-data gravitas-nextcloud php -l /var/www/html/custom_apps/gravitascanonical/lib/AppInfo/Application.php
docker exec -u www-data gravitas-nextcloud php -l /var/www/html/custom_apps/gravitascanonical/lib/Listener/EssayFileEventListener.php
docker exec -u www-data gravitas-nextcloud php -l /var/www/html/custom_apps/gravitascanonical/lib/BackgroundJob/RetryEssayEventDelivery.php
docker exec -u www-data gravitas-nextcloud php occ app:enable gravitascanonical
docker exec -u www-data gravitas-nextcloud php occ config:app:set gravitascanonical service_user --value="$NEXTCLOUD_ADMIN_USER" >/dev/null
set -a
. /etc/gravitas/backend.env
set +a
[[ "${GRAVITAS_NEXTCLOUD_EVENT_SECRET}" =~ ^[0-9a-f]{64}$ ]]
project_id="${TOPIC_01_RESEARCH_PROJECT_ID:-213}"
test "$project_id" = 213
endpoint="${PUBLIC_BASE_URL:-https://graviquest.com}/api/nextcloud/essay-events/"
routes="$(python3 - "$project_id" "$endpoint" "$GRAVITAS_NEXTCLOUD_EVENT_SECRET" <<'PY'
import json, sys
project, endpoint, secret = sys.argv[1:]
print(json.dumps({project: {'url': endpoint, 'secret': secret}}, separators=(',', ':')))
PY
)"
docker exec -u www-data gravitas-nextcloud php occ config:app:set gravitascanonical essay_event_routes --value="$routes" >/dev/null
unset GRAVITAS_NEXTCLOUD_EVENT_SECRET routes
