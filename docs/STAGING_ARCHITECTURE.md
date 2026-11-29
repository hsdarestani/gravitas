# GraviQuest Staging Architecture

Verified baseline, 29 November 2026 · Repository `hsdarestani/gravitas`

[Team guide](STAGING_TEAM_GUIDE.md) · [Development and release workflow](DEVELOPMENT_AND_RELEASE_WORKFLOW.md)

## Operational baseline

[Shared staging](https://staging.graviquest.com/) is a persistent QA environment on the existing GraviQuest STRATO host. It serves the public site, authenticated Workspace, Workspace V2, Release Center, and Visual Editor. Production shares the physical host and edge proxy. Staging has its own application runtime, state, credentials and services.

The managed rehearsal deployed `3ceb12028963c0064d0a7d4936c770d75252911f`, which shares the application Git tree of `6337c23256f70480595e33fd4b3bc4d896243374`. The managed rollback restored `6337c23`; a separate host check confirmed that revision and the closure of the release window. Both switches passed the managed HTTPS, data-service and owner-session checks. The rehearsal exercised application switching with the same code and schema. It did not exercise a schema change or a full disaster recovery. [Deploy](https://github.com/hsdarestani/gravitas/actions/runs/46263733218) · [Rollback](https://github.com/hsdarestani/gravitas/actions/runs/46263955167) · [Final host check](https://github.com/hsdarestani/gravitas/actions/runs/46264007183)

## Service topology

~~~mermaid
flowchart TD
  User["Public visitor or named staging user"] --> Edge["Shared STRATO host: Nginx and HTTPS"]
  Edge --> Vhost["staging.graviquest.com virtual host"]
  Edge --> Prod["Production virtual hosts and services"]
  Vhost --> Static["Staging public pages and assets"]
  Vhost --> App["Staging Django and Workspace"]
  Vhost --> Cloud["Staging Nextcloud"]
  App --> Pg["Staging PostgreSQL container"]
  Cloud --> Pg
  Cloud --> Files["Staging file volume"]
  Timer["Staging Team Folder and canonical sync worker"] --> App
  Timer --> Cloud
~~~

The staging Django and Nextcloud connections terminate at different databases and use different restricted roles inside the staging PostgreSQL container.

| Layer | Verified staging design | Isolation and operating consequence |
| --- | --- | --- |
| Ingress | Separate HTTPS virtual host on `staging.graviquest.com`. Public site at `/` and `/site`. Application and data listeners bind to loopback. | The host, proxy, disk and failure domain are shared. Resolve a staging route or certificate problem in the staging vhost. |
| Application | `gravitas-workspace-staging.service`, loopback port `18000`, dedicated Linux account, staging Django settings, release directories under `/opt/gravitas-workspace-staging/releases/`. | Uses stage-specific settings, session scope and data paths. The legacy staging backend and production Django serve other origins or paths. |
| Database | Dedicated PostgreSQL container at loopback `15432`. Django uses `gravitas_workspace_staging`; Nextcloud uses `workspace_staging_nextcloud`. | Independent databases and restricted roles. The standard stage switch checks migration compatibility without running migrations. |
| Files and SSO | Separate Nextcloud instance at loopback `18081`, reached through `/nextcloud`. It has its own file volume, database and staging-origin OIDC. | Team Folder ACLs, SSO, exact-file access and document revisions were tested. Use staging-only files and accounts. |
| Jobs and cache | Staging Team Folder and canonical synchronization worker uses a dedicated timer. The stage application uses process-local caching. | Production worker and cache topology differs. Always-on stage Redis and cross-worker locking parity remain open. |
| State and recovery | Staging app and Nextcloud data under `/var/lib/gravitas-workspace-staging`. Host lock serializes the managed stage switch. | The shared QA dataset persists across deploy and rollback. A prior recovery rehearsal restored both stage databases into an isolated disposable container and checked the Nextcloud file archive. [Recovery evidence](https://github.com/hsdarestani/gravitas/actions/runs/45972249508) |

Shared-host resource ceilings reduce contention. They do not give staging independent availability. Treat the stage as a shared, capacity-limited environment. Dedicated service configuration for Discourse and Tutor exists under `ops/staging/services`. Their deployment, resource sizing and integration acceptance belong to a separate infrastructure effort.

## Access and change control

~~~mermaid
flowchart TD
  PR["Pull request to staging control branch"] --> Gate["Exact-commit CI and staging policy checks"]
  Gate --> Owner["Manual approval by staging owner"]
  Gate --> Window["Infrastructure operator opens one QA release window"]
  Owner --> SSH["Restricted staging SSH command"]
  Window --> SSH
  SSH --> Smoke["Revision check and staging health smoke"]
  Smoke --> Close["Switch consumes release window"]
~~~

| Authority | Access |
| --- | --- |
| Public visitor | Public staging website and public health routes. Authenticated Workspace and Release Center APIs enforce their access rules. |
| Named staging user | Application rights scoped by Core membership, project visibility or Research access. Nextcloud access follows staging ACLs and staging SSO. |
| Core owner | Team membership and role administration. App permissions do not grant infrastructure or GitHub deployment authority. |
| GitHub deployment reviewer | `hsdarestani` is the sole required reviewer of `workspace-staging` and may approve a run they initiated. Administrator bypass is disabled. |
| Actions runner | The enrolled `gq-stage-deploy` SSH identity validates the pinned server host key and invokes the forced staging command. It accepts `inspect`, `deploy` and `rollback`; it cannot open the QA window. |
| Infrastructure operator | Authorized host administration, QA release window ownership and infrastructure recovery. Record administrative actions against the existing task. |

The [staging ruleset](https://github.com/hsdarestani/gravitas/rules/28256776) applies only to `ops/staging-release-control`. It requires pull requests, protects against branch deletion and non-fast-forward updates, and has an empty bypass list. Required PR reviews are **0** for this single-owner workflow. `workspace-staging` permits that branch only, with zero tags. PR branch governance, GitHub release approval, and in-app Release Center review are separate controls. [Environment configuration](https://github.com/hsdarestani/gravitas/settings/environments/28672122280/edit)

GitHub stores the restricted SSH identity, endpoint and host-key pin as staging environment secrets. A separate staging smoke account is used for authenticated checks. The operator key passed a managed connection test after enrollment. Use authorized credential storage and access channels. [SSH inspection](https://github.com/hsdarestani/gravitas/actions/runs/46262742139)

## Capability and verification matrix

| Capability | Operational status and boundary |
| --- | --- |
| Public staging, application and isolation | **Verified live** for the deployed routes, HTTPS, Django/DB health, Nextcloud status and authenticated smoke checks. [Managed inspection](https://github.com/hsdarestani/gravitas/actions/runs/46262742139) |
| Workspace V2 | **Verified live for selected paths.** Core owner/member and Research-only access boundaries, canonical V1/V2 edits, assigned QA corrections, scheduling, Team Folder provisioning, file access and revisions. Populated-team and broader cross-device acceptance remain open. [Role and task evidence](https://github.com/hsdarestani/gravitas/actions/runs/45860090114) · [File and project evidence](https://github.com/hsdarestani/gravitas/actions/runs/45875356292) |
| Release Center and Visual Editor | **Verified live for selected browser paths.** Named-owner access, page editing entry point, field selection, undo and mobile preview, with anonymous API denial. Independent full-team review, real production dispatch and production content readback are outside this evidence. [Activation](https://github.com/hsdarestani/gravitas/actions/runs/46040962905) · [Browser QA](https://github.com/hsdarestani/gravitas/actions/runs/46041209539) |
| CMS, Labs and native learning | **Partially verified.** Synthetic Topic publication and Lab publication/restore, plus native learning enrollment and progress persistence, have targeted staging evidence. Recheck live course archive behavior before relying on it. Essay revision and broader authoring parity remain open. [CMS and Lab](https://github.com/hsdarestani/gravitas/actions/runs/45973136886) · [Native learning](https://github.com/hsdarestani/gravitas/actions/runs/45974090406) |
| Managed application deployment and rollback | **Verified live for code-identical revisions.** Exact-commit checks, manual approval, restricted SSH, version switch, rollback and release window closure completed. Changes to dependencies or database schema require separate acceptance. |
| Background services and recovery | **Partial.** Staging worker and app health are operational. Redis was tested in a disposable container. Independent off-host backups, continuous service alerting and full-stack disaster recovery remain open. [Redis rehearsal](https://github.com/hsdarestani/gravitas/actions/runs/45998542444) |
| Heavy and external integrations | **Pending full parity.** Isolated Discourse, Tutor/Open edX, S3/IAM, live Pulsar providers, payment sandbox, external notification delivery and broader integration testing need independent stage credentials and acceptance. Staging mail is captured in process. Public staging pages or mocks are not evidence of live upstream integration. |
| Production integration | **Separate and pending cutover.** The stage rehearsal did not exercise the proposed protected production release flow or production rollback. Production workflow consolidation, secret scope migration and promotion of identical packaged artifacts remain open. |

## Evidence and maintenance

Pin evidence to a run and the exact application revision it exercised. The workflow’s own control commit and the deployed application commit are different identifiers. For the current live revision and health, use the managed read-only inspection and authenticated staging release metadata. When the team changes environment policy, service topology or release behavior, update this architecture and the relevant guide together.
