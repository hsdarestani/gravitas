import {initializeProjectRecords} from './project-records.js';
import {tidyWorkflow} from './workflow-layout.js';

const statuses = {
  draft:'idea', ready:'backlog', active:'doing', waiting:'backlog',
  needs_review:'doing', retest:'doing', blocked:'backlog', done:'done', archived:'done',
};
export const canonicalStatus = {idea:'draft', backlog:'ready', doing:'active', done:'done'};
export const importanceByPriority = {p0:10, p1:8, p2:5, p3:2};
export function priorityByImportance(importance) {
  if (importance >= 9) return 'p0';
  if (importance >= 7) return 'p1';
  return importance >= 4 ? 'p2' : 'p3';
}

const timeZone = 'Asia/Tehran';
const dayFormat = new Intl.DateTimeFormat('en-CA', {timeZone, year:'numeric', month:'2-digit', day:'2-digit'});
const timeFormat = new Intl.DateTimeFormat('en-GB', {timeZone, hourCycle:'h23', hour:'2-digit', minute:'2-digit'});
const id = value => value == null ? '' : String(value);
const areaId = value => value ? `area-${value}` : 'core';
const projectId = value => value ? String(value) : 'unassigned';
const colors = ['#8fcfe7','#91d9b8','#bfaae8','#f2bc83','#e9a5b9','#9cb5ea','#d8cb86'];
const symbols = {content:'play', research:'target', commercial:'briefcase', technology:'layout', operations:'flow'};

export function taskSummaryData(row, actor) {
  const override = row.schedule_override || {};
  const recordedStart = Object.hasOwn(override,'start_date') ? override.start_date || '' : row.planned_schedule?.start_date || '';
  const recordedDue = override.use_canonical_due ? row.due_date || '' : row.planned_schedule?.end_date || row.due_date || '';
  return {
    id:id(row.id), project:projectId(row.project_id), title:row.title, description:row.description,
    owners:[id(row.owner_id)], collaboratorIds:(row.contributor_ids||[]).map(id), visibility:row.private?'private':'workspace',
    allowedMembers:(row.allowed_members||[]).map(id), canEditAccess:row.can_edit_access, viewerId:id(actor),
    status:statuses[row.status], canonicalStatus:row.status, archived:row.status === 'archived',
    priority:row.priority || 'p2', labels:row.labels || [], checklistCount:row.checklist_count || 0,
    canEdit:row.can_edit, canComment:row.can_comment, icon:row.workflow_state ? 'flow' : 'circle',
    durationDays:row.duration_days ?? (row.planned_schedule ? Math.round((Date.parse(row.planned_schedule.end_date) -
      Date.parse(row.planned_schedule.start_date))/86400000)+1 : null), importance:importanceByPriority[row.priority] ?? 5,
    dueDate:recordedDue, startDate:recordedStart, recordedDue, recordedStart, handoffDate:'',
    startedAt:row.started_at, completedAt:row.completed_at, updatedAt:row.updated_at,
    parentId:id(row.parent_id), meetingId:id(row.meeting_id),bankSource:row.bank_source, effort:row.effort||{},
    workflowState:row.workflow_state, workflowPosition:row.workflow_position,
    blockedByDependency:row.blocked_by_dependency, blockedReason:row.blocked_reason,
    predecessorIds:row.predecessor_ids.map(id), notes:[], checklist:[], workflowChecklist:row.workflow_checklist||[], attachments:[], history:[],
    dod:row.definition_of_done ? row.definition_of_done.split('\n').filter(Boolean).map(label=>({label,done:row.status==='done'})) : [],
    x:140, y:140,
  };
}

// Only accept a server-confirmed, currently visible standalone record. Full
// state reconciliation still runs after this fast path.
export function insertConfirmedTask(data, result) {
  const row = result?.task;
  const position=result?.canvas_position;
  if (!row || row.id !== result.id || !Number.isSafeInteger(row.id) ||
      !Array.isArray(row.predecessor_ids) || (row.predecessor_ids.length && !position) ||
      row.parent_id || data.tasks.some(item => item.id === id(row.id))) return false;
  const item = taskSummaryData(row, data.actor);
  const flow = data.projects.find(project => project.id === item.project);
  if (!flow) return false;
  if (position) {
    if (!Number.isInteger(position.x)||!Number.isInteger(position.y)||result.canvas_revision!==flow.canvasRevision+1||
        item.predecessorIds.some(id=>!data.tasks.some(task=>task.id===id&&task.project===flow.id))) return false;
    Object.assign(item,position);
    flow.canvasRevision=result.canvas_revision;
    flow.positions={...flow.positions,[item.id]:position};
    flow.savedCanvas={...flow.savedCanvas,positions:flow.positions};
    flow.edges.push(...item.predecessorIds.map(predecessor=>[predecessor,item.id]));
  } else {
    const items = [...data.tasks.filter(task => task.project === flow.id), item];
    const {tasks:layout} = tidyWorkflow(flow, items);
    Object.assign(item, flow.positions?.[item.id] || layout.get(item.id));
  }
  data.tasks.push(item);
  return true;
}

export function updateConfirmedTask(data, result) {
  const row = result?.task;
  const item = data.tasks.find(task => task.id === id(result?.id));
  if (!item || !row || row.id !== result.id || projectId(row.project_id) !== item.project) return false;
  if (result.task_projection === 'metadata') {
    // The response confirms only the edited record. Preserve graph structure,
    // resolved schedule dates, workflow, and the task's open detail state.
    const summary = taskSummaryData({...row, predecessor_ids:[]}, data.actor);
    for (const key of ['title','description','owners','collaboratorIds','visibility','allowedMembers',
      'canEditAccess','canEdit','canComment','priority','labels','checklistCount','importance','dod','updatedAt']) {
      item[key] = summary[key];
    }
    if (row.duration_days != null) item.durationDays = summary.durationDays;
    return true;
  }
  if (!Array.isArray(row.predecessor_ids) || row.predecessor_ids.length ||
      row.parent_id || item.parentId || item.predecessorIds.length) return false;
  const {x, y, notes, checklist, attachments, history, ...summary} = taskSummaryData(row, data.actor);
  Object.assign(item, summary);
  return true;
}

function workAreaData(row) {
  return {
    id:areaId(row.id), title:row.name, lead:id(row.owner_id), icon:symbols[row.key] || 'layout',
    updatedAt:row.updated_at,
  };
}

export function applyConfirmedWorkArea(areas, row) {
  const saved = workAreaData(row);
  const existing = areas.find(area => area.id === saved.id);
  if (existing) Object.assign(existing, saved);
  else {
    const coreIndex = areas.findIndex(area => area.id === 'core');
    areas.splice(coreIndex < 0 ? areas.length : coreIndex, 0, saved);
  }
}

export function notificationRecord(row,tasksById) {
  return {id:id(row.id),actor:id(row.actor?.id),actorName:row.actor?.name,actionable:row.actionable,text:row.title,reason:row.event_type,
    task:id(row.task_id),project:id(row.project_id)||(tasksById instanceof Map?tasksById.get(id(row.task_id))?.project:undefined),
    at:row.created_at,read:row.read,body:row.body,url:row.url,
    reminderType:row.reminder_type,reminderTarget:row.reminder_target};
}

export function workspaceData(payload) {
  const areas = payload.areas.map(workAreaData);

  const projects = payload.projects.filter(row=>!row.idea_id).map(row => initializeProjectRecords({
    id:id(row.id), area:areas.some(area => area.id === areaId(row.process_id)) ? areaId(row.process_id) : 'core',
    title:row.title, description:row.description, owner:id(row.owner_id),
    state:row.outcome || (row.archived ? 'done' : 'active'), canEdit:row.can_edit, canManageAccess:row.can_manage_access === true,
    workflowReview:row.workflow_review,
    kpis:row.kpis||[], draftReport:row.draft_report, completions:row.completions||[],
    revision:row.revision||0, workReport:row.work_report,
    edges:row.canvas.handoffs||[], groups:row.canvas.groups, frames:row.canvas.frames, layoutArrows:row.canvas.arrows, arrowLabels:row.canvas.arrow_labels||{},
    canvasRevision:row.canvas_revision, positions:row.canvas.positions, scheduleStart:row.canvas.start_date,
    deadlineMode:row.canvas.deadline_mode||'optional',
    scheduleDeadline:row.canvas.deadline || '', scheduleDuration:row.canvas.duration_days ?? null,
    savedCanvas:row.canvas,
    loops:row.canvas.loops||[], projectNodes:row.canvas.nodes||[], scheduleEndTime:row.canvas.end_time,
    canvasVersions:(row.canvas_versions||[]).map(version=>({...version,snapshot:{
      nodes:[...Object.entries(version.canvas.positions).map(([id,point])=>({id,...point})),...(version.canvas.nodes||[])],
      frames:version.canvas.frames,edges:version.canvas.handoffs||[],
    }})),
    milestones:[], notes:row.notes||[], updates:row.updates||[], ideaId:id(row.idea_id), ideaSource:id(row.idea_source),
  }));
  if (payload.tasks.some(task => !task.project_id)) {
    projects.push(initializeProjectRecords({
      id:'unassigned', area:'core', title:'Unassigned work', description:'',
      owner:'', canEdit:payload.can_create_task, edges:[], groups:[], loops:[], milestones:[], notes:[], updates:[],
    }));
  }
  if (projects.some(project => project.area === 'core')) {
    areas.push({id:'core', title:payload.workspace.name, lead:'', icon:'briefcase'});
  }
  const projectsById = new Map(projects.map(project => [project.id, project]));
  const tasks = payload.tasks.filter(row=>projectsById.has(projectId(row.project_id))).map(row => taskSummaryData(row, payload.actor.id));
  const tasksById = new Map(tasks.map(item => [item.id, item]));
  for (const item of tasks) {
    const project = projectsById.get(item.project);
    for (const predecessor of item.predecessorIds) {
      if (tasksById.get(predecessor)?.project === project.id) {
        project.edges.push([predecessor, item.id]);
      }
    }
  }
  const byProject = Map.groupBy(tasks, item => item.project);
  for (const project of projects) {
    const items=byProject.get(project.id)||[];
    const needsPlacement=items.some(item=>!item.archived&&item.status!=='idea'&&!project.positions?.[item.id]);
    const layout=needsPlacement?tidyWorkflow(project,items).tasks:null;
    for (const item of items) Object.assign(item,project.positions?.[item.id] || layout?.get(item.id));

  }
  for (const row of payload.milestones) {
    const flow=projectsById.get(id(row.project_id));
    if (!flow) continue;
    flow.milestones.push({
      id:id(row.id),title:row.title,deadline:flow.deadlineMode==='none'?'':flow.scheduleDeadline||'',
      completed:row.status==='done',owner:id(row.owner_id),
      tasks:(row.task_ids||[]).map(id),updatedAt:row.updated_at,completedAt:row.completed_at,description:'',
    });
  }
  const notifications=payload.notifications.map(row=>notificationRecord(row,tasksById));
  const meetings = payload.meetings.map(row => {
    const start = new Date(row.scheduled_for);
    const end = new Date(start.getTime() + row.duration_minutes * 60000);
    const completed = row.google?.cancelled||['done', 'archived'].includes(row.status);
    return {id:id(row.id), startAt:row.scheduled_for,durationMinutes:row.duration_minutes, date:dayFormat.format(start), time:timeFormat.format(start),
      google:row.google, seriesId:row.seriesId, pinnedNote:row.pinnedNote, realId:id(row.real_id),
      end:dayFormat.format(start) === dayFormat.format(end) ? timeFormat.format(end) : '',
      owner:id(row.owner.id), participants:(row.participant_ids||[]).map(id), title:row.title,
      note:row.notes, decisions:row.decisions||'', area:row.process_id?areaId(row.process_id):'', agenda:row.agenda||[], refs:row.refs||[],
      followups:row.followups||[],
      completedAt:completed ? row.scheduled_for : null};
  });
  const objectives = payload.objectives.map(row => ({
    id:'objective-'+row.id, code:row.code, title:row.title, subtitle:row.description,
    quarter:row.quarter, startDate:row.start_date, dueDate:row.due_date, results:row.results.map(result => ({
      id:id(result.id), code:result.code, label:result.title, unit:result.unit,
      detail:result.description, targetText:result.target_text, priority:result.priority,
      metricName:result.metric_name, dueDate:result.due_date, monthly:result.monthly_milestones||[], target:result.target == null ? null : Number(result.target),
    })),
  }));
  const results = Object.fromEntries(payload.objectives.flatMap(row => row.results).map(kr => [
    id(kr.id), {baseline:kr.baseline == null ? null : Number(kr.baseline), links:kr.links||[],
      checkIns:(kr.checkins||[]).map(entry=>({...entry,actor:id(entry.actor),value:entry.value == null ? null : Number(entry.value)})), current:kr.current == null ? null : Number(kr.current)},
  ]));
  const owners = Object.fromEntries(payload.objectives.flatMap(row => [
    ['objective-'+row.id,id(row.owner_id)], ...row.results.map(kr=>[id(kr.id),id(kr.owner_id)]),
  ]));

  const templates = payload.templates.map(entry=>{
    const tasks=entry.steps.map((title,index)=>({title,id:`${entry.id}-${index+1}`,description:'',icon:'circle',x:0,y:0}));
    return {...entry,tasks, groups:[],frames:[],layoutArrows:[],loops:[],
      edges:tasks.slice(1).map((item,index)=>[tasks[index].id,item.id])};
  });
  const dailyLogs = {};
  const actor = id(payload.actor.id);
  const confirmedReports = {};
  for (const row of payload.daily_reports) {
    (confirmedReports[row.date] ||= []).push(row);
  }
  for (const entry of payload.notebooks||[]) {
    (dailyLogs[actor] ||= {})[entry.date] = entry;
  }
  return {
    actor:id(payload.actor.id), workspace:payload.workspace, pulsarControl:payload.pulsar_control===true, googleCalendar:payload.google_calendar||{},
    team:payload.members.map((person,index)=>({...person,id:id(person.id),color:person.color||colors[index % colors.length],
      role:['owner', 'admin'].includes(person.role) ? 'Admin' : 'Member'})),
    areas, projects, tasks, meetings, notifications, objectives, okrs:{owners, results},
    taskPresets:payload.areas.flatMap(area=>(area.studio_task_presets||[]).map(preset=>({...preset,area:areaId(area.id)}))),
    log:payload.activity||[], ideas:(payload.ideas||[]).map(row=>({
      ...row,id:id(row.id),author:id(row.author),area:row.process_id?areaId(row.process_id):'',
      draftProject:row.state==='brought'?null:id(row.project_id),project:row.state==='brought'?id(row.project_id):null,
    })), dailyLogs, confirmedReports, meetingSeries:payload.meeting_series||[], sharedCalendars:payload.shared_calendars||[], calendarNotes:payload.calendar_notes||[],
    templates:[...(payload.project_templates||[]),...templates,...(payload.saved_templates||[])], showroomColors:payload.showroom_colors||{},
    canCreateTask:payload.can_create_task, showroomView:payload.showroom_view||{}, adminReviewDays:payload.admin_review_days,
    myWorkColumns:payload.my_work_columns||[],
    myWorkPlacements:payload.my_work_placements||{},
    personalChecklist:payload.personal_checklist||[],
    reminders:payload.my_reminders||[],
    reminderSettings:payload.reminder_settings||{},
    inboxPreferences:payload.inbox_preferences||{},
    talkConversations:(payload.talk?.conversations||[]).map(row=>({...row,id:String(row.id),peerId:row.peer_id? id(row.peer_id):null,participants:(row.participants||[]).map(person=>({...person,id:id(person.id)}))})),
    directMessages:(payload.talk?.messages||payload.direct_messages||[]).map(row=>({...row,id:String(row.id),conversationId:String(row.conversation_id||row.conversationId||''),senderId:row.sender?.id?id(row.sender.id):null,recipientId:row.recipient?.id?id(row.recipient.id):null})),
    sentReminders:payload.sent_reminders||{},
    contentBank:payload.content_bank||{},
  };
}

export function applyConfirmedChecklistItem(item, expectedId, result) {
  const row = result?.item;
  if (result?.ok !== true || !Number.isSafeInteger(row?.id) || id(row.id) !== expectedId
      || typeof row.title !== 'string' || typeof row.is_completed !== 'boolean') return false;
  const entry = item?.checklist?.find(candidate => candidate.id === expectedId);
  if (!entry) return false;
  Object.assign(entry, checklistData(row));
  if (result.ordered_ids) {
    const positions = new Map(result.ordered_ids.map((item, index) => [id(item), index]));
    item.checklist.sort((left, right) => (positions.get(left.id) ?? Infinity) - (positions.get(right.id) ?? Infinity));
  }
  return true;
}

function checklistData(row) {
  return {id:id(row.id), label:row.title, done:row.is_completed, ...('updated_at' in row ? {
    author:row.created_by?.name, assignedTo:id(row.assigned_to?.id), assignedName:row.assigned_to?.name,
    completedBy:row.completed_by?.name, completedAt:row.completed_at, createdAt:row.created_at,
    editedBy:row.edited_by?.name, editedAt:row.edited_at, updatedAt:row.updated_at,
  } : {})};
}

export function taskDetailsData(payload) {
  return {
    checklist:payload.checklist.map(checklistData),
    notes:payload.comments.map(row=>({id:id(row.id), actor:id(row.author.id), body:row.body, at:row.created_at, updatedAt:row.updated_at,
      mentions:row.mentions.map(person=>id(person.id)), parentId:id(row.parent_id),pinnedAt:row.pinned_at})),
    attachments:payload.attachments, links:payload.links||[],
    history:payload.events.map(row=>({
      id:id(row.id), actor:id(row.actor?.id), text:row.detail?.title || row.action, at:row.created_at,
      body:row.report?.summary || '', action:row.action,
    })),
    workflow:payload.workflow ? {...payload.workflow, final_approval:payload.workflow.final_approval?.by ? payload.workflow.final_approval : null} : null,
  };
}
