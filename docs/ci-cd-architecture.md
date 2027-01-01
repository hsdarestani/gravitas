# GraviQuest CI/CD architecture recovery

Updated 2027-01-01 on branch `codex/ci-cd-recovery-lms-staging-20270101`.

## Observed root causes

The GitHub Actions history was inspected from the repository Actions API. A successful `Deploy Gravitas to Strato` run at `2027-01-01T00:03:47Z` created a fan-out of deployment subscribers. The same event created runs for Science Universe publication `#197`, Open Tasks export `#851`, production and browser E2E, SEO verification, roadmap repair, task consolidation and other operational jobs. Several were pending at the same time.

The following design choices caused unnecessary serialization.

- `openedx-readiness.yml` placed a read-only SSH capacity inspection in the `gravitas-production` concurrency group and required the production environment. It therefore waited behind production mutations and unrelated one-time operations.
- Historical one-time workflows subscribed to `workflow_run` from deployment or acceptance workflows. A normal successful deployment repeatedly requested them even after their one-time work had already been completed or intentionally held.
- Those subscribers commonly used the `gravitas-production` group with `queue: max`, so independent exports, diagnostics and historical operations occupied the same queue as deployments.
- Scheduled monitors remain read-only and do not use the production mutation lock. They were not changed in this recovery.

## Corrections in this branch

- Open edX Readiness is manual-only. Its read-only job now uses `gravitas-readonly-diagnostics` with `cancel-in-progress: false`. It retains the protected environment and SSH secret boundary.
- The historical Science Universe publication and Open Tasks export are manual-only.
- The following historical or explicit operations no longer subscribe to deployment or acceptance `workflow_run` events: GRV-000208 recovery, production E2E cleanup, Content Proxy activation, Forum Pulsar provisioning, Kiarash Core provisioning, public Pulsar live acceptance, roadmap repair, reviewed task consolidation and Team Folder migration.
- Manual-only workflows now use the current dispatch commit (`github.sha`) instead of an absent upstream workflow payload.
- Genuine automated verification remains event-driven. Production E2E, authentication E2E, CMS E2E, Workspace E2E, SEO verification and the explicitly opted-in operational acceptance chain remain available for their existing release gates.
- No active workflow was cancelled. No `cancel-in-progress: true` was added to a deployment or infrastructure lock.

## Trigger and lock matrix

| Class | Trigger | Concurrency | Approval / secrets | Rule |
| --- | --- | --- | --- | --- |
| Application CI | pull request and relevant main push | workflow-specific CI group | none | Path-scoped tests only |
| Production deploy | main push or explicit dispatch | `gravitas-production` | `workspace-production` | Sole application mutation path |
| Staging deploy | explicit dispatch | `gravitas-workspace-staging` | staging environment | Isolated staging mutation |
| Read-only diagnostics | explicit dispatch | `gravitas-readonly-diagnostics` | protected read-only job environment | Never wait behind mutation locks |
| Historical publication / migration | explicit dispatch | operation-specific group or production lock where it mutates production | required production approval | No automatic replay after deploy |
| Release verification | intentional `workflow_run` subscribers | existing production lock when they can inspect or mutate shared state | existing environment protection | Only genuine automated verification remains |
| Scheduled monitors | schedule | no production mutation lock | read-only | Health signals only |

## Operational rules

A workflow that changes shared production state keeps the production lock and environment protection. A workflow that only measures capacity, validates source, or runs isolated tests must use an independent group. One-time work must be dispatched explicitly and must not be reintroduced as a deployment subscriber. Changes to these rules require a focused pull request and validation of both positive and negative trigger cases.

## Validation performed

- All 100 workflow YAML files parse successfully with PyYAML.
- The branch contains no application feature changes.
- No production or staging workflow was triggered by this branch.
- The next validation step is the focused CI/CD architecture test on this branch. After it is triggered, the direct Actions URL will be provided and no polling will occur.
