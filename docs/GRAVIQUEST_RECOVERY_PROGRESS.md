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
