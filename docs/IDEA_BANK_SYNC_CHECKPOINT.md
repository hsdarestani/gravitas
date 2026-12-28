# Idea Bank Bidirectional Synchronization Checkpoint

Branch: `feature/idea-bank-bidirectional`
PR: https://github.com/hsdarestani/gravitas/pull/890

## Implementation

- Remote checkpoint commits `dcac61f0411070b4972a3306127c52d241d20023`, `9599ef89874ea3accde72b1ca144bab099e8a936` and `6ca0e56527b00619b88af69b4017aa6e83f1e8aa`.
- Migration `0154_idea_bank_bidirectional_sync` adds stable shared identities, immutable revisions, explicit conflicts, idempotent event receipts and a transactional outbox.
- Legacy `StudioMaterial`, `StudioBankThread`, `StudioNoteSource` identities and project references remain intact.
- Three-way merge protects overlapping edits, supports non-overlapping automatic merges, tombstones, optimistic revision checks, restore-as-new-revision, durable retry backoff and loop-safe signed event handling.
- Work Studio exposes Sync Now, Push, Pull, status, history, diff, restore and conflict-resolution controls.
- Native Nextcloud listener and installer route only explicitly filed Team Ideas events to the signed backend receiver. No note content, credentials or tokens are written to logs.
- The periodic Notes pass is a bounded recovery fallback that coalesces unchanged objects. It is not the primary synchronization mechanism.

## Local validation

- Django system checks passed.
- `makemigrations --check --dry-run` passed.
- Focused Idea Bank and Notes suites passed: 20 tests.
- Work Studio, Idea Bank, native Notes and Notes safety suites passed: 123 tests.
- Python and JavaScript syntax checks passed.
- PHP lint could not run in this environment because the PHP executable is unavailable. The Nextcloud PHP files remain in the branch for deployment-environment validation.

## Release state

- Draft PR is open and mandatory pull-request CI is running.
- No production migration or deployment has been executed from this branch.
- Staging acceptance, live latency/resource measurements and owner approval remain required before production.
- Production rollback remains the existing backup-and-revert procedure plus migration reverse plan. No destructive data operation is part of the migration.
