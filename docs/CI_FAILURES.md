# Workspace Reliability

## PR #960 · [run 53182273963](https://github.com/hsdarestani/gravitas/actions/runs/53182273963)

The browser job reached the legacy Core redirect and timed out at workspace-browser.mjs line 133 waiting for the Studio heading. The Git blob at ad98cbd was invalid JavaScript. Commit 9e4a24d introduced a tool output header and a truncation marker between cardCue and the profile editor. Restore the intact span from 1ef338f5 and reconcile later changes on both sides. The browser job now checks module syntax before launching Chromium. Keep the real browser checks, including reload, Platform Admin, import and Replace.

The earlier configuration traceback came from the asynchronous project save signal while seeding the isolated SQLite fixture. Intercept only its external Space enqueue during fixture creation and assert the save hook ran for a new project. No change to deployment credentials, runtime signals or Talk authentication.

Before publishing large files, compare git hash-object against the GitHub blob SHA and run node --input-type=module --check on the entry file via stdin. Never write abbreviated tool output into source. Local module parsing and a Node smoke test with a simulated DOM passed. Verified by [Workspace Reliability 53185252794](https://github.com/hsdarestani/gravitas/actions/runs/53185252794) on cb92b506. The separate public regression WebKit install was cancelled in [53185252818](https://github.com/hsdarestani/gravitas/actions/runs/53185252818). Require a complete matrix before staging.


The subsequent b40bb330 checkpoint passed [Workspace Reliability](https://github.com/hsdarestani/gravitas/actions/runs/53187958560) and [public browser regression](https://github.com/hsdarestani/gravitas/actions/runs/53187958523). The earlier cancellation no longer requires a rerun. Keep both gates on the deployment candidate.

## PR #960 · Staging migration graph at 0ea694de

[Platform CI](https://github.com/hsdarestani/gravitas/actions/runs/53201681368), [Fast Task Write](https://github.com/hsdarestani/gravitas/actions/runs/53201681384) and [Demo Readiness](https://github.com/hsdarestani/gravitas/actions/runs/53201681454) reported the same core.test_idea_staging_graph assertion. The loader correctly found 0155_studio_shared_calendars while the contract still expected 0154_idea_bank_bidirectional_sync.

Keep the historical QA replacements, budget ordering and explicit non-replacement checks when adding a migration. Assert the new leaf extends the entire prior plan and check its actual operation. For 0155 this is one additive JSON field with independent empty lists. No historical migration or data operation changed. Local source inspection and Python compilation passed. Verify the graph with Django in all three workflows on the new revision.

## Staging Talk · [run 53317671372](https://github.com/hsdarestani/gravitas/actions/runs/53317671372/job/165119224757)

Both native QA identities and both Studio mailboxes passed. Studio returned 503 on start and the protected job disabled Talk. The log did not capture the upstream POST body. [Talk 24.0.11](https://github.com/nextcloud/spreed/blob/v24.0.11/lib/Controller/RoomController.php) returns 201 for a new direct room and 200 for an existing one. [Nextcloud 34 OCS v2](https://github.com/nextcloud/server/blob/v34.0.5/lib/private/AppFramework/OCS/V2Response.php) mirrors the Created status in the envelope. Studio accepted HTTP 201 but the shared parser rejected OCS 201.

A local start request with simulated HTTP/OCS 201 reproduced the 503 and returned 200 with both mapped participants after the fix. Keep coverage for first creation as well as existing rooms. Only opt in for Talk POSTs expecting creation and require HTTP 201, OCS 201 and status ok together. Before claiming live success, verify the upstream status and both directions of delivery and persisted read state through the protected Staging procedure.
