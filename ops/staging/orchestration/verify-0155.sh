#!/usr/bin/env bash
set -euo pipefail
repo="repos/hsdarestani/gravitas"
candidate=265601981dafa568fd3057599d55a2af1bc7a442
live=d2cf5c7a3ec49a9613eab4f8343321cdf7b0c303
[[ "$GITHUB_REPOSITORY" = hsdarestani/gravitas && "$GITHUB_REF" = refs/heads/main && "$GITHUB_ACTOR" = hsdarestani && "$GITHUB_TRIGGERING_ACTOR" = hsdarestani ]]
gh api "$repo/git/ref/heads/main" | jq -e --arg sha "$GITHUB_SHA" '.object.sha == $sha' >/dev/null
for name in workspace-production workspace-staging-bootstrap; do
  gh api "$repo/environments/$name" | jq -e '.can_admins_bypass == false and .deployment_branch_policy.custom_branch_policies == true and any(.protection_rules[]; .type == "required_reviewers" and any(.reviewers[]; .type == "User" and .reviewer.login == "hsdarestani"))' >/dev/null
  gh api "$repo/environments/$name/deployment-branch-policies" | jq -e '.total_count == 1 and .branch_policies[0].name == "main" and .branch_policies[0].type == "branch"' >/dev/null
done
gh api "$repo/environments/workspace-staging-self-service" | jq -e '.can_admins_bypass == false and .deployment_branch_policy.custom_branch_policies == true and all(.protection_rules[]; .type != "required_reviewers")' >/dev/null
gh api "$repo/environments/workspace-staging-self-service/deployment-branch-policies" | jq -e '.total_count == 1 and .branch_policies[0].name == "release/consolidated-staging" and .branch_policies[0].type == "branch"' >/dev/null
gh api "$repo/git/ref/heads/release/consolidated-staging" | jq -e --arg sha "$candidate" '.object.sha == $sha' >/dev/null
gh api "$repo/pulls/960" | jq -e --arg sha "$candidate" '.merged and .merge_commit_sha == $sha and .base.ref == "release/consolidated-staging"' >/dev/null
check_run() {
  gh api "$repo/actions/runs/$1" | jq -e --arg sha "$2" --arg result "$3" '
    .head_sha == $sha and .head_branch == "release/consolidated-staging" and
    .event == "push" and .path == ".github/workflows/staging-self-service.yml" and
    .repository.full_name == "hsdarestani/gravitas" and .head_repository.full_name == .repository.full_name and
    .status == "completed" and .conclusion == $result' >/dev/null
}
check_run 53151101337 "$live" success
check_run 53206021904 "$candidate" failure
gh api "$repo/actions/runs/53206021904/jobs?per_page=100" | jq -e --arg sha "$candidate" '
  .total_count == 3 and all(.jobs[]; .head_sha == $sha) and
  ([.jobs[] | select(.conclusion == "success") | .name] | sort) == ["integration-checks","trusted-release-checks"] and
  any(.jobs[]; .name == "deploy" and .conclusion == "failure")' >/dev/null
