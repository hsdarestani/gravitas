#!/usr/bin/env bash
set -euo pipefail
umask 077

SOURCE=${1:?Pass the immutable staging release source directory}
CONFIG=/etc/gravitas-workspace-staging/application.env

test "$(id -u)" -eq 0
test -f "$CONFIG"
test "$(cat /etc/gravitas-workspace-staging/created-by)" = gravitas-workspace-staging
set -a
. "$CONFIG"
set +a

[[ "${TOPIC_01_RESEARCH_PROJECT_ID:-}" =~ ^(16|17)$ ]]
test -n "${GQ_STAGING_SHARED_ESSAY_DAV_USER:-}"
test -n "${GQ_STAGING_SHARED_ESSAY_DAV_PASSWORD:-}"

if ! grep -Eq '^GRAVITAS_NEXTCLOUD_EVENT_SECRET=[0-9a-f]{64}$' "$CONFIG"; then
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

release_root="$(dirname "$SOURCE")"
release_sha="$(basename "$release_root")"
[[ "$release_sha" =~ ^[0-9a-f]{40}$ ]]
runtime="$(systemctl show gravitas-workspace-staging.service -p ExecStart --value | sed -n 's|.*path=\(/opt/gravitas-workspace-staging/releases/[0-9a-f]\{40\}/venv\)/bin/gunicorn .*|\1|p')"
[[ "$runtime" =~ ^/opt/gravitas-workspace-staging/releases/[0-9a-f]{40}/venv$ ]]
test -x "$runtime/bin/python"
install -d -m 0755 -o gq-workspace-stage -g gq-workspace-stage /var/lib/gravitas-workspace-staging/topic-media
unit_tmp="$(mktemp)"
trap 'rm -f -- "$unit_tmp"' EXIT
sed -e "s|RUNTIME_VENV|$runtime|g" -e "s/RELEASE_SHA/$release_sha/g" "$SOURCE/ops/systemd/gravitas-topic-essay-event-worker-staging.service" > "$unit_tmp"
install -m 0644 "$unit_tmp" /etc/systemd/system/gravitas-workspace-staging-essay-event-worker.service
systemctl daemon-reload
systemctl restart gravitas-workspace-staging.service
systemctl is-active --quiet gravitas-workspace-staging.service
systemctl enable --now gravitas-workspace-staging-essay-event-worker.service
systemctl restart gravitas-workspace-staging-essay-event-worker.service
systemctl is-active --quiet gravitas-workspace-staging-essay-event-worker.service
bash "$SOURCE/ops/nextcloud/install-canonical.sh" staging-essay-route
runuser -u gq-workspace-stage -- env RELEASE_ROOT="$release_root" RUNTIME_VENV="$runtime" bash -c '
  set -euo pipefail
  set -a
  . /etc/gravitas-workspace-staging/application.env
  set +a
  export DJANGO_SETTINGS_MODULE=gravitas_backend.workspace_staging_settings
  export PYTHONPATH="$RELEASE_ROOT/source/backend"
  cd "$RELEASE_ROOT/source/backend"
  "$RUNTIME_VENV/bin/python" -m django bootstrap_topic_essay_event_sync --timeout 120
'
