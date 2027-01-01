#!/bin/bash
# This job has Actions/Contents read access to Readly only, never its SSH keys.
set -euo pipefail
umask 077
: "${GH_TOKEN:?Configure READLY_ARTIFACT_TOKEN in workspace-production}"
run_id="$1"
dest="$2"
repo=hsdarestani/readly-web
case "$run_id" in
  48976937515)
    tag=readly-web-v0.3.1
    commit=2eb9ab0b37e9aa59718a8af2bd56fe22c8f363d7
    expected_id=16617867454
    expected_hash=sha256:9cf34a41b3b87cfbbc01e62f85e9dd28d0cfd1d5db57a143e2dfc1e3a5f6b242 ;;
  50590644956)
    tag=readly-web-v0.4.0
    commit=05ed8354da4f757ea7b71cfccab01b2e3d8406cd
    expected_id=17351063149
    expected_hash=sha256:bfc91da89b6f108d26df0461c19651bbd2be282ac2295c1055d1e77c38dee4c8 ;;
  *) exit 2 ;;
esac
workflow=$(gh api "repos/$repo/actions/workflows/readly-web.yml" --jq .id)
gh api "repos/$repo/actions/runs/$run_id" | jq -e --argjson workflow "$workflow" '
 .workflow_id == $workflow and .event == "workflow_dispatch" and .head_branch == "main" and
 .status == "completed" and .conclusion == "success" and .head_repository.full_name == "hsdarestani/readly-web"
' >/dev/null
gh api "repos/$repo/git/ref/tags/$tag" | jq -e --arg sha "$commit" '.object.type == "commit" and .object.sha == $sha' >/dev/null
artifact=$(gh api "repos/$repo/actions/runs/$run_id/artifacts?per_page=100" | jq -cer --arg name "$tag" '
 [.artifacts[] | select(.name == $name and .expired == false)] | if length == 1 then .[0] else error("Expected one artifact") end
')
id=$(jq -er .id <<< "$artifact")
size=$(jq -er .size_in_bytes <<< "$artifact")
hash=$(jq -er .digest <<< "$artifact")
[[ "$id" =~ ^[0-9]+$ && "$size" =~ ^[0-9]+$ && "$hash" =~ ^sha256:[0-9a-f]{64}$ ]]
[[ "$id" == "$expected_id" && "$hash" == "$expected_hash" ]]
(( size > 0 && size <= 1073741824 ))
archive=$(mktemp)
trap 'rm -f -- "$archive"' EXIT
gh api "repos/$repo/actions/artifacts/$id/zip" > "$archive"
[[ "$(stat -c %s "$archive")" == "$size" ]]
printf '%s  %s\n' "${hash#sha256:}" "$archive" | sha256sum -c -
python3 ops/readly/verify-release.py unpack "$archive" "$run_id" "$dest"
