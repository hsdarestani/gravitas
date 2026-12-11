#!/bin/bash
# Fixed, reviewed Readly commands only. Never accept a remote command input.
set -euo pipefail
umask 077
op="$1"
port=${SSH_PORT:-22}
login=${SSH_USER:-deploy}
[[ "$SSH_HOST" =~ ^[a-zA-Z0-9][a-zA-Z0-9.-]*$ ]]
[[ "$login" =~ ^[a-z_][a-z0-9_-]*$ ]]
[[ "$port" =~ ^[0-9]{1,5}$ ]] && (( 10#$port >= 1 && 10#$port <= 65535 ))
# This is the historic STRATO fingerprint from the owner-merged protected
# bootstrap PR #498, before the Readly assessment. Require a separate configured
# production variable matching that pin; never fall back to discovery.
[[ "${SSH_HOST_FINGERPRINT:-}" == SHA256:nMIMs71U9EyJylPdawERsaIKMlihd14LzsSKSXC2wms ]]
test -n "${SSH_KEY:-}"
ssh_files=$(mktemp -d)
trap 'rm -rf -- "$ssh_files"' EXIT
printf '%s\n' "$SSH_KEY" > "$ssh_files/key"
unset SSH_KEY
ssh-keyscan -T 8 -p "$port" -t ed25519 -H "$SSH_HOST" > "$ssh_files/hosts" 2>/dev/null
fingerprint=$(ssh-keygen -l -E sha256 -f "$ssh_files/hosts" | awk '{print $2}' | sort -u)
[[ "$fingerprint" == "$SSH_HOST_FINGERPRINT" ]]
echo "Configured historic SSH host identity verified."
opts=(-F /dev/null -i "$ssh_files/key" -p "$port" -o BatchMode=yes
  -o IdentitiesOnly=yes -o IdentityAgent=none -o StrictHostKeyChecking=yes
  -o UserKnownHostsFile="$ssh_files/hosts" -o GlobalKnownHostsFile=/dev/null
  -o ConnectTimeout=10 -o ClearAllForwardings=yes -T)
case "$op" in
  assess) ssh "${opts[@]}" "$login@$SSH_HOST" 'sudo -n /usr/bin/python3 -I -' < ops/readly/preflight.py ;;
  inspect) ssh "${opts[@]}" "$login@$SSH_HOST" 'sudo -n /usr/bin/python3 -I -' < ops/readly/inspect-dependencies.py ;;
  *) echo "Unknown Readly operation" >&2; exit 2 ;;
esac
