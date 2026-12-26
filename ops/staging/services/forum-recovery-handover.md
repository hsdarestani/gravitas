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
