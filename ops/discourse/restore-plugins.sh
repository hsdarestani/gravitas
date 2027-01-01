#!/usr/bin/env bash
# Puts back the two GraviQuest plugins that live in the Forum container's own
# filesystem rather than in its image (2026-11-28).
#
# stage.sh copies storage-plugin.rb in with `docker cp` when the local object
# store is configured, and provision-pulsar.sh does the same for
# moderation-plugin.rb. Both survive a restart but not a recreate: when
# enable-cors.sh recreated the container from its image to apply the CORS
# environment, both were gone. Without the storage plugin the AWS SDK falls
# back to virtual-host addressing, asks for graviquest-uploads.graviquest.com,
# which does not resolve, and every new upload fails - the theme deploy's
# font uploads first among them.
#
# This copies whichever of the two differs from the reviewed source, restarts
# the container once if anything changed, waits for /srv/status, and proves
# both are loaded. Run as root with the repository's ops/discourse directory
# next to it. Idempotent: with both plugins in place it changes nothing.
set -Eeuo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
PLUGINS=/var/www/discourse/plugins
changed=false

put() {
  local source="$1" dir="$2"
  local want have
  want="$(sha256sum "$source" | awk '{print $1}')"
  have="$(docker exec -u root graviquest sha256sum "$PLUGINS/$dir/plugin.rb" 2>/dev/null | awk '{print $1}' || true)"
  if [ "$want" != "$have" ]; then
    docker exec -u root graviquest mkdir -p "$PLUGINS/$dir"
    docker cp "$source" "graviquest:$PLUGINS/$dir/plugin.rb"
    echo "Restored $dir."
    changed=true
  else
    echo "$dir already in place."
  fi
}

test "$(docker inspect -f '{{.State.Running}}' graviquest)" = true
# The storage plugin belongs only where the local object store is configured,
# exactly as in stage.sh.
if [ -f /etc/graviquest-objectstore/credentials.json ]; then
  put "$HERE/storage-plugin.rb" graviquest-local-object-storage
fi
put "$HERE/moderation-plugin.rb" graviquest-pulsar-moderation

if [ "$changed" = true ]; then
  docker restart graviquest >/dev/null
  ready=false
  for attempt in $(seq 1 72); do
    if curl -fsS --max-time 5 -H 'Host: forum.graviquest.com' -H 'X-Forwarded-Proto: https' \
         http://127.0.0.1:18880/srv/status >/dev/null 2>&1; then ready=true; break; fi
    sleep 5
  done
  test "$ready" = true
  echo 'Forum restarted and answering.'
fi

docker exec -u discourse -w /var/www/discourse graviquest bundle exec rails runner '
  abort "Pulsar moderation plugin not loaded" unless defined?(GraviQuestPulsarModeration)
  if File.exist?("/var/www/discourse/plugins/graviquest-local-object-storage/plugin.rb")
    abort "Object storage is not path-style" unless Aws.config.dig(:s3, :force_path_style)
  end
  puts "Plugins loaded."
'
