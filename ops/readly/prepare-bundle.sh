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
    python3 - "$bundle/oidc.env" <<'PYTHON'
import os
import pathlib
import sys
from urllib.parse import urlsplit

names = ("READLY_OIDC_ISSUER", "READLY_OIDC_CLIENT_ID", "READLY_OIDC_CLIENT_SECRET")
issuer, client, secret = (os.environ[name] for name in names)
try:
    url = urlsplit(issuer)
    valid = (url.scheme == "https" and url.hostname and not url.username
             and not url.password and not url.query and not url.fragment
             and not issuer.endswith("/") and len(issuer) <= 768)
except ValueError:
    valid = False
if not valid or not all(0 < len(value) <= 4096 and value.isascii()
                        and all(33 <= ord(char) <= 126 for char in value)
                        and "\\" not in value for value in (issuer, client, secret)):
    raise SystemExit("Configure the dedicated HTTPS Readly OIDC issuer, client ID and client secret")
pathlib.Path(sys.argv[1]).write_text("".join(
    f"{key}={value}\n" for key, value in zip(names, (issuer, client, secret))))
PYTHON
    unset READLY_OIDC_ISSUER READLY_OIDC_CLIENT_ID READLY_OIDC_CLIENT_SECRET
    cp ops/readly/provision.sh ops/readly/verify-release.py ops/readly/health.sh "$bundle/"
    bash ops/readly/fetch-release.sh "$RUN_ID" "$bundle/release"
    unset GH_TOKEN
    docker pull postgres:18-bookworm >/dev/null
    docker image inspect postgres:18-bookworm --format '{{json .RepoDigests}}' | jq -er '
      [.[] | select(test("^postgres@sha256:[0-9a-f]{64}$"))] | if length == 1 then .[0] else error("unexpected digest") end
    ' > "$bundle/postgres-image"
    bash ops/readly/runtime-smoke.sh "$bundle"
    ;;
  activate)
    cp ops/readly/activate.sh "$bundle/"
    ;;
  *) exit 2 ;;
esac
