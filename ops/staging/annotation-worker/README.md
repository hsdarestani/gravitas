# Staging Annotation worker maintenance

The managed release and its fallback both restart gravitas-workspace-staging.
The worker uses PartOf to follow those restarts, After for ordering, and a
web service Wants link to pull it in even when inactive. The runner is the
one installed by services/forum-recovery.sh. It selects the source from
the web unit at every start. A prepared Python runtime can belong to a
different SHA. Never substitute the application SHA into every path.

Only the protected ops/staging-release-control branch can run maintenance.
The workflow is dormant until ops/staging/annotation-worker.request changes.
Use a single line containing inspect, apply or verify and pin the expected
revision in the workflow. The existing environment reviewer must attest
the operation, full SHA and run ID as checked by the workflow.
No maintenance request is included here. Mobile QA uses its own request
path ops/staging/annotation-mobile-qa.request and has no maintenance key.

Inspect records effective properties and process evidence. Apply repeats the
inspection under the deployment lock before any persistent changes. It
recognizes only the historical activation template or recovery template.
Unknown fragments, overrides, disabled units, pending reloads and mismatched
live web revisions stop the operation. Review such evidence separately.
Apply backs up the unit under /var/backups, installs the canonical runner
if absent, migrates the pinned unit, adds the Wants link and restarts only
the worker. On failed verification it restores the prior unit, dependency,
launcher presence and running/stopped state. A failed service may return
as stopped. No web restart, Forum API call or product change is requested.

For live acceptance record the verified PID, source and runtime. After the
next authorized managed deployment to a distinct revision, verify with
the new pin without applying again. Require the new web and worker cwd,
correct Python command, stable running PID and effective dependencies.
Repeat on the next authorized rollback. A successful browser test or
systemctl WorkingDirectory alone cannot establish this result.

Run python3 -m unittest -v in this directory. The lifecycle tests use
fixtures. The launcher test runs Bash against fake systemctl and Python.
