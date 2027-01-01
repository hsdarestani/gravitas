#!/usr/bin/env bash
set -euo pipefail
repo="repos/hsdarestani/gravitas"
candidate=e2d6cc0db1e301e5954271e43634478c4fc39eb6
live=5159ddbf333fce3e2eeaada96377311229048c0c
old=a6328e909bff0a6fb772bcab167b51052aabe515
tree=fe027199c4344c24c3e93438f7a2bfe461369960
[[ "$GITHUB_REPOSITORY" = hsdarestani/gravitas && "$GITHUB_REF" = refs/heads/main && "$GITHUB_ACTOR" = hsdarestani && "$GITHUB_TRIGGERING_ACTOR" = hsdarestani ]]
gh api "$repo/git/ref/heads/main" | jq -e --arg sha "$GITHUB_SHA" '.object.sha == $sha' >/dev/null
gh api "$repo/pulls/958" | jq -e --arg sha "$candidate" --arg old "$old" '.state == "open" and .head.sha == $sha and .base.sha == $old and .base.ref == "release/consolidated-staging" and .head.repo.full_name == "hsdarestani/gravitas"' >/dev/null
gh api "$repo/git/ref/heads/release/consolidated-staging" | jq -e --arg old "$old" '.object.sha == $old' >/dev/null
gh api "$repo/git/commits/$candidate" | jq -e --arg tree "$tree" '.tree.sha == $tree' >/dev/null
gh api "$repo/compare/$live...$candidate" | jq -e --arg live "$live" '.status == "ahead" and .merge_base_commit.sha == $live and (.files | length > 0) and all(.files[]; (.filename | startswith(".github/") or startswith("ops/staging/") or . == "AGENTS.md" or . == "docs/STAGING_SELF_SERVICE_RECONCILIATION.md"))' >/dev/null
for pair in '53143005484 platform-ci.yml' '53143005501 staging-public-browser.yml' '53143005686 staging-trusted-smoke.yml'; do
  read -r run file <<<"$pair"
  gh api "$repo/actions/runs/$run" | jq -e --arg sha "$candidate" --arg path ".github/workflows/$file" '.status == "completed" and .conclusion == "success" and .head_sha == $sha and .event == "pull_request" and (.path | split("@")[0]) == $path and .repository.full_name == "hsdarestani/gravitas"' >/dev/null
done
gh api "$repo/actions/runs/53056751623" | jq -e '.status == "completed" and .conclusion == "success" and .repository.full_name == "hsdarestani/gravitas"' >/dev/null
gh api "$repo/actions/runs/53056751623/jobs?per_page=100" | jq -e --arg live "$live" 'any(.jobs[]; .conclusion == "success" and (.name | startswith("stage deploy " + $live + " ")))' >/dev/null
for name in workspace-production workspace-staging-bootstrap; do
  gh api "$repo/environments/$name" | jq -e '.can_admins_bypass == false and .deployment_branch_policy.custom_branch_policies == true and any(.protection_rules[]; .type == "required_reviewers" and any(.reviewers[]; .type == "User" and .reviewer.login == "hsdarestani"))' >/dev/null
  gh api "$repo/environments/$name/deployment-branch-policies" | jq -e '.total_count == 1 and .branch_policies[0].name == "main" and .branch_policies[0].type == "branch"' >/dev/null
done
gh api "$repo/environments/workspace-staging-self-service" | jq -e '.can_admins_bypass == false and .deployment_branch_policy.custom_branch_policies == true and all(.protection_rules[]; .type != "required_reviewers")' >/dev/null
gh api "$repo/environments/workspace-staging-self-service/deployment-branch-policies" | jq -e '.total_count == 1 and .branch_policies[0].name == "release/consolidated-staging" and .branch_policies[0].type == "branch"' >/dev/null
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
gh api "$repo/git/trees/$tree" > "$work/root"
for path in .github ops backend/requirements.txt backend/gravitas_backend/workspace_staging_settings.py; do
  if [[ "$path" == .github || "$path" == ops ]]; then
    sha=$(jq -er --arg path "$path" '.tree[] | select(.path == $path and .type == "tree") | .sha' "$work/root")
  else
    sha=$(gh api "$repo/contents/$path?ref=$candidate" --jq .sha)
  fi
  [[ "$sha" =~ ^[a-f0-9]{40}$ ]]
  printf '%s %s\n' "$path" "$sha" >> "$work/paths"
done
workflow=$(gh api "$repo/contents/.github/workflows/staging-self-service.yml?ref=$candidate" --jq .sha)
test "$workflow" = f8979a2e0b379fcb31602f76fc7b4d08662bf5e9
gh api "$repo/contents/ops/staging/self-service/gate.py?ref=$candidate" --jq .content | base64 --decode > "$work/gate"
printf '%s  %s\n' 4077bd85922b364bc7fe4a46ccd531985a4ed57104bef087a7b6e1ed3f2026ee "$work/gate" | sha256sum --check --status
gate=$(base64 -w0 "$work/gate")
jq -Rnc --arg workflow "$workflow" --arg gate "$gate" '{workflow: $workflow, gate: $gate, paths: [inputs | split(" ") | {key: .[0], value: .[1]}] | from_entries}' < "$work/paths" | base64 -w0
