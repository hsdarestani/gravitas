#!/bin/bash
set -euo pipefail
umask 077
op="$1"
bundle="$2"
mkdir -m 0700 "$bundle"
if [[ "$op" == provision || "$op" == sync-testers ]]; then
  python3 - "$bundle/github-users" <<'PYTHON'
import os
import pathlib
import re
import sys

ids = list(dict.fromkeys(os.environ.get("READLY_GITHUB_USER_IDS", "").replace(",", " ").split()))
if not 1 <= len(ids) <= 100 or any(not re.fullmatch(r"[1-9][0-9]{0,18}", account) for account in ids):
    raise SystemExit("Configure the approved numeric GitHub user IDs")
pathlib.Path(sys.argv[1]).write_text(",".join(ids) + "\n")
PYTHON
  unset READLY_GITHUB_USER_IDS
fi
case "$op" in
  provision)
    [[ "$RUN_ID" == 48976937515 ]] || exit 2
    : "${READLY_ADMIN_PASSWORD:?Missing dedicated Readly operator password}"
    [[ "$READLY_ADMIN_PASSWORD" =~ ^[a-zA-Z0-9_-]{24,128}$ ]]
    printf '%s' "$READLY_ADMIN_PASSWORD" > "$bundle/operator-password"
    unset READLY_ADMIN_PASSWORD
    python3 - "$bundle/github.env" <<'PYTHON'
import os
import pathlib
import re
import sys

client = os.environ.get("READLY_GITHUB_CLIENT_ID", "")
secret = os.environ.get("READLY_GITHUB_CLIENT_SECRET", "")
if (
    not re.fullmatch(r"[A-Za-z0-9_]{8,128}", client)
    or not re.fullmatch(r"[A-Za-z0-9_]{16,256}", secret)
):
    raise SystemExit("Configure the dedicated Readly GitHub OAuth client and approved numeric user IDs")
pathlib.Path(sys.argv[1]).write_text(
    f"READLY_GITHUB_CLIENT_ID={client}\n"
    f"READLY_GITHUB_CLIENT_SECRET={secret}\n"
    "READLY_GITHUB_USER_IDS_FILE=/etc/readly-access/github-users\n"
)
PYTHON
    unset READLY_GITHUB_CLIENT_ID READLY_GITHUB_CLIENT_SECRET
    cp ops/readly/provision.sh ops/readly/verify-release.py ops/readly/health.sh "$bundle/"
    bash ops/readly/fetch-release.sh "$RUN_ID" "$bundle/release"
    unset GH_TOKEN
    docker pull postgres:18-bookworm >/dev/null
    docker image inspect postgres:18-bookworm --format '{{json .RepoDigests}}' | jq -er '
      [.[] | select(test("^postgres@sha256:[0-9a-f]{64}$"))] | if length == 1 then .[0] else error("unexpected digest") end
    ' > "$bundle/postgres-image"
    bash ops/readly/runtime-smoke.sh "$bundle"
    ;;
  sync-testers)
    cp ops/readly/sync-testers.sh "$bundle/"
    ;;
  activate|refresh-ingress)
    cp ops/readly/activate.sh "$bundle/"
    if [[ "$op" == refresh-ingress ]]; then
      cp ops/readly/ingress-report.sh ops/readly/health.sh "$bundle/"
    fi
    ;;
  *) exit 2 ;;
esac
