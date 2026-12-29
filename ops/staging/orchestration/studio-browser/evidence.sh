#!/usr/bin/env bash
set -euo pipefail
repo="repos/$GITHUB_REPOSITORY"
test "$GITHUB_REPOSITORY" = hsdarestani/gravitas
test "$(gh api "$repo/branches/main" --jq .commit.sha)" = "$GITHUB_SHA"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
sha=ad6ff2c8a4f6a09cfc0ab65d683d1b6bdb3d2784
gh api "$repo/pulls/908" | jq -e --arg sha "$sha" --arg repo "$GITHUB_REPOSITORY" '
    .head.repo.full_name == $repo and .head.sha == $sha and .state == "open" and .base.ref == "main"' >/dev/null
gh api "$repo/actions/runs/52509593936" >"$work/ci"
gh api "$repo/actions/runs/52510451923" >"$work/deployment"
gh api "$repo/environments/workspace-staging" >"$work/environment"
gh api "$repo/environments/workspace-staging/deployment-branch-policies" >"$work/branches"
python3 ops/staging/release_gate.py environment "$work/environment" "$work/branches"
jq -e 'any(.protection_rules[]; .type == "required_reviewers" and
    (.reviewers | length) == 1 and .reviewers[0].type == "User" and
    .reviewers[0].reviewer.login == "hsdarestani")' "$work/environment" >/dev/null
python3 ops/staging/release_gate.py ci "$work/ci" "$GITHUB_REPOSITORY" "$sha"
python3 ops/staging/release_gate.py staging "$work/deployment" "$GITHUB_REPOSITORY"
jq -e '.run_attempt == 1 and .head_sha == "9f9f21f24f10760b1782f2fdf71e6a8c9cf4d126"' "$work/deployment" >/dev/null
