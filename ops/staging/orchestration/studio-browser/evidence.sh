#!/usr/bin/env bash
set -euo pipefail
repo="repos/$GITHUB_REPOSITORY"
test "$GITHUB_REPOSITORY" = hsdarestani/gravitas
test "$(gh api "$repo/branches/main" --jq .commit.sha)" = "$GITHUB_SHA"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
sha=d32892b3dffba0b22765ed07630efdbd4f0ba7cd
gh api "$repo/pulls/912" | jq -e --arg sha "$sha" --arg repo "$GITHUB_REPOSITORY" '
    .head.repo.full_name == $repo and .head.sha == $sha and .state == "open" and .base.ref == "main"' >/dev/null
gh api "$repo/actions/runs/52576413317" >"$work/ci"
gh api "$repo/actions/runs/52577534558" >"$work/deployment"
gh api "$repo/environments/workspace-staging" >"$work/environment"
gh api "$repo/environments/workspace-staging/deployment-branch-policies" >"$work/branches"
python3 ops/staging/release_gate.py environment "$work/environment" "$work/branches"
jq -e 'any(.protection_rules[]; .type == "required_reviewers" and
    (.reviewers | length) == 1 and .reviewers[0].type == "User" and
    .reviewers[0].reviewer.login == "hsdarestani")' "$work/environment" >/dev/null
python3 ops/staging/release_gate.py ci "$work/ci" "$GITHUB_REPOSITORY" "$sha"
python3 ops/staging/release_gate.py staging "$work/deployment" "$GITHUB_REPOSITORY"
jq -e '.run_attempt == 1 and .head_sha == "691bbec930691cbb117e639f9c0f767b552122fa"' "$work/deployment" >/dev/null
# This exact protected worker checked the deployment ledger, live pointer,
# previous unit, active listener and the approved environment after the switch.
gh api "$repo/actions/runs/52578149998" | jq -e --arg repo "$GITHUB_REPOSITORY" '
    .path == ".github/workflows/staging-deployment-orchestration.yml" and
    .event == "workflow_dispatch" and .head_branch == "main" and .run_attempt == 1 and
    .head_sha == "9422e89f65e7325a2a0cbf3b0f5bb893cffe0fa5" and
    .repository.full_name == $repo and .head_repository.full_name == $repo and
    .actor.login == "hsdarestani" and .triggering_actor.login == .actor.login and
    .status == "completed" and .conclusion == "success"' >/dev/null
gh api "$repo/actions/jobs/162687925350" | jq -e '
    .run_id == 52578149998 and .name == "install" and
    .conclusion == "success" and .status == "completed"' >/dev/null
