# GraviQuest Development and Release Workflow

Operational handover · 29 November 2026

[Staging architecture](STAGING_ARCHITECTURE.md) · [Staging team guide](STAGING_TEAM_GUIDE.md)

## Workflow and authority

~~~mermaid
flowchart TD
  Task["Existing task and acceptance criteria"] --> Candidate["Feature branch and product PR"]
  Candidate --> CI["Successful Platform CI for the exact candidate"]
  CI --> Request["Release-request PR to staging control"]
  Request --> Environment["Owner approves the staging environment"]
  Environment --> Stage["Managed deploy or rollback and smoke checks"]
  Stage --> QA["Numbered QA and recorded decision"]
  QA -->|Corrections| Candidate
  QA -->|Separate authorization| Prod["Production release process"]
~~~

| Gate | Verified staging behavior |
| --- | --- |
| Change review | Open a pull request into `ops/staging-release-control`. The [staging-only ruleset](https://github.com/hsdarestani/gravitas/rules/28256776) keeps the PR requirement and branch protections. Required PR reviews are **0**. The bypass list is empty. |
| Automated validation | Managed staging verifies Platform CI success for the exact candidate SHA, verifies the same repository and expected workflow path, checks staging branch rules and the required environment policy, and validates the requested operation and expected current SHA. |
| Deployment approval | `workspace-staging` allows only `ops/staging-release-control`, no tags. `hsdarestani` is the sole required reviewer and may approve their own staging run. Administrator bypass is disabled. |
| Shared QA window | The acting infrastructure operator opens a revision-specific window after the QA owner releases the slot. The restricted workflow identity cannot create the host marker. An application switch consumes the window. |
| Product QA and production | Product QA acceptance, any Final Approval hold, and production change authorization are separate decisions. In-app Release Center independent review is also separate. |

## Develop and validate

1. Use Platform Development **#212** or the existing linked task. Use **#1167** for Workspace V2 and its milestone records. Record the DRI, scope, acceptance criteria, data and service impact, rollout and rollback dependencies.
2. Work on a dedicated feature, fix or operations branch and open a scope-limited PR. Link its exact head SHA and preview evidence in the existing task. Confirm the target branch before merging. A merge to `main` can trigger the existing production workflow.
3. Run the focused local and domain tests relevant to the change. Use synthetic fixtures and local test settings. Platform CI covers Core Django, migration drift and system checks, JavaScript, and staging release safeguards. Keep the successful run URL for the application SHA.
4. Classify the release. The standard managed staging switch expects compatible requirements and schema. It runs `django migrate --check`, prepares release assets, and fails on incompatible prerequisites. Dependency, migration and provider changes need an explicit staging plan with backup, compatibility checks, and a separately agreed data recovery strategy.
5. Ask QA to confirm the staging slot is idle. Verify baseline health, live SHA, rollback record and previous release directory. For human QA, store acceptance decisions and evidence using the [team guide](STAGING_TEAM_GUIDE.md).

Run the following from a local repository checkout for focused platform release checks. Use the project’s virtual environment with `backend/requirements.txt` installed for Django commands.

~~~bash
PYTHONPATH=backend DJANGO_SETTINGS_MODULE=gravitas_backend.test_settings python -m django test core
PYTHONPATH=backend DJANGO_SETTINGS_MODULE=gravitas_backend.test_settings python -m django makemigrations core --check --dry-run
python3 -m unittest discover -s ops/staging -p 'test_*.py'
bash -n ops/staging/release.sh
~~~

## Managed staging deployment

1. Confirm the current deployed SHA and select a repository-owned immutable candidate SHA. Verify the candidate’s CI run and confirm rollback readiness. Record both full SHAs and acceptance scope.
2. Change only the intended release request on a short-lived branch. Open and merge its PR into `ops/staging-release-control` after CI and scope checks. The push of `ops/staging/request.json` starts **GraviQuest Managed Staging**. The workflow is `.github/workflows/staging-managed.yml`. An `inspect` request uses identical `revision` and `expected_current_sha` and checks staging read-only. A `deploy` or `rollback` request requires different SHAs.
3. Wait for the **validate** job to pass. Check the workflow’s request summary and confirm the target and expected live revision before opening the window.
4. For deploy or rollback, the authorized infrastructure operator opens the QA window using the established host administration path. The root-owned mode-`0600` marker `/etc/gravitas-workspace-staging/qa-release` contains exactly the currently live application SHA. Verify the staging unit and active SHA under the stage lock, avoid overwriting another window, and arrange cleanup if the operation expires, is rejected or fails. Read-only inspection requires no release marker. Do not use the Actions SSH identity to administer the host.
5. As the staging owner, open the run and select **Review deployments → workspace-staging → Approve and deploy**. Confirm the operation and SHA before approving. Wait for the job to complete. [GitHub deployment review procedure](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/review-deployments)
6. Verify the workflow’s reported live application revision, HTTPS, Django/PostgreSQL health, Nextcloud status and the owner session. Check the authenticated [release metadata](https://staging.graviquest.com/api/staging/release/) and link the Actions run to the QA record. Confirm consumption or closure of the release window.

This is the historical deployment request from the verified rehearsal. Use current SHAs and CI evidence for a new request.

~~~json
{
  "operation": "deploy",
  "revision": "3ceb12028963c0064d0a7d4936c770d75252911f",
  "expected_current_sha": "6337c23256f70480595e33fd4b3bc4d896243374",
  "ci_run": 46263008988
}
~~~

**Expected evidence.** Record the request PR, validated candidate CI run, staging Actions run, previous and observed live revision, owner approval, smoke results and window state. The managed run’s GitHub head SHA identifies the staging control commit. The runner’s `staging_live_revision` identifies the application commit.

## Managed staging rollback

1. If smoke tests fail, read the actual live revision and service status before selecting a rollback. The host switch can restore configuration after certain in-script failures; a later smoke failure can occur after the application switched. Inspect first.
2. Select the previously deployed compatible SHA. Confirm its on-host deployment record and release files, plus a successful exact-SHA Platform CI run. Preserve the shared database, Nextcloud files and staging accounts.
3. Open a fresh staging control PR with `operation: rollback`, the rollback target as `revision`, the currently live SHA as `expected_current_sha`, and the rollback target’s `ci_run`. Merge after CI and scope checks. Wait for the new run’s validation, open a fresh QA window for the live SHA, and obtain manual deployment approval.
4. Verify the target is active, the stage service checks pass and the window is closed. If the switch fails or expires, the infrastructure operator checks that any remaining marker still belongs to this operation, closes it under the same lock, and records the actual live revision. Keep the failed run linked to the task.

Rollback switches compatible application code. A database or file restore is a separate recovery decision requiring a dedicated scope, verified backup, and approval. The previous recovery rehearsal restored stage data only into a disposable container. The managed rehearsal ran without migrations or data restoration.

| Verified rehearsal step | Proof |
| --- | --- |
| Restricted SSH inspection at `6337c23` | [Managed inspection](https://github.com/hsdarestani/gravitas/actions/runs/46262742139) |
| Same-tree target `3ceb120` passed exact-SHA CI | [Platform CI](https://github.com/hsdarestani/gravitas/actions/runs/46263008988) |
| Deploy switched to `3ceb120` and smoke passed | [PR #415](https://github.com/hsdarestani/gravitas/pull/415) · [Deploy run](https://github.com/hsdarestani/gravitas/actions/runs/46263733218) |
| Rollback restored `6337c23` and smoke passed | [PR #416](https://github.com/hsdarestani/gravitas/pull/416) · [Rollback run](https://github.com/hsdarestani/gravitas/actions/runs/46263955167) |
| Separate host check confirmed `6337c23` and closed window | [Final verification](https://github.com/hsdarestani/gravitas/actions/runs/46264007183) |

## Production protection and outstanding work

Keep the staging settings and credentials scoped to staging. The stage PR review count applies only to the staging control ref. Production depends on its own protections and authorized release procedures. The production workflow on `main` has a push trigger and a manual dispatch. Do not use it to deploy staging or merge a PR into `main` as part of staging QA. [Current production workflow](https://github.com/hsdarestani/gravitas/blob/main/.github/workflows/deploy.yml)

The older `platform-staging.yml` and related release proposals describe a candidate production-oriented chain that includes a separate `staging-final-approval` environment. It is not the verified recurring staging path documented here. The proposed production cutover still needs independent Final Approval, exact-commit CI and acceptance, inventory and migration of legacy production-capable workflows and credentials, and a production-specific rehearsal. The staging exercise does not establish that every existing production path is behind that proposed gate. Keep Release Center content proposals and production dispatch separate. [Cutover proposal #409](https://github.com/hsdarestani/gravitas/pull/409)

## Troubleshooting

| Symptom | Check and next action |
| --- | --- |
| Validation stops before the approval prompt | Check the intended control branch, application SHAs, completed exact-SHA CI, branch rules and environment reviewer policy. Resolve the mismatch in the stage request or policy. |
| Job is waiting | Read the request summary. The staging owner must approve manually. Coordinate the window before approving a switch. |
| SSH fails | Verify that the environment has the dedicated stage identity and correct verified host-key pin. Check host enrollment through the infrastructure operator. Do not disable host checking or substitute production credentials. |
| Host refuses release | Check the current SHA, staging lock, release marker and dependencies or migration compatibility. A stale target or missing window requires fresh evidence and a valid request. |
| Public health fails | Check the stage systemd unit, loopback app upstream, stage PostgreSQL, Nextcloud and staging Nginx routes individually. Confirm the actual live revision before retrying. |
| Staging owner or teammate gets 401/403 | Verify the staging hostname, named account and Core membership. For product permissions, reproduce with a separate authorized and denied role and file a redacted QA report. |
