#!/bin/bash
# This job has Actions/Contents read access to Readly only, never its SSH keys.
set -euo pipefail
umask 077
: "${GH_TOKEN:?Configure READLY_ARTIFACT_TOKEN in workspace-production}"
run_id="$1"
dest="$2"
[[ "$run_id" == 48886522323 ]]
repo=hsdarestani/readly-web
tag=readly-web-v0.3.0
commit=98e808fb80ce140c8ff1566099920c808bba960c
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
[[ "$id" == 16574434596 && "$hash" == sha256:482163fc62c24bf81ab56375eceb9b54a313f20af3e38b790f22c19508682189 ]]
(( size > 0 && size <= 1073741824 ))
archive=$(mktemp)
trap 'rm -f -- "$archive"' EXIT
gh api "repos/$repo/actions/artifacts/$id/zip" > "$archive"
[[ "$(stat -c %s "$archive")" == "$size" ]]
printf '%s  %s\n' "${hash#sha256:}" "$archive" | sha256sum -c -
python3 ops/readly/verify-release.py unpack "$archive" "$run_id" "$dest"
