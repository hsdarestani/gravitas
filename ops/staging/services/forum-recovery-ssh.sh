#!/usr/bin/env bash
# Runner-side bridge. Uses only the existing protected administrative identity
# and pinned host key; never passes credentials to the repository or app.
set -euo pipefail
umask 077
phase=${1:?phase}
[[ "$phase" == prepare || "$phase" == finalize || "$phase" == failed ]]
[[ "$EXPECTED" == 95c38e8b4b256749cd097570b8b54ab8a6927fbc && "$REVISION" == ad7d8f420940f5a75b589822a8765adb866a8d16 ]]
[[ "$GITHUB_RUN_ID" =~ ^[1-9][0-9]{0,19}$ && "$ADMIN_HOST" =~ ^[A-Za-z0-9][A-Za-z0-9.-]+$ && "$ADMIN_USER" =~ ^[a-z_][a-z0-9_-]*$ && -n "$ADMIN_KEY" ]]
port=${ADMIN_PORT:-22}
test "$port" = 22
dir=$(mktemp -d)
trap 'rm -rf -- "$dir"' EXIT
printf '%s\n' "$ADMIN_KEY" > "$dir/key"
unset ADMIN_KEY
printf '%s ssh-ed25519 %s\n' "$ADMIN_HOST" 'AAAAC3NzaC1lZDI1NTE5AAAAIKgaTvt1v6gcdOnT06+zsSBX/O9FQPG6uYGD6A9B2LKv' > "$dir/known_hosts"
test "$(ssh-keygen -lf "$dir/known_hosts" | awk '{print $2}')" = SHA256:nMIMs71U9EyJylPdawERsaIKMlihd14LzsSKSXC2wms
remote=bash
if [[ "$ADMIN_USER" != root ]]; then remote='sudo -n bash'; fi
admin_ssh=(ssh -F /dev/null -p "$port" -i "$dir/key" -o IdentityAgent=none -o IdentitiesOnly=yes
  -o BatchMode=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile="$dir/known_hosts"
  -o GlobalKnownHostsFile=/dev/null -o ConnectTimeout=10 "$ADMIN_USER@$ADMIN_HOST")
cmd='set -euo pipefail; umask 077; d=$(mktemp -d /tmp/gq-forum-recovery.XXXXXX); cleanup(){ rm -rf -- "$d"; }; trap cleanup EXIT; tar -xf - -C "$d" --no-same-owner --no-same-permissions; bash "$d/forum-recovery.sh" "$1" "$2" "$3" "$4"'
tar -C ops/staging/services -cf - forum-recovery.sh forum-parity.rb forum-recovery-control-public_pages.py forum-recovery-control-site_config.py |
  "${admin_ssh[@]}" "$remote -c $(printf %q "$cmd") staging-forum $phase $GITHUB_RUN_ID $EXPECTED $REVISION"
