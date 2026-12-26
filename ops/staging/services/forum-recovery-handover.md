# GraviQuest staging forum and annotation recovery

Updated 2026-12-26. Supersedes the pre-deployment notes on #811.

## Confirmed on deployed staging

- [Protected run 51966786730](https://github.com/hsdarestani/gravitas/actions/runs/51966786730/job/160672550780) passed on control c8d68e2d52a7329119933d8f1499a2756124649e. Candidate cd0f4286f2ec48950a47ed6f9c4972fb47c6bdbd (#797, CI 51930733669). Retain checkpoint 51931264343. Do not retry the successful deployment.
- [Browser evidence](https://github.com/hsdarestani/gravitas/actions/runs/51966786730/artifacts/17918773345) shows desktop/mobile parity checks passed, five visible room links match, original forum import preserved. API-only extra categories retained for history. /forum 302 and /forum.html 410 independently checked. Worker active, signed secret pairing, plugin and webhook checks passed.
- Additional private recipient configured in workspace-staging with owner retained. Strato authenticated. Recipient checks true on 10/112, 11/117, 12/121. Each was published and unmapped with website_author_unavailable. Do not edit users or flags.
- Authenticated staging author session showed is-mine on all three original notes. [10](https://staging.graviquest.com/topic-answer-that-looked-right?annotation=10&level=researcher#essay-2) and [12](https://staging.graviquest.com/topic-answer-that-looked-right?annotation=12&level=researcher#essay-2) are in essay 2, [11](https://staging.graviquest.com/topic-answer-that-looked-right?annotation=11&level=researcher#essay-1) is in essay 1. Author, panel and targeted selection confirmed in browser.
- [QA note 13](https://staging.graviquest.com/topic-answer-that-looked-right?annotation=13&level=researcher#essay-1) created via text selection, private pending state verified, published in /workspace/core/admin/moderation, public API verified exact quote and published state. Only use this disposable note for destructive lifecycle tests.
- Signed-out resend returns generic pending even for ineligible legacy profiles. Receipt unproven. Google sign-in unavailable. Authenticated DiscourseConnect returned to login because the author still needs confirmation. Account tabs stripped the required flag before the deferred bridge could show the resend action.

## Next protected action

Attempt 8 only updates the pinned staging public page renderer and generated account HTML, with rollback. It skips the completed SMTP, import, worker, nginx and mapping operations. Locate GraviQuest Managed Staging by this request's merge SHA. Wait for QA owner approval on workspace-staging with exact comment `QA released cd0f428`. Never rerun older jobs.

After approval use /api/forum/resume/ in the author's authenticated browser and click Send confirmation email once if still required. Have the author follow their own mailbox link. Confirmation requeues eligible comments. Verify stable SSO, actual mappings and Open in Forum links, native author and quote, retries, deduplication, webhook delivery, replies, edits, reactions, likes/unlikes, moderation, deletion and isolation with a second authorized account. Keep production unchanged and #575 on hold.
