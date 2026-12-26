# GraviQuest forum and annotation recovery handover

Updated: 2026-12-26 12:45 UTC

## Current revisions and controls

- Application candidate: `cd0f4286f2ec48950a47ed6f9c4972fb47c6bdbd` from PR #797
- Protected control head: `1d4f14e4745b9d0fae86f370cc2c36213a40eef5`
- Latest application/control integrity repair: PR #804, merged as `32fba2f12152d8c2d205ce42b94d5f01a16a9f28`
- Latest trigger request: PR #805, merged as `1d4f14e4745b9d0fae86f370cc2c36213a40eef5`
- Preserved failed-run checkpoint: `51931264343`
- Successful candidate CI: `51930733669`
- Latest protected staging run: `51949388470`
- Latest protected staging job: `160617876787`
- Latest deployment state: waiting for `workspace-staging` environment approval

## Completed

- PRs #799–#803 merged and incorporated.
- Native reference handling now maps category definition topics and records unavailable source links instead of aborting on absent policy entries.
- SMTP bridge resolves a dedicated staging pair first, otherwise the existing authorized Strato sender/password on the host. Recipient allowlisting remains enforced.
- All 29 reviewed staging file SHA-256 pins pass the complete read-only preflight.
- Platform CI `51948713526` passed.
- Demo Readiness `51948713515` passed.
- Live production forum is healthy and branded.
- Live staging forum remains the untouched default installation until the protected run is approved.

## Remaining blockers

- Owner must approve run `51949388470` in environment `workspace-staging` with exact comment `QA released cd0f428`.
- After approval, verify native parity, SMTP delivery, worker recovery, annotation lifecycle, two-account browser acceptance, and desktop/mobile evidence.
- Production annotation synchronization remains disabled pending explicit final approval.

## Exact next action

Approve the pending protected environment on the run above. Then monitor the native import and recovery steps before any further code or deployment change.
