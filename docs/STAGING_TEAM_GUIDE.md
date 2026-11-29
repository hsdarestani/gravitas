# GraviQuest Staging Team Guide

Team handover · 29 November 2026

[Architecture and capability status](STAGING_ARCHITECTURE.md) · [Development and release workflow](DEVELOPMENT_AND_RELEASE_WORKFLOW.md)

## Start here

| Task | Where to go | Access |
| --- | --- | --- |
| Check the public experience | [Staging website](https://staging.graviquest.com/) | Public |
| Sign in for QA | [Staging login](https://staging.graviquest.com/login) | Named staging account |
| Work with projects, tasks and workflows | [Workspace V2](https://staging.graviquest.com/workspace-v2) | Eligible staging Core member or owner |
| Check shared records in the existing interface | [Workspace](https://staging.graviquest.com/workspace) | Access depends on the area and record |
| Add or manage team members | [Core → Team](https://staging.graviquest.com/workspace/core/team) | Authorized staging Core owner |
| Register or review a tracked change | [Release Center](https://staging.graviquest.com/workspace/core/releases) | Appropriate staging Release Center permission |
| Propose an approved public-page field change | [Visual Editor](https://staging.graviquest.com/workspace/core/visual-editor) | Authorized staging author |
| Check infrastructure | [Application health](https://staging.graviquest.com/api/health/) · [Nextcloud status](https://staging.graviquest.com/nextcloud/status.php) | Public health endpoints |

The verified handover revision is `6337c23`. Confirm the running revision before every QA iteration. Record the exact full SHA from the [authenticated staging release endpoint](https://staging.graviquest.com/api/staging/release/) or ask the release operator for the managed workflow evidence.

## Get access and onboard a teammate

1. Ask the staging Core owner for the product area and minimum role needed. Use a named staging account and an approved credential channel. Public self-signup is disabled on this origin.
2. The owner opens **Core → Team → Add member**, assigns the role, sets a staging-only temporary password where applicable, and clears **Send password setup email**. Standard staging email is captured rather than delivered to external recipients. Share initial access through the team’s approved password manager.
3. Sign in on the staging hostname using a separate browser profile. Confirm the right area opens and that an unrelated private task or file stays inaccessible. Use separate profiles for each assigned QA role.
4. For access changes, return to Core Team, apply the least-privilege role, and verify the result in a fresh session. Deactivate obsolete access through the owner. Keep persistent QA accounts and history unless the owner has approved a specific cleanup.

| Role or permission | What to test |
| --- | --- |
| Core owner | Team enrollment and role scope, authorized Core surfaces, and assigned app permissions. |
| Core member | Allowed project and task operations, denial of owner-only controls, and denial of unrelated private records. |
| Research-only | Assigned Research access and denial of Workspace V2 or protected attachments where the role lacks access. |
| Release Center author | Register a development change, save a visual revision, submit it, and draft a restoration. Permission is `core.author_release_change`. |
| Release Center reviewer | Record QA evidence, review exact revisions and request changes or approve. Permission is `core.review_release_change`. Authors cannot review their own proposals in the app. |
| Release Center rehearsal manager | Apply an approved visual revision to the isolated preview through `core.rehearse_release_change`. |
| GitHub staging deployment owner | Manually approves the managed deployment job. This is separate from app roles and release proposal review. |

Direct **Admin → People** onboarding inside Workspace V2 is a candidate workflow in [PR #410](https://github.com/hsdarestani/gravitas/pull/410). Use Core Team as the handover procedure until the direct V2 flow is accepted on the live revision.

## Workspace V2

Start with a synthetic project and a synthetic task with a named owner, definition of done, and due date or cycle. Keep the project ID and task ID in the QA record.

- Open the same task in Workspace and Workspace V2. Verify that an edit in one appears after refresh in the other with the same ID and history. Check private tasks and attachments with a denied user.
- Use Stages and template revisions to test repeated work. Instantiate a project from an earlier pinned template revision. Verify dependencies, nested handoffs and the required reviewer before closing the test.
- In Workflow & QA, submit a test case, request corrections with the assigned reviewer, resubmit as a new numbered iteration, and verify the shared history and Final Approval eligibility. Confirm an unassigned reviewer cannot approve.
- Open **Project files in Nextcloud**. Give the staging worker time to provision the Team Folder, then upload a harmless file. Verify exact-file SSO, current and prior file revisions, and denial for an unrelated user. Record provisioning failures before retrying.
- Use populated staging projects for broader acceptance of OKRs, roadmap, meetings, notebooks, reports and collaborative edits. Earlier QA covered selected paths. Complete the team’s own role and device matrix before claiming full coverage. [Workspace staging role QA](https://github.com/hsdarestani/gravitas/actions/runs/45860090114) · [Native file and scheduling QA](https://github.com/hsdarestani/gravitas/actions/runs/45860694186)

## Release Center and Visual Editor

**Development changes.** In Release Center, register the existing task ID, PR number and exact proposed Git SHA. Include the previous SHA when useful. Submit the proposal. The app’s reviewer workflow covers validation, QA evidence, review and approval or corrections. The development **Ready for QA** transition checks a successful same-repository Platform CI run for the exact proposed SHA. A revised proposal gets a new revision and clears prior approval.

**Visual changes.** From an eligible staging page, use **Edit Page**, or open Visual Editor directly. Select an element or a field in the inspector. Make a synthetic change, check undo and redo, and preview at wide and mobile widths. Compare before/after values. Save a draft or use **Save and submit**. Saving creates a tracked revision. Public content stays unchanged until a separately authorized publication path applies a release.

| Page or surface | Supported workflow |
| --- | --- |
| Homepage | Page title, search description, heading, hero summary, Topics button label and an allowlisted internal link, and a hero spacing preset. |
| Topics index, Lab index, Education, About | Page title, search description and main heading. |
| Individual Topics and Essays | Canonical CMS and Nextcloud sources. Use existing publication and version history workflows. |
| Labs and courses | Lab Studio and the relevant learning authoring area. |
| Layout, components, navigation, footer, media, Open Graph and theme system | Register a development change linked to the existing task. The Visual Editor does not provide general layout editing or media promotion. |

For an isolated content rehearsal, an independent app reviewer approves the current revision. A staging rehearsal manager uses **Publish to isolated preview**, verifies the authenticated readback, and records the outcome. To revert, use **Draft a restoration** and run it through the same review and isolated publication steps. If the app reports `visual_base_conflict`, capture the affected fields and create a fresh proposal from the current target. The live browser run verified selected editing and authorization surfaces. The isolated publication workflow is a separate test and does not publish to the public staging or production site. [Live browser evidence](https://github.com/hsdarestani/gravitas/actions/runs/46041209539) · [Isolated rehearsal PR](https://github.com/hsdarestani/gravitas/pull/412)

## QA procedure

1. **Reserve the shared stage.** Record QA owner, scope, active SHA, deadline, fixture names and the next requested slot in the existing task. For Workspace V2, use Development task **#1167** and the existing milestone records. Ask the operator before switching the active revision.
2. **Establish the baseline.** Verify health, Nextcloud status and the exact revision. Check the relevant page as a named user and as an anonymous or denied role when the case involves permissions.
3. **Run numbered cases.** Cover the supported desktop and mobile widths, keyboard and touch where relevant, light/dark where available, persistence after reload, permission edges, and service boundaries. Record skipped or mocked dependencies explicitly. Use synthetic people, records and files.
4. **Retest corrections.** Keep the failed case and attach the correction PR. Create a new numbered QA iteration when the tested SHA changes. Verify the exact same issue and relevant adjacent behavior.
5. **Close the QA iteration.** Record passed, failed, blocked and untested areas. Identify the reviewer, outstanding defects and eligibility for the next step. Release the staging slot explicitly when the team has finished. GitHub staging deployment approval authorizes a stage operation. Product and production sign-off are independent.

### Bug report template

~~~text
Title:
Existing development task or issue:
QA iteration and case:
Environment, exact app SHA, URL:
Staging role, browser/OS, device and viewport:
Synthetic fixture or record ID:
Steps to reproduce:
Expected result:
Actual result, error and frequency:
Impact, severity and workaround:
Evidence link, timestamp and timezone:
Related PR, Actions run or request ID:
Retest result and SHA:
~~~

File regressions on the existing development task where possible. Otherwise open a scoped issue and link it back. Attach sanitized screenshots or logs in the approved team location. Keep passwords, session tokens, private records and personal data out of GitHub issues and Actions logs. For access-control or data-isolation failures, stop that test and notify the owner privately with redacted evidence.

## Known gaps

The handover includes verified operational staging and selected product paths. Larger team dataset acceptance, direct V2 onboarding, broader visual fields, authored release scheduling, production deployment or publication from Release Center, and external provider parity remain open. For course archive QA, recheck the live behavior and retain the fixture for investigation if the revision reappears. The current stage is shared with other QA. Keep fixtures within the designated scope and preserve existing accounts and records.
