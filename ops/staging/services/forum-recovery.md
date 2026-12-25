# Exact Staging P0 maintenance request (#778)

Scope: current live `95c38e8b4b256749cd097570b8b54ab8a6927fbc`, candidate `ad7d8f420940f5a75b589822a8765adb866a8d16`. Uses the existing `GraviQuest Managed Staging` / `Protected staging QA window and deployment` workflow on the protected control branch. The existing owner comment, protected environment, exact pull-request checks, pinned host, production concurrency lock, application deployment operator and health checks remain mandatory.

## Staging-only changes

1. Verify native container identities, stage database/ports/mounts, stage-only SSO and webhook secret equivalence (not values), exact candidate and unchanged other protected objects. Preserve root helper semantics via exact reviewed hash variants.
2. Take root-only logical backups of both Staging databases plus existing native uploads; verify archive listings and free disk headroom. The backup directory is `/var/backups/gravitas-workspace-staging/forum-recovery/<workflow-run-id>`. Never publish dumps or credentials as Actions artifacts.
3. Export Production category taxonomy and group ACL names, public topic opening posts, public branding, known safe UI settings and default theme via a read-only native Rails database transaction. Never export users, private topic content, historical replies, passwords, API keys, SSO records, messages, session tokens or storage credentials. Remove temporary export immediately.
4. Deploy the reviewed application via the existing protected release operator. Apply native parity through native Rails models using environment-local category/topic IDs, preserving additional legitimate Staging annotation categories and posts. Reject ambiguous mappings, unknown uploads, unexpected ACLs, private URLs or native compile errors. The topic/category/theme import is transactional; no mass deletion. Map group names, not Production member lists. Existing historic member authors are not cloned to Staging: public opening seeds use the native system identity; real Staging annotations retain the actual verified mapped member.
5. Apply only the reviewed annotation webhook plugin if necessary, retain the signed hook and existing native moderation rules, enable a root-owned stable worker launcher following the application's current release. Re-enroll only the exact reviewed changed ops object; no new key, roles or relaxed checks. Backfill through the existing durable command, retain publication markers and diagnose event 117 independently without printing private author data.
6. Verify real Staging IDs 10 and 12 and emit their exact native forum URLs if mapped. A missing mapping is a failed live check, not an accepted synthetic result. The subsequent two-account browser acceptance is separate from this infrastructure authorization.

## Rollback and recovery

- The protected release operator's existing automatic app/Nginx rollback and health checks remain in force. If it returns to the expected previous release, the failure step restores the saved exact root helpers and prior worker service. No Production rollback or service changes.
- Native parity uses a transaction. An import error rolls back database changes, preserves preexisting stage history, leaves the checkpoint intact and resumes the isolated existing hook/worker (new stage uploads may remain unreferenced).
- If application deployment succeeded but native verification/backfill failed, keep the exact live app and backups for targeted recovery; do not restore a full database while members may have created newer records. A successful app health check is not acceptance.
- For a later full rollback, use the existing protected Staging rollback operation for the previous release, restore the saved helper and root-enrollment bytes from this run only after proving current identity and absence of conflicting newer changes, and use the pinned Stage worker launcher or saved worker unit. If restoring a database is necessary, first quiesce Staging writes, compare post-checkpoint changes and obtain explicit data-restoration authorization. Use the existing verified Staging-only dump archives and upload snapshot; never restore to Production. A retry of the native import reconciles by the persisted origin/custom keys rather than creating duplicate topics.
- Additional Staging annotation categories/history are retained. The isolated local storage/email settings, webhook secrets and SSO provider are intentionally not mirrored from Production. If real authors are unverified, the existing secure identity rules are retained and runtime evidence will identify the blocker. No SMTP mail to Production users.

## Post-maintenance acceptance

Verify two real authorized members, signed forum login and exact return, real annotation creation/approval, forum replies/edits/reactions/deletion, original selection and attribution, refresh/restart recovery, no duplicates, and elapsed approval-to-visible and forum-to-website times (target 10 seconds). Compare live Production vs Staging desktop/mobile theme/category/topic lists and check the exact stage origin of all forum links. No production activation until explicit user acceptance.


## Replacement for failed protected run 51795842679

Job 160127796403 passed owner evidence and bundle validation, but both the
prepare and failed invocations returned 1 without a remote checkpoint
message. The December 21 protected inspection (run 50751776530) recorded
`application.env root_private False` and `annotation-stage.env root_private True`.
That is a demonstrated mismatch with the old common 0600-only preflight,
not proof of the current file's actual mode or the first failed line.
The new bridge uses the already successful pinned maintenance SSH
`sudo -n bash -s --` protocol, checks the transmitted bundle offline, and logs
sanitized phase/checkpoint labels. The original owner attestation is bound
to its run and immutable control commit; the new run requires its own
owner review. No old run attempt or security gate is bypassed.

The new preflight verifies active revision and units, isolated native mounts,
network and database connections, actual configuration metadata and current
annotation/event state in a read-only transaction. It inspects the failed
run's backup checkpoint before any deployment changes. Unexpected writable,
non-root-owned, symlinked or untrusted-group environment files fail closed.
Root-owned 0640 accessible only to root and the dedicated Staging service
group is valid for application.env, while annotation secrets remain 0600.
If the old root-owned application file is 0644, the script reduces it to
0600 after validated database backups and records its previous mode; it
does not modify contents or restore insecure permissions. The unused
bootstrap forum-stage.env is optional but must remain 0600 if present.

Backup verification now fully decodes both PostgreSQL archives and validates
the upload archive, then records checksums for both dumps and saved helpers.
No verification restores data to a live DB. A failure before the ready
marker performs no rollback writes; an unresolved ready marker from the
failed run stops rather than layering changes. The failure path does not
repeat the native-secret/environment preflight.
