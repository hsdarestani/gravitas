#!/usr/bin/env bash
# Run as the existing staging application user, never root.
set -euo pipefail
test "$(id -un)" = gq-workspace-stage
test "${DJANGO_SETTINGS_MODULE:-}" = gravitas_backend.workspace_staging_settings
unit=/etc/systemd/system/gravitas-workspace-staging.service
test "$(stat -c '%u' "$unit")" = 0
source_dir=$(sed -n 's|^WorkingDirectory=\(/opt/gravitas-workspace-staging/releases/[0-9a-f]\{40\}/source\)/backend$|\1|p' "$unit")
runtime=$(sed -n 's|^ExecStart=\(/opt/gravitas-workspace-staging/releases/[0-9a-f]\{40\}/venv\)/bin/gunicorn --bind 127\.0\.0\.1:18000 .*|\1|p' "$unit")
[[ "$source_dir" =~ ^/opt/gravitas-workspace-staging/releases/[0-9a-f]{40}/source$ ]]
[[ "$runtime" =~ ^/opt/gravitas-workspace-staging/releases/[0-9a-f]{40}/venv$ ]]
cd "$source_dir/backend"
# Rollback to a revision without import support is a safe no-op.
test -f core/management/commands/process_staging_olx_imports.py || exit 0
exec "$runtime/bin/python" -m django process_staging_olx_imports
