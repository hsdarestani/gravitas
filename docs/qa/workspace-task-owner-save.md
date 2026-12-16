# Workspace V2 task-owner save on staging

The reported case is Business (area-10), Donation (31), UX Writing (183), assigned to Ahmad from the workflow Graph inspector or Edit task. Use disposable fixtures for repeated writes. The last protected live acceptance identified staging SHA `8a1ce71522fabcd56d40384122567faf3c3a111e`. [Support acceptance run](https://github.com/hsdarestani/gravitas/actions/runs/49104068232)

## Cause identified in the deployed source

Both editors send one optimistic-concurrency PATCH to `/api/workspace-v2/tasks/<id>/`. The deferred task adapter treated every changed `owner_id` as a native permission change. It returned to the strict middleware, which acquired a canonical project lock, recovered the Nextcloud journal, refreshed all canonical project files, wrote task and audit projections, and verified the journal before returning. Ordinary name, duration and contributor updates could use the durable task outbox instead. On a linked task, the mutation returned an ID without a usable confirmation payload. The UI then waited for all Workspace state before clearing its Saving state. The write coordinator already prevents simultaneous submissions for a task in the same browser.

This is source and isolated fixture evidence. Live latency attribution for project 31 still requires an authorized read of its task policy, production timers on staging, worker results, pending jobs and native journal state.

## Candidate behavior

- Inherited task folders do not derive Nextcloud access from the task owner. Their metadata and a pending synchronization witness now commit atomically under the existing task transaction. Worker leases, retry handling, audit mirroring and native conflict handling use the existing outbox.
- Restricted task owner changes retain the synchronous native ACL witness because the old owner can lose native access. Their initial refresh is scoped to the task and project root. Task policy writes and owner classification serialize on the same task row. No ACL weakening or premature native success indication is introduced.
- Metadata receipts update both editors without a full Workspace fetch. They keep links, schedule dates, workflow state and details intact. Errors and unconfirmed writes keep the previous confirmed state.
- The canonical directory marks the reserved staging QA email namespace. Ordinary task assignment controls hide it and retain already assigned members for historical visibility. QA actors can still run disposable tests. Accounts, memberships and audit history are retained pending protected reconciliation.

## Acceptance

- Backend regression verifies 30 consecutive owner changes spanning pending Team Folder provisioning and canonical storage. It checks stale retries, linked task persistence, name, duration, contributor and checklist changes and sealed-off Nextcloud I/O. It independently checks fail-closed restricted access behavior. Existing outbox and authorization regressions remain active.
- Frontend regression covers the metadata receipt and preservation of graph and schedule state.
- Live acceptance remains pending independent staging authorization, a released QA slot, exact-candidate CI and protected deployment. Run 30 consecutive owner changes on each editor and compare P95 API and visible confirmation. Verify persistence through a fresh read and native ACLs through an independent Nextcloud identity after the worker succeeds. Check concurrency, checklist/status operations, outages and delayed workers. Correlate queue generations and inspect expired test identities through the reviewed staging operator before any cleanup.
