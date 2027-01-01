# Ahmad Work Studio V2 · PR #960

Continue on feature/ahmad-studio-v2 against release/consolidated-staging. No production changes. Keep the shared shell, independent Platform Admin, Workflow Replace and all existing integrations. Use the existing staging protection and QA process. Stop after starting each CI, deployment or remote acceptance run and report its SHA and URL.

## Meeting coordination and migration contract after 0ea694de

- [x] Prior calendar checkpoint passed [Workspace Reliability](https://github.com/hsdarestani/gravitas/actions/runs/53201681307) and [public browser regression](https://github.com/hsdarestani/gravitas/actions/runs/53201681269). The three failures at this SHA were the same migration leaf assertion. See CI_FAILURES.md for logs and the updated 0154 → 0155 contract.
- [x] C40, M083–084, M086 and M088 implementation follows the embedded meetStrip13, session13, meetingPick and meetingsPanel. Date and participant filtering, Agenda, Notes & decisions and Linked work now share the session. Task and project actions add a scoped reference to the existing agenda API, separate from follow-up projects. Shared agenda text avoids disclosing restricted titles. Decisions use the canonical meeting field with conflict detection.
- [x] Local Node fixture exercised seven dates, duration totals, participant and day filtering, agenda count, decisions, discussion and follow-up sections. Python projection fixture kept hidden references out of the viewer response without changing stored entries. JS syntax, Python compilation and diff checks passed.
- [ ] Verify CI including core.test_idea_staging_graph and the new test_discussion_links_and_decisions_preserve_meeting_records. On authenticated Staging verify mobile tabs, owner and participant views, inaccessible links, pinned notes, recurring session isolation, closure and reopening. No live acceptance recorded.
- [ ] Continue Talk attachments, drawings, work linking, search, replies, pagination and read behavior, then remaining workflow, planning, reporting and administration entries below. Keep acceptance evidence separate from implementation.

## Shared calendars after 3d830e08

- [x] Compared the supplied User Manual (141 procedure entries) and Change Report (60 entries) with the matrix. All indexed texts match after removing step numbering and formatting. This checks coverage of the source documents only.
- [x] C36, M101, M258 implementation follows the HTML import map's calEditor15, saveCal15 and data24. Admins can create, edit and delete named team calendars, combine five source types and add dated notes. WorkspaceProfile stores definitions via migration 0155. State filters references per viewer. Writes use the Studio admin gate, row lock and per-calendar revision. Deletion leaves linked records intact.
- [x] Local JS module syntax, Python compilation and diff checks passed. Node fixture selected one area, a team note and a dated calendar note and excluded the other project and private note.
- [ ] Check Studio Integration (test_shared_calendar_scope_and_concurrent_edit) and Workspace Reliability (390 and 1440 px creation, reload and edit). Django and Chromium were unavailable locally. No authenticated acceptance yet.
- [ ] Continue the open inventory below, including meeting tabs and linked work, Talk attachments and replies, handoffs, template authoring, OKRs and reporting. Compare remaining embedded HTML screens and controls. Before Staging, confirm the exact revision, full CI, active QA owner and hold status.

## Recovery checkpoint

- [x] Confirmed ad98cbd175f98aaaf794f628950620aa15ec6c7d as the starting head. Diagnosed [browser failure](https://github.com/hsdarestani/gravitas/actions/runs/53182273963) and recovered the missing entry-module span from 1ef338f5fb50caf22c31235c5e0d41169c013881. See CI_FAILURES.md.
- [x] Reconnected inbox filters, saved references, profile schedule and Talk UI to existing APIs. Moved photo validation back into the photo branch. Isolated the browser seed from remote Space provisioning.
- [x] Local Node smoke with a simulated DOM and empty state checked My work, Inbox, Team availability, Profile, Messages and Templates headings. No live evidence yet.
- [x] [Workspace Reliability](https://github.com/hsdarestani/gravitas/actions/runs/53185252794) passed on cb92b506. The separate [public regression](https://github.com/hsdarestani/gravitas/actions/runs/53185252818) completed Chromium and Firefox. WebKit was cancelled during dependency installation.
- [ ] Before deployment require the complete public browser matrix including WebKit and Workspace Reliability on the exact candidate. Check the new runs on explicit continuation. No rerun of the older head is needed.

## Canvas, tasks and reporting checkpoint after b40bb330

- [x] Previous head passed [Workspace Reliability](https://github.com/hsdarestani/gravitas/actions/runs/53187958560) and [public browser regression](https://github.com/hsdarestani/gravitas/actions/runs/53187958523). Do not rerun cb92b506. Verify both jobs again on the staging candidate.
- [x] C53, C56–58 implementation work includes the canvas selection menu, deadlines, grouping, atomic completion and the Studio clipboard. Copy remaps dependencies inside the selection. Cut preserves IDs and requires management of both projects. Cross-project moves with canonical storage, pending folders, linked content or external dependencies are deliberately rejected. Use copy for independent new work.
- [x] C59–60 added board links, contributor estimates and daily actual hours with per-person revision checks. Review controls are in Overview. C63 separates searchable workflows and presets and adds preset deletion.
- [x] C69–71 added graph modes, linked milestones, dependency lines, project spans, logged effort and completed work filters. C73, C75, C77 added report details, separate ACL-filtered archive insights, KPI and report display, project reopening, grouped admin navigation and team reports.
- [x] Local JS parsing, Python compilation and simulated DOM checks covered the three graph modes, four workload views, template tabs, team reports, effort totals and archive outcome filtering. Added Django coverage in test_studio_v9.py for time edits, links, dependency copy replay and rollback. Django and real browser results pending CI.
- [ ] Next verify clipboard, task APIs and report filters on real records. Continue C50–52 readiness and arrow handoffs, template authoring, review independence and manual overrides. Keep Replace and existing permission gates intact.
- [ ] C66–79 still require full monthly planning and OKR operations, archived graph and historical workload coverage, waiting-time history, daily collection controls, closeout prompts, task recovery, administration roles, reminders and visual and mobile acceptance. Check individual matrix entries below. These implementation notes do not mark live acceptance.

## Calendar and coordination implementation

- [x] M071–077, C38–39 implemented in workspace.js and studio-v9.css using the supplied availability layout. Weekly slots use 336 Saturday-first half hours in the profile's local zone. Existing Sunday-indexed single intervals remain readable. Organizer is included automatically. Meeting proposals open the existing Tehran-time editor for confirmation.
- [x] M094–100, C30–35 implemented for personal, team and project views. Selection prefills new task dates. Calendar reads existing permission-filtered records. Added Agenda, Daily load and grouped Timeline with 7/14/28 day windows.
- [x] Sessions default to the next seven days. Local Node fixture exercised DST transitions, legacy schedules, Maybe opt-in, missing meeting duration, organizer and participant conflicts, calendar scope and seven layouts. Added real browser checks for scope, zoom and schedule editing. Browser CI passed on b40bb330.
- [ ] Check live mobile layout, calendar task creation and persistence, schedule reload, recurring conflicts and multi-user behavior. The acceptance matrix below remains unchecked until verified.
- [ ] Complete admin-defined shared calendars (C36, M101, M258), meeting tabs and linked work, then workflow editor and handoffs. Preserve independent Platform Admin.
- [ ] Finish Talk attachments, drawings, work links, search, replies, pagination and synchronized delivery/read behavior. Validate one-to-one and group access using mapped identities. No standalone chat store or iframe.
- [ ] Deploy approved exact SHA to staging only. Record authenticated desktop and mobile results, screenshots, role checks and regression evidence here.

## Implementation inventory inherited from the earlier checkpoint

Prior changes exist for Idea and Content banks, My work, project controls, workflow transfer, sidebar and shortcuts, Explore, favorites, recents and linked personal checklists. Treat them as candidates for acceptance. The previous communication checkpoint lost source before publication. Verify all features below before marking them complete.

## Acceptance matrix

Each unchecked item needs implementation review and authenticated evidence. Check each procedure against the matching screen in GraviQuest-Workspace-Studio-V2 (2).html. Use both themes, pointer and touch layouts, keyboard interactions, mobile navigation, refresh persistence and permission-denied cases. The embedded modules and styles define interaction and layout only. Use real authorized records.


### Try one complete handoff

- [ ] M016 Open Inbox › Ready to start. Choose an assigned task and read its Definition of Done.
- [ ] M017 Check the project’s Flowchart for the next owner. Add the deliverable under Attachments, finish the checklist and use Mark done.
- [ ] M018 Return to the workflow. Verify the successor is ready, or open its remaining blockers. The project owner can review the result under KPIs & report.
- [ ] M020 This guide follows the standalone HTML prototype. It stores demo changes in the current browser. Switching demo teammates changes the view. It does not send messages to live accounts or establish production permissions. Keep a backup before clearing browser data.

### My work and navigation

- [ ] M025 Open My work. Board opens first. Check the upcoming meetings strip, then use Search My Work to enter a task, project or work-area name. Clear any project filter if a result is missing.
- [ ] M026 Choose Work areas to group assignments by their source. Use the status filter and sort by status, priority or estimated deadline. Use List for a simpler scan.
- [ ] M027 Switch to Plan for priorities, Insights for patterns or Showroom for a visual overview. In Focus, choose a ready task, set the minutes and press Start. Pause or reset as needed.
- [ ] M029 Use Ctrl+K to search the workspace. Select a result to open it. Use Explore to browse related work, then pin an item if you want it in Favorites & recent.
- [ ] M030 Drag the inner edge of the sidebar to resize it. Use the control next to the logo to collapse or restore it. On a small screen, use the menu button.
- [ ] M031 Board settings manages the arrangement of personal columns. An administrator viewing a teammate’s board must return to their own board before editing it.

### Checklist and personal notes

- [ ] M036 Open My work › My checklist. Choose Month, Week or Day. Move to the desired period with the arrows and enter a checklist item. A weekly item can stay at week level until you choose a day.
- [ ] M037 To keep a link to real work, right-click a task or sidebar project. Choose Add to my checklist, choose the period and save. Open the linked item from the list when you are ready.
- [ ] M038 Check off a personal item to update your list. To complete the shared task, open its task card and use Mark done.
- [ ] M040 Open Inbox. Use Assigned for ownership changes, Ready to start for actionable work, Completed for finished work and Notes & mentions for conversations.
- [ ] M041 Use Save on a notification. Find it again under Saved even after it leaves the regular 14-day feed. Remove it from Saved when you no longer need it.
- [ ] M042 Use Add to My notes to keep a personal copy. Open My work › My notes to review it. For a shared reply, use Notes on the original work item.

### Profile and preferences

- [ ] M048 Select Edit profile. Check your display name, @handle, role title, photo and time zone. Save the changes. If a handle is already taken, choose a unique one.
- [ ] M049 Use Overview to check your next work and recent activity. Open Availability to check your local schedule. Profile details and Reminders hold your personal settings.
- [ ] M050 Open Reminders. Review which alerts you receive and adjust the available switches. Set your collection time separately under Daily log.
- [ ] M052 Select a member’s name or avatar where it opens a profile. Check their local time, availability and recent completions before choosing Message or Find shared time.
- [ ] M053 On the workflow canvas, clicking the name inside a task circle opens that task. Use Team availability or the conversation header to open the person’s profile.
- [ ] M054 Your role title describes your job. Your access role controls which sections appear. Changing the title does not grant administrator permissions.

### Direct messages

- [ ] M059 Choose Received to see incoming messages or Unread to find those you have not opened. Chats groups the conversation history by person.
- [ ] M060 Select New message, choose a teammate and check the recipient and availability shown above the conversation. Write your message, then choose Send.
- [ ] M061 For a task handoff, right-click the task and choose Direct message. Choose the recipient and verify the linked task before sending.
- [ ] M063 Choose Link work to include a project or another available record. Select Attach for a file or Draw for a sketch. Remove a mistaken attachment before sending.
- [ ] M064 Use Reply on an individual message to keep the earlier statement visible. Use search within a conversation or return to Files & links to find shared work.
- [ ] M065 Save an important message for yourself. Open Saved to return to it. Check Sent for outgoing messages and the message label for its read state.
- [ ] M066 A link still respects project visibility. If a colleague cannot open it, check their access before sharing more details.

### Availability and meetings

- [ ] M071 Check your profile time zone first. Open My schedule, choose Available, Maybe, Busy or Unspecified, then click or drag across half-hour slots. Save the schedule.
- [ ] M072 Choose the viewing time zone and day above the team chart. The current-time marker helps compare local schedules. Hover over a legend item or focus it with the keyboard to isolate that status.
- [ ] M073 Coral meeting blocks come from planned sessions. Change the meeting itself if a block is wrong. The schedule editor controls recurring availability.
- [ ] M075 Under Find shared time, select the people who need to attend. Leave Include Maybe off for confirmed availability. Enable it if tentative options are acceptable.
- [ ] M076 Choose a suggested window and check the proposed participants and times before saving a meeting. If nothing fits, try a different date or review each person’s schedule.
- [ ] M077 Meeting organizers and participants are treated as busy. Unspecified periods are excluded. A meeting without a usable duration reserves a provisional half hour in the availability view.

### Run a meeting

- [ ] M082 Choose New meeting. Enter the title, organizer, date, start and end, and participants. Set recurrence if needed. Review the saved session in the upcoming list.
- [ ] M083 Select the meeting and open Agenda. Add discussion items and check them off as they are covered. To bring in existing work, right-click a task or sidebar project and choose Add to meeting.
- [ ] M084 Use Linked work to confirm which projects and tasks are included. Keep discussion references separate from follow-up commitments.
- [ ] M086 Open Notes & decisions and record the decision and responsible person. An administrator can use Pin to calendar to surface the meeting note on its date.
- [ ] M087 Add follow-up projects and choose Add follow-ups to Daily log when appropriate. Use Mark meeting done after capturing the outcomes.
- [ ] M088 Find closed meetings under Archive › Meetings. If you cannot find a planned session, change the period from Next 7 days and check the participant filter.
- [ ] M089 For a recurring meeting, check which occurrence you selected and the scope offered by the editor before saving a change.

### Use the calendar

- [ ] M094 The main Calendar opens on My calendar. Your assigned work and meetings you organize or attend appear here. Switch to Team calendar for the wider schedule or select a custom calendar.
- [ ] M095 Choose Month or Week. Select a numbered day to see the full agenda. Counts include completed items and multi-day work on each day it spans. The selected day is filled and today is outlined.
- [ ] M096 On a busy day, search by title, project or person. Where several types are present, filter by type. Read the label and source on each card, then select it to open the original record.
- [ ] M098 Left-click or tap the date, then choose New task. Enter the name, editable project, owner, start and estimated deadline. Choose Create task. Use Note to add a calendar note where available.
- [ ] M099 Open Timeline. Group by project, owner or type. Choose 7, 14 or 28 days. Read the row label and the dates above its bar. A continuation arrow means the span extends outside the window.
- [ ] M100 Use Agenda for a list, Daily load for density, or 3 months and Year for a longer view. Check Filters, Overdue and Needs scheduling if something is missing.
- [ ] M101 Calendar uses left-click actions. The personal, project and custom views can show different totals for the same day.

### Work areas and projects

- [ ] M106 Choose a work area. Projects opens first. Check the area timeline and current projects to avoid duplicating work. Use Graph, Stages or Board for a different view.
- [ ] M107 Choose New project if available. Enter a name, brief, start date and accountable owner. Start empty or select a template. Review inherited steps and estimates.
- [ ] M108 Continue to the KPI step. Enter a measure and target if known, or add them later. Finish creation and open the project to confirm its scope and owner.
- [ ] M110 Use Actions › Workflow info for progress, blocked work and the next tasks. Use Setup checklist to jump to missing owners, dates, dependencies or outcome measures. This guide is optional.
- [ ] M111 Right-click the project in the sidebar to edit, add it to a meeting, or duplicate it with permission. The duplicate stays in the work area. Check its name, dates and owners before using it.
- [ ] M112 A project owner manages the workflow. Administrators can also open Settings at the work-area level. Project access and work-area settings serve different purposes.

### Build a workflow

- [ ] M117 Choose Build workflow for an empty project or Edit workflow for an existing one. Add the first task, assign an owner and place it on the canvas. Add the next task and connect the prerequisite to its successor.
- [ ] M118 Select the checklist or completion badge on an arrow. In Arrow card, name the handoff, add checklist items and define what counts as done. Choose Save arrow.
- [ ] M119 Use Tools to inspect task dependencies, sections, parallel groups and review loops. Use a project node to reference another workflow. Check the direction of each dependency before finishing.
- [ ] M121 Choose Done editing. A ready task can proceed before admin review. When a prerequisite is complete, check that its successor is ready or inspect any remaining blockers.
- [ ] M122 Use Flowchart › Tools › Edit estimated timeline to review the schedule. Switch from Flow to Timeline and drag a supported bar or handle to adjust its span. Review affected dates before saving.
- [ ] M123 Open Stages for the sequence, Board for status, Task list for a table and Timeline for dates. Fit to canvas restores the overview. Full screen gives the graph more room.

### Edit several tasks

- [ ] M128 Drag across empty canvas space to draw a selection rectangle. Use Ctrl+click to extend the selection. Check the selected count before changing anything.
- [ ] M129 Right-click a selected task. Choose Change estimated deadlines, Group in parallel or Make a section. Parallel work changes sequencing. A section groups items visually.
- [ ] M130 Use Mark done only when the selected work meets its completion criteria. The shortcut can also complete open checklist items. Check the item count first.
- [ ] M132 Use Ctrl+C to copy or Ctrl+X to cut. Open the destination workflow, right-click the canvas and choose Paste. The canvas also accepts Ctrl+P while it has a copied selection.
- [ ] M133 Check owners, dates, outgoing connections and links to tasks outside the selection. Right-click a section or linked project to edit it. Use Clear selection to stop applying group actions.
- [ ] M134 For a large rearrangement, save a canvas version in the editor first. The project Actions menu manages the project as a whole. A selection’s context menu acts on the selected tasks.

### Complete a task

- [ ] M139 Open a task from My work, a calendar card or a workflow circle. Confirm the project, owner, estimated deadline and any prerequisites. Open a blocker to see what the task is waiting for.
- [ ] M140 Read the description and Definition of Done. Tick checklist items as you finish them. Under Attachments, upload the deliverable or enter a URL and optional title, then choose Add link.
- [ ] M141 Use Notes to record a decision, mention a teammate or reply in context. Use History to check what changed. A private note belongs under My work › My notes.
- [ ] M143 Choose Log time where available. Enter your estimate for the whole task and your actual hours for the selected date. Saving that date again replaces its previous value.
- [ ] M144 When the criteria are satisfied, choose Mark done. Return to the workflow and check the next task. If the action is unavailable, check ownership, prerequisites and required review steps.
- [ ] M145 Right-click the task for Edit task, Change owner or Add note when permitted. Assigning a task and making it ready to start can generate different Inbox entries.

### Reuse templates

- [ ] M150 Open Workflows. Choose Preview to inspect the tasks, stages and dependencies. Choose Use on the template you want.
- [ ] M151 Select the destination work area and enter the new project’s details. Confirm the owner and start date. After creation, check the copied assignments, dates, parallel branches and completion criteria.
- [ ] M152 For a single reusable step, open Task presets. Choose New preset if available, enter the recurring task details and save.
- [ ] M154 To reuse a project’s structure, open the project and choose Save as template on its workflow. Give it a name that tells colleagues when to use it.
- [ ] M155 In Templates, choose Edit on a workflow. Move tasks, change their details and adjust connections on the canvas. Choose Save template to keep the revision or Discard to leave it unchanged.
- [ ] M156 Use Delete on a template only after checking its name and preview. If editing controls are missing, ask an administrator to review your access.
- [ ] M157 Check a project directly when it needs a correction. Editing a reusable template is for future use.

### Transfer a workflow

- [ ] M162 Select Export. Confirm the project name and task count. Open Preview Markdown and check the tasks, estimates, dependencies, checklists and sections.
- [ ] M163 Choose Download .md to keep a file or Copy Markdown to paste the text into another editor. Project links, canvas layout arrows and activity stay in the original project.
- [ ] M165 Open Import. Choose a Markdown or JSON workflow file, or paste the workflow text. Check the destination work area. Use Change if another permitted destination is available.
- [ ] M166 Review the parsed content and resolve any errors. Choose Create project. Open the resulting flow and check assignments, dates, links and parallel branches.
- [ ] M167 For an AI-assisted draft, open AI prompt and choose Copy prompt. Use it in an approved tool with appropriate project information. Review the returned text before importing it.
- [ ] M168 A workflow export is a structural copy. Keep a separate workspace backup if you need to preserve activity and other records.

### Content bank

- [ ] M173 Choose New thread. Name the topic, select an icon and color, and save it. Use New subthread to keep a related format or angle within the parent topic.
- [ ] M174 Choose Add material under the intended heading. Give the item a recognizable title, add a note or Markdown file, and choose Add to thread.
- [ ] M175 Open a material card to read it. Use Edit material and Save material to revise it. Check the selected card before using Remove material.
- [ ] M177 Open one item and select Add to workflow. To bring in the larger topic, use Add thread to workflow at the top of its column. Check the destination project before confirming.
- [ ] M178 Open the destination workflow. Check the new task, assign responsibility and connect it to the correct prerequisite. Confirm its estimated deadline.
- [ ] M179 Use Save as project idea when the material is still a proposal. A useful task title names an outcome, such as “Verify the three citations in the draft.”

### Objectives and milestones

- [ ] M184 In Monthly plan, choose a month and objective. Use Search or Filters to narrow the results. Choose List to compare rows or Cards to scan summaries.
- [ ] M185 Open a key result. Read its measure and milestones. Check the selected month before changing a priority or recording progress. Add a weekly note or comment to explain the evidence.
- [ ] M186 Use Objectives board to compare the wider goals. Open the relevant result to check its linked project milestones.
- [ ] M188 Open the project’s Milestones tab. Choose Add milestone, describe the verifiable outcome and save it. Open the milestone’s link control.
- [ ] M189 Select the relevant key result and choose Save links. Return to OKRs and confirm the milestone is associated with the intended result.
- [ ] M190 When a project closes, check Inbox › OKRs. Review the delivered work against the milestone criteria before updating the goal.
- [ ] M191 A finished task is evidence of work. Confirm the measured outcome separately before recording success against a key result.

### Read the project map

- [ ] M196 Start in Project map. Select All projects for the broadest view, Active for current work or Archive for closed projects. Choose an owner to narrow the selection.
- [ ] M197 Choose Overdue or blocked to investigate delays. Read the relationship description for a line before following it. Open the related project to check the actual task status.
- [ ] M198 Switch to Task network. Trace the incoming prerequisites for the blocked step. Open the unfinished predecessor to check its owner and estimated deadline.
- [ ] M200 Choose Milestones & OKRs. Follow a branch from a project to its milestone and linked key result. Check the project’s Milestones tab if a connection is missing.
- [ ] M201 For a narrower map, open one work area and choose Graph. Return to Projects to compare its timeline with the dependency you found.
- [ ] M202 If an expected project disappears, clear the owner filter and select All projects. The graph reflects what your account can access.

### Daily log

- [ ] M207 Select the day you want to inspect. Use Set time to choose when your own summary is collected. Check the time zone printed alongside the setting.
- [ ] M208 Choose Collect now to preview today’s activity. Look for each task once, with its latest status. A task note count indicates discussion associated with that task.
- [ ] M209 If a task changed again, collect again and check its updated entry. Open the original task’s History when you need the full sequence of changes.
- [ ] M211 Use the day’s notebook to record decisions, obstacles and the next step. For example, write who will approve a source and which task is waiting for it.
- [ ] M212 For meeting commitments, open the session and choose Add follow-ups to Daily log. Return to the log and check the selected day before adding anything by hand.
- [ ] M213 The standalone file runs in your browser. If it was closed at collection time, reopen it and check the summary. Use Collect now if needed. Record actual hours on the task itself.

### Team workload

- [ ] M218 Open Workload. Choose the work area and inspect each member’s assignments. Check blocked work separately before treating a large task count as a full schedule.
- [ ] M219 Open Project timeline. Read project names down the left and dates across the top. Match each bar to its owner in the legend. Look for overlaps near estimated deadlines.
- [ ] M220 Use Work completed to include finished contributions. Select the past week, month, three months or year and the member you want to review.
- [ ] M222 In Estimated vs actual, compare the planned schedule with elapsed days. Check blocked periods and the remaining active span before discussing a delay.
- [ ] M223 Compare effort estimates with logged hours where available. If hours are missing, open the task and check Log time. A missing entry cannot tell you how much effort was spent.
- [ ] M224 Example — A five-day span with two blocked days leaves three active days. If the member logged six hours, report six hours of effort. Active days describe the schedule.

### Report and close a project

- [ ] M229 Open KPIs & report. Choose Add KPI to define a measure and its target. Update the recorded result when evidence is available. Check which side of the target represents success.
- [ ] M230 Open Preview report. Review completion, activity, blockers, estimates and logged effort. Check missing values against the source tasks. The report updates from project activity.
- [ ] M231 Choose PDF for a formatted copy or Markdown for editable text. If a print window opens, choose Save as PDF. Check the project title before sharing.
- [ ] M233 After the last task, the owner can follow the Inbox prompt. Resolve any remaining open work. Use Add notes for a decision or exception if useful.
- [ ] M234 Choose Submit report & mark done for a completed project. If the project ended unsuccessfully, choose Close as failed and follow the confirmation prompts.
- [ ] M235 Verify the outcome in Archive › Projects. Review any linked milestones in Inbox › OKRs with the responsible person.

### Archive and recovery

- [ ] M241 Open Projects. Select the work area and choose Done or Failed. Clear both filters if you are unsure where the project was filed.
- [ ] M242 Choose KPIs & report to inspect results or Workflow to examine its tasks. Use Insights to compare archived outcomes across the selected work.
- [ ] M243 Choose Meetings for completed sessions. Check the session title, organizer and linked work before reusing a decision.
- [ ] M245 For a closed project that needs more work, open KPIs & report and choose Reopen project if authorized. Confirm its status in the original work area.
- [ ] M246 For an archived task, open Tasks, inspect the original project and choose Restore task. Check the assignee and dependencies after recovery.
- [ ] M247 For a deleted record, check Trash. Verify its identity and use the available restore action. If the record is missing, ask an administrator to check the workspace data.
- [ ] M248 Reopening a project changes its outcome. Use the archived workflow or report if you only need to read it.

### Admin operations

- [ ] M253 In Monitor › Overview, choose a period, role and member. Use Team reports for individual contributions, Project reports for outcomes and Activity log for the underlying actions.
- [ ] M254 Open Workflow review. Select a pending project, inspect its flow and choose Actions › Mark reviewed. Check the review label. Review is independent of task activation.
- [ ] M256 In Manage, open People to check membership. Under Work areas, create an area with a name, owner and icon. Use Projects, Tasks, Planning or Meetings to investigate specific records.
- [ ] M257 In Settings › Reminders, choose the recipient, enter the note and check the reminder settings before saving. For workspace backups, check Data management before replacing or clearing any data.
- [ ] M258 In Calendar, open the calendar picker and choose New calendar. Name it and select the work areas, projects, tasks, meetings and notes it should include. Save, select it and verify a day. Use Edit calendar to adjust the sources.

### Roles and permissions

- [ ] M264 Open Access. Read down a role column to see its enabled sections. Preview the menu before assigning that role. The Admin and work-area settings controls are restricted.
- [ ] M265 Change an editable checkbox for the role, check the preview and choose Save changes. Use Restore defaults only when you intend to reset the role configuration. Review it before saving.
- [ ] M266 Check the member’s assigned role in the people list. For a single project, use Actions › Manage access to check membership before broadening a whole role.
- [ ] M268 Admin manages the workspace. Core team member has the general workspace sections. Editorial team starts with those sections except Team workload.
- [ ] M269 Researcher also excludes Templates and All work graph. Community starts with My work, Inbox, Direct messages, Calendar, Meetings and Content bank.
- [ ] M270 These are defaults. If something is missing, check the current role matrix, project membership and ownership. An editable profile title has no effect on access.

## Change report cross-check


### Personal workspace


### Workspace navigation

- [ ] C03 **Sidebar › GraviQuest logo** — The collapse control now sits inside the sidebar. Collapse it to an icon rail, expand it again or drag the inner edge to change its width.
- [ ] C04 **Top bar › Search & actions** — Ctrl+K searches pages, projects, tasks and work areas. Actions in the results open common commands directly.
- [ ] C05 **Top bar › Explore** — Related work opens in a side panel. Pinned items and recent projects give users a shorter route back to frequently used work.

### My work

- [ ] C07 **My work › Heading** — My checklist and My notes appear once above the tabs. The duplicate Board buttons and global shortcuts were removed.
- [ ] C08 **My work › Board** — The board opens first and shows the viewer’s assigned work. A separate read-only team board lets an administrator inspect another member’s board.
- [ ] C09 **My work › Board › Search My Work** — Searching a project or work area also finds its matching assigned tasks. The project filter narrows the board further.
- [ ] C10 **My work › Work areas** — Columns group tasks by work area. Status filters and sorting help distinguish actionable, blocked and completed work.
- [ ] C11 **My work › Plan, Insights, List and Showroom** — Alternative views organize priorities, show activity patterns and provide compact or visual ways to browse assigned work.
- [ ] C12 **My work › Focus** — Ready tasks can be selected individually. The adjustable timer remembers its duration, and the task’s estimated deadline replaces the meeting countdown.
- [ ] C13 **My work › My checklist** — Private monthly, weekly and daily lists are linked. The task and sidebar project menus can add a reference to the original work.

### Communication and profiles


### Inbox and notes

- [ ] C16 **Inbox › Category tabs** — Assigned and Ready to start distinguish ownership from readiness. Completed alerts inform the workflow owner. Notes and mentions share a category.
- [ ] C17 **Inbox › Sidebar badge** — Users choose which unread categories contribute to the sidebar number. An alert that qualifies twice is counted once.
- [ ] C18 **Inbox › Saved** — Saved notifications remain available after they leave the rolling inbox. Removing a saved copy leaves the underlying work intact.
- [ ] C19 **Inbox › Notification actions** — A notification can be copied into My notes. Supported context menus elsewhere also offer Add to My notes.
- [ ] C20 **My work › My notes and page-level Notes** — Private notes and contextual discussions have distinct entry points. Context notes support replies, mentions, attachments and page annotations where available.

### Direct messages

- [ ] C22 **Direct messages › Mailbox** — Chats, Received, Unread, Sent, Files & links and Saved provide separate ways to find conversations and shared material.
- [ ] C23 **Direct messages › Conversation** — The composer links work, attaches files and adds drawings. Replies, search, saved messages and delivery indicators make longer conversations easier to follow.
- [ ] C24 **Workflow › Task context menu › Direct message** — A conversation can start with the selected task attached, avoiding a separate search for the work.

### Profiles

- [ ] C26 **Sidebar › My profile › Edit profile** — Members can update their display name, title, handle and time zone. Weekly availability replaces the separate start and end fields.
- [ ] C27 **Member name or avatar › Member profile** — Profiles show local time, availability, recent completions and contact actions. Names inside workflow task circles open the task instead.

### Calendar and coordination


### Calendar

- [ ] C30 **Calendar › Calendar picker** — My calendar is the default. Tasks follow assignment and meetings follow organizer or participant membership. Team and custom calendars remain selectable.
- [ ] C31 **Calendar › Month and Week** — Numbered date cells show daily totals. Selecting a date opens its complete agenda, including completed work and tasks spanning several days.
- [ ] C32 **Calendar › Selected day** — Cards identify the item type, source, status, relevant person and schedule. Search and type filters help users find items on busy days.
- [ ] C33 **Calendar › Selected day › New task** — A left click or tap selects the day and prefills the new task’s dates. The Calendar right-click command was removed.
- [ ] C34 **Calendar › View picker** — Agenda, Daily load, multi-month and annual views complement the date grid. Overdue and unscheduled items are available below it.
- [ ] C35 **Calendar › Timeline** — Fixed row labels, owner and project grouping, zoom options, daily volume and a highlighted current day make overlaps easier to read.
- [ ] C36 **Calendar › Calendar picker › New calendar** — Administrators can combine work areas, projects, tasks, meetings and notes into a shared custom calendar.

### Team availability and meetings

- [ ] C38 **Team availability › My schedule** — Members edit a repeating weekly schedule in their own zone. The shared view converts schedules to the selected zone and marks the current position.
- [ ] C39 **Team availability › Status legend and Find shared time** — Hover or keyboard focus emphasizes a status. Coral meeting blocks reserve organizers and participants, and shared-time suggestions exclude conflicts.
- [ ] C40 **Meetings › Sessions** — The default view shows the upcoming week. The selected session separates Agenda, Notes & decisions and Linked work. Task and project menus can add discussion items.

### Projects and workflow editor


### Work areas and project controls

- [ ] C43 **Sidebar › Work area › Projects** — Projects opens first. Graph, Stages and Board provide additional views, and administrators can open Settings directly from the work area.
- [ ] C44 **Sidebar › Project context menu** — Owners and administrators can edit or duplicate a project in its work area. Other actions link it to a meeting, checklist or note.
- [ ] C45 **Project › Heading** — The view tabs now share the project heading. Compact screens use icons with labels on hover. Workflow files and Actions have separate entry points.
- [ ] C46 **Project › Actions › Workflow info** — A progress ring, status breakdown, owner progress and upcoming tasks replace the text-heavy summary. Project controls and deletion are grouped separately.
- [ ] C47 **Project › Actions › Setup checklist** — The optional guide links to ownership, dependencies, scheduling, completion criteria, KPIs, milestones, notes and reporting.
- [ ] C48 **Project › Flowchart › Tools** — The filter strip was removed. Tools contains canvas arrangement, arrow visibility and estimated timeline editing where permitted.

### Canvas and dependencies

- [ ] C50 **Project › Flowchart** — Eligible work starts without waiting for administrative review. Completing prerequisites releases eligible successors. Parallel branches retain their own dependencies.
- [ ] C51 **Project › Flowchart › Arrow details** — Connections can be named and carry checklists and definitions of done. Arrow visibility controls reduce clutter on dense maps.
- [ ] C52 **Project › Flowchart › Canvas controls** — Fit, zoom, full screen and map controls support large workflows. The timeline shows task spans with draggable schedule handles.
- [ ] C53 **Project › Edit workflow** — Tasks can be moved and selected by dragging a rectangle or extending the selection with Ctrl+click. Section and linked-project menus provide editing actions.

### Tasks, templates and goals


### Task actions

- [ ] C56 **Project › Flowchart › Selected tasks** — The context menu can finish eligible tasks together, change estimated deadlines, arrange parallel work or create a section.
- [ ] C57 **Project › Flowchart › Copy, Cut and Paste** — Selected tasks can be transferred across editable workflows. The canvas supports Ctrl+C, Ctrl+X and Ctrl+P alongside context-menu commands.
- [ ] C58 **Task › Context menu** — Members with permission can edit a task, change its owner, mark it done or open its Notes. Mark done also completes the included checklist items.
- [ ] C59 **Task › Overview › Attachments** — Links with optional titles can be added below uploads. The task card keeps Overview, Notes and History without a separate Workflow & QA tab.
- [ ] C60 **Task › Overview › Log time** — Contributors can record a whole-task effort estimate and their actual effort for a selected day. Updating a saved entry replaces that day’s value.
- [ ] C61 **Task and project forms › Validation** — Errors appear in front of open cards and dialogs so users can correct the field without closing the form.

### Reuse and planning

- [ ] C63 **Templates › Workflows and Task presets** — Searchable previews separate reusable flows from task presets. Authorized editors can change or delete entries and edit workflows on the template canvas.
- [ ] C64 **Project › Workflow files** — Export, Import and AI prompt are separate views. Import creates a new project and offers a destination change when multiple work areas are available.
- [ ] C65 **Sidebar › Content bank** — Threads and individual materials can feed tasks into a workflow. Subthreads, notes and Markdown files keep the source material together.
- [ ] C66 **OKRs › Monthly plan and Objectives board** — Members can move between monthly planning and objective-level progress. Project milestones can link delivery work to key results.

### Reporting and administration


### Work and outcomes

- [ ] C69 **All work graph › Project map, Milestones & OKRs and Task network** — The map includes archived projects, goal relationships and dependency views. Filters and relationship descriptions help explain the links.
- [ ] C70 **Team workload › Workload and Project timeline** — Workload summaries and owner-colored project spans show concurrent commitments across work areas and estimated deadlines.
- [ ] C71 **Team workload › Estimated vs actual and Work completed** — The comparison separates waiting from active spans and logged effort. Completed work remains in historical reporting, with member and period filters.
- [ ] C72 **Daily log › Daily activity** — Members can choose automatic collection or collect immediately. Repeated activity is consolidated under each task’s latest status, alongside an editable notebook.
- [ ] C73 **Project › KPIs & report** — Activity produces a report with project progress, scheduling, effort and blockers. Preview, PDF and Markdown are available. Additional closing notes are optional.
- [ ] C74 **Inbox › Projects and OKRs** — Completion prompts direct the owner to project closeout and flag linked milestones for review. Completing work does not automatically verify a goal.
- [ ] C75 **Archive › Projects, Insights, Meetings, Tasks and Trash** — Outcome and work-area filters, historical summaries and separate recovery controls distinguish closed work from removed records.

### Administration

- [ ] C77 **Admin › Monitor** — Overview, Workflow review, Team reports, Project reports and Activity log organize team monitoring. Review counts identify pending projects. Project Actions contains Mark reviewed.
- [ ] C78 **Admin › Access** — The permissions matrix covers five roles. Administrators can adjust section visibility, preview menus and assign roles. Administrative controls stay restricted.
- [ ] C79 **Admin › Manage and Settings** — Work-area creation includes an icon picker. Administrators can target reminders to members and inspect data operations. Members manage notification preferences in their own profiles.
