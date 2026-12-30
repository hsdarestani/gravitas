#!/usr/bin/env bash
set -euo pipefail
repo="repos/$GITHUB_REPOSITORY"
test "$GITHUB_REPOSITORY" = hsdarestani/gravitas
test "$(gh api "$repo/branches/main" --jq .commit.sha)" = "$GITHUB_SHA"
PR=${STAGING_PR:-912}
SHA=${STAGING_REVISION:-d32892b3dffba0b22765ed07630efdbd4f0ba7cd}
PREVIOUS=${STAGING_PREVIOUS_SHA:-ad6ff2c8a4f6a09cfc0ab65d683d1b6bdb3d2784}
CI=${STAGING_CI_RUN:-52576413317}
DEPLOY=${STAGING_DEPLOYMENT_RUN:-52577534558}
WORKER=${STAGING_WORKER_REBIND_RUN:-52578149998}
case "$PR:$SHA:$PREVIOUS:$CI" in
  912:d32892b3dffba0b22765ed07630efdbd4f0ba7cd:ad6ff2c8a4f6a09cfc0ab65d683d1b6bdb3d2784:52576413317) ;;
  920:1e8ff95dc78db88abacaa3532ee5958561f1a931:d32892b3dffba0b22765ed07630efdbd4f0ba7cd:52634327914) ;;
  932:dd8acc9f277cf56b1cca9a356fa7151bff877dd8:1e8ff95dc78db88abacaa3532ee5958561f1a931:52701315859) ;;
  939:91cfd8904d4ab579751d7962e6379e6b3d1a6d91:dd8acc9f277cf56b1cca9a356fa7151bff877dd8:52792379510) ;;
  941:aa655438a4dd0de4422883542abbd37586f0d22f:91cfd8904d4ab579751d7962e6379e6b3d1a6d91:52827277798) ;;
  *) echo 'Unreviewed Staging release tuple' >&2; exit 1 ;;
esac
[[ "$DEPLOY" =~ ^[1-9][0-9]{0,18}$ && "$WORKER" =~ ^[1-9][0-9]{0,18}$ ]]
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
gh api "$repo/pulls/$PR" | jq -e --arg sha "$SHA" --arg repo "$GITHUB_REPOSITORY" '
    .head.repo.full_name == $repo and .head.sha == $sha and .state == "open" and (.base.ref == "main" or .base.ref == "release/staging-studio-937-938")' >/dev/null
gh api "$repo/actions/runs/$CI" >"$work/ci"
gh api "$repo/actions/runs/$DEPLOY" >"$work/deployment"
gh api "$repo/environments/workspace-staging" >"$work/environment"
gh api "$repo/environments/workspace-staging/deployment-branch-policies" >"$work/branches"
python3 ops/staging/release_gate.py environment "$work/environment" "$work/branches"
jq -e 'any(.protection_rules[]; .type == "required_reviewers" and
    (.reviewers | length) == 1 and .reviewers[0].type == "User" and
    .reviewers[0].reviewer.login == "hsdarestani")' "$work/environment" >/dev/null
python3 ops/staging/release_gate.py ci "$work/ci" "$GITHUB_REPOSITORY" "$SHA"
python3 ops/staging/release_gate.py staging "$work/deployment" "$GITHUB_REPOSITORY"
jq -e --arg repo "$GITHUB_REPOSITORY" '
    .run_attempt == 1 and .head_branch == "main" and
    .path == ".github/workflows/platform-staging.yml" and
    .repository.full_name == $repo and .head_repository.full_name == $repo and
    .actor.login == "hsdarestani" and .triggering_actor.login == .actor.login and
    .status == "completed" and .conclusion == "success"' "$work/deployment" >/dev/null
deploy_job="stage deploy $SHA $PREVIOUS pr/$PR $CI"
gh api "$repo/actions/runs/$DEPLOY/jobs?per_page=100" | jq -e --arg name "$deploy_job" '
    [.jobs[] | select(.name == $name and .status == "completed" and .conclusion == "success")]
    | length == 1' >/dev/null
gh api "$repo/actions/runs/$WORKER" >"$work/worker"
jq -e --arg repo "$GITHUB_REPOSITORY" --arg title "Protected Staging ingress orchestration / rebind-$PR" '
    .path == ".github/workflows/staging-deployment-orchestration.yml" and
    .display_title == $title and .event == "workflow_dispatch" and
    .head_branch == "main" and .run_attempt == 1 and
    .repository.full_name == $repo and .head_repository.full_name == $repo and
    .actor.login == "hsdarestani" and .triggering_actor.login == .actor.login and
    .status == "completed" and .conclusion == "success"' "$work/worker" >/dev/null
gh api "$repo/actions/runs/$WORKER/jobs?per_page=100" | jq -e '
    [.jobs[] | select(.name == "install" and .status == "completed" and .conclusion == "success")]
    | length == 1' >/dev/null
printf 'Verified protected Staging PR %s at %s, deployment %s, Worker rebind %s.\n' "$PR" "$SHA" "$DEPLOY" "$WORKER"
