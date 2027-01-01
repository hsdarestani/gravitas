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


## LMS Capacity Assessment — 2027-01-01

- Readiness run: [#16](https://github.com/hsdarestani/gravitas/actions/runs/53122907983), success
- Branch: `codex/lms-capacity-assessment-20270101`
- Evidence commit: `359f5416daaf2790d2e168a44ad857042ca37517`
- Measurements: 6 vCPU, 7,855 MiB total RAM, 88 GiB free of 232 GiB root disk, 63% disk use, load 1.02/0.96/0.99, 140 days uptime. Nginx, PostgreSQL and Gravitas backend active. Docker 29.1.3 and Compose 2.40.3.
- Decision: isolated LMS Staging is not safe on the current host. Total RAM is approximately 7.7 GiB before adding Tutor/Open edX services, and the workflow did not expose swap, per-container memory or OOM history. Existing Production services and limits remain unchanged.
- Persistent assessment: `docs/LMS_STAGING_CAPACITY_ASSESSMENT.md`
- Remaining blocker: obtain an approved isolated capacity increase or host, then rerun readiness with available memory, swap, container limits and OOM/restart measurements before provisioning.
- Exact next action: review the capacity assessment and do not start LMS provisioning or SSO acceptance on this host.
