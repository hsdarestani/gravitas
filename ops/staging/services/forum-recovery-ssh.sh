#!/usr/bin/env bash
# Runner-side bridge. Use the same stdin-script administrative SSH protocol
# already used by the successful protected operator installation. Never print
# credentials, enable tracing, or relax host-key checking.
set -Eeuo pipefail
umask 077

forum_recovery_payload() {
  local bundle=$1
  cat <<'REMOTE'
set -Eeuo pipefail
umask 077
trap 'rc=$?; printf "forum remote wrapper failed at line %s (exit %s)\n" "$LINENO" "$rc" >&2; exit "$rc"' ERR
printf 'forum administrative SSH reached: phase=%s run=%s\n' "$1" "$2"
d=$(mktemp -d /tmp/gq-forum-recovery.XXXXXX)
cleanup(){ rm -rf -- "$d"; }
trap cleanup EXIT
base64 -d <<'GQ_FORUM_RECOVERY_ARCHIVE' | tar -xf - -C "$d" --no-same-owner --no-same-permissions
REMOTE
  tar -C "$bundle" -cf - forum-recovery.sh forum-parity.rb forum-recovery-control-public_pages.py forum-recovery-control-site_config.py | base64 -w76
  cat <<'REMOTE'
GQ_FORUM_RECOVERY_ARCHIVE
printf 'forum reviewed bundle unpacked: phase=%s\n' "$1"
bash "$d/forum-recovery.sh" "$1" "$2" "$3" "$4"
REMOTE
}

main() {
  local phase=${1:?phase} port remote
  local cleanup
  trap 'rc=$?; printf "forum SSH bridge failed at line %s (exit %s)\n" "$LINENO" "$rc" >&2; exit "$rc"' ERR
  [[ "$phase" == prepare || "$phase" == finalize || "$phase" == failed ]] || { echo 'invalid forum phase' >&2; exit 1; }
  [[ "$EXPECTED" == 95c38e8b4b256749cd097570b8b54ab8a6927fbc && "$REVISION" == ad7d8f420940f5a75b589822a8765adb866a8d16 ]] || { echo 'forum revision pin mismatch' >&2; exit 1; }
  [[ "$GITHUB_RUN_ID" =~ ^[1-9][0-9]{0,19}$ && "$ADMIN_HOST" =~ ^[A-Za-z0-9][A-Za-z0-9.-]+$ && "$ADMIN_USER" =~ ^[a-z_][a-z0-9_-]*$ && -n "$ADMIN_KEY" ]] || { echo 'invalid protected maintenance SSH configuration' >&2; exit 1; }
  port=${ADMIN_PORT:-22}
  test "$port" = 22 || { echo 'unexpected maintenance port' >&2; exit 1; }
  dir=$(mktemp -d)
  printf -v cleanup 'rm -rf -- %q' "$dir"
  trap "$cleanup" EXIT
  printf '%s\n' "$ADMIN_KEY" > "$dir/key"
  unset ADMIN_KEY
  ssh-keygen -y -f "$dir/key" >/dev/null || { echo 'invalid protected maintenance identity' >&2; exit 1; }
  printf '%s ssh-ed25519 %s\n' "$ADMIN_HOST" 'AAAAC3NzaC1lZDI1NTE5AAAAIKgaTvt1v6gcdOnT06+zsSBX/O9FQPG6uYGD6A9B2LKv' > "$dir/known_hosts"
  test "$(ssh-keygen -lf "$dir/known_hosts" | awk '{print $2}')" = SHA256:nMIMs71U9EyJylPdawERsaIKMlihd14LzsSKSXC2wms || { echo 'maintenance host fingerprint mismatch' >&2; exit 1; }
  remote='bash -s --'
  if [[ "$ADMIN_USER" != root ]]; then remote='sudo -n bash -s --'; fi
  local -a admin_ssh=(ssh -T -F /dev/null -p "$port" -i "$dir/key" -o IdentityAgent=none -o IdentitiesOnly=yes
    -o BatchMode=yes -o PreferredAuthentications=publickey -o StrictHostKeyChecking=yes -o UserKnownHostsFile="$dir/known_hosts"
    -o GlobalKnownHostsFile=/dev/null -o ConnectTimeout=10 "$ADMIN_USER@$ADMIN_HOST")
  printf 'forum verified pinned SSH configuration: phase=%s\n' "$phase"
  # Phase, run and both SHAs are strictly validated shell tokens. The payload
  # is sent as a script on stdin, not nested bash -c/printf %%q quoting.
  forum_recovery_payload ops/staging/services | "${admin_ssh[@]}" "$remote $phase $GITHUB_RUN_ID $EXPECTED $REVISION"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then main "$@"; fi
