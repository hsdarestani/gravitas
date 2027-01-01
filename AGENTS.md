# GraviQuest development

Use the [Development and Release Guide](docs/development-and-release-workflow.md) for task tracking, CI, shared staging and release approval. Check the existing QA owner and active staging SHA before requesting a deployment. Obtain explicit Final Approval before merging or releasing changes covered by an approval hold.

See [CLAUDE.md](CLAUDE.md) for repository conventions, the brand system and development commands.

Use the [architecture](docs/staging-architecture.md) and [staging parity matrix](docs/staging-feature-parity.md) to confirm subsystem-specific acceptance, credential scope and evidence before marking a change verified.

For production, check exact-commit Platform CI, exact-commit staging acceptance and independent Final Approval. Keep the shared staging revision on hold until its QA owner releases it. Record evidence on the existing development task.

Use the [Release Center](docs/release-center.md) for tracked candidate proposals and independent review. Use the [Visual Editor registry](docs/visual-editor.md) for supported fields. Preserve canonical CMS, Nextcloud, Lab and LMS records.
# Agent instructions for GraviQuest

Read [CLAUDE.md](CLAUDE.md) for repository architecture, brand, commands and deployment constraints.

For code, test, migration and GitHub Actions changes, read [docs/CI_FAILURES.md](docs/CI_FAILURES.md). Use it to avoid recurring failures, run relevant pre-push checks and diagnose actual red jobs. Whenever you discover or resolve a failure, update its record and reusable prevention advice with the actual run, cause, fix and verification evidence. Do not treat unavailable historical logs as a blocker for unrelated work.

Respect existing staging/production boundaries, explicit approval gates, permissions and verified backup/rollback procedures. Never weaken a test or silently skip a required check to get green.
