#!/usr/bin/env bash
# Run before and after the protected environment review. The host checks
# the identical deployment ID, candidate, CI and ref under its release lock.
set -euo pipefail
test "$GITHUB_REPOSITORY" = hsdarestani/gravitas
[[ "$LIVE_RUN" =~ ^[1-9][0-9]{0,18}$ ]]
test "$LIVE" = d32892b3dffba0b22765ed07630efdbd4f0ba7cd
repo="repos/$GITHUB_REPOSITORY"
run="$repo/actions/runs/$LIVE_RUN"
prior=ad6ff2c8a4f6a09cfc0ab65d683d1b6bdb3d2784
name="stage deploy $LIVE $prior pr/912 52576413317"
operator=$(gh api "$run" | jq -er --arg repo "$GITHUB_REPOSITORY" --arg id "$LIVE_RUN" '
  select((.id|tostring) == $id and .repository.full_name == $repo and .head_repository.full_name == $repo
    and .path == ".github/workflows/platform-staging.yml" and .head_branch == "main"
    and .event == "workflow_dispatch" and .run_attempt == 1 and .status == "completed"
    and .conclusion == "success" and .actor.login == .triggering_actor.login
    and (.actor.login == "hsdarestani" or .actor.login == "kiaa-raad")) | .head_sha')
[[ "$operator" =~ ^[0-9a-f]{40}$ ]]
gh api "$run/jobs?per_page=100" | jq -e --arg head "$operator" --arg name "$name" '
  .total_count == (.jobs | length) and
  ([.jobs[] | select(.name == $name and .head_sha == $head and .status == "completed"
                    and .conclusion == "success")] | length == 1)' >/dev/null
gh api "$repo/contents/.github/workflows/platform-staging.yml?ref=$operator" |
  jq -e --arg blob "$(git rev-parse "$GITHUB_SHA:.github/workflows/platform-staging.yml")" '.sha == $blob' >/dev/null
printf 'Verified protected Staging deployment %s for PR 912 at %s.\n' "$LIVE_RUN" "$LIVE"
