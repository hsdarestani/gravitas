const studio = '/api/workspace-v2/';
const taskUrl = id => `${studio}tasks/${Number(id)}/`;

const messages = {
  calendar_changed: "This calendar changed. Reopen it after refreshing.",
  invalid_calendar: "Check the calendar name, notes and selected sources.",
  invalid_effort:'Choose a valid date through today and enter up to 24 actual hours.',
  effort_changed:'Your time entry changed elsewhere. Reload before editing it.',
  invalid_link_url:'Enter an HTTP or HTTPS address without embedded credentials.',
  transfer_conflict:'The selection changed or includes related records that cannot move safely. Check dependencies and try copying instead.',
  transfer_restricted:'Only editable workspace tasks can be transferred. Private and reviewed tasks must stay in their workflow.',
  okr_milestone_not_found: 'This milestone is no longer available. Reopen the key result to see its current milestones.',
  okr_review_changed: 'The milestone or review changed. Refresh and check the latest report before saving.',
  okr_report_pending: 'Review the pending report before changing this milestone.',
  okr_own_report: 'Another administrator must review your report.',
  invalid_okr_review: 'Check the progress, priority and explanation for this month.',
  duplicate_okr_item: 'This item already exists. Open the existing record to edit it.',
  invalid_okr_milestone: 'Enter a title and a month from 1 to 6.',
  invalid_okr_milestone_progress: 'Milestone progress must be a whole number from 0 to 100.',
  okr_milestone_progress_conflict: 'This milestone changed since you opened it. Reload its card before saving.',
  invalid_meeting_agenda: 'Add a unique agenda item of up to 160 characters.',
  invalid_reminder_settings: 'Choose a report time and a meeting reminder from 15 minutes to 168 hours in advance.',
  parallel_group_dependency: 'Linked tasks cannot run in parallel.',
  invalid_note_annotation:'Reposition the annotation and try saving again.',
  project_report_required:'Save the project owner’s closing report before marking the project done.',
  invalid_content_thread: 'Enter a thread name and choose a valid parent thread.',
  invalid_content_card: 'Check the title, material type, and file or link.',
  content_card_unavailable: 'This material is no longer available.',
  stale_idea_revision: 'This idea changed. Reopen it and compare versions before saving.',
  idea_conflict_requires_resolution: 'Resolve the conflicting changes before editing or restoring this idea.',
  task_reminder_unavailable: 'Choose a pending task assigned to another teammate.',
  task_reminder_recent: 'A reminder for this task was sent in the last hour.',
  invalid_template_name: 'Choose a unique template name of up to 100 characters.',
  empty_workflow_template: 'Add at least one shared workflow step before saving a template.',
  invalid_reminder: 'Add a title and a valid reminder date and time.',
  reminder_not_found: 'This reminder is no longer available.',
  invalid_personal_check: 'Enter a checklist item with 1–160 characters.',
  invalid_direct_message: 'Choose a workspace teammate and enter a message or linked work.',
  message_not_found: 'This message is no longer available.',
  invalid_inbox_preferences: 'Choose valid Inbox categories and saved notifications.',
  invalid_profile_timezone: 'Choose a supported time zone.',
  invalid_profile_availability: 'Check the weekly availability values.',
  invalid_meeting_project: 'Choose a project you can access.',
  invalid_activity_filter: 'Check the activity filters and date range.',
  workflow_activation_required: 'Activate the approved workflow before starting or completing tasks.',
  workflow_activation_requires_approval: 'This workflow needs approval before it can be activated.',
  workflow_review_changed: 'This review was updated elsewhere. Reopen it before making a decision.',
  workflow_review_comment_required: 'Explain what should change before sending this decision.',
  workflow_review_material_changed: 'The workflow changed after submission. Submit the updated revision for review.',
  workflow_review_no_reviewer: 'A reviewer must have access to the full workflow before it can be submitted.',
  workflow_review_scope_required: 'This action requires access to the full workflow.',
  workflow_review_tasks_required: 'Add a task before submitting this workflow.',
  area_not_found: 'This work area is no longer available. Reload the workspace to see the current list.',
  area_name_exists: 'A work area with that name already exists.',
  invalid_work_area: 'Check the work area name and select an active workspace member as its lead.',
  work_area_changed_elsewhere: 'Someone edited this work area. Reopen it to review their changes before saving.',
  workflow_export_empty: 'Add at least one task to the workflow before exporting.',
  workflow_export_restricted_tasks: 'This workflow contains restricted tasks and cannot be exported.',
  workflow_export_external_links: 'This workflow links to another project or its tasks and cannot be exported.',
  workflow_replacement_duplicate_ids: 'The existing workflow has duplicate stable task identifiers. Export or repair it before replacing.',
  workflow_replacement_confirmation_required: 'Review the replacement preview and confirm the changes before applying them.',
  workflow_replacement_changed: 'This workflow changed after the preview. Reload it and review a new replacement preview.',
  workflow_replacement_unarchivable: 'A task that cannot be archived safely would be removed. No changes were made.',
  workflow_replacement_failed: 'The replacement could not be applied. No changes were made.',
  invalid_workflow_template_size: 'A workflow template must contain between 1 and 120 tasks.',
  invalid_workflow_document: 'Check the workflow format, task details and dependencies before trying again.',
  canonical_storage_unavailable: 'Nextcloud could not confirm this change. Try again when storage is available.',
  authentication_required: 'Sign in to GraviQuest to open this workspace.',
  core_workspace_required: 'Your account needs GraviQuest Core workspace access.',
  studio_preview_unavailable: 'Workspace Studio preview is unavailable.',
  meeting_fields_changed: 'Someone changed the same meeting details. Your edits are still here. Reopen the meeting to compare.',
  meeting_series_changed: 'Someone changed the repeat window. Reopen it before saving.',
  meeting_agenda_changed: 'Someone changed the agenda. Reopen this meeting to see the latest items.',
  permission_denied: 'Your workspace role does not allow this change.',
  project_edit_required: 'You need permission to edit this project.',
  project_not_found: 'This project is unavailable or you no longer have edit access.',
  project_changed_elsewhere: 'This project changed since you opened it. Reload the workspace and try again.',
  project_access_changed: 'These permissions changed elsewhere. Reopen Manage access before saving.',
  invalid_project_access: 'Select an eligible internal team member and a valid role.',
  project_access_cleanup_required: 'Review and remove other project members, grants or active share links first. Protected or external access must be reviewed in the existing project controls.',
  studio_project_access_restricted: 'This permission is protected or must be managed through the native project access controls.',
  invalid_note: 'Check the note text and reply target before posting.',
  note_revision_changed: 'Someone updated this note. Reopen it to see their changes.',
  note_not_found: 'This note or its reply target is no longer available.',
  note_retry_conflict: 'This submission was already used. Check the existing notes before posting again.',
  invalid_project_kpis: 'The project KPIs could not be saved. Check the KPI fields and existing metrics.',
  task_changed_elsewhere: 'Another edit changed this task. Reload the task and try again.',
  task_prerequisites_incomplete: 'Finish the prerequisite tasks first.',
  task_checklist_incomplete: 'Complete the task checklist first.',
  task_already_started: 'A task that has already started cannot gain an unfinished prerequisite.',
  workflow_approval_required: 'Use Final approval after all QA parts are approved.',
  workflow_reviewer_required: 'This action requires a reviewer other than the submitter.',
  workflow_assigned_reviewer_required: 'This action is reserved for the assigned reviewer.',
  workflow_invalid_reviewers: 'Assign only teammates who can edit this task.',
  cloud_unavailable: 'Nextcloud storage is temporarily unavailable.',
  nextcloud_talk_unavailable: 'Direct messages are temporarily unavailable because Staging Talk could not be reached.',
  talk_identity_mismatch: 'Direct messages could not match your GraviQuest account to its Staging Talk identity. Ask a Staging administrator to repair the mapping.',
  talk_identity_rejected: 'Direct messages could not authenticate your Staging Talk identity. Your cloud account credentials need repair.',
  talk_permission_denied: 'Staging Talk rejected this request for your account. Check that Talk access is enabled for your cloud identity.',
  talk_api_incompatible: 'Direct messages are unavailable because the Staging Talk API is not compatible with this workspace release.',
  talk_network_unavailable: 'The Staging Talk service could not be reached. Try again when the service is available.',
  talk_invalid_response: 'Staging Talk returned an invalid response. Ask a Staging administrator to check the Talk service.',
  native_folder_unavailable: 'This folder is unavailable in Nextcloud for your account. Check the folder or ask a project manager to review access.',
  studio_project_storage_pending: 'Nextcloud project files are being prepared. Try again shortly.',
  existing_account_required: 'Enter the email of an active GraviQuest account.',
  account_exists: 'This account already exists. Use Add existing account.',
  password_invalid: 'Choose a stronger temporary password.',
  invalid_okr_code: 'Use up to 32 uppercase letters, digits, periods, underscores or hyphens for the code.',
  duplicate_okr_code: 'This code already belongs to an OKR in this group.',
  incomplete_current_okr_import: 'The current roadmap import must include all six objectives and all 33 key result codes.',
  okr_english_text_required: 'Use the English translation file for the current roadmap.',
  okr_translation_conflict: 'One or more roadmap records differ from the translation source. No changes were saved.',
  invalid_okr_import: 'Check the import format and remove any repeated codes.',
  invalid_okr_due_date: 'Enter a valid deadline after the start date.',
  core_admin_required: 'Only Core administrators can manage team accounts.',
  cannot_remove_your_own_admin_access: 'You cannot deactivate your own administrator account.',
  at_least_one_core_admin_required: 'Keep at least one active Core administrator.',
  already_core_member: 'This person is already a Core member.',
  workflow_finish_steps: 'Finish the workflow steps before submitting QA.',
  workflow_preview_required: 'Add a preview or evidence URL before submitting.',
  workflow_changed: 'The workflow changed elsewhere. Reopen it and try again.',
  dependency_cycle: 'This dependency would create a cycle.',
  title_and_done_definition_required: 'Enter a task name and Definition of Done.',
  task_requires_title_owner_priority_and_done_definition: 'Check the task name, owner, priority and Definition of Done.',
  invalid_checklist: 'Check the checklist items, then try again.',
  invalid_checklist_assignee: 'Select an active member who can open this checklist.',
  checklist_item_changed: 'Someone updated this checklist item. Reopen the task to see their changes.',
  invalid_duration: 'Enter a valid task duration.',
  invalid_canvas_positions: 'Choose a valid position in this workflow.',
  canvas_changed_elsewhere: 'The canvas revision changed while you were editing.',
  invalid_schedule_batch: 'Schedule up to 150 tasks in the same workflow at a time.',
  invalid_schedule_date: 'Choose a valid calendar date.',
  invalid_schedule_interval: 'Choose a valid start and a deadline on or after the start.',
  invalid_workflow_schedule: 'Check the workflow date, duration and finish time.',
  canvas_changed_elsewhere: 'The workflow changed elsewhere. Reload it to review the latest graph and schedule.',
  meeting_action_requires_deadline: 'This meeting action needs a deadline.',
  invalid_task_access: 'Check the selected task access and team members.',
  invalid_creation_request_id: 'This task submission could not be identified. Reopen the form and try again.',
  creation_request_payload_mismatch: 'The original task was already saved. Check the project before creating another task.',
  task_requires_due_date: 'This task needs a planned finish date in the canonical plan.',
  invalid_task_labels: 'Use at most 10 labels, each up to 32 characters.',
  invalid_my_work_columns: 'Use a distinct name of 1–30 characters for each column.',
  my_work_columns_changed: 'Your board settings changed elsewhere. Reload My Work to see them.',
  invalid_my_work_selection: 'Select between 2 and 40 task records for a new workflow.',
  standalone_task_unavailable: 'This standalone task is unavailable or has already been linked.',
  standalone_task_has_links: 'This task is linked to a hierarchy or milestone. Review those links before moving it.',
  standalone_task_has_native_file: 'This task already has a native file in another project and requires a managed move.',
};

let csrfToken;
let csrfRequest;

async function getCsrfToken(timeoutMs) {
  if (csrfToken) return csrfToken;
  csrfRequest ||= request('/api/workspace-v2/csrf/', 'GET', undefined, {timeoutMs})
    .then(({csrf_token}) => {
      if (!csrf_token) throw new Error('Workspace could not confirm the session. Reload and try again.');
      return csrfToken = csrf_token;
    }).finally(() => {csrfRequest = undefined;});
  return csrfRequest;
}

export async function request(path, method = 'GET', body, {timeoutMs = 20000} = {}) {
  const headers = new Headers({Accept: 'application/json'});
  if (method !== 'GET') {
    headers.set('X-CSRFToken', await getCsrfToken(timeoutMs));
    if (!(body instanceof FormData)) {
      headers.set('Content-Type', 'application/json');
      body = JSON.stringify(body);
    }
  }
  let response;
  try {
    response = await fetch(path, {method, headers, body, credentials:'same-origin', cache:'no-store',
      ...(timeoutMs ? {signal:AbortSignal.timeout(timeoutMs)} : {})});
  } catch (error) {
    throw Object.assign(new Error('The connection was interrupted or timed out. Check your connection and try again.'), {code:'request_unconfirmed', cause:error});
  }
  const payload = await response.json().catch(() => null);
  if (!response.ok || payload?.ok === false) {
    const code = payload?.error || (response.status === 403 ? 'permission_denied' : 'request_failed');
    if (response.status === 403 && !payload?.error) csrfToken = undefined;
    const message = code === 'meeting_import_invalid' ? payload?.message : messages[code];
    throw Object.assign(new Error(message || 'Workspace could not complete this request. Check your changes and try again.'), {code, status:response.status});
  }
  if (!payload || typeof payload !== 'object') {
    throw Object.assign(new Error('Workspace could not confirm the response. Check whether the change appeared before retrying.'), {code:'request_unconfirmed'});
  }
  return payload;
}

async function createTask(payload) {
  try {
    const result = await request(studio + 'tasks/', 'POST', payload, {timeoutMs:20000});
    if (result.ok !== true || !Number.isSafeInteger(result.id) || result.id < 1) {
      throw Object.assign(new Error('Invalid task creation confirmation.'), {code:'request_unconfirmed'});
    }
    return result;
  } catch (error) {
    if (error.code === 'request_unconfirmed' || error.status >= 500) {
      throw Object.assign(new Error('Task creation could not be confirmed. Your form is preserved. Retry Create task with the same details to check or complete the original submission without duplicates.'), {code:'request_unconfirmed', cause:error});
    }
    throw error;
  }
}

export const workspaceApi = {
  myWork: payload => request(studio + 'my-work/', 'POST', payload),
  myWorkMember: id => request(studio+'my-work/'+Number(id)+'/'),
  contentBank:fields=>request(studio+'content-bank/','POST',fields),
  contentBankSync:(action,id)=>request(studio+'content-bank/sync/','POST',{action,id}),
  contentBankStamp:id=>request(studio+'content-bank/sync-status/?card='+encodeURIComponent(id),'GET',undefined,{timeoutMs:5000}),
  contentBankReceipts:ids=>request(studio+'content-bank/sync-status/?jobs='+ids.join(','),'GET',undefined,{timeoutMs:3500}),
  contentBankHistory:id=>request(studio+`content-bank/${Number(id)}/history/`),
  contentBankDiff:(id,params='')=>request(studio+`content-bank/${Number(id)}/diff/${params}`),
  contentBankDeleted:before=>request(studio+'content-bank/sync-status/?deleted=1'+(before?'&before='+encodeURIComponent(before):'')),
  contentBankRestore:(id,revision_id,expected_revision)=>request(studio+`content-bank/${Number(id)}/restore/`,'POST',{revision_id,expected_revision}),
  contentBankConflict:(id,body)=>request(studio+`content-bank/conflicts/${id}/`,body?'POST':'GET',body),
  reminders: fields => request(studio+'reminders/','POST',fields),
  archive: () => request(studio + 'state/?view=archive'),
  load: timeoutMs => request(studio + 'state/', 'GET', undefined, {timeoutMs}),
  logout: () => request('/api/auth/logout/', 'POST', {}),
  detail: id => request(taskUrl(id) + 'details/'),
  create: createTask,
  bookmark:(id,fields)=>request(taskUrl(id)+'links/',fields.link_id?'DELETE':'POST',fields),
  effort:(id,fields)=>request(taskUrl(id)+'effort/','POST',fields),
  transfer:fields=>request(studio+'transfer/','POST',fields,{timeoutMs:60000}),
  patch: (item, payload) => request(taskUrl(item.id), 'PATCH', {...payload, expected_updated_at:item.updatedAt}),
  taskSchedule: tasks => request(studio + 'schedule/', 'POST', {tasks}),
  taskReminder: (id,note) => request(studio + `tasks/${Number(id)}/reminder/`, 'POST', {note}),
  inbox:()=>request(studio+'reminders/'),
  talk: (fields={}, method='GET') => request(studio+'talk/', method, method==='GET'?undefined:fields),

  project: (flow,action,fields={}) => request(studio + 'projects/' + (flow ? Number(flow.id)+'/' : ''), flow?'PATCH':'POST',
    {action,revision:flow?.revision,...fields}),
  projectAccess: id => request(studio + 'projects/' + Number(id) + '/', 'GET', undefined, {timeoutMs:15000}),
  projectReportData: id => request(studio + `projects/${Number(id)}/report-data/`),
  projectFeedbackReport: id => request(studio + `context-notes/?report_project=${Number(id)}`),
  changeProjectAccess: (id, fields) => request(studio + 'projects/' + Number(id) + '/', 'PATCH', {action:'access',...fields}, {timeoutMs:45000}),
  shareProjectAccess: (id, fields) => request(studio + 'projects/' + Number(id) + '/', 'PATCH', {action:'access_bulk',...fields}, {timeoutMs:45000}),
  projectVisibility: (id, fields) => request(studio + 'projects/' + Number(id) + '/', 'PATCH', {action:'access_policy',...fields}, {timeoutMs:45000}),
  pinNote:(type,id,note,pinned)=>request((type==='project'?studio+'projects/'+Number(id)+'/notes/':taskUrl(id)+'comments/')+
    Number(note)+'/','PATCH',{pinned}),
  projectNote: async (flow,body,parent,clientId) => {
    const result=await request(studio+`projects/${Number(flow.id)}/notes/`, 'POST', {
      body,parent_id:parent?Number(parent):null,client_id:clientId,
    });
    if (result.ok!==true || !Number.isSafeInteger(result.id) || result.note?.id!==String(result.id)) {
      throw Object.assign(new Error('The note save could not be confirmed. Retry with the same text.'), {code:'request_unconfirmed'});
    }
    return result;
  },
  editNote: (scope,note,body) => {
    const [type,id] = scope.split('/');
    const path = type==='project'?`${studio}projects/${Number(id)}/notes/`:`${taskUrl(id)}comments/`;
    return request(path+`${Number(note.id)}/`,'PATCH',{body,expected_updated_at:note.updatedAt});
  },
  milestone: (flow,entry,fields) => request(studio+`projects/${Number(flow.id)}/milestones/`+(entry?`${Number(entry.id)}/`:''),
    entry?'PATCH':'POST',{...fields,expected_updated_at:entry?.updatedAt}),
  projectFiles: (id,path) => request(`/api/platform/projects/${Number(id)}/structure/?path=${encodeURIComponent(path)}`),
  projectUpload: (id,path,file) => {
    const body=new FormData();
    body.set('action','upload');
    body.set('path',[path,file.name].filter(Boolean).join('/'));
    body.set('file',file);
    return request(`/api/platform/projects/${Number(id)}/structure/?receipt=1`,'POST',body).then(result=>{
      if (result.ok!==true || result.path!==body.get('path')) {
        throw Object.assign(new Error('The upload could not be confirmed. Check the folder before retrying.'), {code:'request_unconfirmed'});
      }
      return result;
    });
  },
  idea: (id,action,fields={}) => request(studio+'ideas/'+(id?Number(id)+'/':''),id?'PATCH':'POST',{action,...fields}),
  result: (id,action,fields) => request(studio+`results/${Number(id)}/`,'PATCH',{action,...fields}),
  okrs: fields => request(studio+'okrs/','POST',fields),
  okrOwner: (kind,id,owner_id) => request(studio+`okr-owner/${kind}/${Number(id)}/`,'PATCH',{owner_id}),
  area: async (id, fields) => {
    const result = await request(studio+'areas/'+(id?Number(id.slice(5))+'/':''),id?'PATCH':'POST',fields);
    if (fields.action === 'area' && (result.ok !== true || !Number.isSafeInteger(result.area?.id)
        || result.id !== result.area.id || (id && id !== 'area-'+result.id)
        || result.area.name !== fields.title || result.area.owner_id !== fields.owner_id
        || typeof result.area.updated_at !== 'string')) {
      throw Object.assign(new Error('The work area save could not be confirmed. Reload and check your changes.'), {code:'request_unconfirmed'});
    }
    return result;
  },
  addMember: (fields) => request(studio+'members/','POST',fields),
  teamAccounts: () => request('/api/platform/team/'),
  updateTeamAccount: (id,fields) => request(`/api/platform/team/${Number(id)}/`,'PATCH',fields),
  resetTeamPassword: (id,password) => request(`/api/platform/team/${Number(id)}/password-reset/`,'POST',{mode:'temporary',password}),
  profile: (id,fields) => request(studio+(id?'members/'+Number(id)+'/':'profile/'),'PATCH',fields),
  template: fields => request(studio+'templates/','POST',fields),
  templateVersion: (id,number) => request(studio+`templates/${Number(id)}/revisions/${Number(number)}/`),
  fileRevisions: (id,path,version) => request(`/api/platform/projects/${Number(id)}/file-revisions/?path=${encodeURIComponent(path)}`+
    (version?'&revision_id='+Number(version):'')),
  meetingSeries: (id,end_date,original_end_date) => request(studio+'meeting-series/'+Number(id)+'/','PATCH',{end_date,original_end_date}),
  notebook: fields => request(studio + 'notebook/', 'PATCH', fields),
  notebookImage: (file,scope) => {
    const body=new FormData();
    body.set('file',file);
    for (const [key,value] of Object.entries(scope)) body.set(key,value);
    return request(studio+'notebook/images/','POST',body);
  },
  sharedCalendar: fields => request(studio+'calendar/shared/','POST',fields),
  calendarNote: (note,method,fields={}) => request(studio+'calendar/notes/'+(note?Number(note.id)+'/':''),method,{
    ...fields,expected_updated_at:note?.updatedAt,
  }),
  inboxPreferences: inbox => request(studio + 'preferences/', 'PATCH', {inbox}),
  preferences: showroom => request(studio + 'preferences/', 'PATCH', {showroom}),
  showroomView: showroom_view => request(studio + 'preferences/', 'PATCH', {showroom_view}),
  reviewInterval: days => request(studio+'review-interval/','PATCH',{days}),
  canvasVersion: (flow,action,fields) => request(studio+`projects/${Number(flow.id)}/canvas/`, 'PATCH', {
    revision:flow.canvasRevision,action,...fields,
  }),
  review: (flow,id,findings) => request(studio+`projects/${Number(flow.id)}/review/`,'POST',{
    revision:flow.canvasRevision,id,findings,
  }),
  canvas: (flow,canvas) => request(studio+`projects/${Number(flow.id)}/canvas/`, 'PATCH', {
    revision:flow.canvasRevision, canvas,
  }),
  workflowSchedule: (flow,schedule) => request(studio+`projects/${Number(flow.id)}/canvas/`, 'PATCH', {
    action:'schedule', revision:flow.canvasRevision, schedule,
  }),
  dependencies: changes => request(studio + 'dependencies/', 'POST', {
    changes: changes.map(({from,to,action})=>({predecessor_id:Number(from),task_id:Number(to),action})),
  }),
  addCheck: (id, label) => request(taskUrl(id) + 'checklist/', 'POST', {title:label}),
  editCheck: (id, entry, fields) => request(taskUrl(id) + `checklist/${Number(entry.id)}/`, 'PATCH', {
    ...fields, expected_updated_at:entry.updatedAt,
  }),
  check: (id, entry, done) => request(taskUrl(id) + `checklist/${Number(entry)}/`, 'PATCH', {is_completed:done}),
  removeCheck: (id, entry) => request(taskUrl(id) + `checklist/${Number(entry)}/`, 'DELETE', {}),
  note: (id, body, members, parentId) => request(taskUrl(id) + 'comments/', 'POST', {
    body, mention_user_ids:members.map(Number), ...(parentId?{parent_id:Number(parentId)}:{}),
  }),
  upload: (id, file) => {
    const body = new FormData();
    body.set('file', file);
    return request(taskUrl(id) + 'attachments/', 'POST', body);
  },
  workflow: (id, payload) => request(taskUrl(id) + 'workflow/', 'POST', payload),
  workflowTemplates: () => request('/api/platform/task-workflow-templates/'),
  connectGoogleCalendar: () => request(studio+'calendar/google/', 'POST', {}),
  meeting: (id, payload) => request(studio+'meetings/'+(id?encodeURIComponent(id)+'/':''), id?'PATCH':'POST', payload),
  markRead: ids => request('/api/task-notifications/in-app/', 'PATCH', {ids:ids.map(Number)}),
};
