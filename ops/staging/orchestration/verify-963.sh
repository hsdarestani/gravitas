#!/usr/bin/env bash
set -euo pipefail
repo="repos/hsdarestani/gravitas"
candidate=2ead50d656c1de07f38f5dba4ef30909f6f657aa
live=703959e55d4acd730d83a96215ea09a41ca12832
[[ "$GITHUB_REPOSITORY" = hsdarestani/gravitas && "$GITHUB_REF" = refs/heads/main && "$GITHUB_ACTOR" = hsdarestani && "$GITHUB_TRIGGERING_ACTOR" = hsdarestani ]]
gh api "$repo/git/ref/heads/main" | jq -e --arg sha "$GITHUB_SHA" '.object.sha == $sha' >/dev/null
gh api "$repo/git/ref/heads/release/consolidated-staging" | jq -e --arg sha "$candidate" '.object.sha == $sha' >/dev/null
gh api "$repo/compare/$live...$candidate" | jq -e --arg live "$live" '
  .status == "ahead" and .merge_base_commit.sha == $live and
  ([.files[] | select(.filename | startswith("ops/")) | .filename] == ["ops/staging/public_pages.py"])' >/dev/null
check_run() {
  gh api "$repo/actions/runs/$1" | jq -e --arg sha "$2" --arg result "$3" '
    .head_sha == $sha and .conclusion == $result and .status == "completed" and
    .repository.full_name == "hsdarestani/gravitas" and .event == "push" and
    .head_branch == "release/consolidated-staging" and .path == ".github/workflows/staging-self-service.yml"' >/dev/null
}
check_run 53261667510 "$live" success
check_run 53267152700 "$candidate" failure
gh api "$repo/actions/runs/53267152700/jobs?per_page=100" | jq -e '
  ([.jobs[] | select(.conclusion == "success") | .name] | sort) == ["integration-checks","trusted-release-checks"] and
  any(.jobs[]; .name == "deploy" and .conclusion == "failure")' >/dev/null
for name in workspace-production workspace-staging-bootstrap; do
  gh api "$repo/environments/$name" | jq -e '.can_admins_bypass == false and .deployment_branch_policy.custom_branch_policies == true and any(.protection_rules[]; .type == "required_reviewers" and any(.reviewers[]; .type == "User" and .reviewer.login == "hsdarestani"))' >/dev/null
  gh api "$repo/environments/$name/deployment-branch-policies" | jq -e '.total_count == 1 and .branch_policies[0].name == "main" and .branch_policies[0].type == "branch"' >/dev/null
done
gh api "$repo/environments/workspace-staging-self-service" | jq -e '.can_admins_bypass == false and .deployment_branch_policy.custom_branch_policies == true and all(.protection_rules[]; .type != "required_reviewers")' >/dev/null
gh api "$repo/environments/workspace-staging-self-service/deployment-branch-policies" | jq -e '.total_count == 1 and .branch_policies[0].name == "release/consolidated-staging" and .branch_policies[0].type == "branch"' >/dev/null
work=$(mktemp -d)
for revision in "$live" "$candidate"; do
  tree=$(gh api "$repo/git/commits/$revision" --jq .tree.sha)
  test "$(gh api "$repo/contents/ops/staging/public_pages.py?ref=$revision" --jq .sha)" = "$(
    if [[ "$revision" == "$live" ]]; then echo 8ac193562237ccb3807eebd30ed620d614bf440f; else echo 1b667d3faea4ca7299b22554c982e5ebac2ee697; fi
  )"
  trap 'rm -rf "$work"' EXIT
  gh api "$repo/git/trees/$tree" > "$work/root"
  for path in .github ops backend/requirements.txt backend/gravitas_backend/workspace_staging_settings.py; do
    if [[ "$path" == .github || "$path" == ops ]]; then
      sha=$(jq -er --arg path "$path" '.tree[] | select(.path == $path and .type == "tree") | .sha' "$work/root")
    else
      sha=$(gh api "$repo/contents/$path?ref=$revision" --jq .sha)
    fi
    [[ "$sha" =~ ^[a-f0-9]{40}$ ]]
    printf '%s %s\n' "$path" "$sha" >> "$work/$revision"
  done
  jq -Rn ' [inputs | split(" ") | {key: .[0],value: .[1]}] | from_entries' < "$work/$revision" > "$work/$revision.json"
done
jq -cn --slurpfile old "$work/$live.json" --slurpfile new "$work/$candidate.json" '{old:$old[0],new:$new[0]}' | base64 -w0
