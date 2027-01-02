# Self-service staging reconciliation — 2027-01-01

Current verified Staging application: `5159ddbf333fce3e2eeaada96377311229048c0c` (managed deployment [53056751623](https://github.com/hsdarestani/gravitas/actions/runs/53056751623)).
Old independent integration branch: `a6328e909bff0a6fb772bcab167b51052aabe515`.
Kiarash #950 head `655b80c9f102b72d37a2da10ec1de997563c3d22` is an ancestor of the active release (six intervening commits). No #950 redeployment is needed.

This reconciliation candidate deliberately starts from the exact live tree and preserves the old integration tip in Git ancestry, rather than replaying hundreds of divergent historical commits or force pushing. Restore only the existing staging self-service workflow and operator source, extend required Platform CI to the integration branch, and arrange browser CI on every integration PR, including non-UI changes. All application files follow the verified live tree. The old branch's historical source remains recoverable through its parent; review the candidate diff before merging.

**Do not merge or deploy until the separately protected host registration is updated for this exact reviewed tree.** The installed root gate rejects stale/non-descendant revisions and changes to root-enrolled infrastructure, including the public browser test driver. Those checks must not be disabled. A follow-up operator change must separate the immutable trusted release checks from editable contributor UI tests; preserve an independent immutable security/smoke gate, no privileged secrets in candidate test jobs, exact SHA CI evidence, QA holds, shared-host locking, rollback receipts, and Production approval rules.

The existing GitHub environment `workspace-staging-self-service` already has no human reviewer and allows only `release/consolidated-staging`; no permission expansion is needed. No production deploy, credentials change, or branch protection change is part of this candidate.

Next: validate this PR, exact reviewed tree, and root host registration update; then controlled integration branch merge and live self-service acceptance. Do not claim completion until the restricted operator receipt verifies the current candidate and a routine test-changing contributor PR can deploy without owner approval.

## Independent trusted checks

The candidate now keeps the contributor browser driver and all existing PR/three-engine checks intact, adds an independently executed root-enrolled public entry-point smoke and operator policy test, and requires both exact-SHA push jobs in the host gate. Only the contributor browser driver is removed from the root manifest; the trusted smoke is within the already-enrolled `.github` tree. Existing root lock, QA hold, rollback receipt, actor, branch, and remaining protected objects stay mandatory. An owner-approved host update remains necessary; do not merge before that operation succeeds.

## CI run 53141874161

Thirty workflows passed. Trusted release checks failed before browser smoke: the restored historical privileged-workflow inventory was missing 12 workflows already present in the exact verified live tree. Reviewed their credential-bearing jobs and owner/main guards (including prerequisite verification for the orchestration install job); all twelve use the existing protected workspace-production or workspace-staging-bootstrap environments. No workflow definitions, privilege scopes, or triggers were changed. Updated the root-enrolled inventory explicitly for these paths; unknown credential paths continue to fail closed. Browser smoke has not yet run on CI.

- annotation-production-maintenance.yml
- forum-cors.yml
- forum-plugins.yml
- openedx-maintenance.yml
- readly-infrastructure.yml
- sso-readiness.yml
- staging-deployment-orchestration.yml
- staging-integration-manifest-790.yml
- staging-operator-bootstrap.yml
- staging-topic-routes-790.yml
- topic-essay-recovery.yml
- workspace-calendar-recovery.yml
