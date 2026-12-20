# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Non-negotiable brand and Lab scope (2026-10-28)

- **The canonical source of truth for all UI design is `brand.html`**, backed by `assets/gravitas.css` and `assets/site.css`. Before implementing or proposing a visual change, read the brand book and reuse its tokens, typography, theme rules, layout, button shapes, logo art and components. Do not create a competing visual language or hard-code a decorative palette.
- Brand palette: Cosmos Blue `#003049`, White Tint `#f1efec`, Sisal `#d4c9be`, Royal Black `#030303`; derive components from semantic `--g-*` tokens, including light theme. Interface typography is DM Sans, long-form reading Literata, data/code DM Mono in the defined limited roles. Use supplied logos, never redraw them.
- The **Lab** is a topic-agnostic GraviQuest space, **not** a synonym for AI in Research. **AI in Research** is one Topic that may have contextual Lab experiences, alongside other Topics. The specific Lab concept, connections to Topics, learning goals and experiments are **not yet approved**. The earlier planetary orbit example was illustrative only, not a product requirement. Do not introduce unapproved experiences, sample experiments or model selection.
- `lab.html` is a **generic landing** (since 2026-11-02, at the user's request; it was header-only before), built like Topics and Learn: the shared hero with a decorative figure (`assets/lab-hero.js`), then the list and nothing else. Published Labs reach the page only through the registry (`lab-studio.js` filling `#lab-experiences`). Since 2026-11-17 an "under construction" card sits between hero and list, the same one as the landing's Lab chapter: one Lab by title (from the registry via `landing.js`, `[data-lab-title]`), Open This Lab disabled, and the three steps saying what a Lab is. learn.html carries the landing's Learn card the same way, with the course-interest form. Do not hard-code experiment cards, sample experiments or simulation assets into it until the product design is explicitly agreed.

## What this repository is

The GraviQuest site (`graviquest.com`): a static public frontend, a signed-in
workspace built as ES modules, and a Django backend under `backend/`. Deployed
by SSH/rsync to a Strato VPS via `.github/workflows/deploy.yml`. Follow the
[Development and Release Guide](docs/development-and-release-workflow.md) for
shared staging, tracking, QA, production approval and rollback. Check the
[staging architecture](docs/staging-architecture.md) and [feature parity matrix](docs/staging-feature-parity.md)
before starting subsystem integration QA. See [Release Center](docs/release-center.md) and [Visual Editor](docs/visual-editor.md) for their permission, preview and publication boundaries. Follow the exact SHA gate and the QA owner’s staging hold before switching revisions.

**There is no build step and no package manager.** No `package.json`, no
bundler, no CSS preprocessor. HTML files load `assets/*.css` and `assets/*.js`
directly; the workspace loads `assets/ws/*.js` as native ES modules. Never
introduce a dependency, a transpile step or a framework — a file must run in the
browser exactly as it sits on disk.

## Commands

Backend tests (Django's own runner, SQLite via `test_settings`):

```powershell
cd backend
$env:DJANGO_SETTINGS_MODULE = 'gravitas_backend.test_settings'
python -m django test core                       # everything
python -m django test core.test_space_v1         # one module
python -m django test core.test_space_v1.SpaceFilesystemTests.test_nested_categories_keep_parent_paths
python -m django makemigrations core --check --dry-run
python -m django check
```

Frontend syntax gate and Node tests (what `deploy.yml` runs before it ships;
plain `node --check` misparses ES modules as CommonJS):

```bash
for m in assets/lab-bridge.js assets/lab-studio.js assets/science-evidence-engine.js \
         assets/science-evidence-ui.js assets/science-pulsar-guide.js assets/ws/*.js; do
  node --input-type=module --check < "$m"
done
node --check assets/site.js assets/hero.js assets/production-bridge.js
node --test tests/science-evidence.test.cjs tests/science-evidence-integration.test.cjs \
  tests/science-universe-original.test.cjs tests/science-pulsar-scenarios.test.cjs
```

`scripts/test-*.cjs|mjs` are standalone Node checks run by the area workflows
(e.g. `node scripts/test-lab-studio.cjs`); the `*-browser.cjs` ones need a
Playwright install that the workflow does into `$RUNNER_TEMP`, never into the
repo. `scripts/education/package.json` exists only for those tests.

Bumping a `?v=` token: about seventeen `backend/core/test_*.py` files pin exact
tokens from the HTML, and `test_every_workspace_asset_carries_one_release_token`
requires every `/assets/ws/*` link and `./ws-*.js?v=` import to share **one**
token. Bump the whole workspace release at once and update the pins in the same
commit (`grep -rn '?v=' backend/core/test_*.py`), or `django test core` fails
and takes the deploy with it.

Local preview, serving this working tree with the production nginx routing and
proxying `/api/`, `/admin/`, `/content/` to a real backend:

```bash
node scripts/preview-server.mjs                          # proxies to production
node scripts/preview-server.mjs --api http://127.0.0.1:8000
node scripts/preview-server.mjs --api off                # static only
```

Frontend/backend contract check (textual, no DB, no network) — fails on a UI
call to an unregistered route:

```bash
node scripts/check-api-coverage.mjs            # --strict also fails on orphan routes
```

`scripts/audit-live-content.js` is not a CLI script. Paste it into the browser
console on `/workspace.html` while signed in to see which routes actually hold
rows. `scripts/probe-avatar-save.js` is pasted the same way and walks the size
of a profile-picture PATCH upwards to find where the serving chain starts
returning 502; unlike the audit, it writes, and restores the original picture
when it finishes.

Seed or remove the private workspace demo for an existing account:

```bash
cd backend && DJANGO_SETTINGS_MODULE=gravitas_backend.settings \
  python -m django seed_workspace_demo --user researcher@example.com [--remove]
```

## Backend architecture

Single Django app, `backend/core/`, no DRF — views are plain functions returning
`JsonResponse`, registered in two URLconfs:

- `backend/gravitas_backend/urls.py` registers OIDC, AI, `space/*` and a few
  canonical wrappers **before** `path('api/', include('core.urls'))`, so those
  deliberately shadow same-named legacy routes in `core/urls.py`. Reading only
  one of the two files gives a wrong picture of what is live.
- `core/urls.py` calls `install_runtime()` from `platform_runtime_v3` at import
  time, before the V2 modules import their workspace helper. Order matters here.

The domain is layered rather than flat, and the layer names carry meaning:

| Layer | Modules | Purpose |
|---|---|---|
| Content | `models.py`, `content_api.py`, `reader_library.py` | public site: articles, comments, newsletter, the reader's saved items |
| Platform | `platform_models.py`, `platform_api.py`, `platform_runtime_v3.py` | organizations, workspaces, researchers, projects |
| Operating | `operating_models.py`, `operating_api*.py`, `roadmap_*.py` | Objective → Key Result → Initiative → Task, documented in `docs/operating-workspace.md` |
| Space | `space_*.py` | the page/file tree |
| Nextcloud | `nextcloud_*.py`, `oidc_provider.py`, `cloud.py` | external storage plus the OIDC provider Nextcloud signs in against |

`platform_access.py` is the single authorization surface: `ROLE_RANK`,
`TARGET_MODELS` and `can_view`. Access decisions belong there, not in views.

Two workspace purposes exist server-side: **Core** (explicit internal
membership) and **Research** (per-project/object ACL). The frontend hides
entries the reader cannot open, but the check is always the server's.

## Frontend architecture

Public pages are standalone HTML sharing `assets/gravitas.css` (the brand design
system, treated as unchanged) plus `site.css`/`hero.css`. `README.md` documents
the editorial decisions behind them — the dossier as the unit, the depth switch,
the seven layers — and is worth reading before restructuring a page.

The workspace is `workspace.html` plus `assets/ws/`:

```
ws-app.js        shell: router, panes, index tree, editor, dock
ws-nav.js        the three workspaces (Core, Research, Knowledge) and their sections
ws-platform.js   platform API — no fallback, by design
ws-api.js        page store — localStorage fallback, by design
ws-views.js      screens over platform data
ws-core-assets.js / ws-kms.js / ws-kms-views.js   Core assets and the Knowledge workspace
ws-library.js    what the reader kept from the public site (see `docs/reader-library.md`)
ws-home.js       dashboard (Home and each workspace Overview are one screen)
ws-palette.js · ws-ai.js · ws-settings.js · ws-seed.js
```

Rendering is direct DOM work. The discipline that makes that survivable: **every
view owns one container and redraws it whole from state.**

The two data layers differ on purpose and the difference is load-bearing.
`ws-platform.js` hits registered routes and, on failure, renders what failed
plus a retry — never invented data, because a fabricated Core dashboard is a
false report on a real team's work. `ws-api.js` hits `/api/platform/space/…`,
which `space_api.py` implements but is registered only in the project URLconf,
and falls back to a real `localStorage` store while saying so in the status bar;
`adopt()` lifts local pages to the account once the routes answer. There is
deliberately no local task store.

Icons come from `assets/gravitas-icons.js`. Theme is set inline in `<head>`
before first paint to avoid a wrong-theme frame.

## Labs and Pulsar

Labs are authored in the workspace (`/workspace/core/admin/labs`, `ws-lab-studio.js`)
and stored server-side with revision history; publishing snapshots a draft into
separate published fields, so editing never changes live code until the next
explicit Publish. `docs/LAB_STUDIO_CONTRACT.md` is the contract. At runtime
`assets/lab-studio.js` renders the registry into `#lab-experiences` and runs each
Lab's own code in an **opaque-origin iframe**; the server injects
`assets/lab-bridge.js`, through which the simulator talks to the page only with
`graviquest.lab.v1` messages (`GraviLab.register/emit/onControl…`). The shell
accepts messages only from that iframe and keeps only numeric metrics.

**Pulsar** is the AI guide (mascot and assistant): `assets/chat.js` on public
pages, a sidecar inside Labs, and a Discourse initializer in the Forum. It is
given only published teaching context and bounded reported values, and is
rate-limited server-side.

Two Lab sources live outside the Studio:
- `lab-sources/science-universe/` is rsynced to the backend by `deploy.yml` and
  loaded from its `manifest.json`; deploy compares it with an approved revision,
  and `science-universe-*` workflows gate it (`docs/SCIENCE_UNIVERSE_LAB01.md`).
- `lab-protein-stability.html` / `lab-prompt-bias.html` are static Topic 01 Lab
  pages on `assets/labs/`, gated by `topic-01-labs-validation.yml`.

## The Forum (Discourse)

"The Forum" is a stock Discourse install at `forum.graviquest.com`; this repo
holds only its theme (`discourse/theme/`: SCSS, `head_tag.html`, `.gjs`
components, api-initializers) and its ops (`ops/discourse/`, room list in
`backend/core/forum_rooms.json`). The theme does **not** ship with `deploy.yml`:
`forum-theme.yml` deploys it only from a `feat/discourse-*` branch whose head
commit message contains `[deploy-forum-theme]` (or by manual dispatch). It
assembles the theme, applies it in the container, checks three browsers and
rolls back if they fail.

Preview CSS changes locally before deploying:

```bash
node scripts/forum-preview.mjs        # http://127.0.0.1:4420, the live forum with this checkout's CSS
```

It swaps only the compiled stylesheets and shows signed-out pages only. Changes to
`.gjs` or `head_tag.html` are imitated by `scripts/forum-preview-shim.js`, which
has to be kept in step with the theme by hand.

## This repository is the frontend source

It was not always. The public HTML and `assets/**` used to be mirrored in from
`desdevrad`/`kiaa-raad/gravitasplus` by scheduled workflows that re-copied a
`CANONICAL_VISUAL_CORE` list unconditionally, so a hand edit to `index.html` or
`assets/site.css` was silently reverted within fifteen minutes. That is gone:
the sync workflows, the `.upstream-gravitasplus` revision marker and the
`assets/upstream-*.css` CDN parity layer have all been deleted. Edit the real
file. Nothing overwrites it.

Two leftovers of that arrangement are harmless and deliberately left alone:

- Stylesheet and script URLs carry a `?v=up-f706806e3a02-…` query string. It is
  now just a cache-busting version token that happens to name the last upstream
  revision. Bump it as one string across the HTML when a shared asset changes.
- `assets/production-bridge.js`, `assets/production-overrides.css` and
  `assets/production-cleanup.js` exist because the sync could not touch them.
  They are still the right home for what they hold — prototype forms wired to
  real Django calls, production-only style corrections, prototype copy removed
  at runtime — but they are no longer a way of hiding an edit from a mirror.

## Conventions

- Module headers in `assets/ws/` and `scripts/` are long prose comments
  explaining *why* a design was chosen and what failed before. Match that
  register when adding a module; keep the reasoning, not just the what.
- Never render a value the backend does not have. The dashboard shows status
  and deadline rather than a progress bar because the project payload carries no
  percentage. A screen that does not know yet shows loading, never failure.
- The workspace makes exactly one request outside Gravitas: Open-Meteo for
  weather, keyless, city coordinates only, switchable off, silent on failure.
- Migrations are checked in CI with `makemigrations --check`; a model change
  without its migration fails the deploy.
- No `MEDIA_ROOT`, no `FileField`, no Pillow in this deployment. The researcher
  avatar is a `TextField` holding a data URI, cropped and resized client-side
  to 256px.
- Beyond the deploy workflow there are about sixty validation, E2E and ops
  workflows in `.github/workflows/` (space, roadmap/OKR, initiative planner,
  Lab Studio, Pulsar, Forum, education, Nextcloud SSO, demo readiness,
  production E2E). When touching one of those areas, check its workflow for its
  path triggers and the exact test module it gates on. Some are one-off
  production operations (provision, purge, repair) run by manual dispatch, not
  checks.
- Long-form design and operations notes live in `docs/` (operating workspace,
  reader library, Lab Studio contract, Discourse community, launch checklist).

Before code, test, migration or workflow changes, read [docs/CI_FAILURES.md](docs/CI_FAILURES.md) for the living CI failure playbook and update it with the verified cause, correction and prevention when a relevant red workflow is found. See [AGENTS.md](AGENTS.md) for cross-agent guidance.
