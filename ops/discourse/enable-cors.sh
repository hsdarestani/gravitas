#!/usr/bin/env bash
# Opens the Forum's CORS to graviquest.com (2026-11-28), on the running server.
#
# graviquest.com's header bell and Saved drawer read the member's Forum
# notifications and bookmarks with the member's own Forum session, and the
# Saved drawer removes a bookmarked thread the same way. Discourse answers
# those cross-origin requests only when CORS is on, which it reads from the
# container's environment once at boot (DISCOURSE_ENABLE_CORS,
# DISCOURSE_CORS_ORIGIN) plus the cors_origins site setting.
#
# render_config.py already writes both keys for a fresh install, but stage.sh
# never rebuilds a container that exists, so the running Forum does not have
# them. This script does the smallest thing that applies them:
#
#   1. Back up containers/graviquest.yml, then add the two keys to its env and
#      change nothing else (the file is JSON, written by render_config.py).
#      It does not re-render the file: whatever else differs between the
#      running container and a fresh render stays as it is.
#   2. Recreate the container from the image it already has (launcher destroy
#      and start, no bootstrap): a minute or two of downtime, not a rebuild.
#   3. Wait for /srv/status, set cors_origins, and prove from the loopback that
#      Discourse now sends Access-Control-Allow-Origin for graviquest.com.
#
# Any failure after the edit restores the backup and recreates the container
# again, so the Forum comes back as it was. Run as root. Idempotent: if both
# keys are already present it only sets the site setting and verifies.
set -Eeuo pipefail

ORIGIN='https://graviquest.com'
YML=/var/discourse/containers/graviquest.yml
LOG=/var/log/graviquest-discourse-cors.log
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
BACKUP="$YML.bak-$STAMP"

install -m 600 /dev/null "$LOG"
cd /var/discourse
test -f "$YML"
test "$(docker inspect -f '{{.State.Running}}' graviquest)" = true

wait_ready() {
  for attempt in $(seq 1 72); do
    if curl -fsS --max-time 5 -H 'Host: forum.graviquest.com' -H 'X-Forwarded-Proto: https' \
         http://127.0.0.1:18880/srv/status >/dev/null 2>&1; then
      echo "Forum answered after $((attempt * 5))s."
      return 0
    fi
    sleep 5
  done
  return 1
}

recreate() {
  # The launcher prints environment values; its output stays in a root-only
  # log and never reaches the workflow log.
  ./launcher destroy graviquest >>"$LOG" 2>&1
  ./launcher start graviquest >>"$LOG" 2>&1
}

CHANGED=$(python3 - "$YML" "$ORIGIN" <<'PY'
import json, sys
path, origin = sys.argv[1], sys.argv[2]
data = json.loads(open(path).read())
env = data.setdefault('env', {})
want = {'DISCOURSE_ENABLE_CORS': 'true', 'DISCOURSE_CORS_ORIGIN': origin}
print('no' if all(str(env.get(k)) == v for k, v in want.items()) else 'yes')
PY
)

if [ "$CHANGED" = yes ]; then
  cp -p "$YML" "$BACKUP"
  echo "Backed up the container definition to $BACKUP."
  python3 - "$YML" "$ORIGIN" <<'PY'
import json, sys
path, origin = sys.argv[1], sys.argv[2]
before = json.loads(open(path).read())
after = json.loads(json.dumps(before))
after.setdefault('env', {}).update({'DISCOURSE_ENABLE_CORS': 'true', 'DISCOURSE_CORS_ORIGIN': origin})
# Only those two keys may differ.
diff = {k for k in set(before.get('env', {})) | set(after['env']) if before.get('env', {}).get(k) != after['env'].get(k)}
assert diff <= {'DISCOURSE_ENABLE_CORS', 'DISCOURSE_CORS_ORIGIN'}, diff
assert {k: v for k, v in before.items() if k != 'env'} == {k: v for k, v in after.items() if k != 'env'}
open(path, 'w').write(json.dumps(after, indent=2))
print('Added DISCOURSE_ENABLE_CORS and DISCOURSE_CORS_ORIGIN; nothing else changed.')
PY

  restore() {
    status=$?
    if [ "$status" -ne 0 ]; then
      echo 'Enabling CORS failed. Restoring the previous container definition.' >&2
      cp -p "$BACKUP" "$YML"
      recreate || true
      wait_ready || echo 'The Forum did not answer after the restore either; see the root-only log.' >&2
    fi
  }
  trap restore EXIT

  echo 'Recreating the Forum container from its current image (no rebuild).'
  recreate
  wait_ready
  # A recreate drops what stage.sh and provision-pulsar.sh copied into the
  # container itself (the object-storage and Pulsar plugins); put them back
  # before anything else uses the Forum (restore-plugins.sh, 2026-11-28).
  bash "$(dirname "$0")/restore-plugins.sh"
else
  echo 'Both CORS keys are already in the container definition; no restart needed.'
fi

docker exec -u discourse -w /var/www/discourse graviquest bundle exec rails runner \
  "SiteSetting.cors_origins = '$ORIGIN'; puts 'cors_origins = ' + SiteSetting.cors_origins"

HEADERS="$(curl -sS --max-time 10 -o /dev/null -D - \
  -H 'Host: forum.graviquest.com' -H 'X-Forwarded-Proto: https' -H "Origin: $ORIGIN" \
  http://127.0.0.1:18880/session/csrf.json)"
if ! printf '%s' "$HEADERS" | tr -d '\r' | grep -qi "^access-control-allow-origin: $ORIGIN\$"; then
  echo 'Discourse is up but does not send the CORS header for graviquest.com.' >&2
  exit 1
fi
if ! printf '%s' "$HEADERS" | tr -d '\r' | grep -qi '^access-control-allow-credentials: true$'; then
  echo 'Discourse sends the origin but not Allow-Credentials.' >&2
  exit 1
fi
trap - EXIT
echo "CORS is on for $ORIGIN (with credentials)."
