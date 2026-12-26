#!/usr/bin/env bash
# Runner-side bridge. Use the same stdin-script administrative SSH protocol
# already used by the successful protected operator installation. Never print
# credentials, enable tracing, or relax host-key checking.
set -Eeuo pipefail
umask 077

forum_recovery_payload() {
  local bundle=$1
  local smtp_profile=${2:-}
  local repair=${3:-}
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
  printf '%s\n' GQ_FORUM_RECOVERY_ARCHIVE
  if [[ -n "$smtp_profile" ]]; then
    printf '%s\n' 'base64 -d > "$d/forum-smtp.json" <<'"'"'GQ_FORUM_SMTP_PROFILE'"'"''
    base64 -w76 < "$smtp_profile"
    printf '%s\n' GQ_FORUM_SMTP_PROFILE
  fi
  cat <<'REMOTE'
printf 'forum reviewed bundle unpacked: phase=%s\n' "$1"
bash "$d/forum-recovery.sh" "$1" "$2" "$3" "$4" "${5:-}"
REMOTE
}

main() {
  local phase=${1:?phase} port remote smtp_profile=
  local cleanup
  trap 'rc=$?; printf "forum SSH bridge failed at line %s (exit %s)\n" "$LINENO" "$rc" >&2; exit "$rc"' ERR
  [[ "$phase" == prepare || "$phase" == finalize || "$phase" == failed ]] || { echo 'invalid forum phase' >&2; exit 1; }
  if [[ "${GQ_RECOVERY_REPAIR:-}" == repair || "${GQ_RECOVERY_REPAIR:-}" == confirmation || "${GQ_RECOVERY_REPAIR:-}" == resume ]]; then
    [[ "$EXPECTED" == cd0f4286f2ec48950a47ed6f9c4972fb47c6bdbd && "$REVISION" == "$EXPECTED" ]] || { echo 'forum repair revision pin mismatch' >&2; exit 1; }
  else
    [[ "$EXPECTED" == 0e92d9051ec49742eb8b0ed740cb8ad32637bb50 && "$REVISION" == cd0f4286f2ec48950a47ed6f9c4972fb47c6bdbd ]] || { echo 'forum revision pin mismatch' >&2; exit 1; }
  fi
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
  if [[ "$phase" == finalize && "${GQ_RECOVERY_REPAIR:-}" != confirmation && "${GQ_RECOVERY_REPAIR:-}" != resume ]]; then
    python3 - "$dir" <<'PY'
import hashlib, json, os, re, sys
from pathlib import Path

user = os.environ.get('GQ_STAGING_SMTP_USER', '').strip().lower()
password = os.environ.get('GQ_STAGING_SMTP_PASSWORD', '')
# A dedicated pair takes precedence. Resolve the shared secret's username
# only on the host from the actual Strato configuration, never a guess.
shared = not user and not password
if shared:
    password = os.environ.get('SMTP_PASSWORD', '')
addresses = set(re.split(r'[,\s]+', ' '.join(os.environ.get(key, '') for key in (
    'STAGE_OWNER_EMAIL', 'GQ_STAGING_VERIFICATION_RECIPIENTS',
)).strip().lower())) - {''}
address = r'[^\s@,]+@[^\s@,]+\.[^\s@,]+'
if addresses and (password or not user):
    # An empty pair is intentional here. The remote root operator will resolve
    # both sender and password from the already-configured Strato Discourse
    # service, while this runner supplies only approved recipient fingerprints.
    if not all(re.fullmatch(address, value) for value in (addresses if shared else {user, *addresses})):
        raise SystemExit('Invalid Staging SMTP sender or approved test mailbox')
    profile = {'user': user, 'password': password, 'recipients': sorted(
        hashlib.sha256(value.encode()).hexdigest() for value in addresses
    )}
    (Path(sys.argv[1]) / 'forum-smtp.json').write_text(json.dumps(profile), encoding='utf-8')
PY
    if [[ -f "$dir/forum-smtp.json" ]]; then smtp_profile=$dir/forum-smtp.json; fi
    unset GQ_STAGING_SMTP_USER GQ_STAGING_SMTP_PASSWORD SMTP_PASSWORD STAGE_OWNER_EMAIL GQ_STAGING_VERIFICATION_RECIPIENTS
  fi
  # Phase, run and both SHAs are strictly validated shell tokens. The payload
  # is sent as a script on stdin, not nested bash -c/printf %%q quoting.
  recovery_run=${RECOVERY_RUN_ID:-$GITHUB_RUN_ID}
  [[ "$recovery_run" =~ ^[1-9][0-9]{0,19}$ ]] || { echo 'invalid recovery checkpoint run' >&2; exit 1; }
  forum_recovery_payload ops/staging/services "$smtp_profile" "${GQ_RECOVERY_REPAIR:-}" |
    "${admin_ssh[@]}" "$remote $phase $recovery_run $EXPECTED $REVISION ${GQ_RECOVERY_REPAIR:-}"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then main "$@"; fi
