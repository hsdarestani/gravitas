# Idea Bank Bidirectional Synchronization Checkpoint

Branch: `feature/idea-bank-bidirectional`
PR: https://github.com/hsdarestani/gravitas/pull/890
Latest remote implementation: `df03dc3c68f3b5fc40e10e6004dedc7082489055`

## Implementation

- Remote checkpoint commits `dcac61f0411070b4972a3306127c52d241d20023`, `9599ef89874ea3accde72b1ca144bab099e8a936`, `6ca0e56527b00619b88af69b4017aa6e83f1e8aa`, `c86a52a83d8eeb474007e380957f40422311d23c`, `7d3411380b2bff6a00e5fb70b72c0588c0d57b51` and `df03dc3c68f3b5fc40e10e6004dedc7082489055`.
- Migration `0154_idea_bank_bidirectional_sync` adds stable shared identities, immutable revisions, explicit conflicts, idempotent event receipts and a transactional outbox.
- Legacy `StudioMaterial`, `StudioBankThread`, `StudioNoteSource` identities and project references remain intact.
- Three-way merge protects overlapping edits, supports non-overlapping automatic merges, tombstones, optimistic revision checks, restore-as-new-revision, durable retry backoff and loop-safe signed event handling.
- Signed events now include verified owner context for new native notes. Unknown creation events stay in the durable outbox, retry transient reads, and adopt only through the existing publication, membership and attribution gates.
- Work Studio exposes Sync Now, Push, Pull, status, history, diff, restore and conflict-resolution controls.
- Native Nextcloud listener and installer route only explicitly filed Team Ideas events to the signed backend receiver. No note content, credentials or tokens are written to logs.
- The periodic Notes pass is a bounded recovery fallback that coalesces unchanged objects. It is not the primary synchronization mechanism.

## Local validation

- Django system checks passed.
- `makemigrations --check --dry-run` passed.
- Full Core suite passed: 1,585 tests, 9 skipped.
- Focused Idea Bank and Notes suites passed: 20 tests.
- Work Studio, Idea Bank, native Notes and Notes safety suites passed: 123 tests.
- Python and JavaScript syntax checks passed.
- PHP lint could not run in this environment because the PHP executable is unavailable. The Nextcloud PHP files remain in the branch for deployment-environment validation.
- Pull-request validation for head `df03dc3c68f3b5fc40e10e6004dedc7082489055` completed successfully across the repository's mandatory workflows.

## Release state

- Draft PR #890 is open with all observed pull-request workflows successful.
- No production migration or deployment has been executed from this branch.
- The attempted direct move of protected `release/consolidated-staging` was rejected by the safety gate. Draft staging PR #892 was closed because the consolidated Staging branch is 365 commits behind current main and the candidate would carry 427 unrelated files.
- Live Staging health is `{"status":"ok","database":"ok"}`. The current Staging deployment does not expose the current Work Studio Idea Bank route, so bidirectional acceptance has not started.
- Staging acceptance, live latency/resource measurements, PHP lint in a Nextcloud environment, owner approval and contributor acceptance remain required before production.
- Production rollback remains the existing backup-and-revert procedure plus migration reverse plan. No destructive data operation is part of the migration.
