# GraviQuest recovery checkpoint

Updated 2026-12-30.

## Completed or verified

- Staging release `91cfd8904d4ab579751d7962e6379e6b3d1a6d91` is live from deployment `52793572549`.
- Existing Worker rebind completed in run `52800387932`.
- PRs #937, #938 and #939 remain the application and Staging integration checkpoints. PR #940 is the protected operator checkpoint.
- Browser acceptance reached authentication, route, authorization and logout checks at both 1440px and 390px.

## Active correction

- PR #941 adds deterministic replacement-preview item rendering for title/name/label/workflow identifiers. The failed acceptance was `studio-import.mjs:72:98` at both viewports after create and before replacement confirmation.

## Remaining blockers

- PR #941 needs protected CI review and Staging deployment before rerunning browser acceptance.
- Telegram Production activation, Readly Production SSO acceptance and independent LMS Staging provisioning require protected operator credentials and live receipts. No claim of completion is made here.

## Safety

- No Production deployment or bot configuration change was made during this recovery checkpoint.
- No Staging-only candidate was merged into `main`.


## 2026-12-31 continuation

- PR #941 CI passed in Platform CI run `52827277798` and the fix was integrated at `aa655438a4dd0de4422883542abbd37586f0d22f`.
- Protected Staging deployment run `52829031890` completed successfully after owner approval. The deployed immutable candidate is `aa655438a4dd0de4422883542abbd37586f0d22f`.
- Unintended documentation-only Production run `52827396201` was rejected and completed cancelled. No Production deployment occurred from that run.
- Readly Production activation run `52829421052` was dispatched and owner-approved. Final live completion and SSO verification remain pending while the protected job runs.

## CI/CD Recovery Audit — 2027-01-01

- Branch: `codex/ci-cd-recovery-lms-staging-20270101` (local, pending publication)
- Commit: `d31f836d` (`Separate CI diagnostics from production workflow fan-out`)
- PR: pending branch publication
- Root cause: successful production deployment runs emitted multiple `workflow_run` subscribers. Historical publication, export, acceptance and browser workflows then entered shared `gravitas-production` concurrency queues. Open edX Readiness also used that production group, so read-only capacity inspection waited behind unrelated production work.
- Evidence: Actions history showed successful Deploy Gravitas followed by Science Universe publication, Export Open Tasks and additional workflow-run subscribers. Readiness run `53119993825` remained queued behind the shared lock.
- Corrections: Open edX Readiness is manual-only and uses `gravitas-readonly-diagnostics` with `cancel-in-progress: false`. Historical one-time publication and migration workflows are manual-only. Workflow-run subscriptions were removed from the identified historical jobs. Manual jobs now use the dispatch commit safely. Production and staging mutation locks remain intact.
- Validation: all 100 workflow YAML files parsed with PyYAML. `python3 scripts/validate-ci-cd-architecture.py` passed with `CI/CD architecture invariants passed`.
- Resource measurements: production host measurements are pending the corrected readiness workflow. No infrastructure changes were made in this phase.
- Remaining tasks: publish branch, open PR, run focused CI validation, merge only after checks pass, then dispatch readiness and continue LMS staging and SSO.
- Exact next action: publish `codex/ci-cd-recovery-lms-staging-20270101` and create the dedicated PR against `main`.


## Updated Readiness Run 18 — 2027-01-01

- Workflow: [Open edX Readiness #18](https://github.com/hsdarestani/gravitas/actions/runs/53132340652), success
- Main SHA: `5b0b1cb07d96dc0c298f2374dc4c6a2584db35dd`
- New evidence: 7,854.9 MiB RAM, 3,777.3 MiB available and 191.6 MiB free at start. Swap 16,384 MiB total with 8,249 MiB used at start and 8,369 MiB after the 30-second sample. PSI avg300 0.03. Paging sample showed repeated swap activity including 202/5046, 233/6848 and 86/5187 swap-in/swap-out pages per interval. Existing Open edX peaks include LMS worker 1,708 MiB, CMS 1,093.7 MiB, CMS worker 1,220.9 MiB and Meilisearch 706.7 MiB. Existing Open edX containers have no cgroup memory ceilings.
- Decision: capacity does not permit safe additional LMS Staging. Do not start duplicate Tutor services, and do not modify Production.
- Persistent report: `docs/LMS_RUN18_CAPACITY_GATE.md`
- Remaining blocker: approved physical-memory increase or isolated host. Future start workflow requires explicit limits, reserved headroom, swap-pressure gate and automatic abort.
- Exact next action: keep LMS Staging provisioning and SSO deployment stopped until the capacity gate is satisfied.
