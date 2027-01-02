#!/usr/bin/env bash
set -euo pipefail
repo="repos/hsdarestani/gravitas"
# Keep the separate read-only inspection bound to its original receipt.
case "$GITHUB_WORKFLOW_REF" in
  hsdarestani/gravitas/.github/workflows/staging-talk-enable.yml@refs/heads/main)
    candidate=a806203698d43b800951fdfb4a1bee651b147b30
    deployment=53319628084 ;;
  hsdarestani/gravitas/.github/workflows/staging-talk-inspection.yml@refs/heads/main)
    candidate=2ead50d656c1de07f38f5dba4ef30909f6f657aa
    deployment=53267152700 ;;
  *) exit 1 ;;
esac
[[ "$GITHUB_REPOSITORY" = hsdarestani/gravitas && "$GITHUB_REF" = refs/heads/main && "$GITHUB_ACTOR" = hsdarestani && "$GITHUB_TRIGGERING_ACTOR" = hsdarestani ]]
gh api "$repo/git/ref/heads/main" | jq -e --arg sha "$GITHUB_SHA" '.object.sha == $sha' >/dev/null
for name in workspace-staging workspace-staging-bootstrap; do
  gh api "$repo/environments/$name" | jq -e '.can_admins_bypass == false and .deployment_branch_policy.custom_branch_policies == true and any(.protection_rules[]; .type == "required_reviewers" and any(.reviewers[]; .type == "User" and .reviewer.login == "hsdarestani"))' >/dev/null
  gh api "$repo/environments/$name/deployment-branch-policies" | jq -e '.total_count == 1 and .branch_policies[0].name == "main" and .branch_policies[0].type == "branch"' >/dev/null
done
gh api "$repo/environments/workspace-staging-self-service" | jq -e '.can_admins_bypass == false and .deployment_branch_policy.custom_branch_policies == true and all(.protection_rules[]; .type != "required_reviewers")' >/dev/null
gh api "$repo/environments/workspace-staging-self-service/deployment-branch-policies" | jq -e '.total_count == 1 and .branch_policies[0].name == "release/consolidated-staging" and .branch_policies[0].type == "branch"' >/dev/null
gh api "$repo/git/ref/heads/release/consolidated-staging" | jq -e --arg sha "$candidate" '.object.sha == $sha' >/dev/null
check_run() {
  gh api "$repo/actions/runs/$1" | jq -e --arg sha "$2" --arg result "$3" '
    .head_sha == $sha and .head_branch == "release/consolidated-staging" and
    .event == "push" and .path == ".github/workflows/staging-self-service.yml" and
    .repository.full_name == "hsdarestani/gravitas" and .head_repository.full_name == .repository.full_name and
    .status == "completed" and .conclusion == $result' >/dev/null
}
check_run "$deployment" "$candidate" success
gh api "$repo/actions/runs/$deployment/jobs?per_page=100" | jq -e --arg sha "$candidate" '
  any(.jobs[]; .name == "deploy" and .head_sha == $sha and .conclusion == "success")' >/dev/null
