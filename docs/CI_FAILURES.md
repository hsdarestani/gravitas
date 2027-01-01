# Workspace Reliability

## PR #960 · [run 53182273963](https://github.com/hsdarestani/gravitas/actions/runs/53182273963)

The browser job reached the legacy Core redirect and timed out at workspace-browser.mjs line 133 waiting for the Studio heading. The Git blob at ad98cbd was invalid JavaScript. Commit 9e4a24d introduced a tool output header and a truncation marker between cardCue and the profile editor. Restore the intact span from 1ef338f5 and reconcile later changes on both sides. The browser job now checks module syntax before launching Chromium. Keep the real browser checks, including reload, Platform Admin, import and Replace.

The earlier configuration traceback came from the asynchronous project save signal while seeding the isolated SQLite fixture. Intercept only its external Space enqueue during fixture creation and assert the save hook ran for a new project. No change to deployment credentials, runtime signals or Talk authentication.

Before publishing large files, compare git hash-object against the GitHub blob SHA and run node --input-type=module --check on the entry file via stdin. Never write abbreviated tool output into source. Local module parsing and a Node smoke test with a simulated DOM passed. Verified by [Workspace Reliability 53185252794](https://github.com/hsdarestani/gravitas/actions/runs/53185252794) on cb92b506. The separate public regression WebKit install was cancelled in [53185252818](https://github.com/hsdarestani/gravitas/actions/runs/53185252818). Require a complete matrix before staging.


The subsequent b40bb330 checkpoint passed [Workspace Reliability](https://github.com/hsdarestani/gravitas/actions/runs/53187958560) and [public browser regression](https://github.com/hsdarestani/gravitas/actions/runs/53187958523). The earlier cancellation no longer requires a rerun. Keep both gates on the deployment candidate.
