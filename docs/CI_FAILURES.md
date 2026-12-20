# GraviQuest CI failure playbook

Additional reviewed failures on 2026-12-20 are tracked below in CI-028 and CI-030. Last full historical inventory: 2026-12-19, through run [50528302128](https://github.com/hsdarestani/gravitas/actions/runs/50528302128). This is a living engineering record. Read it before modifying code, tests, migrations, or workflows. See also [CLAUDE.md](../CLAUDE.md).

## 1. Evidence and coverage

- 4,645 distinct failed workflow run IDs across 156 workflow names, from 2026-08-13 through 2026-12-19. The GitHub Actions API was queried with `status=failure`, paginated in successive date windows because a search is limited to 1,000 retrievable results. Boundary dates were checked and IDs deduplicated.
- 86 runs selected for job/log inspection, including recent failures, older repeated failures, and explicit fix references. Some jobs had no readable diagnostic, only exit codes, or no runner. Older logs may expire. The inventory is the accessible failure history at collection time, not proof that every historical failure remains available, nor that every run was individually diagnosed.
- 352 repair, recovery, validation and CI-related PRs located through repository searches (300 merged). See [fix-prs.csv](ci-failures/fix-prs.csv) for the candidate repair history. A linked or merged PR is not proof of resolution. Only a passing affected check on the corrected SHA or a successful fresh acceptance run establishes resolution.
- Each monthly CSV contains all retrieved failed runs for that month, including duplicates of a root cause across workflows. `related_prs` is context only, `repair_reference_prs` means a merged PR explicitly mentions the run, and `review_status` indicates whether jobs/logs were inspected. Empty repair fields intentionally mean unverified. Do not invent a fix or retry history to fill them.
- No raw logs, secrets, or private record contents are stored here. Current workflow YAML, code, and live release state remain authoritative.

| Month | Failed runs | Inventory |
|---|---:|---|
| 2026-08 | 1025 | [2026-08.csv](ci-failures/2026-08.csv) |
| 2026-09 | 1281 | [2026-09.csv](ci-failures/2026-09.csv) |
| 2026-10 | 1111 | [2026-10.csv](ci-failures/2026-10.csv) |
| 2026-11 | 722 | [2026-11.csv](ci-failures/2026-11.csv) |
| 2026-12 | 508 | [2026-12.csv](ci-failures/2026-12.csv) |

### Most frequent failing workflow names

| Workflow | Failed runs |
|---|---:|
| Gravitas Demo Readiness | 555 |
| .github/workflows/sync-desdevrad-frontend.yml | 514 |
| Validate Space Notes AI | 435 |
| Gravitas Backend Error Monitor | 302 |
| Gravitas Production Auth E2E | 261 |
| Gravitas Workspace Production E2E | 240 |
| Gravitas Operating Browser E2E | 232 |
| Cleanup Gravitas Production E2E Users | 178 |
| Deploy Gravitas to Strato | 128 |
| Gravitas Production Monitor | 105 |
| Gravitas Demo Data Gate | 104 |
| Fast Task Write Regression Tests | 101 |
| Native Forum Pulsar production rollout after verified deployment | 93 |
| .github/workflows/deploy.yml | 91 |
| Gravitas Backend Validation | 72 |
| Provision Gravitas Nextcloud | 69 |
| Gravitas Five-Layer Platform Validation | 64 |
| Lab Studio runtime and admin checks | 64 |
| Selected Operational Project Acceptance | 62 |
| Migrate Research Files to Team Folders | 58 |

## 2. Known failure patterns and remedies

Status key: **verified** = passing corrective run observed; **documented** = explicit corrective change or PR evidence, completion not independently verified here; **investigate** = log signal observed, no verified fix. Use the actual failing step and traceback before applying a remedy.

| ID | Symptom / failing evidence | Corrective action and regression prevention | Evidence / status |
|---|---|---|---|
| CI-001 | Python `NameError: name 'defaultdict' is not defined` in protected Studio reconciliation | Import `defaultdict` from `collections` in the exact generated Python process. Execute the affected branch with representative rows; py_compile alone cannot detect missing runtime names. | [50510338350](https://github.com/hsdarestani/gravitas/actions/runs/50510338350), [#688](https://github.com/hsdarestani/gravitas/pull/688); later combined fix [50526663560](https://github.com/hsdarestani/gravitas/actions/runs/50526663560) **verified** |
| CI-002 | `AttributeError: 'list' object has no attribute 'values'` after CI-001 | `rows_for()` returns a list; iterate rows directly. Test empty, numeric, duplicate and null object references. | [50525895325](https://github.com/hsdarestani/gravitas/actions/runs/50525895325), [#689](https://github.com/hsdarestani/gravitas/pull/689), [50526663560](https://github.com/hsdarestani/gravitas/actions/runs/50526663560) **verified** |
| CI-003 | Rehearsal inline process references `EXCLUDED_PROJECTS` / `EXCLUDED_WORKSPACES` defined in another process | Define exact approved sets locally or import a shared module. Test generated scripts separately. Never silently broaden exclusions. | [#677](https://github.com/hsdarestani/gravitas/pull/677) **documented** |
| CI-004 | Failed Core workspace integrity / mapping conflicts during final rehearsal | Trace exact project/workspace IDs; fix the mapping for genuine shared workspace 3 to existing Core 75; preserve exact ACL projection, shared dependencies and historical attribution. Exercise isolated inserts and rollback. | [#682](https://github.com/hsdarestani/gravitas/pull/682), [#683](https://github.com/hsdarestani/gravitas/pull/683), [50382581830](https://github.com/hsdarestani/gravitas/actions/runs/50382581830) **verified rehearsal** |
| CI-005 | `ImportError: cannot import name 'connection' from 'django.db.models'` across many unrelated Django suites | Import `connection` from `django.db`. Run Django initialization/check and a targeted event test before pushing. Related workflows can turn red from one import-time fault. | [50126589420](https://github.com/hsdarestani/gravitas/actions/runs/50126589420), [e4b4c7fc](https://github.com/hsdarestani/gravitas/commit/e4b4c7fc25b025eae083cb4d3736ffe56cb96317) **documented** |
| CI-006 | Workspace/static bundle cache token assertion failures, stale HTML/module URLs | Bump the workspace release token consistently across all HTML, module imports, service-worker references when applicable, and pinned tests. Cache tokens must satisfy the existing alphanumeric contract. Test `test_every_workspace_asset_carries_one_release_token`. | [36848257092](https://github.com/hsdarestani/gravitas/actions/runs/36848257092), [35799471184](https://github.com/hsdarestani/gravitas/actions/runs/35799471184), [#425](https://github.com/hsdarestani/gravitas/pull/425) **documented** |
| CI-007 | Static test still pins old topic-talk.js version; multiple backend tests red | Check all consumers and exact-version assertions together when updating an asset. Preserve meaningful assertions. | [50186832456](https://github.com/hsdarestani/gravitas/actions/runs/50186832456), [50186830860](https://github.com/hsdarestani/gravitas/actions/runs/50186830860) **investigate exact correction** |
| CI-008 | Workflow validation before runner, unsupported `runner.temp` context | Move runner-dependent expressions into supported step contexts, use step env or explicit outputs, run actionlint before push. Inspect workflow annotations when there are no jobs. | [49103929228](https://github.com/hsdarestani/gravitas/actions/runs/49103929228), [#533](https://github.com/hsdarestani/gravitas/pull/533), [#447](https://github.com/hsdarestani/gravitas/pull/447) **documented** |
| CI-009 | Deploy workflow inline run script exceeds GitHub's 21,000-character limit | Extract long remote shell scripts to `ops/` (existing pattern `ops/bootstrap-production.sh`); preserve arguments, environment guards and quoting. `bash -n` and actionlint. | [#428](https://github.com/hsdarestani/gravitas/pull/428) **documented** |
| CI-010 | Checkout 503 or connection refused; browser install failures | Distinguish runner/network dependency failure from application failure. Inspect actual install error. After transient issue clears, rerun failed job on same SHA at most once initially; investigate persistent failures. | [50378640138](https://github.com/hsdarestani/gravitas/actions/runs/50378640138), [50376688396](https://github.com/hsdarestani/gravitas/actions/runs/50376688396), [42404253804](https://github.com/hsdarestani/gravitas/actions/runs/42404253804) **investigate** |
| CI-011 | PostgreSQL health output repeatedly reports role "root" does not exist | Check configured service DB user, health probe (-U), DB name and env; determine if health noise or actual failing test. Use isolated PostgreSQL for lock/transaction tests. Never change production roles to make CI green. | [50269856241](https://github.com/hsdarestani/gravitas/actions/runs/50269856241), [50127907513](https://github.com/hsdarestani/gravitas/actions/runs/50127907513) **investigate** |
| CI-012 | PostgreSQL lock timeout applying OKR schema on staging | Use existing protected staging checkpoint and host lock, briefly drain the staging application and Team Folder worker, apply the same atomic migration with bounded lock timeout, restore services through exit handler. | [49301435717](https://github.com/hsdarestani/gravitas/actions/runs/49301435717), [#550](https://github.com/hsdarestani/gravitas/pull/550) **documented** |
| CI-013 | UUID PK fails `json.dumps` in protected staging selector | Normalize primary keys at serialization boundary for records and private findings; preserve native types during ORM/dependency checks. Test UUID, int and string. | [#506](https://github.com/hsdarestani/gravitas/pull/506) **documented** |
| CI-014 | Clean URL transition causes old .html snapshots and browser routes to fail | Update canonical route normalization, expected URLs, snapshots, mobile/browser navigation and redirects together. Test public access and legacy redirects. | [#396](https://github.com/hsdarestani/gravitas/pull/396), [#397](https://github.com/hsdarestani/gravitas/pull/397) **documented** |
| CI-015 | `essay_empty_render` when native Nextcloud acceptance fixture only contains H1 | Add a short body paragraph to the disposable fixture, because renderer extracts H1 separately. Preserve empty-body validation in production code. | [#627](https://github.com/hsdarestani/gravitas/pull/627), [50183569450](https://github.com/hsdarestani/gravitas/actions/runs/50183569450) **verified deploy** |
| CI-016 | Nextcloud event bursts, concurrent claims, duplicate notifications, bootstrap isolation | Use generation coalescing, preserve active queue claims, authenticate HMAC and bind event ID to payload, recover exhausted transient jobs, restart workers on release. Cover both destinations with synthetic events without touching real essays. | [#607](https://github.com/hsdarestani/gravitas/pull/607), [#621](https://github.com/hsdarestani/gravitas/pull/621) **documented** |
| CI-017 | Open edX OAuth `User.profile.RelatedObjectDoesNotExist`, original private empty course recovery | Initialize the dedicated synthetic author profile only; verify course/receipt/author identity and private empty metadata; no replacement imports; verify guest, unenrolled, enrolled and locked asset access; clean only test enrollment. | [#565](https://github.com/hsdarestani/gravitas/pull/565), [#650](https://github.com/hsdarestani/gravitas/pull/650), [50291070168](https://github.com/hsdarestani/gravitas/actions/runs/50291070168) **documented acceptance** |
| CI-018 | TLS cert validation fails just after Nginx reload; ACME 403 | Wait/poll until correct SNI cert is active; verify effective listener, hostname, ACME webroot permissions and public challenge. Reuse valid cert. Never use insecure curl as the fix. | [49837727134](https://github.com/hsdarestani/gravitas/actions/runs/49837727134), [#563](https://github.com/hsdarestani/gravitas/pull/563), [#583](https://github.com/hsdarestani/gravitas/pull/583), [#587](https://github.com/hsdarestani/gravitas/pull/587) **documented** |
| CI-019 | Native Forum acceptance cleanup FK violation in core_forumlogout | Check actual FK dependencies and logout receipt lifecycle before removing only disposable QA users. Preserve real account records and immutable audit. | [43932015739](https://github.com/hsdarestani/gravitas/actions/runs/43932015739), [#365](https://github.com/hsdarestani/gravitas/pull/365) **documented** |
| CI-020 | Pulsar Cloudflare response schema misclassifies safe synthetic fixture; native moderation acceptance fails | Normalize provider model output, use supported JSON Schema mode, verify safe/unsafe synthetic cases, preserve fail-closed moderation and sanitized errors. | [44028424325](https://github.com/hsdarestani/gravitas/actions/runs/44028424325), [#378](https://github.com/hsdarestani/gravitas/pull/378) **documented** |
| CI-021 | Workspace task/workflow import `studio_project_storage_pending` / 409 during Team Folder provisioning | Build V9 workflow snapshot before provisioning; use existing scoped canonical sync outbox for writes, preserve idempotency, test pending/adopted states. | [#448](https://github.com/hsdarestani/gravitas/pull/448), [#652](https://github.com/hsdarestani/gravitas/pull/652), [#655](https://github.com/hsdarestani/gravitas/pull/655) **documented** |
| CI-022 | Dependency graph rejects draft edits or restored retired edge | Validate active edges consistently from canvas and manual dialog, guard restoration and verify actual graph without blanket deleting dependencies. | [#566](https://github.com/hsdarestani/gravitas/pull/566), [#655](https://github.com/hsdarestani/gravitas/pull/655) **documented** |
| CI-023 | HTTP 502/504 during deploy or synchronous Nextcloud task write | Follow existing graceful restart/drain design; use bounded asynchronous outbox and idempotent writes; avoid hard restarts and unsafe retries, verify fresh authenticated E2E and latency. | [#235](https://github.com/hsdarestani/gravitas/pull/235) **documented** |
| CI-024 | Read-only diagnostic runs cancel or collide with production deployment concurrency | Use scoped workflow/event and existing separate concurrency group, verify current eligible SHA and run only relevant checks; do not bypass production protections. | [#673](https://github.com/hsdarestani/gravitas/pull/673), [#674](https://github.com/hsdarestani/gravitas/pull/674) **documented** |
| CI-025 | V9 integration acceptance expects 403/409 but invite endpoint returns 201/200; membership policy regression | Investigate latest integration branch's server authorization, existing-user conflict handling and tests; preserve legitimate invite flow. Check the actual access contract before changes. | [50528302128](https://github.com/hsdarestani/gravitas/actions/runs/50528302128) **investigate** |
| CI-026 | Task Lifecycle Dates `SimpleNamespace` missing headers | Trace request mock and production code contract. Use representative Django request fixtures or handle optional attributes only where contract allows. | [50528302028](https://github.com/hsdarestani/gravitas/actions/runs/50528302028) **investigate** |
| CI-027 | Pulsar Validation assertion 1 != 2, Copy Studio staging verification exit 1, Unified AI Lab contract exit 1 | Inspect exact failing assertion/step and relevant PR/head; do not guess or weaken tests. These are separate failures on the recent development branches. | [50528301997](https://github.com/hsdarestani/gravitas/actions/runs/50528301997), [50527999702](https://github.com/hsdarestani/gravitas/actions/runs/50527999702), [50527392221](https://github.com/hsdarestani/gravitas/actions/runs/50527392221) **investigate** |
| CI-028 | Isolated Studio replay fails on unique_gravitas_object_policy | Generic object references can reserve IDs without native target rows. Reserve all mapped policy, grant, link and request IDs before projecting, then check key uniqueness and verify every previous row after rollback. | [50557361654](https://github.com/hsdarestani/gravitas/actions/runs/50557361654) fixed in #696, [50588455996](https://github.com/hsdarestani/gravitas/actions/runs/50588455996) passed with 1,822 inserts and rollback |
| CI-029 | API coverage interprets an incomplete path prefix as an endpoint | Use the complete template literal for published copy URLs and run the actual coverage scanner on both histories. | Local preflight, verified with node scripts/check-api-coverage.mjs |
| CI-030 | Staging Checkout provisioning rejects a missing or non-test key | Validate a test-only Stripe credential before remote writes. Never reuse live keys. Keep equivalent service helpers independently pinned when merging staging control branches. Run audit-workflows.py and check embedded shell before dispatch. | [50615173780](https://github.com/hsdarestani/gravitas/actions/runs/50615173780) in #706. Protected credential validation remains required. |
| CI-031 | Django test settings context raises TypeError | Avoid shadowing TestCase.settings with an override_settings instance. Use the imported override_settings context manager for nested overrides. | Local staging and production OIDC tests passed after correction. |
| CI-032 | Login completes at the default Forum destination during an OIDC flow | A query parameter alone cannot resume a client. Store the validated local request in the Django session and consume it once at the common resume endpoint. Test expired targets, registered redirects and a real PKCE client exchange. Run Ruff on the provider to catch unused imports and unbounded exception handling. | Local Django and Python Social Auth exchange on both candidates, December 20 |
| CI-033 | LMS test returns 503 despite successful code exchange | requests.post and requests.request can reach separate call paths. Bind both to the isolated Django client and block network transport. Tutor 22 uses explicit MOUNTS for LMS, the LMS worker and LMS jobs. Validate rendered compose files, not just syntax. | Local Python Social Auth 4.9.0 session middleware check |
| CI-034 | Workspace dependency tests could not import dependencyChanges after V9 embedded the validation in the canvas. | Export a single validator from planning.js, use it for the canvas and preserve the delta check for legacy parallel groups. Run node --test tests/workspace-studio-dependencies.test.mjs on every Studio change. | Local regression suite passed on December 20. |
| CI-035 | Staging preview digests failed on [50607955179](https://github.com/hsdarestani/gravitas/actions/runs/50607955179). Canonical activation then failed after Nginx reload on [50610249062](https://github.com/hsdarestani/gravitas/actions/runs/50610249062). | The served route did not match the pinned HTML. Use exact-file aliases from #704 and verify both extensionless URLs and byte hashes over HTTPS before acceptance. The initial preview mismatch was observed but its exact origin remains unconfirmed. | [Repair 50613774625](https://github.com/hsdarestani/gravitas/actions/runs/50613774625) passed. |
| CI-036 | Local Tutor render failed with missing Indigo and MFE plugins. | Match the host plugin set before rendering. Run bash ops/openedx/render-test.sh with Tutor 22.0.2, tutor-indigo 22.0.0 and tutor-mfe 22.1.0. Verify LMS-only identity mounts and CMS exclusion. | Reproduced locally, then passed with the pinned plugins. No service was launched. |

## 3. Pre-push checklist (select checks relevant to changed files)

1. Read the current workflow YAML, `CLAUDE.md`, and this playbook. Inspect current branch/PR and recent relevant runs. Use the exact candidate SHA and avoid stale staged/production baselines.
2. Django changes: in `backend/`, with `DJANGO_SETTINGS_MODULE=gravitas_backend.test_settings`, run `python -m django check`, `python -m django makemigrations core --check --dry-run`, and the affected test modules. Use PostgreSQL test settings for concurrency/lock constraints when the workflow requires them. Check imports and migrations also for unrelated suites importing the same modules.
3. JS/HTML changes: `node --input-type=module --check < path.js` for native ESM and `node --check path.js` for classic scripts. Run matching Node tests and `node scripts/check-api-coverage.mjs` for affected API routes. Review every related cache/version pin. Repository frontend does not use a bundler. For UI changes use existing Playwright workflow and test real desktop/mobile interactions.
4. Workflows: run actionlint, `bash -n` on changed shell scripts, syntax-check extracted inline Python and execute representative branches using synthetic data. Check required contexts, permissions, environment, runner/service dependencies, trigger, concurrency and script length. Review every relevant workflow consumer.
5. For migrations/integrations, verify backup/rollback, exact IDs, scopes and ACL, clean fixtures, fail-closed behavior, idempotency and separate staging/production. Respect existing protected gates. Never use live production to debug a unit test.
6. Push focused changes. Verify actual required checks on the latest head. On red, read the failed job and first real exception instead of fixing exit code 1. Group common root causes across suites. Rerun a transient failure only when justified; never skip or disable a check merely to obtain green.

## 4. How every developer or agent keeps this record current

- Before starting, look up failure signature, workflow, and related PR in this guide and the CSV inventory. Check whether a previous correction has regressed.
- After observing a new red run, record the run ID (unique), UTC date, workflow, failing job and step, head SHA, sanitized error signature, cause, corrective change/PR, verification command or passing run (when available), and status. Repeated runs with the same cause should reference the same CI pattern row. If cause is unknown, record it as investigating; never claim it was fixed.
- Update the relevant existing pattern or append a new CI ID here in the same fix PR when there is a reusable lesson. Maintain the monthly CSV row and its reviewed/repair fields; do not rewrite historical failure IDs or remove failed entries after a green run. If a repair PR is not yet created, add its link when available.
- Prefer the repository's authenticated CLI to read full results: `gh run view RUN_ID --json jobs,headSha,conclusion`, `gh run view RUN_ID --log-failed`, `gh pr checks PR_NUMBER`. Log access may expire. Do not store raw logs or sensitive material in this repository.
- Refresh the historical inventory with `python scripts/refresh_ci_failure_inventory.py --since YYYY-MM-DD` (see script help). Use a reasonable overlap with the last month of records; deduplication is by run ID. It only reads GitHub and writes local CSVs. It does not rerun or deploy anything.
- Never mark an incident verified on the basis of a commit message alone. Record the successful affected workflow run URL or explicit verification and keep release approvals independent of this documentation.
- This is an engineering aid. Unrelated historical incidents or unavailable logs do not block new work; resolve the relevant current failure and document genuine limitations.

### New incident template

```markdown
### CI-NNN — concise signature
- Failure run(s): links, UTC, workflow + job + step + SHA
- Status: investigating | documented | verified
- Cause: evidence and relevant file/function
- Fix: concrete code/config/test and PR
- Prevention: targeted regression check
- Verification: exact command/result or successful run link; unknown if unavailable
```
