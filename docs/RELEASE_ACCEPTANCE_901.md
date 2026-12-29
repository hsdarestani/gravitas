# Release acceptance for #901

The evidence branch is `qa/901-evidence`. Append dated observations here to avoid moving a tested application or operator SHA. Issue [#901](https://github.com/hsdarestani/gravitas/issues/901) links this record. All dates are UTC. A successful CI job or deployment alone does not close an acceptance item.

## 2026-12-29 17:14 UTC · Baseline and failed developer parity

* The signed-in browser read healthy pr/908 `ad6ff2c8a4f6a09cfc0ab65d683d1b6bdb3d2784` from /api/staging/release/, deployed at 12:58:08 by [52510451923](https://github.com/hsdarestani/gravitas/actions/runs/52510451923/job/162454805268). Server revision and health agreed. The newer main operator is `691bbec930691cbb117e639f9c0f767b552122fa` (#909).
* Re-read [worker job 162508025102](https://github.com/hsdarestani/gravitas/actions/runs/52526221101/job/162508025102). Its #908 backup and unit checks passed and ExecMainStatus was 0. The sample recorded one 1.057 s inbound completion and one outbound still processing after three retries. Existing #901 evidence reports 13 samples, Nextcloud peak 75.79% CPU and 326.1/768 MiB, Core 214.86 MiB and worker 91.60 MiB. Keep synthetic card 3, GQ QA 901 listener, under GQ QA 901. Open detail was stale and notes_http_423 showed Offline. Check status and history before any new action. Never remove a native lock.
* Previous signed-in #908 desktop counts were 33 / 15 / 33 for Inbox All / Unread / All and 76 / 26 / 76 for review All / Month 4 / Clear. No synthetic review, Telegram receipt or six-service expiry proof was logged. Repeat only on a changed candidate or to fill an evidence gap. No external send authorized beyond one clearly labelled Staging QA notification to the verified owner private account. Stop on any uncertainty about prior delivery or ownership.
* Production health and database returned ok. [52137176624](https://github.com/hsdarestani/gravitas/actions/runs/52137176624/job/161217509381) last successful deploy job checked out `fd8d5597a819050bf7d547f6e60c39983038da42`. The next run skipped deploy, then four runs were cancelled. Current Production runtime SHA still needs independent verification.
* Fetched 964 remote heads. No newer Kiarash/kiaa-raad change after #899. All 45 paths from #898 and #899 differed on #908. Live /topics showed the old row and no planned shelf or search. Live /learn showed the old title and disabled Start This Course. Six artwork files were absent.

## 2026-12-29 17:18 UTC · Integrated Staging candidate

[Draft #912](https://github.com/hsdarestani/gravitas/pull/912) is `0a39b17c15e99ae887097a3da6dce9f444a72700` and the fetched tree matches local `eb8a8647878f9108d965dc7c08afba3c2cd734d3`. [Full path diff from #908](https://github.com/hsdarestani/gravitas/compare/ad6ff2c8a4f6a09cfc0ab65d683d1b6bdb3d2784...0a39b17c15e99ae887097a3da6dce9f444a72700) covers 61 paths. The current Staging migrations, dependencies, settings and Nextcloud installer and bridge have zero changes from #908. The protected release script backs up current unit and site files and restores on switch failure. Keep the #908 PR and verified release directory for protected rollback and rebind. A new restore exercise has not run.

| Input | Verification |
| --- | --- |
| #890, #906 and #911 | Ancestors 881b369f555bf1e07d7d08067c1afd82f3d266c5, 950bc955c97722b5358e25af52d1cb36bfaef3b4, a7cfcc123983fe7f675f72285617b12a181016a5. [#911 CI](https://github.com/hsdarestani/gravitas/actions/runs/52528023533) ran 1,612 with 4 skipped, no model drift. |
| #897, #902, #903 | Ancestry verified for effaccf49cdd3f7c42e9dd9110a036aed573588f, bb693d2b8aef6fae54f7f47de0574e27e27334a8 and 62c99cf09556729217f69a0c8c3b6de7676ff7ec. |
| #898 | Ported f51bc2113c9e73a02944804e83c79c3c645276e2 via 2acbf14390b1b96b35d4ec10abca529adc7814df. Matched cms-live.js, site.css, public Topic reader, six WebPs and the #750 touch scripts. Retained active login and Forum code and regenerated loader fingerprints. Kept #762 labels. Support is absent in #908 and its only delta was cache keys. |
| #899 | Ported 31e6d91f0bbb28965dcd6901235e8f52f9361dc5 via a6328e909bff0a6fb772bcab167b51052aabe515. Preserved Learn and landing course details, responsive sections and router anchor correction. Added missing #sajad to current about.html and scoped landing.js listeners to page lifetime. No other branch was moved. |

Local checks passed on the candidate tree. 12 Node Studio tests, 99 Django tests covering courses, auth header, Pulsar, Idea Bank, OIDC and notifications, 8 more for OKR review and My Work. Django check, model drift check and frontend API coverage passed. These use an isolated test database. [Platform CI 52573015930](https://github.com/hsdarestani/gravitas/actions/runs/52573015930) and [browser regression 52573015866](https://github.com/hsdarestani/gravitas/actions/runs/52573015866) started.

Next inspect CI, register the exact candidate and CI in the protected worker operator, refresh refs and signed-in receipt, then request the protected switch. #910 still pins the old revision. No change to Production or live records in this checkpoint.

## 2026-12-29 17:35 UTC · Recovered newer #912 head

The signed-in browser read healthy pr/908 `ad6ff2c8a4f6a09cfc0ab65d683d1b6bdb3d2784` from /api/staging/release/ ([52510451923](https://github.com/hsdarestani/gravitas/actions/runs/52510451923)). The last protected [Worker job](https://github.com/hsdarestani/gravitas/actions/runs/52526221101/job/162508025102) logged the same staging_ideas_ready SHA and ExecMainStatus=0. This is historical Worker evidence. Live Staging OIDC discovery currently omits end_session_endpoint, both logout flags and sid. No changes to live records, notification delivery or Production.

* 966 remote heads. Main `691bbec930691cbb117e639f9c0f767b552122fa` is an ancestor. Consolidated Staging still ends at #899 `a6328e909bff0a6fb772bcab167b51052aabe515`. Developer heads unchanged, no newer Kiarash commit. #898 and #899 merged into Staging. No separate GitHub review submissions found for those PRs or #912. No Production approval inferred.
* The previous #912 `0a39b17c15e99ae887097a3da6dce9f444a72700` has 33 successful workflows. **Current draft is three commits newer**. Retain OKR `bc1c69b61287bf65fdd4f27ffc5791465902f772`, Nextcloud `bc10b6974ea51f8b22b5d4873de9c7242458d7fb` and Idea Bank `4e5b73ff85f462097115dfe4bf3570fae76ba17e`.
* [52574228300](https://github.com/hsdarestani/gravitas/actions/runs/52574228300), [52574228424](https://github.com/hsdarestani/gravitas/actions/runs/52574228424), [52574227286](https://github.com/hsdarestani/gravitas/actions/runs/52574227286), [52574227463](https://github.com/hsdarestani/gravitas/actions/runs/52574227463), [52574227316](https://github.com/hsdarestani/gravitas/actions/runs/52574227316) all failed at the same direct Push fixture missing workspace scope. With valid scope the original UUID returned, but a new assertion reproduced stale failed instead of pending after manual 423 recovery. Next correct the response, verify both routes and pin the new exact CI. Keep #910 and old receipts out of the acceptance count.

## 2026-12-29 17:41 UTC · Candidate pinned for protected Staging

[Draft #912](https://github.com/hsdarestani/gravitas/pull/912) is [d32892b3dffba0b22765ed07630efdbd4f0ba7cd](https://github.com/hsdarestani/gravitas/commit/d32892b3dffba0b22765ed07630efdbd4f0ba7cd), tree `eefe744878bc2d8db6786e8e18cfcff32358f17d`. Protected workflow blob `73147f0e9fdda7eac846be47a1973bd4e4310f98` unchanged. Fetched main and consolidated Staging remain at the revisions above. No delta in migrations, QA graph, settings, dependencies or Nextcloud installer/bridge versus the open #908 recovery target. No symlinks or submodules. Keep #908 directory and PR, preserve the managed switch backup and existing rebind-908 registration. No fresh restore exercise or new host backup verified yet.

* Browser on live #908 at 1363 × 936 checked only the existing GQ QA 901 listener in GQ QA 901, card 3. Observed Sync failed and notes_http_423 with three versions (Studio, Nextcloud, migration). No Pull, Push, Restore or new edit. The original receipt still needs server confirmation. Baseline only.
* Direct Push with no scope rejected with 400. Scoped Push and sync/ retries preserved one UUID and returned pending after the fix. Both targeted local Django regressions passed. Four changed OKR Node checks passed. Candidate CI [job 162681649634](https://github.com/hsdarestani/gravitas/actions/runs/52576413317/job/162681649634) reported 1,617 Django tests, 4 skipped, no failures or model drift. The owner submits 45 against 12, admin returns it, owner resubmits 60 and approval applies only 60. The regression checks actor order, report IDs, notes, stale requests and self-approval. Live role and expiry checks remain open.
* [#913](https://github.com/hsdarestani/gravitas/pull/913) operator only, `ade892c04bacc7ae6f7ddad9ef702f7650b62586`, [52577218858](https://github.com/hsdarestani/gravitas/actions/runs/52577218858) and [52577218859](https://github.com/hsdarestani/gravitas/actions/runs/52577218859). 20 orchestration tests and embedded shell/YAML checks passed locally. Requires the successful deployment run twice, matching host receipt, timer backup, existing listener and environment approval. Reads only flag and provider readiness, and the synthetic receipt when unambiguous. No provider write or new worker. Preserve main while a deployment is outstanding.
* The Staging settings explicitly empty Telegram credentials and exclude Readly registration. Do not copy Production credentials or enable broad delivery. Resolve the isolated owner-only delivery route and verify shared-service boundaries before attempting those checks. No external send, live write or Production switch.

<details><summary>All 33 exact-head PR workflows succeeded</summary>

* Gravitas Five-Layer Platform Validation [52576413703](https://github.com/hsdarestani/gravitas/actions/runs/52576413703)
* Provision Gravitas Nextcloud [52576413433](https://github.com/hsdarestani/gravitas/actions/runs/52576413433)
* Verify Gravitas SEO Output [52576413451](https://github.com/hsdarestani/gravitas/actions/runs/52576413451)
* Viewpoints multi-account QA [52576413021](https://github.com/hsdarestani/gravitas/actions/runs/52576413021)
* Gravitas Initiative Planner Validation [52576413491](https://github.com/hsdarestani/gravitas/actions/runs/52576413491)
* Task Lifecycle Dates [52576413587](https://github.com/hsdarestani/gravitas/actions/runs/52576413587)
* Clean public URLs [52576413022](https://github.com/hsdarestani/gravitas/actions/runs/52576413022)
* Website analytics validation [52576413367](https://github.com/hsdarestani/gravitas/actions/runs/52576413367)
* Prelaunch public browser regression [52576413035](https://github.com/hsdarestani/gravitas/actions/runs/52576413035)
* Nextcloud essay event integration validation [52576413632](https://github.com/hsdarestani/gravitas/actions/runs/52576413632)
* Topic 01 Lab safety checks [52576413336](https://github.com/hsdarestani/gravitas/actions/runs/52576413336)
* Workspace Reliability [52576413649](https://github.com/hsdarestani/gravitas/actions/runs/52576413649)
* Canonical Notes Sync Safety [52576413396](https://github.com/hsdarestani/gravitas/actions/runs/52576413396)
* Repair Core Roadmap After Deploy [52576413666](https://github.com/hsdarestani/gravitas/actions/runs/52576413666)
* Workspace V9 integration [52576413225](https://github.com/hsdarestani/gravitas/actions/runs/52576413225)
* Core Planning Traceability Validation [52576413617](https://github.com/hsdarestani/gravitas/actions/runs/52576413617)
* Copy Studio editorial regression [52576413405](https://github.com/hsdarestani/gravitas/actions/runs/52576413405)
* Gravitas Backend Validation [52576413453](https://github.com/hsdarestani/gravitas/actions/runs/52576413453)
* GraviQuest Platform CI [52576413317](https://github.com/hsdarestani/gravitas/actions/runs/52576413317)
* Operational Workflows Validation [52576413061](https://github.com/hsdarestani/gravitas/actions/runs/52576413061)
* Lab Studio runtime and admin checks [52576412842](https://github.com/hsdarestani/gravitas/actions/runs/52576412842)
* Gravitas Demo Data Gate [52576412795](https://github.com/hsdarestani/gravitas/actions/runs/52576412795)
* Education models and bilingual learning studio [52576412788](https://github.com/hsdarestani/gravitas/actions/runs/52576412788)
* Gravitas Roadmap OKR Validation [52576412802](https://github.com/hsdarestani/gravitas/actions/runs/52576412802)
* Unified AI Lab checks [52576412859](https://github.com/hsdarestani/gravitas/actions/runs/52576412859)
* Safe Task Consolidation Validation [52576412805](https://github.com/hsdarestani/gravitas/actions/runs/52576412805)
* Pulsar Validation [52576412782](https://github.com/hsdarestani/gravitas/actions/runs/52576412782)
* Gravitas Demo Readiness [52576412826](https://github.com/hsdarestani/gravitas/actions/runs/52576412826)
* Validate Nextcloud SSO [52576412789](https://github.com/hsdarestani/gravitas/actions/runs/52576412789)
* Prelaunch Feedback Validation [52576412876](https://github.com/hsdarestani/gravitas/actions/runs/52576412876)
* Fast Task Write Regression Tests [52576412811](https://github.com/hsdarestani/gravitas/actions/runs/52576412811)
* Validate Space Notes AI [52576412839](https://github.com/hsdarestani/gravitas/actions/runs/52576412839)
* Execution Intelligence Acceptance [52576412790](https://github.com/hsdarestani/gravitas/actions/runs/52576412790)

</details>

## 2026-12-29 17:42 UTC · Protected deploy waiting for owner review

Re-read healthy pr/908 at `ad6ff2c8a4f6a09cfc0ab65d683d1b6bdb3d2784`. No competing managed run. Dispatched [52577534558](https://github.com/hsdarestani/gravitas/actions/runs/52577534558) once on main `691bbec930691cbb117e639f9c0f767b552122fa` with deploy / pr / 912 / expected current #908 / CI 52576413317. [Select 162685590663](https://github.com/hsdarestani/gravitas/actions/runs/52577534558/job/162685590663) succeeded. [Stage 162685719072](https://github.com/hsdarestani/gravitas/actions/runs/52577534558/job/162685719072) is waiting for workspace-staging for exactly `d32892b3dffba0b22765ed07630efdbd4f0ba7cd`. No switch confirmed. Keep main and the candidate fixed, do not redispatch. After review inspect the deploy job and authenticated receipt, then use the separately reviewed #913 operator to rebind the existing Worker before QA writes. No Production action or external send.

## 2026-12-29 17:46 UTC · #912 live, Worker approval requested

[Deploy 52577534558](https://github.com/hsdarestani/gravitas/actions/runs/52577534558/job/162685719072) succeeded. Managed authorization, server revision and independent signed-in /api/staging/release/ matched healthy pr/912 `d32892b3dffba0b22765ed07630efdbd4f0ba7cd`, deployed 17:44:11 UTC. Owner session scope and Team smoke passed. The final acceptance job was skipped for deploy. The live Staging issuer now advertises sid, https://staging.graviquest.com/api/oidc/end-session/ and both backchannel logout flags. The existing card 3 now displays the native lock and specific close/retry advice. Discovery and wording alone leave actual logout and receipt recovery open.

Both #913 operator checks passed. Merged the six Staging orchestration files only into main `9422e89f65e7325a2a0cbf3b0f5bb893cffe0fa5`, tree `782a819aba135bd2ea106edd86a507155b4bbccf` identical to the validated PR. #912 remains draft. Only Platform CI, Performance Budget and Demo Readiness were triggered by this push. [Rebind-912 52578149998](https://github.com/hsdarestani/gravitas/actions/runs/52578149998) used both SHA fields set to the signed-in #912 receipt, PR 912 and deployment 52577534558. [Verify 162687717794](https://github.com/hsdarestani/gravitas/actions/runs/52578149998/job/162687717794) succeeded and the [Worker job 162687925350](https://github.com/hsdarestani/gravitas/actions/runs/52578149998/job/162687925350) is waiting for workspace-staging-bootstrap owner review. Keep main fixed. Next verify binding, backup, QA receipt, provider, resource samples and timer outcome before any card write. No Production switch.

## 2026-12-29 17:51 UTC · Worker bound and synthetic receipt identified

[Protected rebind 52578149998 / 162687925350](https://github.com/hsdarestani/gravitas/actions/runs/52578149998/job/162687925350) succeeded on main `9422e89f65e7325a2a0cbf3b0f5bb893cffe0fa5`. Verified host receipt and managed run, QA backup checksum, previous units archived, activated listener 881b369f55 retained and effective working directory matched pr/912 `d32892b3dffba0b22765ed07630efdbd4f0ba7cd`. Timer active, Result=success and ExecMainStatus=0. Staging logout enabled, Nextcloud provider, end-session and hint settings confirmed. No cross-service logout claim yet.

* On the synthetic note, the sole current-revision push was `f2b65e02-9387-4ca8-8610-83a3ea780883`, failed after 9 attempts, locked=true. Verify this same receipt with the original actor before and after Push. No native lock removal. No Pull over pending changes.
* 13 samples 17:47:26–17:50:16 UTC. Nextcloud peak 75.83% CPU, 224/768 MiB. Maximum reported MemoryPeak was 198.63 MiB Core and 89.30 MiB Worker. Zero Notes API log entries and no new synchronization samples in the window. No inference on active latency.
* Additional signed-in 1363 × 936 check on #912. One open and five planned Topics, all six WebPs decoded at 1280px width. Search “quantum measurement” isolated one planned card, clear restored six. Follow rendered unpressed. The owner preference was untouched. Learn opened from Topics, See All 12 Sessions expanded five groups covering 1–2, 3–7, 8–9, 10–11 and 12. The two requested viewports are still pending.
* [#910](https://github.com/hsdarestani/gravitas/pull/910) advanced from dd2a890b to `2f255f393adcd3f5d70fef061924b496fd55484b` with these pins. [CI 52579168469](https://github.com/hsdarestani/gravitas/actions/runs/52579168469) and [52579168446](https://github.com/hsdarestani/gravitas/actions/runs/52579168446). Four local browser harness guards passed. Next use the gated run after review. Retain the owner-only external delivery limit, keep real OKRs unchanged, leave Production untouched.

## 2026-12-29 17:56 UTC · Live QA guard verified

Both checks passed on #910 `2f255f393adcd3f5d70fef061924b496fd55484b`. Squash [ea586f2f3a86e4ee03dd410cbd0b0ef7ca6e5328](https://github.com/hsdarestani/gravitas/commit/ea586f2f3a86e4ee03dd410cbd0b0ef7ca6e5328) adds the Staging workflow and five harness files only. Compared each to the reviewed head. #912 remains draft at `d32892b3dffba0b22765ed07630efdbd4f0ba7cd`.

[Run 52579785666](https://github.com/hsdarestani/gravitas/actions/runs/52579785666) passed [preflight 162693404845](https://github.com/hsdarestani/gravitas/actions/runs/52579785666/job/162693404845). [Browser 162693568271](https://github.com/hsdarestani/gravitas/actions/runs/52579785666/job/162693568271) waiting on workspace-staging. No other dispatch. Planned input is the actor-owned QA note with receipt `f2b65e02-9387-4ca8-8610-83a3ea780883`. Expect one same-ID recovery, then distinct sync timing, independent dialog refresh and no draft writes. Also test Inbox and review controls, Topics and Learn in 1440 × 900 and 390 × 844. Inspect the original receipt before any further recovery. No authorization to edit real OKRs or owner preferences.

## 2026-12-29 18:43 UTC · Browser stopped before any sync

* #912 remains draft at `d32892b3dffba0b22765ed07630efdbd4f0ba7cd`. Deploy 52577534558 and rebind 52578149998 succeeded. No newer browser run in Actions. The unauthenticated live release endpoint requires login.
* 52579785666 failed installing Chromium. On #914 `6e9be8f12210cee753b5a9e4f232e1e1bfc4940e` and #915 `105353fb8ef45956b16c62eda97ad81ac10f3d3f`, 52583042725 and 52583914290 got past installation. [52584412133 / 162709643397](https://github.com/hsdarestani/gravitas/actions/runs/52584412133/job/162709643397) on #916 `2eda424a090e0feadf94477011816be4730c6ee4` reached the 1440 × 900 owner session, healthy pinned release and synthetic card 3. Author comparison failed. Core logout, access denial and repeat anonymous check passed. Mobile never started.
* Worker job 162687925350 last recorded `f2b65e02-9387-4ca8-8610-83a3ea780883` failed, locked, 9 attempts. No subsequent receipt lookup or write by these browser runs. Studio serializes the material author separately from the actor on the Push. A different actor or revision can enqueue a new job. Inspect the actor-scoped receipt before any mutation. Keep the lock and listener intact.
* Next separate the read-only viewport checks from the blocked write. Inbox, OKR decisions, Kiarash parity, active sync timings and cross-service SSO remain open. No external Telegram or Production actions.

## 2026-12-29 18:47 UTC · One original-actor Push in live Studio

* Authenticated Staging release healthy `d32892b3dffba0b22765ed07630efdbd4f0ba7cd`, pr/912, 52577534558, deployed 17:44:11. Interactive Core account matched both card 3 author and latest editor. Three revisions, last Studio 13:04:30.411Z, unchanged since the Worker identified the sole Push. History comparison showed pending changes, no conflict. Actor-scoped original was failed=1 pending=0. Both open dialogs displayed the native lock recovery guidance.
* Clicked Push **once** at 18:45:01.217Z. Same `f2b65e02-9387-4ca8-8610-83a3ea780883` changed to pending=1 failed=0 within 547 ms. Observer showed automatic retry at the 6.408 s check. Still notes_http_423 with unchanged native file, shared binding, revision and history count. These are observation bounds, not delivery latency. Do not retry manually, Pull, delete or open the native editor while pending. The Worker backs off up to 300 seconds on this revision. Recheck that UUID and history after backoff.
* Central login succeeded, Forum changed from anonymous to authenticated via /api/forum/resume/ without credentials. Unified logout still pending. Readly excluded, Telegram disabled. No OKR writes.
* #917 `7f529a2933ac2be14a9ab76277d60cfe42c9d942` confines the existing protected operator to read-only checks after recovery was submitted. Four local guards passed, CI 52589130551 and 52589130577. No change to deployment, Worker or listener.

## 2026-12-29 19:17 UTC · Protected run 5 and live lock

* #917 merged at `b845297fe112466e539e26a8cf939f5769c5b71c` after CI 52589130551 and 52589130577 passed. Only ops/staging/orchestration/studio-browser/run.mjs changed. [52594502228](https://github.com/hsdarestani/gravitas/actions/runs/52594502228) passed verify 162744248970. Job 162744398805 requires workspace-staging review. No redispatch.
* Reconfirmed healthy pr/912 `d32892b3dffba0b22765ed07630efdbd4f0ba7cd` run 52577534558. Existing Core admin session reached Nextcloud Files through the configured same-host /nextcloud/ SSO and Forum through resume. A single listener file in the QA folder was marked locked by editing online in Text. Did not enter Text or remove the lock. At 19:16 UTC the original UUID still showed pending=1 failed=0, notes_http_423. No common revision or delivery proof. No second submission.
* Interactive account had 33 distinct Inbox IDs, 15 unread in navigation. All 76 available milestones offered History only. Zero QA objectives in the authenticated Studio state. Two designated QA identities are available in the selector. Need an isolated objective and different submitter and reviewer. No existing records modified. Readly excluded, LMS and Studio cross-service paths unverified, Telegram disabled.

## 2026-12-29 19:21 UTC · Read-only acceptance passed on live #912

[52594502228 / 162744398805](https://github.com/hsdarestani/gravitas/actions/runs/52594502228/job/162744398805) passed at `b845297fe112466e539e26a8cf939f5769c5b71c` against Staging `d32892b3dffba0b22765ed07630efdbd4f0ba7cd`. Both 1440 × 900 and 390 × 844:

* Synthetic card 3 still locked and failed, original receipt correctly unavailable to the other actor. Unsaved draft retained with zero stamp reads during 4.6 seconds in edit mode. History comparison and deleted-items dialog passed. No deletion or restoration claim.
* QA owner Inbox 11 / 11 / 11, unique, all 11 links scoped, daily date resolved. Separate signed-in administrator 33 / 15 / 33, 33 distinct IDs, 22 actor names matched, 23 reminder destinations matched, no flag mismatches. Daily date and meeting title with agenda independently resolved. No notification read mutation requested. Producer retries and recipient completeness still open. Telegram delivery intentionally disabled.
* 77 / 26 / 77 with exactly one new month 1 synthetic item. Board and history navigation passed. New isolated QA901 objective 11, KR 38 and milestone 81 have a designated QA owner, null progress and empty history. #918 `12fb6ab70a490fcc46f042f6a6e91e11371b6dbf` adds an opt-in review only for that fixture.
* Topics shelf, labels/tags, six images decoded, search and reset, Follow enabled and pressed state checked without changing preferences. Learn group expansion, collapse, deep link and instructor target passed. Mobile hold and swipe passed. Core logout, anonymous recheck, access denial and surviving sibling verified. Cross-service expiry and logout remain separate.

## 2026-12-29 19:24 UTC · Card 3 delivery verified

* Earlier automated retry exhausted with failed=1 pending=0 and notes_http_423. Matched the sole native file ID to the revision. Native Text lacked the outbound change. Opened and normally closed the synthetic Text session without editing. Files no longer reported a lock after reload. No unlock command, lock removal or Pull. Rechecked actor, revision, scope, native binding, conflict absence and release. One explicit retry at 19:23:08.991Z under the original author.
* Same `f2b65e02-9387-4ca8-8610-83a3ea780883` failed → pending by +4.278 s → failed=0 pending=0 by +8.307 s. Synced 19:23:15.600Z (+6.609 s), common=remote=local, same three revisions, same shared and native IDs, no error/conflict. Both open dialogs reached Synced and Studio reported completion. One matching file and visible outbound text, normalized body matched. No extra Push submitted after completion.
* Separate native marker at 19:23:42.414Z created exactly one Nextcloud revision 19:23:46.408Z and synced 19:23:46.417Z (+4.003 s). Already-open separate detail showed the marker and Synced by +5.786 s without reopening or pulling. Unsaved Studio draft remained byte-for-byte unchanged and absent from server content. Normalized native body matched. These are individual cross-clock observations. Resource measurements above are from the Worker window only. Deletion and restoration still outstanding.
* #918 merged `a76478f107e3c699231714a1f55262d178f72631` after 52595242344 and 52595241901. Next run only review-81. No application deployment.

## 2026-12-30 · Milestone 81 preflight and live identity split

* Authenticated Staging release receipt healthy at #912 `d32892b3dffba0b22765ed07630efdbd4f0ba7cd`, [deploy 52577534558](https://github.com/hsdarestani/gravitas/actions/runs/52577534558). Main #918 `a76478f107e3c699231714a1f55262d178f72631`. [52596001152 / 162749680244](https://github.com/hsdarestani/gravitas/actions/runs/52596001152/job/162749680244) failed at 1440 isolated milestone 81, run.mjs:113:9, before report submission. Core logout and denial passed. All six browser runs terminal.
* Live Studio state and board agree on objective 11 QA901, quarter QA901, KR 38 QA901.KR1, month 1 milestone 81. All three labels match. Exactly one QA-designated owner holds both assignments. There are two owner-role identities, only one designated. The interactive admin is distinct and lacks the QA flag. Official progress null, zero events. No edits. The failed run omitted individual predicate results, so its actor match is still unproven. Check protected owner identity separately before proceeding. No changes to #912, Worker, listener or Production.

## 2026-12-30 · Live restore left a duplicate binding

* Authenticated Staging #912 `d32892b3dffba0b22765ed07630efdbd4f0ba7cd` [52577534558](https://github.com/hsdarestani/gravitas/actions/runs/52577534558). Read-only recovery of events later than checkpoint 5320b2c. Card 3 in the isolated QA901 thread has six revisions. The 19:25:24.216Z Studio tombstone links to the prior Nextcloud revision. Common and remote point to the tombstone, last synced at 19:25:32.041Z (+7.825 s). A single 19:26:04.508Z restore points to that tombstone and restores the exact former body. No QA tombstone remains listed.
* **Restore convergence failed.** At 19:26:12.112Z (+7.604 s) a second card 4 appeared as a Nextcloud import with identical title and body, distinct shared and native identities, synced by 19:26:19.198Z. Card 3 shows conflict, native_identity_already_bound, no open conflict ID, can_restore=true. These are stored timestamps, not fresh submissions. Do not retry Push, delete, rebind or edit either copy. Investigate event/import versus restore and retain all history. Prior #912 Worker window [52578149998](https://github.com/hsdarestani/gravitas/actions/runs/52578149998) measured Nextcloud 75.83% peak CPU, 224/768 MiB, Core 198.63 MiB and Worker 89.30 MiB peak memory, unrelated to active restore load.
* For [52596001152](https://github.com/hsdarestani/gravitas/actions/runs/52596001152), the full line 113 expression evaluates true using the assigned QA owner from live members. The admin board shows History only for month 1, Unreported. The runner must identify its own owner independently. No newer Kiarash PR than #899 found.

## 2026-12-30 · Protected reporter diagnostics and authenticated session evidence

* [#919](https://github.com/hsdarestani/gravitas/pull/919) `b2cc004fa3bcc2fcbf5ba8129e2e773bd6a2c159` on #918 `a76478f107e3c699231714a1f55262d178f72631` keeps the exact #912 pins and payload, splits the failed [52596001152](https://github.com/hsdarestani/gravitas/actions/runs/52596001152) predicate into redacted booleans, requires the designated assignee of both records and checks central board values on both viewports after decisions. Validated Node syntax and 4 local operator guards. CI [52633953573](https://github.com/hsdarestani/gravitas/actions/runs/52633953573) queued, [52633953380](https://github.com/hsdarestani/gravitas/actions/runs/52633953380) queued. No run dispatched yet.
* Rechecked authenticated #912 `d32892b3dffba0b22765ed07630efdbd4f0ba7cd` [52577534558](https://github.com/hsdarestani/gravitas/actions/runs/52577534558). Core subject matches Studio admin. Forum initially offered Join Us, /api/forum/resume/ restored Your account and matching subject through reload without credentials. Same-host Nextcloud dashboard authenticated and identity matched. /api/lms/me/ returned access=true, zero enrollments. Open edX registration explicitly returns None on Staging (backend/core/openedx_sso.py). Readly OIDC is disabled in workspace_staging_settings.py. Both need isolated clients, callback hosts and mapped QA accounts. Preserve the reviewing admin session until the OKR decisions.
* Core and Studio both return 33 distinct Inbox IDs, 15 unread, all actor IDs, names and read flags agree across feeds. All actors are members. 11 distinct daily dates match their links. All 12 meeting targets identify sessions with this recipient as participant or owner. 11 titles match, one active session has a different title but a matching destination ID. One owner/admin actor across all 23 reminders. These are stored events, not producer retries or external deliveries. No read mutations to the real admin feed. Staging Telegram token and webhook secret are explicitly blank.
