# GraviQuest forum and annotation recovery

Updated 2026-12-26. Supersedes the pending approval in #806.

## Last deployed evidence

- Application cd0f4286f2ec48950a47ed6f9c4972fb47c6bdbd (#797, CI 51930733669). Keep checkpoint 51931264343. Control #809 fd6a48baf0d863ef97bd10d083e70cef1080f8b8 fixes the final smoke check.
- [Attempt 6](https://github.com/hsdarestani/gravitas/actions/runs/51951496733/job/160624499950) ran from #808. Native import completed, 5 public opening posts and 5 discussion keys. Website, worker and forum units active at inspection. Strato authenticated. Desktop and mobile branding, staging links and sample topic passed. [Screenshots](https://github.com/hsdarestani/gravitas/actions/runs/51951496733/artifacts/17913591293). Only final smoke failed on the intentional /forum redirect. Do not retry that run.
- Live anonymous checks after #809 found healthy website/database and staging forum config. /session/sso redirects to the staging provider. All five opening texts and topic tags matched production. Staging topic/post pairs 64/69, 65/70, 66/71, 67/72, 68/73 are public imports, not recovered annotations. /forum.html still redirects. The previous subset check missed extra public categories (27 vs 5 in site.json). Preserve registered annotation destinations and history. Browser confirmed those links in Rooms. #810 filters only staging navigation and compares visible room names and order on both layouts. The native API will still include preserved categories.
- 10/112, 11/117, 12/121 published, awaiting author confirmation, no forum URL at last protected check. Recipient authorization false on all three. No proof they share an address. Never change identity, moderation or verification flags.

## Next protected window

PR #810 merged as e0a9168297b5f62eeae27e89e0c3cb3d0b96e45a. CI 51964943729 and 51964943733 passed. Local checks covered the 29 integrity pins, focused workflow audit, shell and Node syntax, 12 recovery tests (4 local Ruby skips), and simulated route success and rollback. Recheck CI and deployed behavior before acceptance.

1. The workspace-staging GQ_STAGING_VERIFICATION_RECIPIENTS secret was created on Dec 26 and confirmed in GitHub. WORKSPACE_STAGING_OWNER_EMAIL remains unchanged. Do not overwrite or add further addresses. The service must still load the new profile. No SMTP credential change.
2. Attempt 7 requests the focused controls. Find its GraviQuest Managed Staging run by the merge SHA of this request on ops/staging-release-control. Do not trigger another attempt. The QA owner must personally release workspace-staging with review comment `QA released cd0f428`. Verify SMTP recipient eligibility, /forum.html 410, /forum 302, active webhook and worker, Rooms parity and screenshots after approval.
3. Each author should request and follow their own staging confirmation. The account confirmation handler requeues published unmapped comments. Confirm actual worker delivery, IDs, authors, exact source and forum links. Check signed webhook deliveries, independent SSO identities, moderation, both directions, edits, replies, likes/unlikes, reactions, deletion, retry, deduplication, loop and unrelated topic isolation. Record browser evidence before acceptance.
4. Production sync remains gated by explicit final owner approval. Leave #575 untouched.
