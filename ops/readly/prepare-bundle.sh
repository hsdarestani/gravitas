#!/bin/bash
set -euo pipefail
umask 077
op="$1"
bundle="$2"
mkdir -m 0700 "$bundle"
case "$op" in
  provision)
    : "${READLY_ADMIN_PASSWORD:?Missing dedicated Readly operator password}"
    [[ "$READLY_ADMIN_PASSWORD" =~ ^[a-zA-Z0-9_-]{24,128}$ ]]
    printf '%s' "$READLY_ADMIN_PASSWORD" > "$bundle/operator-password"
    unset READLY_ADMIN_PASSWORD
    cp ops/readly/provision.sh ops/readly/verify-release.py "$bundle/"
    bash ops/readly/fetch-release.sh "$RUN_ID" "$bundle/release"
    unset GH_TOKEN
    docker pull postgres:18-bookworm >/dev/null
    docker image inspect postgres:18-bookworm --format '{{json .RepoDigests}}' | jq -er '
      [.[] | select(test("^postgres@sha256:[0-9a-f]{64}$"))] | if length == 1 then .[0] else error("unexpected digest") end
    ' > "$bundle/postgres-image"
    bash ops/readly/runtime-smoke.sh "$bundle"
    ;;
  configure-backup)
    : "${READLY_BACKUP_RECIPIENT:?Missing approved recipient}"
    : "${READLY_BACKUP_TELEGRAM_TOKEN:?Missing dedicated approved Telegram credential}"
    : "${READLY_BACKUP_TELEGRAM_CHAT_ID:?Missing approved destination}"
    python3 - "$bundle" <<'PY'
import json, os, pathlib, re, sys
bundle=pathlib.Path(sys.argv[1])
recipient=os.environ["READLY_BACKUP_RECIPIENT"]
token=os.environ["READLY_BACKUP_TELEGRAM_TOKEN"]
chat=os.environ["READLY_BACKUP_TELEGRAM_CHAT_ID"]
if not re.fullmatch(r"age1(?:pq1)?[a-z0-9]{58,4096}", recipient) or not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token) or not re.fullmatch(r"-100[0-9]+", chat):
    raise SystemExit("Invalid approved backup settings")
(bundle/"backup-recipient").write_text(recipient)
(bundle/"delivery.json").write_text(json.dumps({"token":token,"chat_id":chat}))
PY
    unset READLY_BACKUP_TELEGRAM_TOKEN READLY_BACKUP_TELEGRAM_CHAT_ID
    curl -fsSL --proto '=https' --max-time 120 https://github.com/FiloSottile/age/releases/download/v1.4.0/age-v1.4.0-linux-amd64.tar.gz -o "$bundle/age.tar.gz"
    printf '%s  %s\n' 63d2f666efd5456eff86c956449ecb322f2b6eb6c5a5af4714ebb318650867cd "$bundle/age.tar.gz" | sha256sum -c -
    cp ops/readly/configure-backup.sh ops/readly/backup.py ops/readly/health.sh "$bundle/"
    ;;
  activate)
    : "${READLY_PILOT_CIDRS:?Missing authorized pilot CIDRs}"
    : "${READLY_RESTORE_CONFIRMED_SHA256:?Missing confirmed encrypted restore}"
    [[ "$READLY_RESTORE_CONFIRMED_SHA256" =~ ^[a-f0-9]{64}$ ]]
    printf '%s' "$READLY_PILOT_CIDRS" > "$bundle/pilot-cidrs"
    printf '%s' "$READLY_RESTORE_CONFIRMED_SHA256" > "$bundle/restore-confirmed-sha256"
    cp ops/readly/activate.sh "$bundle/"
    ;;
  *) exit 2 ;;
esac
