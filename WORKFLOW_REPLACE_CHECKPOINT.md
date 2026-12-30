# Workflow replacement checkpoint

- Branch: `feature/workflow-replace`
- PR: https://github.com/hsdarestani/gravitas/pull/937
- Base: `main` at `a9fe4b8040120bbd665b95a2ae07524830a872f4`
- Current PR head: `13e810561795ea79d60f01e25b08232a8b885e78`
- Commits: checkpoint `13c8da4a24053f3ea91ad9081cee21e6c1dcebc6`, feature `2564f83d929c8b5a27cd93416962fa120c89aeb9`, complete-bundle fix `13e810561795ea79d60f01e25b08232a8b885e78`.

## Implemented

- Workflow files modal has Create new workflow and Replace existing workflow modes.
- Existing workflow opens with itself selected as replacement target.
- JSON and fenced Markdown are parsed through the existing v2 parser.
- Backend preview reports additions, updates, archives, dependency changes, sections, checklists, parallel groups, and review loops.
- Apply requires a preview fingerprint, canvas revision, in-app confirmation checkbox and final confirmation.
- Replacement updates the existing project and preserves project ID, matching task IDs, assignments, status, comments, attachments and activity history.
- Unmatched ordinary tasks are archived. External relationships are reported and retained.
- Duplicate IDs, invalid references, cycles and invalid parallel groups remain rejected by v2 validation.
- Stable task IDs are stored in `source_metadata.studio_workflow_id` and reused by v2 export.
- Apply is transactional and uses project, workspace, canvas and task locks plus a fingerprint for stale concurrent edits.
- Create new workflow and V1 template import remain unchanged.

## Verification

- Targeted replacement and idempotency test passed.
- Confirmation, stale fingerprint and unauthorized access test passed after the final 403 assertion update.
- Full `core.test_workspace_studio` passed with 67 tests before the final assertion-only test adjustment. Re-run it after resuming.
- `node --check assets/workspace-v2/workspace.js` passed.
- `git diff --check` passed.

## Remaining

- Wait for PR CI and record run IDs/conclusions.
- Deploy the PR SHA to protected staging using `.github/workflows/platform-staging.yml` after CI succeeds.
- Run authenticated desktop and mobile browser acceptance against staging, then record the staging revision and browser evidence.
- Do not merge or deploy production from this task.
