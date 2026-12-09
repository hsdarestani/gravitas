const studio = '/api/workspace-v2/';
const taskUrl = id => `${studio}tasks/${Number(id)}/`;

const messages = {
  area_not_found: 'This work area is no longer available. Reload the workspace to see the current list.',
  area_name_exists: 'A work area with that name already exists.',
  invalid_work_area: 'Check the work area name and select an active workspace member as its lead.',
  work_area_changed_elsewhere: 'Someone edited this work area. Reopen it to review their changes before saving.',
  workflow_export_empty: 'Add at least one task to the workflow before exporting.',
  workflow_export_restricted_tasks: 'This workflow contains restricted tasks and cannot be exported.',
  workflow_export_external_links: 'This workflow links to another project or its tasks and cannot be exported.',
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
  native_folder_unavailable: 'This folder is unavailable in Nextcloud for your account. Check the folder or ask a project manager to review access.',
  studio_project_storage_pending: 'Nextcloud project files are being prepared. Try again shortly.',
  existing_account_required: 'Enter the email of an active GraviQuest account.',
  account_exists: 'This account already exists. Use Add existing account.',
  password_invalid: 'Choose a stronger temporary password.',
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
  invalid_duration: 'Enter a valid task duration.',
  invalid_task_access: 'Check the selected task access and team members.',
  invalid_creation_request_id: 'This task submission could not be identified. Reopen the form and try again.',
  creation_request_payload_mismatch: 'The original task was already saved. Check the project before creating another task.',
  task_requires_due_date: 'This task needs a planned finish date in the canonical plan.',
};

let csrfToken;

export async function request(path, method = 'GET', body, {timeoutMs = 20000} = {}) {
  const headers = new Headers({Accept: 'application/json'});
  if (method !== 'GET') {
    if (!csrfToken) {
      csrfToken = (await request('/api/workspace-v2/csrf/', 'GET', undefined, {timeoutMs})).csrf_token;
    }
    headers.set('X-CSRFToken', csrfToken);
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
    throw Object.assign(new Error(messages[code] || 'Workspace could not complete this request. Check your changes and try again.'), {code, status:response.status});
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
  load: timeoutMs => request(studio + 'state/', 'GET', undefined, {timeoutMs}),
  logout: () => request('/api/auth/logout/', 'POST', {}),
  detail: id => request(taskUrl(id) + 'details/'),
  create: createTask,
  patch: (item, payload) => request(taskUrl(item.id), 'PATCH', {...payload, expected_updated_at:item.updatedAt}),
  project: (flow,action,fields={}) => request(studio + 'projects/' + (flow ? Number(flow.id)+'/' : ''), flow?'PATCH':'POST',
    {action,revision:flow?.revision,...fields}),
  projectAccess: id => request(studio + 'projects/' + Number(id) + '/', 'GET', undefined, {timeoutMs:15000}),
  changeProjectAccess: (id, fields) => request(studio + 'projects/' + Number(id) + '/', 'PATCH', {action:'access',...fields}, {timeoutMs:45000}),
  shareProjectAccess: (id, fields) => request(studio + 'projects/' + Number(id) + '/', 'PATCH', {action:'access_bulk',...fields}, {timeoutMs:45000}),
  projectVisibility: (id, fields) => request(studio + 'projects/' + Number(id) + '/', 'PATCH', {action:'access_policy',...fields}, {timeoutMs:45000}),
  projectNote: async (flow,body,parent,clientId) => {
    const result=await request(studio+`projects/${Number(flow.id)}/notes/`, 'POST', {
      body,parent_id:parent?Number(parent):null,client_id:clientId,
    });
    if (result.ok!==true || !Number.isSafeInteger(result.id) || result.note?.id!==String(result.id)) {
      throw Object.assign(new Error('The note save could not be confirmed. Retry with the same text.'), {code:'request_unconfirmed'});
    }
    return result;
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
  calendarNote: (note,method,fields={}) => request(studio+'calendar/notes/'+(note?Number(note.id)+'/':''),method,{
    ...fields,expected_updated_at:note?.updatedAt,
  }),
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
  dependencies: changes => request(studio + 'dependencies/', 'POST', {
    changes: changes.map(({from,to,action})=>({predecessor_id:Number(from),task_id:Number(to),action})),
  }),
  addCheck: (id, label) => request(taskUrl(id) + 'checklist/', 'POST', {title:label}),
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
