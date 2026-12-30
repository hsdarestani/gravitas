#!/usr/bin/env bash
set -euo pipefail
SOURCE="$(cd "$(dirname "$0")" && pwd)/gravitascanonical"
test -f "$SOURCE/lib/Controller/AclController.php"
mode=${1:-production}
[[ "$mode" == production || "$mode" == staging-essay-route || "$mode" == staging-ideas ]]
exec 9>/run/lock/gravitas-canonical-nextcloud.lock
flock -x 9
container=gravitas-nextcloud
if [[ "$mode" == staging-ideas ]]; then
  container=gravitas-workspace-staging-nextcloud
  test "$(cat /etc/gravitas-workspace-staging/created-by)" = gravitas-workspace-staging
  test "$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/var/www/html"}}{{.Source}}{{end}}{{end}}' "$container")" = /var/lib/gravitas-workspace-staging/nextcloud
  unset GRAVITAS_NEXTCLOUD_EVENT_SECRET GQ_STAGING_NEXTCLOUD_ADMIN_USER
  set -a
  . /etc/gravitas-workspace-staging/application.env
  set +a
  [[ "$GRAVITAS_NEXTCLOUD_EVENT_SECRET" =~ ^[0-9a-f]{64}$ ]]
  NEXTCLOUD_ADMIN_USER=${GQ_STAGING_NEXTCLOUD_ADMIN_USER:?}
else
  set -a
  . /etc/gravitas/backend.env
  set +a
fi
test -n "$NEXTCLOUD_ADMIN_USER"
docker exec "$container" mkdir -p /var/www/html/custom_apps/gravitascanonical
docker cp "$SOURCE/." "$container":/var/www/html/custom_apps/gravitascanonical/
docker exec "$container" chown -R www-data:www-data /var/www/html/custom_apps/gravitascanonical
docker exec -u www-data "$container" php -l /var/www/html/custom_apps/gravitascanonical/lib/Controller/AclController.php
docker exec -u www-data "$container" php -l /var/www/html/custom_apps/gravitascanonical/lib/AppInfo/Application.php
docker exec -u www-data "$container" php -l /var/www/html/custom_apps/gravitascanonical/lib/Listener/EssayFileEventListener.php
docker exec -u www-data "$container" php -l /var/www/html/custom_apps/gravitascanonical/lib/Listener/StudioIdeaNoteEventListener.php
docker exec -u www-data "$container" php -l /var/www/html/custom_apps/gravitascanonical/lib/BackgroundJob/RetryEssayEventDelivery.php
docker exec -u www-data "$container" php occ app:enable gravitascanonical
# An already enabled app is not upgraded by app:enable. Complete only the
# custom bridge upgrade, so copied app metadata cannot block DAV requests.
docker exec -i -u www-data -w /var/www/html "$container" php <<'NEXTCLOUD'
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
if ($apps->isUpgradeRequired($app) && !$apps->upgradeApp($app)) {
    throw new RuntimeException('The GraviQuest bridge app upgrade did not succeed.');
}
if ($config->getAppValue($app, 'installed_version', '') !== $apps->getAppVersion($app, false)) {
    throw new RuntimeException('The GraviQuest bridge upgrade has not been recorded.');
}
NEXTCLOUD
docker exec -u www-data "$container" php occ status --output=json |
  python3 -c 'import json,sys; status=json.load(sys.stdin); assert status["installed"] and not status["maintenance"] and not status["needsDbUpgrade"]'
docker exec -u www-data "$container" php occ config:app:set gravitascanonical service_user --value="$NEXTCLOUD_ADMIN_USER" >/dev/null


# Team ideas are instance-local. The legacy shared essay path must never
# register a Staging Notes destination on the Production Nextcloud server.
if [[ "$mode" != staging-essay-route && -n "${GRAVITAS_NEXTCLOUD_EVENT_SECRET:-}" ]]; then
  destination=production
  if [[ "$mode" == staging-ideas ]]; then destination=staging; fi
  [[ "$GRAVITAS_NEXTCLOUD_EVENT_SECRET" =~ ^[0-9a-f]{64}$ ]]
  DESTINATION="$destination" python3 - <<'PYTHON' |
import json
import os

name = os.environ["DESTINATION"]
origin = {"staging": "https://staging.graviquest.com", "production": "https://graviquest.com"}[name]
route = {"url": origin + "/api/nextcloud/idea-events/", "secret": os.environ["GRAVITAS_NEXTCLOUD_EVENT_SECRET"]}
print(json.dumps({"apps": {"gravitascanonical": {
    "studio_idea_event_routes": json.dumps({name: route}),
    "studio_idea_environment": name,
}}}))
PYTHON
    docker exec -i -u www-data "$container" php occ config:import >/dev/null
  test "$(docker exec -u www-data "$container" php occ config:app:get gravitascanonical studio_idea_environment)" = "$destination"
  if [[ "$mode" == staging-ideas ]]; then exit 0; fi
fi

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
print(json.dumps({"apps": {"gravitascanonical": {
    "essay_event_routes": json.dumps(routes),
}}}))
PYTHON
  docker exec -i -u www-data gravitas-nextcloud php occ config:import >/dev/null
