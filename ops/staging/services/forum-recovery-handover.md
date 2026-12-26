# GraviQuest staging forum and annotation recovery

Updated 2026-12-26 13:23 UTC. Keep production annotation sync unchanged. PR #575 is an inactive draft.

## Deployment and recovery

- Application #797 `cd0f4286f2ec48950a47ed6f9c4972fb47c6bdbd` on #790 integration `0e92d9051ec49742eb8b0ed740cb8ad32637bb50`. Ten GitHub checks passed, including Platform CI 51930733669. Keep #797 open.
- Protected control `fd6a48baf0d863ef97bd10d083e70cef1080f8b8` (#809). Last executed run [51951496733](https://github.com/hsdarestani/gravitas/actions/runs/51951496733), job 160624499950, attempt 6 at `84fcb969fdb1e255fa389b5ef01a93a76b03637a`. Confirmed active app cd0f428, healthy DB/Nextcloud/forum, running worker, matching Connect and webhook secrets and protected backup checksums. Reuse checkpoint 51931264343.
- #799–#804 handled definition topics, absent references and pins. #807 fixed the Saved URL. Attempt 6 imported five categories, five public openings and five unique website mappings, neutralized one unavailable reference and confirmed both 300×52 logos. Six screenshots in artifact 17913591293. Smoke stopped at the intentional 302 before owner login. #809 fixes that check.
- At takeover the attempt 7 branch pointed at #809 with request 6. No newer managed run, pending deployment or PR existed.

## Live acceptance

- Anonymous browser comparison, production topic → staging topic / post. 21 → 64 / 69, 106 → 65 / 70, 108 → 66 / 71, 109 → 67 / 72, 110 → 68 / 73. All five opening texts matched and all website links were staged.
- Staging exposed 25 room links versus 4, extra welcome and mail banners, flat instead of nested threads and incorrect activity ordering. Existing browser check only verified a subset.
- Strato authenticated. No extra recipients were configured. Published 10/112, 11/117, 12/121 await original author verification. No forum URLs. Never mark them verified or post as staff. Set approved mailbox addresses in workspace-staging secret GQ_STAGING_VERIFICATION_RECIPIENTS before review. Each author must use the real confirmation link.
- Still open: corrected mobile and desktop parity, two independent member sign-ins, mail delivery, exact SSO returns, moderation, both directions, reactions, withdrawals, retries, duplicates and recovery IDs. Production awaits manual staging acceptance and explicit approval.

## Next action

Finish the staging-only parity repair on ops/trigger-forum-repair-7, verify the full graph, pin and test it before a single protected request. Check the latest control and pending queue first. No reuse of an old approval.
