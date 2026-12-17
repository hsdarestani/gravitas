# Private staging Open edX imports

## Operator acceptance and activation

The import page is `/workspace/core/admin/lms/import`. The app uses the existing
shared Verawood instance, the original staging OAuth client and its existing
course-specific staff roles. It never uses the production LMS enrollment bridge.
Do not merge this candidate onto main or activate it against production.

This feature requires a protected staging operator transaction because the
existing OAuth client cannot create courses and the generic staging switch does
not apply migrations. Do not grant the client global staff, superuser, global
course creation or organization-wide author access. The provisioner is a fixed,
root-controlled, socket-activated program and the worker is an unprivileged,
separate staging timer. The root-owned registry is an additional allowlist, not
a prefix-based bypass. Existing root-pinned course keys remain valid.

1. Verify the current staging release, release queue owner, exact candidate
   Platform CI and the protected environment approval. The existing active
   Workspace V2, essay and annotation QA slots take precedence. Rebase against
   the actual current stage application if it advances; reconcile migration
   heads before the rollout. Do **not** release another QA slot automatically.
2. **Before any new submission**, run the read-only legacy inventory on the
   authorized existing host, using the exact reviewed candidate:
   `sudo python3 -I ops/staging/openedx_import_provisioner.py --inspect-legacy`.
   It reads only the previously pinned legacy acceptance run's native
   `CourseImportTask` statuses for the existing restricted OAuth identity. It
   emits timestamps and states only. A nonterminal task or missing status is
   a blocker: reconcile it in Studio (including the original signed receipt
   if still available) and confirm its mapping/units before retrying inventory.
   Do not restart, overwrite, or delete the original course. Do not treat
   absence from one browser session as proof of completion.
3. Using the existing protected stage-only migration procedure, check the
   exact migration plan, take the scoped staging checkpoint required by the
   release guide, rehearse rollback compatibility and apply only
   `0144_staging_olx_import` (or its reviewed rebased equivalent) on the staging
   DB. No production DB, app, Nginx or Tutor installation changes. Deploy the
   exact CI-validated revision through the existing protected release operator.
4. From that exact verified checkout, execute
   `sudo ops/staging/install-openedx-import-provisioner.sh`. It rechecks legacy
   task status and the staging marker, verifies the existing Tutor project,
   installs only the stage-scoped socket, worker and timer, and never modifies
   Tutor configuration, production service units or OAuth credentials.
   The worker dynamically follows only the root-owned active staging unit and
   no-ops after a rollback to code without the command. Do not expose the Unix
   socket publicly or grant the app sudo/Docker access.
5. Check the stage LMS admin page as a Core admin: OAuth is healthy and the
   provisioner is available. Generate the original acceptance archive with
   `python3 ops/staging/make_olx_acceptance.py /tmp/graviquest-olx-qa.tar.gz`.
   Upload **as a new course**, observe actual queue/Studio states, wait for
   completion, then confirm the newly assigned unique staging key and mapping.
   Inspect the native Studio chapter, subsection, unit, HTML, problem and
   asset, including the uploaded archive's rewritten invitation/privacy policy.
   Verify the original destination's content has not changed. Upload the
   same fixture again as a new independent course and check distinct keys and
   distinct GraviQuest mappings. Do not replace existing courses for this test.
6. In Studio, as the existing restricted QA author, check the content is
   published and ready, then preview and explicitly publish any edited units.
   Invite one dedicated non-staff synthetic QA learner **only** to the new
   private staging run; grant the corresponding locked GraviQuest enrollment
   through LMS Admin. Publish privately from the import history. Confirm the
   GraviQuest learner launch link is absent before private publication and
   available afterward. Sign in as the non-staff learner in a separate
   browser session, open the exact native course and unit, verify the HTML,
   problem interaction and locked asset. Check a logged-out/uninvited session
   cannot access the run/unit/asset and the course is not in the public catalog.
   Native Open edX enrollment is deliberately course-scoped and manual; the
   production enrollment synchronization API remains disabled on staging.
7. Record exact candidate SHA, CI run, protected activation result, two new
   keys, original task verdict, learner verification and negative access
   evidence. Retain the synthetic fixture as a private QA record unless its
   owner explicitly requests removal. Do not mark the work live-complete until
   these checks pass. No secrets, tokens, learner credentials or archive binary
   data belong in Actions logs.

## Failure behavior

The normalized compressed archive (up to 20 MB) is temporarily stored in the
isolated staging database journal while queued, then erased when the upload
request is attempted. The staging worker is bounded; it never repeats an
uncertain upload. A unique active-run DB constraint serializes explicit
replacement. A lost task identifier keeps the run in reconciliation, instead
of silently resubmitting to Studio. The original signed receipt can still be
polled in its original browser session. Private publication does not set the
ordinary public catalog status; invited learners alone obtain the GraviQuest
launch link. Native editing and unit publication remain in Studio. The
existing provider must be the authoritative test of the actual unit access.

Disable the new timer/socket in an approved staging-only rollback if needed;
keep the additive journal and root receipts so existing private runs can be
reconciled. Do not revoke working OAuth or remove other course mappings.
