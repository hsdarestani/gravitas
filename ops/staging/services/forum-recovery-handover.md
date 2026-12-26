# GraviQuest staging forum and annotation recovery

Updated 2026-12-26. Supersedes the pre-deployment notes on #811.

## Earlier evidence before mailbox confirmation

- [Protected run 51966786730](https://github.com/hsdarestani/gravitas/actions/runs/51966786730/job/160672550780) passed on control c8d68e2d52a7329119933d8f1499a2756124649e. Candidate cd0f4286f2ec48950a47ed6f9c4972fb47c6bdbd (#797, CI 51930733669). Retain checkpoint 51931264343. Do not retry the successful deployment.
- [Browser evidence](https://github.com/hsdarestani/gravitas/actions/runs/51966786730/artifacts/17918773345) shows desktop/mobile parity checks passed, five visible room links match, original forum import preserved. API-only extra categories retained for history. /forum 302 and /forum.html 410 independently checked. Worker active, signed secret pairing, plugin and webhook checks passed.
- Additional private recipient configured in workspace-staging with owner retained. Strato authenticated. Recipient checks true on 10/112, 11/117, 12/121. Each was published and unmapped with website_author_unavailable. Do not edit users or flags.
- Authenticated staging author session showed is-mine on all three original notes. [10](https://staging.graviquest.com/topic-answer-that-looked-right?annotation=10&level=researcher#essay-2) and [12](https://staging.graviquest.com/topic-answer-that-looked-right?annotation=12&level=researcher#essay-2) are in essay 2, [11](https://staging.graviquest.com/topic-answer-that-looked-right?annotation=11&level=researcher#essay-1) is in essay 1. Author, panel and targeted selection confirmed in browser.
- [QA note 13](https://staging.graviquest.com/topic-answer-that-looked-right?annotation=13&level=researcher#essay-1) created via text selection, private pending state verified, published in /workspace/core/admin/moderation, public API verified exact quote and published state. Only use this disposable note for destructive lifecycle tests.
- Signed-out resend returns generic pending even for ineligible legacy profiles. Receipt unproven. Google sign-in unavailable. Authenticated DiscourseConnect returned to login because the author still needs confirmation. Account tabs stripped the required flag before the deferred bridge could show the resend action.

## After mailbox confirmation on December 26

The #812 renderer repair passed in run 51969328501. The required flag was missing on the legacy community profile. Run 51975208277 enabled it and delivered one message. The account holder confirmed through the mailbox. The authenticated me response now reports a verified account. The original comments 10, 11 and 12 open native topics 70, 71 and 72 with the matching source, quote and author. Never replay these events.

One authenticated browser exercised selection, pending note, moderation, publication, native reply, both edits, reapproval, native reply deletion and recovery with stable IDs. Disposable comments 14 and 15 were removed. Anonymous topic 74 returned 404 and the earlier notes remained. Preserve prior content including note 13. This is partial acceptance only.

## Protected Staging ingress repair

The homepage Forum entry currently returns an Nginx 302 to the Workspace. Native sign-in through Reply succeeded. Attempt 9 keeps the app revision, backups, SMTP, data and worker unchanged. It verifies both databases read-only and requires a working Django resume response before changing only the staging virtual host. The extra exact route survives regeneration of the managed page section. The rollback trap restores the checked backup on configuration or immediate probe failure. For later rollback verify the live file matches the recorded after file and validate before.sha256 in the printed backup directory. Restore only before to the same staging vhost, validate nginx and reload.

After the protected run, repeat authenticated Forum entry from the homepage. Confirm a second authorized identity, full mobile flow and safe retry evidence before release. No Production approval requested.

## Browser timeout after the ingress repair

[Run 51978501196](https://github.com/hsdarestani/gravitas/actions/runs/51978501196/job/160709544218) verified the staging account in PostgreSQL, the three completed events 112/117/121 and their matching Discourse Connect owner. The ingress fix passed. The browser test then timed out on the source link because Discourse adds a click-count suffix to its accessible name. The correct source link and post remained visible. Use the first post, the exact visible text and the full source URL, then follow the link and verify that the original note is selected.

[SSO run 52005507353](https://github.com/hsdarestani/gravitas/actions/runs/52005507353/job/160795707707) subsequently deployed `52ada044ecd9fb311eff8647fcd2797790f6210b` from #836. The live browser confirmed this revision, sign-in through the repaired endpoint and a round trip through annotation 11 with the existing account. The corrected anonymous browser test passed on desktop and Pixel 7 against that revision. On isolated PostgreSQL, 105 tests passed including a lost-acknowledgment recovery case that verified one remote creation and one mapping across repeats. Event 117 was read only. The owner waived the second account. A signed-in mobile lifecycle remains open.

This change updates only the browser check and its reviewed hashes. Leave the existing SSO request and current QA window with their owners. For a Production candidate, start from current main and review both the migration graph and the overlapping #837 SSO changes. Staging's revision includes unrelated development and is unsuitable for wholesale promotion.
