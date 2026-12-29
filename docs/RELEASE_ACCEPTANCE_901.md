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
