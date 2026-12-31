#!/usr/bin/env bash
# Run before and after the protected environment review. The host checks
# the identical deployment ID, candidate, CI and ref under its release lock.
set -euo pipefail
test "$GITHUB_REPOSITORY" = hsdarestani/gravitas
[[ "$LIVE_RUN" =~ ^[1-9][0-9]{0,18}$ ]]
case "$LIVE" in
  d32892b3dffba0b22765ed07630efdbd4f0ba7cd) prior=ad6ff2c8a4f6a09cfc0ab65d683d1b6bdb3d2784; pr=912; ci=52576413317 ;;
  1e8ff95dc78db88abacaa3532ee5958561f1a931) prior=d32892b3dffba0b22765ed07630efdbd4f0ba7cd; pr=920; ci=52634327914 ;;
  dd8acc9f277cf56b1cca9a356fa7151bff877dd8) prior=1e8ff95dc78db88abacaa3532ee5958561f1a931; pr=932; ci=52701315859 ;;
  91cfd8904d4ab579751d7962e6379e6b3d1a6d91) prior=dd8acc9f277cf56b1cca9a356fa7151bff877dd8; pr=939; ci=52792379510 ;;
  4a42b1f2cfbdf3185a425b22498212edb047ce80) prior=abe35b68174fa442afb07e67f481810cb2670165; pr=951; ci=53041898519; test "$LIVE_RUN" = 53042500062 ;;
  9b0b32ffc2a8a06b71a66b141d7c2ed3b8350012) prior=4a42b1f2cfbdf3185a425b22498212edb047ce80; pr=951; ci=53045663408; test "$LIVE_RUN" = 53046113962 ;;
  *) exit 1 ;;
esac
repo="repos/$GITHUB_REPOSITORY"
run="$repo/actions/runs/$LIVE_RUN"
ref=pr/$pr
if [[ "$pr" = 951 ]]; then ref=$LIVE; fi
name="stage deploy $LIVE $prior $ref $ci"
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
printf 'Verified protected Staging deployment %s for PR %s at %s.\n' "$LIVE_RUN" "$pr" "$LIVE"
