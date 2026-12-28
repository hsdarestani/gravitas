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
# An already enabled app is not upgraded by app:enable. Complete only the
# custom bridge upgrade, so copied app metadata cannot block DAV requests.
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
if ($apps->isUpgradeRequired($app) && !$apps->upgradeApp($app)) {
    throw new RuntimeException('The GraviQuest bridge app upgrade did not succeed.');
}
if ($config->getAppValue($app, 'installed_version', '') !== $apps->getAppVersion($app, false)) {
    throw new RuntimeException('The GraviQuest bridge upgrade has not been recorded.');
}
NEXTCLOUD
docker exec -u www-data gravitas-nextcloud php occ status --output=json |
  python3 -c 'import json,sys; status=json.load(sys.stdin); assert status["installed"] and not status["maintenance"] and not status["needsDbUpgrade"]'
docker exec -u www-data gravitas-nextcloud php occ config:app:set gravitascanonical service_user --value="$NEXTCLOUD_ADMIN_USER" >/dev/null

destination=production
endpoint=https://graviquest.com/api/nextcloud/essay-events/
idea_endpoint=https://graviquest.com/api/nextcloud/idea-events/
if [[ "$mode" == staging-essay-route ]]; then
  destination=staging
  endpoint=https://staging.graviquest.com/api/nextcloud/essay-events/
  idea_endpoint=https://staging.graviquest.com/api/nextcloud/idea-events/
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
stored_idea_routes="$(docker exec -u www-data gravitas-nextcloud php occ config:app:get gravitascanonical studio_idea_event_routes --default-value='{}')"
STORED_ROUTES="$stored_routes" STORED_IDEA_ROUTES="$stored_idea_routes" DESTINATION="$destination" ENDPOINT="$endpoint" IDEA_ENDPOINT="$idea_endpoint" python3 - <<'PYTHON' |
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
idea_routes = json.loads(os.environ.get("STORED_IDEA_ROUTES") or "{}")
if "url" in idea_routes:
    old_name = "staging" if idea_routes["url"].startswith("https://staging.graviquest.com/") else "production"
    idea_routes = {old_name: idea_routes}
idea_routes[os.environ["DESTINATION"]] = {
    "url": os.environ["IDEA_ENDPOINT"], "secret": os.environ["GRAVITAS_NEXTCLOUD_EVENT_SECRET"],
}
print(json.dumps({"apps": {"gravitascanonical": {
    "essay_event_routes": json.dumps(routes),
    "studio_idea_event_routes": json.dumps(idea_routes),
}}}))
PYTHON
  docker exec -i -u www-data gravitas-nextcloud php occ config:import >/dev/null
