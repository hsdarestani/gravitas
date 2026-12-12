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
    : "${READLY_PILOT_CIDRS:?Missing authorized pilot CIDRs}"
    printf '%s' "$READLY_PILOT_CIDRS" > "$bundle/pilot-cidrs"
    cp ops/readly/activate.sh "$bundle/"
    ;;
  *) exit 2 ;;
esac
