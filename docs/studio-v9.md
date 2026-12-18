# Workspace Studio V2 · Version 9 release checklist

2026-12-18 · Platform Development 212 / task 1167 · QA iteration V9-01. Application base 7d38907166e16a9be2332ccc61642b22bb604456 includes the staging Discourse correction. Compare the candidate at the PR head against this base. Handoff sections 12 and 14 govern sign-off. Reference Studio SHA-256 b2974a07f01978748b0c797fc20e92c5efe5ca0f96892ae7b9a3b19af92565a6.

[Staging](https://staging.graviquest.com/workspace-v2) returned sign-in in Chrome. No authenticated V9 staging results yet. All rows remain open for live acceptance. Keep production on hold.

| Requirement | Baseline | Candidate and local evidence | Required staging check |
|---|---|---|---|
| 1 · Roles | Partial, object roles and team membership | Reused Studio access and canonical permissions. Tightened peer, report, pin, milestone and private task access | 01 sign in as Admin, Member, project owner. Check area, meeting and KR owners and direct requests after reload |
| 2 · My Work | Partial, personal lists and columns | Board default, blocked lane, meeting cards, private tools and filtered peer views. API placement, deletion and privacy tests | 02 move, block, remove lane, verify read-only peer and private tools |
| 3 · Inbox | Partial, existing notification feed | Persisted settings and reminders, scheduled command on staging worker, recipient dedupe and hourly task guard. Repeated delivery and changed attendees tested | 03 verify worker with browser closed, sender, links, date, agenda, offsets, removal and reschedule |
| 4 · Meetings and notes | Partial, meeting lifecycle, series, context threads and attachments | Project references, pin check on writes, markup and normalized annotations. API rejected task refs and member unpin | 04 participant agenda, both lists, recurring edits, uploads, replies, mentions, resolution and resize/reopen |
| 5 · Content Bank | Missing, previous Ideas path | Threads and children, text, URL, Markdown and image materials, permission-scoped legacy projection and idempotent draft reuse. Image and reuse tests | 05 import both formats, reuse twice and follow original links under each role |
| 6 · Canvas | Partial, integrated workflow editor | Flow-first tools, ownership colors, groups, sections, review loops, layout and arrow names. Named round trip and cycle rejection tested | 06 create from toolbar and node, link a project, group, arrange, cycle and both arrow switches |
| 7 · Scheduling and exchange | Partial, scheduler and templates | Optional deadlines, timeline, Markdown and JSON v2 exchange and task reminder guard | 07 drag and confirm, toggle modes, privacy exclusions, no inherited template dates, named arrow and repeat nudge |
| 8 · OKRs and milestones | Partial, canonical OKR and project rows | Objective and KR views, percentages, stale and unauthorized writes rejected. 100/50/25 averages to 58 rounded. Separate closure restoration tested | 08 verify rendered 58%, KR owner denial, larger imports and close/reopen |
| 9 · Reports | Partial, historical evidence and project statements | Admin-only data endpoint, scoped workflow and checklist evidence, preview, PDF, Markdown and closure history | 09 compare multi-day decision, step, checklist, milestone, author and private exclusions in three outputs |
| 10 · Design | Partial, existing Studio shell | Integrated V9 components and styles, theme variants and responsive rules. Chromium desktop and mobile viewport smoke | Compare both themes, large graphs, long names, focus, non-drag controls, screen reader and physical touch |
| 11 · Release checks | Open | See section 12 below | Close only after evidence |
| 12 · Acceptance | Open | Local API coverage and limited browser smoke | Record 01–09 on the same deployed SHA |

## Section 12

- [x] Local P0 checks for pin changes, report denial and personal data isolation. No demo identity or sample records imported.
- [ ] P0 repeat against authenticated staging and both UI and direct API.
- [ ] P1 verify non-milestone OKR operations, recurring meetings and multipart persistence across sessions.
- [ ] P1 verify actual worker cadence, sender, retry and recipient changes. Run deliver_studio_reminders twice with approved fixtures.
- [ ] P1 reconcile historical material links, report populations and imported KRs with over three milestones on staging.
- [ ] P2 complete accessibility, touch and large graph matrix above. Owner color uses identity.

## Local verification and resumption

- [x] Applied migrations through core.0148_studio_v9 to disposable SQLite. Django check and migration drift check passed. All Studio modules passed Node syntax checks.
- [x] 106 tests passed using fast SQLite settings with migrations disabled for the test suite. Run django test core.test_studio_v9 core.test_workspace_studio core.test_workspace_studio_upgrade core.test_workspace_studio_my_work core.test_workspace_studio_scheduling core.test_workspace_studio_google_calendar core.test_workspace_studio_calendar_watch.
- [x] Local migrated Django server with disposable accounts in Chromium at 1360 and 390 CSS pixels. Board and peer selector, checklist and thread reload, project flow, meetings, OKRs and report downloads. One pending step and no milestones or checks in both outputs.
- [ ] Confirm Platform CI on exact PR SHA. Recheck active staging revision and QA owner before protected release. Require backup and exactly migration 0148. Stop on conflicting QA or unexpected plan. No production authorization.
- [ ] Record run link, reviewer, signed-in screenshots and results on task 1167. Verify canonical files, integration health and rollback compatibility. Obtain separate Final Approval before any production action.

### Correction and evidence

[Application PR 647](https://github.com/hsdarestani/gravitas/pull/647) initially exposed two legacy Markdown parser regressions. Supported V1 input again through the canonical saved-template path and retained V2 direct project import. Reject ambiguous blocks. Suppress stale meeting links after rescheduling or participant removal. All 22 Studio JavaScript tests and a second 104-test Django selection covering V9, canonical projects, task board, roles and workflows passed locally. The two Django selections overlap.

Local disposable browser evidence only · [desktop](qa/studio-v9/qa1360.png) · [mobile viewport](qa/studio-v9/qa390.png) · [PDF](qa/studio-v9/export.pdf) · [Markdown](qa/studio-v9/export.md).
