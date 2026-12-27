# Idea Bank Bidirectional Synchronization Checkpoint

Branch: `feature/idea-bank-bidirectional`

This checkpoint records the start of the authorized implementation from main revision 447c1b0e. Existing one-way Nextcloud Notes to Work Studio behavior remains the baseline and will be preserved while the bidirectional revision, conflict, outbox, webhook and UX layers are added incrementally.

## Baseline

- Existing cards, categories, project references and StudioNoteSource file mappings are retained.
- Existing Annotation ↔ Forum and SSO functionality are out of scope and must remain unchanged.
- No production migration has been run from this branch.

## Planned milestones

1. Add backward-compatible revision, conflict, inbox and outbox models with a dry-run migration check.
2. Add three-way merge and event-driven service APIs with idempotent retry handling.
3. Add signed Nextcloud webhook and management worker fallback.
4. Add Work Studio push, pull, history, diff and conflict-resolution APIs and UX.
5. Validate staging, then request the required owner approval before any production migration.

## Acceptance evidence

Pending implementation and independent staging verification.
