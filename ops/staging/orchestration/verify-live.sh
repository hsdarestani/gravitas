#!/usr/bin/env bash
# Read-only checks on both sides of the bootstrap review. The host checks
# the identical SHA and run under its lock before allowing any mutation.
set -euo pipefail
[[ "$LIVE" =~ ^[0-9a-f]{40}$ && "$LIVE_RUN" =~ ^[1-9][0-9]{0,18}$ ]]
test "$GITHUB_REPOSITORY" = hsdarestani/gravitas
repo="repos/$GITHUB_REPOSITORY"
gh api "$repo/git/ref/heads/release/consolidated-staging" |
  jq -e --arg sha "$LIVE" '.object.sha == $sha' >/dev/null
gh api "$repo/actions/runs/$LIVE_RUN" |
  jq -e --arg sha "$LIVE" --arg run "$LIVE_RUN" --arg repo "$GITHUB_REPOSITORY" '
    (.id|tostring) == $run and .head_sha == $sha and .run_attempt == 1 and
    .repository.full_name == $repo and .head_repository.full_name == $repo and
    .path == ".github/workflows/staging-self-service.yml" and .event == "push" and
    .head_branch == "release/consolidated-staging" and .status == "completed" and
    .conclusion == "success" and .actor.login == .triggering_actor.login and
    (.actor.login == "hsdarestani" or .actor.login == "kiaa-raad")' >/dev/null
gh api "$repo/actions/runs/$LIVE_RUN/jobs?per_page=100" |
  jq -e --arg sha "$LIVE" '
    .total_count == (.jobs|length) and
    ([.jobs[] | select(.name == "deploy")] |
      length == 1 and .[0].head_sha == $sha and .[0].status == "completed"
      and .[0].conclusion == "success")' >/dev/null
printf 'Verified healthy integration source %s from deployment %s.\n' "$LIVE" "$LIVE_RUN"
