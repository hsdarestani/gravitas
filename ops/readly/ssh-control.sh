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
  oidc-upgrade|provision|sync-testers|activate|refresh-ingress)
    bundle="$2"
    [[ -d "$bundle" ]]
    case "$op" in
      oidc-upgrade)
        [[ "$3" == 50590644956 ]]
        files=(oidc-upgrade.sh verify-release.py release links)
        command='bash "$work/oidc-upgrade.sh" "$work"'
        ;;
      provision)
        run_id="$3"; [[ "$run_id" =~ ^[1-9][0-9]{0,19}$ ]]
        files=(provision.sh verify-release.py health.sh release postgres-image operator-password github.env github-users)
        command='bash "$work/provision.sh" "$work" '"$run_id"
        ;;
      sync-testers)
        files=(sync-testers.sh github-users)
        command='bash "$work/sync-testers.sh" "$work"'
        ;;
      activate)
        files=(activate.sh)
        command='bash "$work/activate.sh"'
        ;;
      refresh-ingress)
        files=(activate.sh ingress-report.sh health.sh)
        command='bash "$work/activate.sh" --refresh && bash "$work/health.sh"'
        ;;
    esac
    # All remote command fragments are checked-in fixed operations. Only a numeric
    # release run ID is interpolated. Production credentials cannot select commands.
    boot='set -euo pipefail; umask 077; work=$(mktemp -d /var/tmp/readly-pilot.XXXXXX); trap '\''rm -rf -- "$work"'\'' EXIT; tar -xf - -C "$work" --no-same-owner --no-same-permissions; '
    quoted=$(python3 -c 'import shlex,sys; print(shlex.quote(sys.argv[1]))' "$boot$command")
    tar -c -C "$bundle" "${files[@]}" | ssh "${opts[@]}" "$login@$SSH_HOST" "sudo -n /bin/bash -c $quoted"
    ;;
  health) ssh "${opts[@]}" "$login@$SSH_HOST" 'sudo -n /bin/bash /opt/readly-pilot/health.sh' ;;
  rollback) ssh "${opts[@]}" "$login@$SSH_HOST" 'sudo -n /bin/bash -s' < ops/readly/rollback.sh ;;
  *) echo "Unknown Readly operation" >&2; exit 2 ;;
esac
