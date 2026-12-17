#!/usr/bin/env bash
set -euo pipefail
SOURCE="$(cd "$(dirname "$0")" && pwd)/gravitascanonical"
test -f "$SOURCE/lib/Controller/AclController.php"
mode=${1:-production}
[[ "$mode" == production || "$mode" == staging-essay-route ]]
exec 9>/run/lock/gravitas-canonical-nextcloud.lock
flock -x 9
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

destination=production
endpoint=https://graviquest.com/api/nextcloud/essay-events/
if [[ "$mode" == staging-essay-route ]]; then
  destination=staging
  endpoint=https://staging.graviquest.com/api/nextcloud/essay-events/
  test "$(cat /etc/gravitas-workspace-staging/created-by)" = gravitas-workspace-staging
  unset GRAVITAS_NEXTCLOUD_EVENT_SECRET
  set -a
  . /etc/gravitas-workspace-staging/application.env
  set +a
  test -n "${GQ_STAGING_SHARED_ESSAY_DAV_USER:-}"
  test -n "${GQ_STAGING_SHARED_ESSAY_DAV_PASSWORD:-}"
fi
if [[ "$mode" == production && -z "${GRAVITAS_NEXTCLOUD_EVENT_SECRET:-}" ]]; then
  exit
fi
[[ "$GRAVITAS_NEXTCLOUD_EVENT_SECRET" =~ ^[0-9a-f]{64}$ ]]
stored_routes="$(docker exec -u www-data gravitas-nextcloud php occ config:app:get gravitascanonical essay_event_routes --default-value='{}')"
STORED_ROUTES="$stored_routes" DESTINATION="$destination" ENDPOINT="$endpoint" python3 - <<'PYTHON' |
import json
import os

routes = json.loads(os.environ["STORED_ROUTES"])
destinations = routes.get("213", {})
if "url" in destinations:
    old_name = "staging" if destinations["url"].startswith("https://staging.graviquest.com/") else "production"
    destinations = {old_name: destinations}
destinations[os.environ["DESTINATION"]] = {
    "url": os.environ["ENDPOINT"], "secret": os.environ["GRAVITAS_NEXTCLOUD_EVENT_SECRET"],
}
routes["213"] = destinations
print(json.dumps({"apps": {"gravitascanonical": {"essay_event_routes": json.dumps(routes)}}}))
PYTHON
  docker exec -i -u www-data gravitas-nextcloud php occ config:import >/dev/null
