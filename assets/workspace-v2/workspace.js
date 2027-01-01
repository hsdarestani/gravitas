import { inboxCopy } from './inbox-copy.js';
import { contentBankUI } from './content-bank.js?v=studio-bank-v2';
import { projectStory } from './project-story.js';
import { defaultReminderSettings, meetingParticipant, meetingStart, systemReminderPlan } from './system-reminders.js';
import { reminderWindow } from './personal-reminders.js';
import { renderNoteMarkup, applyMarkup } from './note-markup.js';
import {durationIssue,isDuration,isScheduleDate,maxTaskDays} from './task-schedule.js';
import {effectiveTaskDates,offsetScheduleDate,rescheduledTasks,scheduleConflicts,workspaceSchedules} from './workflow-schedule.js';
import {bindWorkflowTimeline,timelineLayout} from './workflow-timeline.js';
import {administrationUI} from './workspace-admin.js';
import {dataManagement} from './data-management.js';
import {reviewIntervals} from './admin-insights.js';
import {kpiDisplay} from './kpi-display.js';
import {focusedLayout,relationshipLayout} from './network-layout.js';
import {priorities,reviewRows,visibleReviews,reviewSummary,reviewMode} from './okr-review.js?v=studio901-4';
import {objectives,northStar,objectiveById,resultById,metricValue,resultProgress,setObjectives} from './roadmap-okrs.js';
import {daysLabel,taskDayLoad} from './workload-days.js';
import {uniqueDailyBlocks} from './daily-dedupe.js';
import {allowsProjectLink, linkedHalfWidth, linkedNode, projectGate, projectNodes, unmetWorkflowSteps} from './linked-projects.js';
import {orderedTaskRows} from './task-table-sort.js';
import {templateFlowLayout} from './template-flow.js';
import { attachIdeaWorkflow, ideaArea, isArchivedProject, projectInWork, projectSignals } from './project-lifecycle.js';
import { calendarRange, calendarState, calendarUI, inPeriod, periodChoices } from './calendar.js?v=coordination1';


import { downloadReport, httpLinkParts, reportPreview } from './report-export.js';
import { profilePhoto, validPhoto } from './member-profile.js';
import { captureCanvasVersion, restoreCanvasVersion } from './canvas-versions.js';
import { floatingDialog, blockerTooltips } from './workspace-interactions.js';
import { canReadTask, canReadEvent } from './task-access.js';
import { weightedMosaic } from './showroom-layout.js';

import { tidyWorkflow } from './workflow-layout.js';
import { canvasHistory, gridCoordinate, moveSelection, sameCanvas } from './workflow-builder.js';
import { workflowMarkdown, parseWorkflowMarkdown, downloadWorkflow, maxBytes, emptyWorkflowMessage, workflowPrompt } from './workflow-markdown.js';
import { icons, statuses } from './data.js';
import { workspaceApi } from './studio-api.js?v=task-tools1';
import { mountContextNotes, mentionDirectory } from './context-notes.js';
import { installMentions } from './mentions.js';
import { reviewStatusLabel } from './workflow-review.js';
import './workspace-activity.js';
import { attachMeetingImport, meetingImportForm } from './meeting-import.js';
import { notificationRecord, canonicalStatus, priorityByImportance, taskDetailsData, workspaceData, insertConfirmedTask, updateConfirmedTask, applyConfirmedWorkArea, applyConfirmedChecklistItem } from './studio-data.js?v=task-tools1';
import { clearConfirmedNoteDraft, studioWrites } from './studio-writes.js';
import { notebookSaves } from './notebook-saves.js';
import { myWorkUI } from './my-work.js?v=studio-personal-v2';
import { asDate, dayAt, dayIndex, planLayout, timeZone, timing, today } from './timing.js';
import {findMeeting, meetingsInWindow, seriesOccurrence, weeklyDay} from './meeting-series.js';
import { containsFrame, containsPoint, frameBox, frameHierarchy, frameKey, groupKey, resizeBox, shapeArrow, shapeId, shapeKind } from './workflow-frames.js';
import { completionRecord, initializeProjectRecords, reportReady, upgradeProjectRecords } from './project-records.js';
import { eventsForDay, markRead, noteRecipients, notifications, recipientsFor, threadNotes } from './journal.js';

import { mountGravityGrid } from './gravity-header.js';
import { captureTemplate, materializeTemplate, reachable, starterTemplate, workflowStages } from './planning.js';

const app = document.querySelector('#app');
const dialog = document.querySelector('#dialog');
const taskDialog = document.querySelector('#task-dialog');
const data = {};
let stateLoaded = false;
let personalWork,contentBank;
let restoringRoute = false;
let talkLoading = false;
let talkError = '';
const availableDetails = new Map();
const pendingDetails = new Map();
const detailsErrors = new Map();
const writes = studioWrites(
  async () => workspaceData(await workspaceApi.load(20000)),
  next => {
    availableDetails.clear();
    detailsErrors.clear();
    setStudioState(next);
  },
);

let projectSchedules;
const newNetworkState=()=>({type:'',area:'',owner:'',query:'',archived:false,inspect:false,focus:'',zoom:100});
const ui = {
  adminPlanning:'okrs', adminPlanArea:'', adminPlanOwner:'', adminMilestoneState:'', adminMeetingState:'',
  adminMeetingOwner:'', adminReportState:'', adminReportArea:'', adminActivityQuery:'', adminActivityType:'',
  adminActivityWindow:'', adminActivityLimit:30,
  ideasView:'bank',okr:'',kr:'',okrsView:'results', allGraph:newNetworkState(), areaGraphs:new Map(), areaViews:new Map(),
  linkReturns:[], periods:{meetings:'next7'}, tableSort:new Map(), locatedTask:null, calendars:{mine:calendarState(),team:calendarState(),project:calendarState()},
  page:'mine', myView:'board', area:null, project:null, task:null, view:'flow', detail:'details', builderView:'graph', builderSnap:true,
  archiveView:'projects', archiveArea:'', archiveOutcome:'', actor:null, own:'all', admin:'overview', editor:false, ownerFilter:null,
  myWork:{filters:{query:'',project:'',priority:''}, selected:new Set()},
  mobileOpen:false, zoom:null, adminFilter:'', linkStart:null, timeView:'layout', taskReturn:null,
  showroom:{scope:'mine',query:'',area:'',owner:'',status:'',size:'priority',color:'signal',page:0}, idea:null, meeting:null,
  messagePeer:null, messageBox:'chats',
  expandedAreas:new Set(), inboxFilter:'all', dailyDate:today(), focusNote:null, replyNote:null, projectReply:null, focusProjectNote:null,
  taskQuery:'', taskStatus:'', taskOrder:'priority', myProject:'', workloadArea:'', workloadProject:'', workloadOwner:'', workloadStatus:'', builderTool:'select', builderSelection:new Set(), canvasUndo:[], placement:null, adminTaskFilter:'', adminOwnerFilter:'', adminProjectFilter:'', adminStateFilter:'', adminAreaFilter:'', adminActorFilter:''
};
let observer;
let resizeWorkflowGraph;
let unmountGravityGrid;
let toastTimer;
let lastFocus;
let renderedRoute;
let openReport;
const reportImageUrls = new Set();
const imageUrls = new Set();
const noteDrafts = new Map();
const builderDrafts = new Map();
const builderHistory = new Map();
const builderEdits = new Map();
const builderPlacements = new Map();
const builderSavingTasks = new Set();
const builderKey = id => ui.actor+'/'+id;
const annotationKey='gq-workflow-arrow-details';
let arrowDisplay={checklist:true,dod:true};
try {Object.assign(arrowDisplay,JSON.parse(localStorage.getItem(annotationKey)));} catch {}
let builderUnloadGuard=false;
const retainBuilderWork=event=>{event.preventDefault();event.returnValue=true;};
const newId = () => crypto.randomUUID();
const area = id => id===ideaArea.id?ideaArea:data.areas.find(item => item.id === id);
const project = id => data.projects.find(item => item.id === id);
const taskRecord = id => data.tasks.find(item => item.id === id);
const canSeeTask = item => canReadTask(item,ui.actor);
const needsSchedule=item=>!item.dueDate&&isOpen(item);
const task = id => {
  const item=taskRecord(id);
  return canSeeTask(item)?item:undefined;
};
const taskRefVisible = ref => !ref.startsWith('task:')||Boolean(task(ref.slice(5)));
const canSeeEvent = event => {
  if (!canReadEvent(event,ui.actor,taskRecord)) return false;
  // Legacy canvas history could include a task name without a task ID.
  if (event.task||event.relatedTasks||!event.project||
    !/^(Connected |Drew layout arrow from |Removed from workflow: )/.test(event.text)) return true;
  return !data.tasks.some(item=>item.project===event.project&&!canSeeTask(item)&&event.text.includes(item.title));
};
const inboxEvents = () => data.notifications.filter(canSeeEvent);
const dailyEvents = () => projectNotebook()
  ? visibleActivity().filter(entry=>entry.task&&entry.project===ui.project&&task(entry.task)).slice(0,40)
  : eventsForDay(data,ui.actor,ui.dailyDate).filter(canSeeEvent);
const visibleActivity = () => data.log.filter(canSeeEvent);
const person = id => data.team.find(member => member.id === id);
const currentProject = () => project(ui.project);
const currentActor = () => person(ui.actor);
const activeTasks = () => data.tasks.filter(item=>!item.archived&&canSeeTask(item));
const projectTasks = id => data.tasks.filter(item=>item.project===id&&!item.archived&&canSeeTask(item));
const workingTasks = () => activeTasks().filter(item=>{
  const flow=project(item.project);
  return flow?.area!==ideaArea.id&&projectInWork(flow);
});
const rawProjectTasks = id => data.tasks.filter(item=>item.project===id&&!item.archived);
function refreshDerivedSchedule() {
  projectSchedules=workspaceSchedules(data);
  for (const item of data.tasks) {
    if (item.archived||isArchivedProject(project(item.project))) continue;
    const enabled=project(item.project)?.deadlineMode!=='none';
    const startDate=enabled?item.recordedStart:'';
    const dueDate=enabled?item.recordedDue:'';
    Object.assign(item,{startDate,dueDate,handoffDate:dueDate});
  }
}
const isAdmin = () => currentActor()?.role === 'Admin';
const stagingAccounts = () => location.hostname === 'staging.graviquest.com' && isAdmin();
const isActiveProject = flow => flow?.state==='active';
const canManageProject = flow => Boolean(flow?.canEdit && isActiveProject(flow));
const canEdit = id => canManageProject(project(id));
const canCreateTask = id => data.canCreateTask && canManageProject(project(id));
const shapeExists = (flow,id) => {
  if (shapeKind(id)==='frame') return flow.frames.some(frame=>frame.id===shapeId(id));
  if (shapeKind(id)==='group') return flow.groups.some(group=>group.id===shapeId(id));
  if (linkedNode(flow,id)) return true;
  const item=taskRecord(id);
  return Boolean(item?.project===flow.id&&!item.archived&&item.status!=='idea');
};
const idFor = (group, items) => {
  let n = items.length+1;
  while (items.some(item => item.id === group + n)) n++;
  return group + n;
};
const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
const symbol = (name, extra = '') => `<svg class="ico ${extra}" viewBox="0 0 24 24" aria-hidden="true">${icons[name] || icons.circle}</svg>`;
const button = (action, label, icon, css = '', value = '') => `<button type="button" class="btn ${css}" data-action="${action}" data-value="${esc(value)}">${icon ? symbol(icon) : ''}${esc(label)}</button>`;
const iconButton = (action, label, icon, value = '', css = 'icon-btn') => `<button type="button" class="${css}" data-action="${action}" data-value="${esc(value)}" aria-label="${esc(label)}" title="${esc(label)}">${symbol(icon)}</button>`;
const tab = (group, key, label, icon, active) => `<button type="button" role="tab" aria-selected="${active === key}" class="tab" data-action="${group}" data-value="${key}">${icon ? symbol(icon) : ''}${esc(label)}</button>`;
const initials = member => member.name.split(/\s+/).slice(0,2).map(part => part[0]).join('').toUpperCase().slice(0,2);
const avatar = (member, css = '') => member ? `<span class="avatar ${css}" style="--person:${esc(member.color)}" aria-label="${esc(member.name)}" title="${esc(member.name)}">${validPhoto(member.photo)?`<img src="${member.photo}" alt="">`:esc(initials(member))}</span>` : '';
const memberAvatars = ids => `<span class="avatars">${ids.map(id => avatar(person(id),'small')).join('') || 'Unassigned'}</span>`;
const roleTitle = member => member.roleTitle || member.role;
const ownerName = id => person(id)?.name || 'Former member';
const dayTime = stamp => new Intl.DateTimeFormat(undefined,{timeZone,hour:'2-digit',minute:'2-digit'}).format(new Date(stamp));
const shortTime = stamp => new Intl.DateTimeFormat(undefined,{timeZone,month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'}).format(new Date(stamp));
const incoming = item => {
  const flow=project(item.project);
  return (flow?.edges||[]).filter(([,to])=>to===item.id).map(([from])=>workflowShape(flow,from)).filter(Boolean);
};
const waitingSteps = item => {
  const flow=project(item.project);
  const unfinished = [...new Set([
    ...unmetWorkflowSteps(flow,item.id,task,node=>linkDetails(node).gate),
    ...(item.predecessorIds||[]).filter(id=>task(id)?.status!=='done'),
  ])];
  if (item.blockedByDependency && !unfinished.length) unfinished.push('restricted');
  if (item.canonicalStatus === 'blocked' && !unfinished.length) unfinished.push('blocked');
  return unfinished;
};
const blockers = item => {
  const flow=project(item.project);
  return waitingSteps(item).map(id=>workflowShape(flow,id)).filter(Boolean);
};
const hasBlockers = item => waitingSteps(item).length>0;
const dialogGrip = () => '<button type="button" class="dialog-grip" aria-label="Move window with arrow keys. Home recenters." title="Drag to move. Double-click to recenter."></button>';
floatingDialog(taskDialog,'.task-modal-head');
floatingDialog(dialog,'.dialog-head');
const hideBlockerTip=blockerTooltips(id=>{
  const item=task(id);
  if (!item || !isOpen(item) || !hasBlockers(item)) return '';
  const names=blockers(item).map(previous=>previous.title);
  const count=waitingSteps(item).length;
  if (count>names.length) names.push('a restricted prerequisite');
  return item.blockedReason || 'Waiting on '+names.join(', ')+'.';
});
const visibleLoop = loop => Boolean(task(loop.from)&&task(loop.to));
const visibleGroup = group => group.members.length>0&&group.members.every(id=>task(id));
const rounds = item => (project(item.project)?.loops ?? []).filter(loop => loop.from === item.id);
const checklistReady = item => item.checklist.every(entry => entry.done);
const involved = item => item.owners.includes(ui.actor) || item.collaboratorIds.includes(ui.actor) || item.notes.some(note => note.mentions.includes(ui.actor));
const readableStatus = item => !isActiveProject(project(item.project))&&item.status!=='done'?'Closed':
  isOpen(item)&&hasBlockers(item)?'Blocked':statuses[item.status];
function statusChip(item) {
  if (item.archived) return '<span class="status">'+symbol('inbox')+'Archived</span>';
  const label = readableStatus(item);
  const tone=label==='Closed'?'quiet':label==='Blocked'?'blocked':item.status;
  const statusIcon=({quiet:'lock',blocked:'lock',idea:'light',backlog:'circle',doing:'play',done:'check'})[tone];
  return `<span class="status ${tone}">${symbol(statusIcon)}${label}</span>`;
}
function save() {
  announce('This change is unavailable in the current preview.','danger');
  return false;
}
function record(text, item = null, projectId = item?.project || ui.project, details = {}, preserveUndo = false) {
  if (!preserveUndo&&ui.canvasUndo.at(-1)?.flow===projectId) ui.canvasUndo=[];
  if (details.recipients) details={...details,recipients:Object.fromEntries(Object.entries(details.recipients).filter(([id])=>id!==ui.actor))};
  data.log.unshift({ id:newId(), actor:ui.actor,text,project:projectId,task:item?.id || null,at:new Date().toISOString(),...details });
  save();
}
function recordTask(text,item,details = {}) {
  record(text,item,item.project,details);
}
function announce(message,tone='') {
  const node = document.querySelector('#toast');
  node.dataset.tone=tone;
  node.textContent = message;
  node.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => node.classList.remove('show'), 3900);
}
try { document.documentElement.classList.toggle('wide-mode',localStorage.getItem('gq-wide')==='yes'); } catch {}
function header(tag = "header") {
  const location = ui.page === 'area' ? [area(ui.area)?.title, currentProject()?.title].filter(Boolean) : [{mine:'My work', inbox:'Inbox', messages:'Direct messages',availability:'Team availability', daily:'Daily log', showroom:'Showroom', ideas:'Content bank', meetings:'Meetings',calendar:'Calendar',profile:'My profile', admin:'Admin', areas:'All areas', workload:'Team workload', templates:'Templates',archive:'Archive',okrs:'OKRs', allgraph:'All work graph'}[ui.page]];
  const isLight = document.documentElement.dataset.theme === 'light';
  return `<${tag} class="topbar">
    ${iconButton('mobile-nav','Toggle navigation','menu','','icon-btn mobile-nav')}
    <div class="breadcrumbs" aria-label="Current location"><button class="home-crumb" data-action="page" data-value="mine" title="Go to My work">Workspace</button><span class="home-sep">${symbol('chevron')}</span>
    ${location.map((part,i) => i===location.length-1 ? `<strong>${esc(part)}</strong>` : `<button data-action="area" data-value="${esc(ui.area)}">${esc(part)}</button>${symbol('chevron')}`).join('')}</div>
    <div class="top-actions">
      <button class="btn ghost explore-button" aria-label="Explore" data-action="peek15" data-value="home">${symbol('layout')}<span>Explore</span></button>
      <button type="button" class="btn top-search" data-action="search" aria-label="Search workspace">${symbol('search')} <span>Search & actions</span><kbd>Ctrl K</kbd></button>
      ${iconButton('theme',isLight?'Use dark theme':'Use light theme',isLight?'moon':'sun')}
    </div>
  </${tag}>`;
}
function navButton(action, key, title, mark, active) {
  return `<button class="nav-button ${active ? 'active' : ''}" data-action="${action}" data-value="${esc(key)}" type="button" ${active?'aria-current="page"':''}>${symbol(mark)}<span>${esc(title)}</span>${active ? symbol('chevron','nav-arrow') : ''}</button>`;
}
const projectSignalInfo={
  blocked:['lock','Blocked work assigned to you'],
  overdue:['clock','Overdue work assigned to you'],
  ready:['play','Work ready or in progress for you'],
  completed:['check','Completed'],
  failed:['close','Failed'],
  active:['circle','Active project']
};
function projectNavigation(flow,active) {
  const signals=projectSignals(flow,projectTasks(flow.id),ui.actor,{blocked:hasBlockers,overdue:isOverdue});
  const labels=signals.map(signal=>projectSignalInfo[signal][1]).join(' · ');
  return `<button type="button" class="nav-button project-nav-button ${active?'active':''}" data-action="workflow" data-value="${esc(flow.id)}"
    ${active?'aria-current="page"':''} aria-label="${esc(flow.title)}" aria-description="${esc(labels)}" title="${esc(labels)}">
    <span class="project-nav-name">${esc(flow.title)}</span><span class="project-nav-signals" aria-hidden="true">
      ${signals.map(signal=>`<span class="project-signal ${signal}">${symbol(projectSignalInfo[signal][0])}</span>`).join('')}
    </span></button>`;
}
let archiveSource;
function archiveHierarchy() {
  if (archiveSource?.data !== data) {
    const source = archiveSource = {data};
    workspaceApi.archive().then(response => { source.rows=response.archive; })
      .catch(() => { source.failed=true; })
      .finally(() => { if (archiveSource===source && ui.page==='archive') render(); });
  }
  if (archiveSource.failed) return '<p role="alert">Could not load archived work. Reopen Archive to retry.</p>';
  if (!archiveSource.rows) return '<p role="status">Loading archived work…</p>';
  const tasksOnly=ui.archiveView==='tasks';
  const rows=archiveSource.rows.filter(p=>tasksOnly?p.tasks.length:p.archived);
  const areas=new Map(rows.map(p=>[String(p.area_id),p.area]));
  const visible=rows.filter(p=>(!ui.archiveArea||String(p.area_id)===ui.archiveArea)&&(!ui.archiveOutcome||p.outcome===ui.archiveOutcome));
  const controls=`<div class="archive-filters">
    ${adminSelect('archive-area','Filter archived work by work area',[['','All work areas'],...areas],ui.archiveArea)}
    ${adminSelect('archive-outcome','Filter by project outcome',[['','All outcomes'],['done','Done'],['failed','Failed'],['active','Active']],ui.archiveOutcome)}
    </div>`;
  if(ui.archiveView==='insights')return controls+archiveInsights(visible);
  if(!visible.length)return controls+'<p class="panel empty">No matching archived work</p>';
  return controls+visible.map(p=>{
    const tasks=p.tasks.map(t=>`<li>${esc(t.title)} <small>#${esc(t.id)}${t.parent?' · subtask of #'+esc(t.parent):''}</small></li>`).join('');
    return `<details class="panel" ${tasksOnly?'open':''}><summary>${esc(p.area)} / <strong>${esc(p.title)}</strong> · ${p.tasks.length} tasks</summary><p>${esc(p.description)}</p>
      ${p.archived?`<details><summary>KPIs &amp; report · ${esc(p.outcome)}</summary>
      ${p.kpis.map(k=>`<p><strong>${esc(k.label)}</strong> · Target ${esc(k.target)} · Result ${esc(k.result||'—')}</p>`).join('')}
      ${p.completions.map(c=>`<p>${esc(c.closedAt?.slice(0,10))} · ${esc(c.body)}</p>`).join('')}
      ${p.can_reopen?button('archive-reopen','Reopen project','loop','ghost',p.id):''}</details>`:''}
      <ul>${tasks}</ul></details>`;
  }).join('');
}
function archiveInsights(flows){
  const rows=flows.flatMap(f=>f.tasks);
  const total=rows.reduce((sum,t)=>sum+t.actual,0);
  return `<section class="panel studio-load"><h2>Historical outcomes</h2>
    <p>${flows.length} projects · ${flows.filter(f=>f.outcome==='done').length} completed · ${flows.filter(f=>f.outcome==='failed').length} failed</p>
    <p>${rows.filter(t=>t.completed).length} of ${rows.length} visible tasks completed · Logged effort ${hoursLabel(total||null)}</p>
    ${flows.map(f=>`<article><strong>${esc(f.title)}</strong><small>${esc(f.area)}</small>
    <span>${esc(f.outcome)}</span><span>${esc(f.completions.at(-1)?.closedAt?.slice(0,10)||'')}</span></article>`).join('')}</section>`;
}
function archivePage() {
  const tabs=`<div class="views" role="tablist" aria-label="Archive views">
    ${tab('archive-view','projects','Projects','briefcase',ui.archiveView)}
    ${tab('archive-view','insights','Insights','layout',ui.archiveView)}
    ${tab('archive-view','meetings','Meetings','people',ui.archiveView)}${tab('archive-view','tasks','Tasks','checklist',ui.archiveView)}
    ${tab('archive-view','trash','Trash','trash',ui.archiveView)}</div>`;
  const heading=hero('Team workspace','Archive','')+tabs;
  if (ui.archiveView==='trash') return heading+'<section class="panel admin-index" data-studio-data-management="trash"></section>';
  if (ui.archiveView==='meetings') return heading+meetingsPanel(true);
  return heading+archiveHierarchy();
}

function areaNavigation(group) {
  const flows=group.id===ideaArea.id?[]:data.projects.filter(flow=>flow.area===group.id&&projectInWork(flow));
  const open=ui.expandedAreas.has(group.id);
  const current=(ui.page==='area'&&ui.area===group.id&&!isArchivedProject(currentProject()))||(ui.page==='ideas'&&group.id===ideaArea.id);
  return `<div class="area-nav">
    <div class="area-nav-main ${current?'current-area':''}">
      <button class="nav-button ${current&&!ui.project?'active':''}" data-action="area" data-value="${group.id}" type="button" ${current&&!ui.project?'aria-current="page"':''} aria-label="${esc(group.id===ideaArea.id?group.title:group.title+' · Owner '+(group.lead?ownerName(group.lead):'unassigned'))}">
        ${symbol(group.icon)}<span class="area-name">${esc(group.title)}${group.id===ideaArea.id?'':`<small title="Work area owner">${group.lead?avatar(person(group.lead),'small')+esc(ownerName(group.lead)):'Unassigned'}</small>`}</span></button>
      ${flows.length?`<button class="area-expand icon-btn" type="button" data-action="toggle-area" data-value="${group.id}" aria-label="${open?'Collapse':'Expand'} ${esc(group.title)} projects" aria-expanded="${open}" aria-controls="projects-${group.id}">${symbol(open?'down':'chevron')}</button>`:''}
    </div>
    ${flows.length?`<div class="area-nav-projects" id="projects-${group.id}" ${open?'':'hidden'}>${flows.map(flow=>
      projectNavigation(flow,current&&ui.project===flow.id)).join('')}</div>`:''}
  </div>`;
}
function sidebar() {
  const member = currentActor();
  const unread=badgeCount();
  return `<aside id="rail19" class="sidebar ${ui.mobileOpen?'open':''}">
      <div class="brand"><img src="/assets/workspace-v2/assets/graviquest.svg" alt="GraviQuest"><span>Team workspace</span>
      ${iconButton('wide-mode',document.documentElement.classList.contains('wide-mode')?'Expand sidebar':'Collapse sidebar','layout','','icon-btn wide-switch')}</div>
      <div id="grip19" role="separator" aria-label="Resize sidebar" aria-orientation="vertical" aria-valuemin="216" tabindex="0"></div>
      <nav aria-label="Workspace navigation">
        <div class="nav-group">
          <div class="eyebrow">Personal</div>
          ${navButton('page','mine','My work','user',ui.page==='mine')}
          <button class="nav-button ${ui.page==='inbox'?'active':''}" data-action="page" data-value="inbox" type="button" ${ui.page==='inbox'?'aria-current="page"':''}>
            ${symbol('inbox')}<span>Inbox</span>${unread?`<span class="unread-count" aria-label="${unread} unread">${unread}</span>`:''}</button>
          ${navButton('page','daily','Daily log','journal',ui.page==='daily')}
          ${navButton('page','calendar','Calendar','timeline',ui.page==='calendar')}
          ${navButton('page','messages','Direct messages','message',ui.page==='messages')}
          ${navButton('page','availability','Team availability','people',ui.page==='availability')}
        </div><div class="nav-group">
          <div class="eyebrow">Workspace</div>
          ${navButton('page','meetings','Meetings','people',ui.page==='meetings')}
          ${navButton('page','workload','Team workload','people',ui.page==='workload')}
          ${navButton('page','okrs','OKRs','target',ui.page==='okrs')}
          ${navButton('page','allgraph','All work graph','flow',ui.page==='allgraph')}
          ${navButton('page','templates','Templates','layout',ui.page==='templates')}
          ${navButton('page','archive','Archive','inbox',ui.page==='archive'||(ui.page==='area'&&isArchivedProject(currentProject())))}
          ${isAdmin() ? navButton('page','admin','Admin','admin',ui.page==='admin') : ''}

        </div>
        ${favoriteNavigation()}
        <div class="nav-group">
          <div class="eyebrow">Work areas</div>
          ${areaNavigation(ideaArea)}
          ${data.areas.map(areaNavigation).join('')}
        </div>
      </nav>
      <div class="identity"><button class="nav-button" type="button" data-action="page" data-value="profile" aria-label="My profile">
        ${avatar(member,'large')}<span>${esc(member.name)}<small>${esc(roleTitle(member))}</small></span>${symbol('down','nav-arrow')}</button>${iconButton('page','My profile','edit','profile','icon-btn profile-shortcut')}<small class="local-label">${esc(data.workspace.name)}</small></div>
    </aside>`;
}
const pageSymbols={mine:'user',inbox:'inbox',daily:'journal',showroom:'layout',ideas:'light',meetings:'people',calendar:'timeline',messages:'message',availability:'people',profile:'user',workload:'people',templates:'layout',areas:'briefcase',archive:'inbox',okrs:'target',allgraph:'flow'};
function hero(eyebrow, title, description, actions = '') {
  const icon=ui.page==='area'?area(ui.area)?.icon:pageSymbols[ui.page];
  return `<header class="hero workspace-hero"><div class="workspace-hero-title">${icon?`<span class="workspace-emblem">${symbol(icon)}</span>`:''}
    <div class="hero-copy"><div class="eyebrow">${esc(eyebrow)}</div><h1>${esc(title)}</h1>${description?`<p>${esc(description)}</p>`:''}</div></div>
    ${actions?`<div class="hero-actions">${actions}</div>`:''}</header>`;
}
function areaPage() {
  const group = area(ui.area);
  if (group.id===ideaArea.id) return ideasPage();
  const flow = currentProject();
  const items = flow ? projectTasks(flow.id) : [];
  const filtered=sortProjectTasks(items.filter(matchesProjectTask));
  const done = items.filter(item => item.status === 'done').length;
  const flows = data.projects.filter(item => item.area === ui.area&&projectInWork(item));
  const workflowPicker = iconButton('area',group.title+' projects','layout',group.id);
  const createWorkflow = canManageArea(group.id) ? button('new-workflow','New project','plus','primary',group.id) : '';
  if (!flow) {
    return workAreaViews(group,flows,createWorkflow);
  }
  if(ui.editor&&ui.view==='flow')return `<header class="wf9-heading"><div><small>${esc(group.title)} / Workflow editor</small><h1>${esc(flow.title)}</h1></div>${button('editor','Done editing','check','primary')}</header>${canvas(flow,items)}`;
  const projectOwner=person(flow.owner);
  const hasCanvasItems=items.some(item=>item.status!=='idea')||flow.frames.length||projectNodes(flow).length;
  const idea=flow.area===ideaArea.id?ideaRecord(flow.ideaId):null;
  const navigation=isArchivedProject(flow)?button('page','Archive','inbox','ghost','archive'):workflowPicker;
  const actions=idea?navigation+ideaActions(idea):
    (canEdit(flow.id)?button('editor',ui.editor?'Done editing':hasCanvasItems?'Edit workflow':'Build workflow',ui.editor?'check':'edit','primary'):
      isArchivedProject(flow)?button('page','Archive','inbox','ghost','archive'):'')+
    (!ui.editor&&ui.view!=='flow'&&canCreateTask(flow.id)?button('new-task','New task','plus',''):'');
  return `<header class="project-hero compact13 ${ui.view==='flow'?'workflow-hero':''}">

    <div class="hero">
      <div class="project-hero-title"><span class="project-emblem">${symbol(group.icon)}</span><div class="hero-copy">
        <div class="eyebrow">${esc(flow.sample?group.title+' · Sample project':group.title)}</div>
        <h1>${esc(flow.title)}</h1>${flow.description?`<details class="brief13"><summary>Brief</summary><p>${esc(flow.description)}</p></details>`:''}
      </div></div>
      ${actions||!ui.editor?`<div class="hero-actions">${actions}${!idea?(canEdit(flow.id)?button('workflow-md-text','Workflow files','file','ghost',flow.id):''):""}
        ${!idea&&!ui.editor?button('workflow-project-options','Actions','down','ghost actionMenu21',flow.id).replace('<button','<button aria-label="Project actions"'):''}</div>`:''}
    </div>
    <div class="project-meta">${projectStateChip(flow)}
      ${flow.workflowReview&&flow.workflowReview.state!=='active'?`<span class="status ${flow.workflowReview.active?'quiet':'attention'}">${esc(reviewStatusLabel(flow.workflowReview.state))}</span>`:''}
      <span class="project-owner">${avatar(projectOwner,'small')}${projectOwner?esc(projectOwner.name):'Owner unassigned'}</span>
      <span class="progress-pill"><span class="linear-done"><i style="width:${100*done/(items.length||1)}%"></i></span><strong>${done} / ${items.length}</strong> done</span>
      ${idea?ideaStatus(idea)+button('view','Idea notes','message','ghost','idea-notes'):''}${isArchivedProject(flow)?'<span class="status quiet">'+symbol('inbox')+'Archived</span>':''}
      ${flow.ideaSource?button('open-idea','Source idea','light','ghost',flow.ideaSource):''}
    </div>
    ${views19(flow,idea)}
    </header>
    ${ui.view!=='flow'?workflowScheduleCard(flow):''}
    ${!ui.editor&&!['flow','summary','updates','calendar','timeline','idea-notes','idea-bank','project-notes','project-report','workflow-review'].includes(ui.view)?projectFilters(items,filtered):''}
    ${ui.view==='flow' ? canvas(flow,items)+projectWorkflowActions(flow,items) :
      ui.view==='stages' ? stagesView(flow,items,filtered) : ui.view==='updates' ? projectUpdates(flow) :
      ui.view==='project-notes' ? projectNotes(flow) :
      ui.view==='workflow-review'&&flow.id!=='unassigned'&&!idea?`<studio-workflow-review project-id="${esc(flow.id)}"></studio-workflow-review>`:
      ui.view==='calendar' ? calendar.page(ui.calendars.project,'project') : ui.view==='timeline' ? workflowScheduleTimeline(flow,items) :
      ui.view==='list' ? taskTable(filtered) : ui.view==='summary' ? projectSummary(flow,items) : taskBoard(filtered)}`;
}

const canRemindTask=(flow,item)=>Boolean(canManageProject(flow)&&(isAdmin()||flow.owner===ui.actor)&&
  isOpen(item)&&item.owners[0]&&item.owners[0]!==ui.actor);
const canSaveWorkflowTemplate=(flow,items)=>Boolean(flow&&(isAdmin()||flow.owner===ui.actor)&&
  items.some(item=>item.visibility!=='private'&&item.status!=='idea'));
function projectWorkflowActions(flow,items) {
  if (flow.id==='unassigned'||ui.editor) return '';
  return `<footer class="project-workflow-actions" data-note-region="workflow-actions" data-note-label="Workflow actions">
    ${button('project-workflow-info','Workflow info','flow','ghost',flow.id)}
    ${items.some(item=>canRemindTask(flow,item))?button('project-task-reminder','Remind assignee','clock','ghost',flow.id):''}
    ${canSaveWorkflowTemplate(flow,items)?button('save-template','Save as template','layout','ghost'):''}
    ${ui.view==='stages'&&canSaveWorkflowTemplate(flow,items)&&data.templates.some(entry=>entry.templateId)?button('revise-template','Save template revision','layout','ghost'):''}
  </footer>`;
}

function summary21(f){
 const ts=projectTasks(f.id).filter(t=>t.status!=='idea'),done=ts.filter(t=>t.status==='done').length,p=ts.length?Math.round(done/ts.length*100):0;
 return `<div class="head21"><div class="ring21" style="--pct:${p}%"><b>${p}%</b></div><div><small>${esc(area(f.area)?.title)} · ${done} / ${ts.length} done</small><h3>${esc(f.title)}</h3><span>${esc(f.owner?ownerName(f.owner):'Unassigned')} · ${f.deadlineMode!=='none'&&f.scheduleDeadline?'Est. '+asDate(f.scheduleDeadline,true):'No estimated deadline'}</span></div></div>`
}
function workflowInfo21(f){
 const items=projectTasks(f.id).filter(t=>t.status!=='idea'),phase=t=>t.status==='done'?0:isBlocked(t)||['blocked','waiting'].includes(t.canonicalStatus)||t.workflowState==='pending'?3:t.status==='doing'?1:2;
 const totals=items=>[0,1,2,3].map(i=>items.filter(t=>phase(t)===i).length);
 const bar=ts=>`<div class="stack21">${totals(ts).map((v,i)=>v?`<i class="c21-${i}" style="width:${v/ts.length*100}%"></i>`:'').join('')}</div>`;
 const people=Array.from(new Set(items.flatMap(t=>t.owners.length?t.owners:[''])));
 const open=items.filter(t=>phase(t)===1||phase(t)===2).sort((a,b)=>(a.dueDate||'z').localeCompare(b.dueDate||'z'));
 return `<article class="info21">${summary21(f)}${f.description?`<p>${esc(f.description)}</p>`:''}${bar(items)}
 <div class="key21">${totals(items).map((n,i)=>`<span><i class="c21-${i}"></i>${['Done','In progress','Ready','Blocked'][i]} <b>${n}</b></span>`).join('')}</div>
 <h4>Progress by owner</h4>${people.map(id=>{const ts=items.filter(t=>id?t.owners.includes(id):!t.owners.length);return `<div class="line21"><span>${avatar(person(id),'small')}${esc(id?ownerName(id):'Unassigned')}</span>${bar(ts)}<small>${totals(ts)[0]}/${ts.length}</small></div>`}).join('')||'<p>No tasks yet.</p>'}
 <h4>Next up</h4>${open.slice(0,3).map(t=>`<button type="button" class="item21" data-action="open-dialog-task" data-value="${esc(t.id)}">${symbol('play')}<span>${esc(t.title)}</span><small>${t.dueDate?asDate(t.dueDate):'No date'}</small>${symbol('chevron')}</button>`).join('')||'<p>No actionable tasks.</p>'}
 <div class="tools20">${button('report21','KPIs & report','journal','primary',f.id)}${canManageProject(f)&&f.id!=='unassigned'?button('workflow-schedule','Edit estimated timeline','timeline','ghost',f.id):''}${projectTasks(f.id).some(t=>t.status==='idea')?button('workflow-idea-basket','Idea basket','light','ghost',f.id):''}</div></article>`
}
function action21(k,id,title,icon,detail){
 return `<button class="item21" type="button" data-action="${k}" data-value="${esc(id)}">${symbol(icon)}<span>${title}<small>${detail}</small></span>${symbol('chevron')}</button>`
}
function actions21(id){
 const f=project(id),active=isActiveProject(f),real=id!=='unassigned';
 const manage=(isAdmin()&&active?action21('project-settings',id,'Project settings','edit','Update project details'):'')+(f.canManageAccess?action21('project-access',id,'Manage access','admin','Members and permissions'):'');
 showDialog('Project actions',`<section class="actions21">${summary21(f)}
 ${ui.linkReturns.at(-1)?.target===id?action21('return-linked-node','','Back to source','left','Return to the linked workflow'):''}
 <h4>Project</h4><div class="group21">
 ${real&&!ui.myWork.peer?action21('plan-link','project:'+id,'Add to my checklist','checklist','Plan privately'):''}
 ${action21('project-workflow-info',id,'Workflow info','flow','Progress and next tasks')}
 ${active&&real&&(f.owner===ui.actor||isAdmin())?action21('flow-guide',id,'Setup checklist','checklist','Review optional setup steps'):''}
 ${action21('report21',id,'KPIs & report','journal','Review results')}
 ${active&&real?action21('project-files',id,'Project files','file','Browse attachments'):''}
 ${action21('workflow-area',f.area,'Work area','layout','Browse related projects')}
 ${canCreateTask(id)?action21('new-task','','Add a task','plus','Open task details'):''}
 </div>
 ${manage?`<h4>Manage</h4><div class="group21">${manage}</div>`:''}
 ${f.canManageAccess&&real?`<div class="delete21">${action21('studio-trash-record',JSON.stringify({kind:'project',id:Number(id)}),'Delete project','trash','Review before deleting')}</div>`:''}</section>`)
}
function projectWorkflowInfo(id){const f=project(id);if(f)showDialog('Workflow info',workflowInfo21(f),'flow')}

function setupGuide(id) {
  const f=project(id),all=projectTasks(id).filter(t=>t.status!=='idea'),assigned=all.every(t=>person(t.owners[0]));
 const list=[['tasks','Tasks & owners',!!all.length&&assigned,'list'],['connections','Dependencies',!!f.edges.length,'flow'],['schedule','Start and end dates',!!all.length&&all.every(t=>t.recordedDue&&t.recordedStart),'timeline'],['checks','Task checklists',!!all.length&&all.every(t=>t.workflowChecklist.length),'checklist'],['dod','Definitions of Done',!!all.length&&all.every(t=>t.dod.length),'target'],['kpi','KPIs & targets',!!f.kpis.length,'spark'],['milestones','Milestones & OKRs',!!f.milestones.length,'target'],['notes','Project notes',!!f.notes?.length,'message'],['report','Automatic report',true,'journal']];

  showDialog('Setup checklist',`<section class="actions21">
    <p>Optional · ${list.filter(row=>row[2]).length} of ${list.length} checked. Work continues while you set up.</p>
    ${list.map(([key,title,ready,icon])=>action21('setup-step',key,title,ready?'check':icon,ready?'Complete':'Review')).join('')}
  </section>`);
}
function setupStep(key) {
  const flow=currentProject();
  dialog.close();
  if (key==='checks'||key==='dod'||key==='tasks') {
    const rows=projectTasks(flow.id).filter(t=>t.status!=='idea');
    if (!rows.length&&canCreateTask(flow.id)) return editTaskDialog(null);
    const ready=t=>key==='checks'?t.workflowChecklist.length:key==='dod'?t.dod.length:person(t.owners[0]);
    return showDialog({checks:'Task checklists',dod:'Definitions of Done',tasks:'Tasks & owners'}[key],
      rows.map(t=>button('open-dialog-task',t.title,ready(t)?'check':'circle','ghost',t.id)).join('')||'<p>No tasks yet.</p>');
  }
  if(key==='schedule'&&canEdit(flow.id)) return workflowScheduleDialog(flow.id);
  handlers.view(({connections:'flow',schedule:'timeline',kpi:'summary',milestones:'updates',notes:'project-notes',report:'summary'})[key]);
}
function remindTaskDialog(projectId,taskId='') {
  const flow=project(projectId);
  const pending=projectTasks(projectId).filter(item=>canRemindTask(flow,item));
  if (!pending.length) return;
  const selected=pending.find(item=>item.id===taskId)||pending[0];
  formDialog('Remind assignee','task-reminder-form',`<input type="hidden" name="project" value="${esc(projectId)}">
    ${selectField('task','Pending task',pending.map(item=>option(item.id,item.title+' · '+ownerName(item.owners[0]),selected.id)).join(''))}
    <p class="task-nudge-preview" data-nudge-deadline></p>
    <label class="field">Add a message <small>Optional</small><textarea name="note" maxlength="500" rows="3" placeholder="Add context for the assignee"></textarea></label>`,'Send reminder');
  const form=dialog.querySelector('#task-reminder-form');
  const showDeadline=()=>{
    const item=task(form.elements.task.value);
    const due=flow.deadlineMode==='none'?'':item?.dueDate||flow.scheduleDeadline;
    form.querySelector('[data-nudge-deadline]').textContent=due?
      `Inbox reminder to ${ownerName(item.owners[0])} for ${asDate(due,true)}.`:
      `Inbox reminder to ${ownerName(item?.owners[0])}. This task has no deadline.`;
  };
  form.elements.task.addEventListener('change',showDeadline);
  showDeadline();
}

function sendTaskReminder(form,fields) {
  const item=task(fields.get('task'));
  const flow=project(fields.get('project'));
  if (!item||item.project!==flow?.id||!canRemindTask(flow,item)) return formError(form,'Choose a pending task assigned to another teammate.');
  return runWrite(()=>workspaceApi.taskReminder(item.id,fields.get('note').trim()),result=>{
    dialog.close();
    announce('Reminder sent to '+result.recipient+'.','success');
  },form,{silent:true});
}
const projectCutoff=flow=>flow.scheduleEndTime||'23:59';
function scheduleFinishText(flow,plan) {
  return plan?.finish?`<time datetime="${plan.finish}T${projectCutoff(flow)}">${asDate(plan.finish,true)} · ${projectCutoff(flow)} Tehran</time>`:'Pending';
}
function workflowScheduleCard(flow) {
  if (flow.id==='unassigned') return '';
  const count=projectTasks(flow.id).filter(item=>isScheduleDate(item.dueDate)).length;
  return `<section class="panel workflow-deadlines-summary" aria-label="Workflow deadlines">
    ${symbol('clock')}<span>${flow.deadlineMode==='none'?'No deadlines':flow.scheduleDeadline?'Workflow due '+asDate(flow.scheduleDeadline,true):count+' tasks with deadlines'}</span>
    ${canManageProject(flow)?button('workflow-schedule','Edit deadlines','edit','ghost',flow.id):''}</section>`;
}

function scheduleConflictList(conflicts=[]) {
  if (!conflicts.length) return '';
  return `<details class="workflow-schedule-details schedule-conflicts"><summary>${symbol('alert')} ${conflicts.length} dependency ${conflicts.length===1?'conflict':'conflicts'}</summary>
    <ul>${conflicts.map(({from,to,prerequisite,start})=>
      `<li>${esc(task(to)?.title||'Linked project')} starts ${asDate(start,true)} before the ${asDate(prerequisite,true)} handoff from ${esc(task(from)?.title||'linked project')}.</li>`).join('')}</ul></details>`;
}

function workflowScheduleTimeline(flow,items) {
  if (flow.deadlineMode==='none') return workflowScheduleCard(flow);
  const tasks=items.filter(item=>item.status!=='idea'&&!item.archived);
  const timeline=timelineLayout(tasks,today(),flow.scheduleDeadline);
  const overdue=item=>item.dueDate&&item.status!=='done'&&item.dueDate<today();
  const todayLine=`<i class="schedule-timeline-marker today" style="--at:${timeline.today}%"></i>`;
  const deadline=timeline.deadline===null?'':`<i class="schedule-timeline-marker deadline" style="--at:${timeline.deadline}%"></i>`;
  return `<section class="workflow-timeline workflow-dates" aria-label="Workflow timeline" data-timeline="${timeline.span}" data-first-date="${timeline.first}">
    <div class="schedule-timeline-scroll" tabindex="0" aria-label="Scrollable task timeline">
      <div class="schedule-timeline-row schedule-timeline-heading"><strong>Deadline</strong>
        <div class="schedule-timeline-track">${todayLine}${deadline}
          ${timeline.ticks.map(({date,x})=>`<time datetime="${date}" style="--at:${x}%">${asDate(date)}</time>`).join('')}
          ${timeline.deadline!==null&&canManageProject(flow)?`<button type="button" class="timeline-pin workflow-pin"
            data-schedule-bar="workflow" style="--at:${timeline.deadline}%" title="Drag the workflow deadline" aria-label="Move workflow deadline">${symbol('target')}</button>`:''}
        </div>
      </div>
      ${timeline.rows.map(({item,bar})=>`<div class="schedule-timeline-row">
        <div class="schedule-timeline-task"><button type="button" class="text-link" data-action="task" data-value="${esc(item.id)}">${esc(item.title)}</button>
          <small>${item.dueDate?asDate(item.dueDate):item.startDate?'Starts '+asDate(item.startDate):'Undated'}</small></div>
        <div class="schedule-timeline-track">${todayLine}${deadline}
          ${canChange(item)?`<button type="button"
            class="${bar&&item.startDate&&item.dueDate?'schedule-timeline-bar':'timeline-pin'} ${overdue(item)?'late':''} ${!bar?'undated-pin':''}"
            data-schedule-bar="${esc(item.id)}" ${bar?'':'data-undated'}
            style="--at:${bar?.x??0}%;--span:${bar?.width??0}%" title="${bar?'Drag to reschedule':'Drag onto the timeline'}"
            aria-label="${esc((bar?'Reschedule ':'Set deadline for ')+item.title)}">${bar&&item.startDate&&item.dueDate?'':symbol(bar?'target':'plus')}</button>`:
            bar?`<span class="timeline-pin passive-pin" style="--at:${bar.x}%" aria-hidden="true">${symbol('target')}</span>`:''}
        </div>
      </div>`).join('') || '<p class="empty">Add tasks to schedule this workflow.</p>'}
    </div>
    ${tasks.length?'<p class="schedule-timeline-help">Drag a date to move it. Drag an undated task’s + onto the timeline to set a deadline.</p>':''}
  </section>`;
}

function workAreaViews(group,flows,createWorkflow) {
  const view=ui.areaViews.get(group.id)||'graph';
  const settings=[['graph','Graph','flow'],['stages','Stages','list'],['board','Board','board'],['projects','Projects','briefcase']];
  const items=view==='board'?flows.flatMap(flow=>projectTasks(flow.id)):[];
  const lead=person(group.lead);
  const actions=lead?`<span class="work-area-lead">${avatar(lead,'small')} ${esc(lead.name)}</span>`+createWorkflow:createWorkflow;
  return hero('Work area',group.title,'',actions)+
    `<div class="views work-area-tabs" role="tablist" aria-label="Work area views">${settings.map(([key,title,icon])=>tab('area-view',key,title,icon,view)).join('')}</div>
    <div class="work-area-content">${view==='graph'?networkPanel():view==='board'?taskBoard(items,{areaView:true}):
      view==='stages'?(flows.length?`<div class="area-stages">${flows.map((flow,index)=>`<details class="panel area-stage-project" ${index===0?'open':''}>
        <summary>${symbol('briefcase')}<strong>${esc(flow.title)}</strong>${projectStateChip(flow)}</summary>
        <div class="area-stage-body">${button('workflow','Open project','flow','ghost',flow.id)}${areaProjectStages(flow)}</div>
      </details>`).join('')}</div>`:'<section class="panel empty"><h2>No projects yet</h2></section>'):
      flows.length?projectList(flows):'<section class="panel empty"><h2>No projects yet</h2></section>'}</div>`;
}
function areaProjectStages(flow) {
  const items=projectTasks(flow.id);
  return stagesView(flow,items,items,{areaView:true});
}
const areaDashboard=()=>ui.page==='area'&&!ui.project&&ui.area!==ideaArea.id;
const areaGraph=()=>areaDashboard()&&(ui.areaViews.get(ui.area)||'graph')==='graph';
function networkState() {
  if (!areaGraph()) return ui.allGraph;
  if (!ui.areaGraphs.has(ui.area)) ui.areaGraphs.set(ui.area,newNetworkState());
  return ui.areaGraphs.get(ui.area);
}
function views19(flow,idea){
 const views=[['flow','Flowchart','flow'],['stages','Stages','list'],['board','Board','board'],['updates','Milestones','timeline'],['project-notes','Notes','message']];
 if(flow.id!=='unassigned'&&!idea)views.push(['workflow-review','Review','check']);
 views.push(['summary','KPIs & report','journal'],['list','Task list','list'],['calendar','Calendar','timeline'],['timeline','Timeline','clock']);
 if(flow.area===ideaArea.id)views.push(['idea-notes','Idea notes','light']);
 const glyphs={list:'<path d="M9 6h12M9 12h12M9 18h12M2 5l1 1 2-2M2 11l1 1 2-2M2 17l1 1 2-2"/>',calendar:'<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M7 3v4m10-4v4M3 10h18M8 14h1m5 0h1m-7 3h1"/>',timeline:'<path d="M3 3v18h18M6 6h7v2H6zM10 11h9v2h-9zM8 16h6v2H8z"/>',summary:'<path d="M4 20V4m0 16h17M9 16v-5m5 5V6m5 10V9"/>',updates:'<path d="M5 21V4m0 1c5-5 9 4 15-1v10c-6 5-10-4-15 1"/>'};
 return `<nav class="project-viewbar dock14" aria-label="Workflow"><div class="views project-views strip19" role="tablist" aria-label="Project views">${views.map(([key,title,icon])=>`<button type="button" class="tab" data-action="view" data-value="${key}" title="${title}" aria-label="${title}" role="tab" aria-selected="${ui.view===key}">${glyphs[key]?`<svg class="ico" viewBox="0 0 24 24" aria-hidden="true">${glyphs[key]}</svg>`:symbol(icon)}<span>${title}</span></button>`).join('')}</div><small aria-live="polite">${views.find(v=>v[0]===ui.view)?.[1]||''}</small></nav>`
}
function projectStateChip(flow) {
  const [label,tone,icon]=({active:['Active','doing','play'],done:['Done','done','check'],failed:['Failed','late','close']})[flow.state]||['Active','doing','play'];
  return `<span class="status ${tone}">${symbol(icon)}${label}</span>`;
}
function projectSummary(flow,items) {
  const owner=person(flow.owner);
  const canAuthor=owner?.id===ui.actor && flow.state==='active';
  const canClose=flow.owner===ui.actor || isAdmin();
  const canEditKpis=canManagePlan(flow);
  const closed=flow.completions.at(-1);
  const report=flow.state!=='active' ? closed : flow.draftReport;
  const totals=report?.tasksAtClose?.filter(entry=>task(entry.id));
  const countText=totals?`${totals.filter(entry=>entry.done).length}/${totals.length} done`:
    rawProjectTasks(flow.id).every(canSeeTask)&&report?`${report.doneCount}/${report.totalCount} done`:'';
  const failed=flow.state==='failed';
  const open=items.filter(item=>item.status!=='done'&&item.status!=='idea').length;
  const complete=items.filter(item=>item.status==='done').length;
  const kpiRows=flow.kpis.map(entry=>{
    const signal=kpiDisplay(entry);
    return `<article class="kpi-card ${signal.tone}">
      <div class="kpi-card-head"><span class="tile-icon">${symbol('target')}</span><h3>${esc(entry.label)}</h3>
        ${canEditKpis?iconButton('edit-kpi','Edit KPI '+entry.label,'edit',entry.id):''}</div>
      <strong class="kpi-current">${esc(entry.result||'—')}</strong>
      <div class="kpi-target"><span>Target</span><b>${esc(entry.direction==='min'?'≥ ':entry.direction==='max'?'≤ ':'')}${esc(entry.target)}</b></div>
      ${signal.progress!==null?`<span class="kpi-meter" role="progressbar" aria-label="Progress to target" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(signal.progress)}"><i style="width:${signal.progress}%"></i></span>`:''}
      <footer><span class="status ${signal.tone==='met'?'done':signal.tone==='attention'?'attention':'quiet'}">${symbol(signal.tone==='met'?'check':signal.tone==='attention'?'alert':'circle')}${signal.label}</span>
        ${entry.measuredAt?`<small>Updated ${shortTime(entry.measuredAt)}</small>`:''}</footer>
    </article>`;
  }).join('');
  return `<div class="project-summary">
    <div class="summary-strip panel">
      <span class="summary-stat">${completionDial(complete,complete+open,complete+' of '+(complete+open)+' scheduled tasks done')}<strong>${complete}/${complete+open}</strong><span>Tasks done</span></span>
      <span class="summary-stat">${symbol('target')}<strong>${flow.kpis.filter(entry=>entry.result).length}/${flow.kpis.length}</strong><span>KPI results</span></span>
      <span class="summary-stat">${symbol(report?'journal':'circle')}<strong>${closed&&flow.state!=='active'?'Filed':report?'Drafted':'Pending'}</strong><span>Closing report</span></span>
    </div>
    <section class="panel project-metrics">
      <div class="panel-head"><h2>${symbol('spark')} Project KPIs</h2>${canEditKpis?button('edit-kpi','Add KPI','plus','ghost'):''}</div>
      ${kpiRows?`<div class="kpi-grid">${kpiRows}</div>`:
        `<div class="empty"><p>${canEditKpis?'Add a metric and its target.':owner?`${esc(owner.name)} can add project KPIs.`:'Assign a project owner to add KPIs.'}</p></div>`}
    </section>
    <section class="panel closing-panel">
      <div class="panel-head"><h2>${symbol('journal')} Closing report</h2><div class="closing-downloads">${report?reportControls('project'): ''}${projectStateChip(flow)}</div></div>
      <div class="closing-body">
        ${report?`<div class="closing-meta">${avatar(person(report.author),'small')} <span>${esc(ownerName(report.author))} · ${shortTime(report.closedAt||report.updatedAt)}</span></div>
          ${failed?'<h3 class="failure-report-label">'+symbol('alert')+'Failure note</h3>':''}
          <p class="report-body">${richText(report.body)}</p>
          ${!isActiveProject(flow)&&countText?`<p class="dim">Workflow tasks at closure · ${countText}</p>`:''}`:
          `<p>${owner?`A report from ${esc(owner.name)} is required to move this project to Done.`:'Assign a project owner to start a closing report.'}</p>`}
        ${report && flow.state==='active' && !reportReady(flow)?'<p class="project-note">The current owner needs to save this report before completion.</p>':''}
        ${flow.state==='active'&&open?`<p class="project-note">${open} ${open===1?'task is':'tasks are'} still open.</p>`:''}
        ${flow.state!=='active'&&report?`<p class="dim">Closed by ${esc(ownerName(report.closedBy))}</p>`:''}
        ${canClose||canAuthor?`<div class="closing-actions">
          ${canAuthor?button('write-report',report?'Edit report':'Write report','edit',report?'':'primary'):''}
          ${canClose&&flow.state==='active'?`<button type="button" class="btn ${reportReady(flow)?'primary':''}" data-action="complete-project" ${reportReady(flow)?'':'disabled'}>${symbol('check')}Mark project done</button>`:''}
          ${canClose&&isActiveProject(flow)?button('fail-project','Close as failed','alert','danger-outline'):''}
          ${canClose&&flow.state!=='active'?button('reopen-project','Reopen project','loop'):''}
        </div>`:''}
      </div>
      ${flow.completions.length > (flow.state!=='active'?1:0)?`<details class="report-history"><summary>Earlier reports</summary>
        ${flow.completions.slice(0,flow.state!=='active'?-1:undefined).reverse().map(item=>`<details><summary>${item.outcome==='failed'?'Failed':'Done'} · ${shortTime(item.closedAt)} · ${esc(ownerName(item.author))}</summary><p class="report-body">${esc(item.body)}</p>${reportControls('history-'+item.closedAt)}</details>`).join('')}</details>`:''}
    </section>
  </div>`;
}
function kpiDialog(id) {
  const flow=currentProject();
  if (!canManagePlan(flow)) return;
  const entry=flow.kpis.find(item=>item.id===id);
  editorDialog(entry?'Edit KPI':'Add KPI','kpi-form','target',
    `<input type="hidden" name="id" value="${entry?.id || ''}"><div class="editor-section">${textField('label','Metric',entry?.label,90)}
    ${textField('target','Target',entry?.target,140)}
    ${selectField('direction','Compare results',option('','Show values only',entry?.direction||'')+
      option('min','Result should be at least the target',entry?.direction)+option('max','Result should be at most the target',entry?.direction))}
    <label class="field">Current result<input type="text" name="result" maxlength="160" value="${esc(entry?.result)}"></label>
    ${entry?button('remove-kpi','Remove KPI','trash','ghost',entry.id):''}</div>`,'Save KPI');
}
function saveProjectRecord(flow,action,fields,key,form) {
  return runWrite(()=>workspaceApi.project(flow,action,fields),()=>{if (dialog.contains(form)) dialog.close();},form,{
    scope:'project:'+flow.id,
    reconcile:false,
    apply:result=>{
      const current=project(flow.id);
      if (current) Object.assign(current,{revision:result.revision,[key]:result[action]});
      return true;
    },
  });
}
function saveKpi(form,fields,flow) {
  if (!canManagePlan(flow)) return formError(form,'KPIs can only be changed on a project you can edit that is still active.');
  const id=fields.get('id');
  const entry=flow.kpis.find(item=>item.id===id);
  if (id && !entry) return formError(form,'This KPI is no longer available. Reopen Project KPIs.');
  const label=fields.get('label').trim(), target=fields.get('target').trim(), result=fields.get('result').trim();
  if (!label || !target) return formError(form,'Enter a metric and its target.');
  if (flow.kpis.some(other=>other!==entry&&String(other.label??'').toLowerCase()===label.toLowerCase())) return formError(form,'This metric already exists.');
  const direction=['min','max'].includes(fields.get('direction'))?fields.get('direction'):'';
  const measuredAt=result?(entry?.result===result&&entry.measuredAt||new Date().toISOString()):'';
  const updated={id:entry?.id||newId(),label,target,result,direction,measuredAt};
  const kpis=entry?flow.kpis.map(item=>item===entry?updated:item):[...flow.kpis,updated];
  return saveProjectRecord(flow,'kpis',{kpis},'kpis',form);
}

function reportDialog() {
  const flow=currentProject();
  if (flow?.owner!==ui.actor || flow.state!=='active') return;
  formDialog('Closing report','report-form',
    `<label class="field">What was delivered?<textarea name="body" rows="6" maxlength="6000" required placeholder="Summarize the outcome, KPI results, and any open handoffs.">${esc(flow.draftReport?.body)}</textarea></label>`,'Save report');
}
function saveReport(form,fields,flow) {
  if (flow?.owner!==ui.actor || flow.state!=='active') return;
  const body=fields.get('body').trim();
  if (!body) return formError(form,'Write the closing report.');
  return saveProjectRecord(flow,'report',{body},'draftReport',form);
}
function finishProject() {
  const flow=currentProject();
  if (!canManageProject(flow)||!reportReady(flow)) return;
  return runWrite(()=>workspaceApi.project(flow,'done'));
}

function failProjectDialog() {
  const flow=currentProject();
  if (!isActiveProject(flow)||!canManageProject(flow)) return;
  formDialog('Close as failed','failure-form',`<div class="failure-callout">${symbol('alert')}<div><strong>${esc(flow.title)}</strong>
    <p>The project moves to Archive with its workflow, tasks and report.</p></div></div>
    <label class="field">Failure note<textarea name="body" rows="5" maxlength="6000" required placeholder="What prevented the project from succeeding?"></textarea></label>`,'Close as failed');
  dialog.querySelector('[type=submit]').classList.add('danger-primary');
}
function failProject(form,fields,flow) {
  if (!isActiveProject(flow)||!canManageProject(flow)) return;
  const body=fields.get('body').trim();
  if (!body) return formError(form,'Enter a failure note to close the project.');
  return runWrite(()=>workspaceApi.project(flow,'failed',{body}),()=>dialog.close(),form);
}
function reopenProject() {
  const flow=currentProject();
  if (!flow?.canEdit || isActiveProject(flow)) return;
  return runWrite(()=>workspaceApi.project(flow,'reopen'));
}

let taskClipboard=null;
const selectedWork=()=>[...ui.builderSelection].map(task).filter(t=>t&&t.project===ui.project);
const selectionRows=items=>items.map(t=>({id:Number(t.id),revision:t.updatedAt}));
function selectionButtons(items){
  const canTransfer=items.length&&items.every(t=>canChange(t)&&t.visibility!=='private'&&!t.workflowState&&!t.parentId);
  return [
    items.length===1&&canChange(items[0])?button('selection-edit','Edit task','edit','ghost',items[0].id):'',
    items.length===1?button('task-to-meeting','Add to meeting','people','ghost',items[0].id):'',
    items.length===1?button('selection-notes','Notes','message','ghost',items[0].id):'',
    items.length&&items.every(canChange)&&currentProject().deadlineMode!=='none'?button('selection-date','Change estimated deadlines','clock','ghost'):'',
    items.length&&items.every(t=>canChange(t)&&['ready','active'].includes(t.canonicalStatus)&&!hasBlockers(t))?button('selection-finish','Mark done','check','ghost'):'',
    items.length>1?button('selection-section','Make a section','rectangle','ghost')+button('selection-parallel','Group in parallel','board','ghost'):'',
    canTransfer?button('selection-copy','Copy','file','ghost','copy')+button('selection-copy','Cut','edit','ghost','cut'):'',
    taskClipboard?button('selection-paste','Paste','plus','ghost'):'',
    items.length?button('selection-clear','Clear selection','close','ghost'):'',
  ].join('');
}
function stageTasks(mode){
  const tasks=selectedWork();
  if(!tasks.length||tasks.length!==ui.builderSelection.size||tasks.length>100||tasks.some(t=>!canChange(t)||t.visibility==='private'||t.workflowState||t.parentId))
    return announce('Select up to 100 editable workspace tasks without attached workflows.','danger');
  taskClipboard={mode,actor:ui.actor,project:ui.project,rows:selectionRows(tasks)};
  if(dialog.open)dialog.close();
  render();
  announce(tasks.length+' tasks ready to '+(mode==='cut'?'move':'copy')+'. Choose Paste in the destination editor.');
}
function confirmTransfer(finish=false,id=''){
  const items=finish?(id?[task(id)]:selectedWork()):taskClipboard?.rows.map(r=>task(String(r.id)));
  const flow=finish&&id?project(items[0]?.project):currentProject();
  if(!items?.length||items.some(t=>!canChange(t))||(!finish&&(!ui.editor||!canEdit(flow?.id)||taskClipboard.actor!==ui.actor)))return;
  if(!finish&&items.some((t,i)=>t.updatedAt!==taskClipboard.rows[i].revision||t.project!==taskClipboard.project))return announce('Source changed. Select the tasks again.','danger');
  const mode=finish?'finish':taskClipboard.mode;
  const ids=new Set(items.map(t=>t.id)),edges=project(items[0].project)?.edges||[];
  const outside=edges.filter(([a,b])=>ids.has(a)!==ids.has(b)).length;
  const text=finish?'This completes all remaining checklist items. Prerequisites and review requirements still apply.':
    mode==='copy'?'New tasks retain owners, recorded dates, criteria, checklist titles and internal dependencies. External connections, history, attachments and activity stay in the source.':
    'Move the original tasks. A move that would leave related records behind will be rejected.';
  const title=finish?'Mark done':mode==='copy'?'Copy tasks':'Move tasks';
  formDialog(title+' · '+items.length,'selection-form',`
    <p>${esc(text)}</p>${finish?'':`<p>Destination · ${esc(flow.title)} · ${outside} external connections</p>`}
    <ul>${items.map(t=>`<li>${esc(t.title)} · ${esc(t.owners.map(ownerName).join(', '))} · ${esc(t.dueDate||'Unscheduled')}</li>`).join('')}</ul>`,title);
  const rows=selectionRows(items);
  if(!finish){
    const used=canvasItems(flow).filter(t=>mode!=='cut'||!ids.has(t.id)).map(t=>({x:t.x,y:t.y}));
    const minX=Math.min(...items.map(t=>t.x)),minY=Math.min(...items.map(t=>t.y));
    for(let i=0;i<rows.length;i++){
      const free=p=>p.x>=100&&p.x<=3750&&p.y>=100&&p.y<=3750&&!used.some(q=>Math.abs(p.x-q.x)<170&&Math.abs(p.y-q.y)<125);
      let pos={x:Math.round(140+items[i].x-minX),y:Math.round(140+items[i].y-minY)};
      for(let j=0;!free(pos)&&j<480;j++)pos={x:140+j%20*180,y:140+Math.floor(j/20)*150};
      if(!free(pos))return formError(dialog.querySelector('form'),'No free canvas space. Choose a smaller selection.');
      rows[i].position=pos;used.push(pos);
    }
  }
  dialog.querySelector('#selection-form').selection={action:mode,tasks:rows,destination:Number(flow.id),nonce:newId()};
}
function saveSelection(form){
  const payload=form.selection;
  if(!payload)return;
  return runWrite(()=>workspaceApi.transfer(payload),result=>{
    if(dialog.contains(form))dialog.close();
    if(payload.action==='cut')taskClipboard=null;
    if(ui.editor&&Number(ui.project)===payload.destination)ui.builderSelection=new Set(result.ids.map(String));
  },form);
}
function deadlineSelection(){
  const items=selectedWork();
  if(!items.length||items.some(t=>!canChange(t)))return;
  formDialog('Change estimated deadlines · '+items.length,'selection-dates',
    items.map(t=>`<label class="field">${esc(t.title)}<input name="due-${t.id}" type="date" required min="${esc(t.recordedStart||'')}" value="${esc(t.dueDate||'')}"></label>`).join(''),'Save deadlines');
  dialog.querySelector('#selection-dates').tasks=items;
}
function saveSelectionDates(form,fields){
  const updates=form.tasks.map(t=>({id:Number(t.id),expected_updated_at:t.updatedAt,start_date:t.recordedStart||null,due_date:fields.get('due-'+t.id),duration_days:t.durationDays}));
  return runWrite(()=>workspaceApi.taskSchedule(updates),()=>dialog.close(),form);
}
async function editSelectedTask(id){
  const item=task(id);if(!canChange(item))return;
  if(!availableDetails.has(id))await loadTaskDetails(item);
  if(task(id)===item)editTaskDialog(item);
}
function sectionSelection(){
  const items=selectedWork();if(items.length<2)return;
  const box=bounds({members:items.map(t=>t.id)},new Map(items.map(t=>[t.id,t])));
  dialog.close();
  startRectangle(frameBox(box,{x:box.right,y:box.bottom}));
}
function selectionMenu(event){
  const node=event.target.closest('.node[data-value],.builder-list-item,.frame-label,.parallel-shape');
  if(node){
    const key=node.dataset.value;
    if(!ui.builderSelection.has(key))setBuilderSelection(key);
    if(!task(key)){event.preventDefault();return editBuilderSelection();}
  }
  const items=selectedWork();
  if(!items.length&&!taskClipboard)return;
  event.preventDefault();
  showDialog(items.length+' selected',`<div class="builder-settings">${selectionButtons(items)}</div>`);
}

function builderSelectionBar(flow) {
  const keys=[...ui.builderSelection];
  if (!keys.length) return '';
  const current=keys[0];
  const label=keys.length>1?`${keys.length} selected`:selectionName(flow,current);
  const item=keys.length===1?task(current):null;
  const editable=keys.length===1 && ![current.startsWith('dependency:'),current.startsWith('layout:'),current.startsWith('loop:')].some(Boolean);
  const namedArrow=keys.length===1&&arrowNameKeys(flow,current).length>0;
  const groupable=keys.length>1 && keys.every(key=>task(key)?.project===flow.id);
  return `<div class="builder-selection-bar" aria-label="Selected workflow items">
    <strong>${esc(label)}</strong>
    ${item?button('task','Open task','chevron','ghost',current):''}
    ${keys.length===1&&linkedNode(flow,current)?button('view-project-node','Open link','briefcase','ghost',current):''}
    ${editable&&!item?button('edit-selection','Edit','edit','ghost'):''}
    ${item&&canCreateTask(flow.id)?button('builder-duplicate','Duplicate','plus','ghost',current):''}
    ${groupable||item?selectionButtons(selectedWork()):''}
    ${namedArrow?button('name-arrow',arrowName(flow,current)?'Rename':'Name arrow','edit','ghost',current):''}
    ${!item||canChange(item)?button('remove-selection',item?'Archive task':'Remove','trash','ghost remove-shape'):''}</div>`;
}
function builderToolbar(flow) {
  const history=builderHistory.get(builderKey(flow.id));
  const tool=ui.builderTool;
  const mode={pan:'Pan',frame:'Section',loop:'Review loop',connect:'Connect',place:'Place task',project:'Place project'}[tool];
  const undo=history?.previous('undo',flow.canvasRevision),redo=history?.previous('redo',flow.canvasRevision);
  return `<div class="workflow-toolbar" aria-label="Workflow editing">
    <div class="workflow-edit-actions">
      ${button('workflow-add','Add','plus','primary')}
      ${taskClipboard?.actor===ui.actor?button('selection-paste','Paste','plus','ghost'):''}
      ${mode?button('builder-tool',mode+' · Exit','close','wf9-cancel','select'):button('builder-tool','Connect','link','ghost','connect')}
      ${button('tidy-canvas','Tidy','fit','ghost')}
      ${undo?iconButton('undo-canvas','Undo layout','undo'):''}
      ${redo?iconButton('redo-canvas','Redo layout','redo'):''}
    </div>
    ${tool==='connect'?`<small role="status">${ui.linkStart?'Choose a destination':'Choose a starting point'}</small>`:''}
    <div class="builder-save-area" data-builder-save>${builderSaveIndicator(flow)}</div>
    ${iconButton('builder-options','More editing tools','more')}
  </div>`;
}
const wf9Palette=[['#6bc6ff','#005c90'],['#ffb879','#8e450a'],['#58dabf','#006554'],['#c6a5ff','#65469b'],['#ff9bb5','#9d2854'],['#c0d978','#47630b'],['#edcf73','#785600'],['#84b1ff','#204e9d']];
function wf9Owner(item){
  const member=person(item.owners[0]);
  if(!member)return {id:'none',short:'No owner',full:'Unassigned',color:'#a9b5bd',ink:'#455666'};
  const index=Number(member.id);
  const [color,ink]=wf9Palette[index%wf9Palette.length];
  const given=member.name.replace(/^(Dr\.?|Prof\.?)\s+/i,'').trim().split(/\s+/)[0];
  return {id:member.id,full:member.name,short:given.length>9?initials(member):given,color,ink};
}
function wf9Legend(flow,items){
  const rows=items.filter(t=>t.status!=='idea');
  const owners=new Map();
  for(const item of rows){const o=wf9Owner(item);if(!owners.has(o.id))owners.set(o.id,{...o,count:0});owners.get(o.id).count++;}
  if(!rows.length)return '';
  const review=wf9Issues(rows);
  return `<div class="wf9-legend"><div class="wf9-team" role="group" aria-label="Highlight tasks by owner">${[...owners.values()].map(o=>`<button type="button" class="wf9-owner" data-action="wf9-owner" data-value="${esc(o.id)}" style="--wf-color:${o.color};--wf-ink:${o.ink}" aria-pressed="false" title="Highlight ${esc(o.full)}" aria-label="Highlight ${esc(o.full)}, ${o.count} tasks"><i></i>${esc(o.short)} <small>${o.count}</small></button>`).join('')}</div>
    ${review.length?`<button class="wf9-review" type="button" data-action="wf9-review" title="Review blockers, overdue work and missing owners">${symbol('alert')}${review.length} to review</button>`:''}</div>`;
}
function wf9Issues(rows){
  const active=rows.filter(t=>t.status!=='idea'&&isOpen(t));
  return active.map(t=>{
    const reasons=[];
    if(isOverdue(t))reasons.push('Overdue · '+asDate(t.dueDate));
    if(!person(t.owners[0]))reasons.push('No owner');
    if(t.canonicalStatus==='blocked')reasons.push(t.blockedReason||'Blocked');
    const waiting=active.filter(child=>waitingSteps(child).includes(t.id));
    if(waiting.length&&!hasBlockers(t))reasons.push('Holding up '+waiting.length+(waiting.length===1?' step':' steps'));
    if(!reasons.length)return null;
    return {t,reasons,waiting};
  }).filter(Boolean);
}
function wf9Review(flow){
  const rows=wf9Issues(projectTasks(flow.id));
  showDialog('Workflow review points',`<div class="wf9-issues">${rows.map(({t,reasons,waiting})=>`<button type="button" data-action="wf9-find" data-value="${esc(t.id)}"><span><small>${esc(reasons.join(' · '))}</small><strong>${esc(t.title)}</strong><span>${esc(wf9Owner(t).full)}</span>${waiting.length?`<span>Waiting · ${esc(waiting.map(w=>w.title).join(', '))}</span>`:''}</span>${symbol('chevron')}</button>`).join('')}</div>`);
}
function workflowAddMenu() {
  return `<div id="workflow-add-menu" popover="auto" class="workflow-add-menu" aria-label="Add to workflow">
    <small data-add-context>Add to workflow</small>
    ${[['task','Task','circle'],['project','Project link','briefcase'],['section','Section','rectangle']].map(([key,title,icon])=>
      `<button type="button" data-action="workflow-add-kind" data-value="${key}">${symbol(icon)}<strong>${title}</strong>${symbol('chevron')}</button>`).join('')}
  </div>`;
}
function toggleWorkflowAdd(source,trigger) {
  const flow=currentProject(),menu=document.querySelector('#workflow-add-menu');
  if (!canEdit(flow?.id)||!menu||!ui.editor) return;
  if (builderDrafts.has(builderKey(flow.id))) return announce('Finish saving the layout before adding work.','danger');
  if (menu.matches(':popover-open')&&menu.dataset.source===source) return menu.hidePopover();
  const title=shapeTitle(flow,source);
  menu.dataset.source=title?source:'';
  menu.querySelector('[data-add-context]').textContent=title?'After '+title:'Add to workflow';
  menu.querySelector('[data-value="task"]').hidden=!canCreateTask(flow.id);
  menu.querySelector('[data-value="project"]').hidden=flow.id==='unassigned'||!data.projects.some(item=>allowsProjectLink(data.projects,flow.id,item.id));
  menu.querySelector('[data-value="section"]').hidden=flow.id==='unassigned';
  menu.showPopover();
  const bounds=trigger.getBoundingClientRect();
  menu.style.left=Math.max(8,Math.min(bounds.left,innerWidth-menu.offsetWidth-12))+'px';
  menu.style.top=(bounds.bottom+menu.offsetHeight+10<innerHeight?bounds.bottom+7:Math.max(8,bounds.top-menu.offsetHeight-7))+'px';
  menu.querySelector('button:not([hidden])')?.focus();
}
function addWorkflowShape(kind) {
  const flow=currentProject(),menu=document.querySelector('#workflow-add-menu');
  if (!canEdit(flow?.id)||!ui.editor||!menu) return;
  const source=menu.dataset.source;
  const from=workflowShape(flow,source);
  const frame=flow.frames.find(entry=>frameKey(entry.id)===source);
  const preferred=from?{x:from.x+205,y:from.y}:frame?{x:frame.x+frame.width+108,y:frame.y+60}:null;
  const point=freeTaskPosition(flow.id,preferred);
  menu.hidePopover();
  if (kind==='task') return startCircle(point,{predecessorId:source});
  if (kind==='project') return editProjectNode('',point,source);
  if (kind==='section') {
    const bounds=frameBox({x:point.x-85,y:point.y-60},{x:point.x+85,y:point.y+60});
    return startRectangle(bounds,source);
  }
}

function builderDraftForm() {
  const placement=ui.placement;
  if (!placement) return '';
  const {kind,input={},predecessorId,copy}=placement;
  const submitting=builderSavingTasks.has(placement.id);
  return `<form class="builder-inspector" id="canvas-task-form" ${submitting?'aria-busy="true"':''}>
    ${predecessorId?`<strong class="builder-add-context">After ${esc(shapeTitle(currentProject(),predecessorId) || 'selected work')}</strong>`:''}
    ${textField('title',kind==='frame'?'Section name':'Task name',input.title,80)}
    ${kind==='frame'?'':`<details class="quick-task-details"><summary>Checklist & Definition of Done</summary>
        <label class="field">Checklist<textarea name="checklist" rows="3" placeholder="One item per line">${esc(input.checklist)}</textarea></label>
        <label class="field">Definition of Done<textarea name="definition" rows="3" placeholder="One criterion per line">${esc(input.definition)}</textarea></label>
      </details>`}
    <button class="btn primary" type="submit" ${submitting?'disabled':''}>${submitting?'Saving…':'Add'}</button>
    ${iconButton('cancel-placement','Cancel placement','close')}
    <p class="form-error" role="alert" ${placement.error?'':'hidden'}>${esc(placement.error)}</p></form>`;
}

function taskAssignmentPeople(current) {
  const qaActor = person(ui.actor)?.qa_assignment_identity;
  return data.team.filter(member => qaActor || !member.qa_assignment_identity || current.includes(member.id));
}

function builderTaskProperties(flow, item) {
  const draft=builderEdits.get(builderKey('task/'+item.id));
  const allowed=canChange(item);
  const saving=builderSavingTasks.has(item.id);
  const fields=draft?.fields||{};
  const owner=fields.owner??item.owners[0];
  const candidates=taskAssignmentPeople([item.owners[0]]);
  const choices=(candidates.some(member=>member.id===owner)?'':option(owner||'',owner?'Former member':'Choose an owner',owner||''))+
    candidates.map(member=>option(member.id,member.name,owner)).join('');
  const prerequisites=flow.edges.filter(([,destination])=>destination===item.id).map(([source])=>workflowShape(flow,source)).filter(Boolean);
  const known=new Set(prerequisites.map(entry=>entry.id));
  const alternatives=projectTasks(flow.id).filter(entry=>entry.id!==item.id&&!known.has(entry.id)&&entry.status!=='idea');
  return `<section class="builder-properties" aria-label="Task properties">
    ${allowed?`<form id="builder-task-properties" data-task="${esc(item.id)}" data-revision="${esc(draft?.revision??item.updatedAt)}" ${saving?'aria-busy="true"':''}>
      ${textField('title','Task name',fields.title??item.title,80)}

      ${selectField('owner','Owner',choices)}
      <button class="btn primary" type="submit" ${saving?'disabled':''}>${saving?'Saving…':'Save task'}</button>
      ${draft?button('builder-discard-task-draft','Discard edits','','ghost',item.id):''}
      <p class="form-error" role="alert" ${draft?.error?'':'hidden'}>${esc(draft?.error)}</p>
    </form>`:''}
    <div class="builder-property-actions">
      ${allowed&&flow.deadlineMode!=='none'?button('schedule-task',item.dueDate?'Due '+asDate(item.dueDate):'Set deadline','clock','ghost',item.id):''}
    </div>
    <details class="builder-prerequisites"><summary>Prerequisites (${prerequisites.length})</summary>
      ${prerequisites.length?`<ul>${prerequisites.map(entry=>`<li><span>${esc(entry.title)}</span>
        ${allowed&&!entry.targetProjectId?button('builder-remove-dependency','Remove','close','ghost',entry.id+'|'+item.id):''}</li>`).join('')}</ul>`:''}
      ${allowed&&alternatives.length?`<form id="builder-prerequisite-form" data-task="${esc(item.id)}">
        ${selectField('predecessor','Preceding task',alternatives.map(entry=>option(entry.id,entry.title)).join(''))}
        <button type="submit" class="btn">Connect</button><p class="form-error" role="alert" hidden></p></form>`:''}
    </details></section>`;
}

function builderInspector(flow) {
  if (ui.placement) return builderDraftForm();
  const selection=ui.builderSelection.size===1?task([...ui.builderSelection][0]):null;
  return builderSelectionBar(flow)+(selection?.project===flow.id?builderTaskProperties(flow,selection):'');
}

function builderTaskList(flow, items) {
  const cards=items.filter(item=>item.status!=='idea');
  const selected=ui.builderSelection;
  return `<div class="builder-task-list" aria-label="Workflow tasks">${cards.map(item=>`<article>
    <button type="button" class="builder-list-item" data-action="builder-select-task" data-value="${esc(item.id)}" aria-pressed="${selected.has(item.id)}">
      <strong>${esc(item.title)}</strong><small>${esc(taskDurationText(item))} · ${esc(item.owners.map(ownerName).join(', ') || 'Unassigned')}</small>
    </button>${canCreateTask(flow.id)?iconButton('builder-after','Add a task after '+item.title,'plus',item.id):''}
  </article>`).join('') || '<p class="detail-empty">Add a task to start this workflow.</p>'}</div>`;
}
function projectFilters(items,matching) {
  const ownerChoices=[['','All owners'],['mine','My tasks'],['unassigned','Unassigned'],
    ...data.team.filter(member=>items.some(item=>item.owners.includes(member.id))).map(member=>[member.id,member.name])];
  const statusChoices=[['','All statuses'],...Object.entries(statuses),['blocked','Blocked']];
  const orders=[['priority','Priority'],['due','Planned finish'],['name','Name']];
  return `<div class="project-filters" aria-label="Filter project tasks">
    <label class="project-search">${symbol('search')}<input type="search" id="project-query" aria-label="Find project tasks" placeholder="Find a task" value="${esc(ui.taskQuery)}" autocomplete="off"></label>
    ${adminSelect('project-owner-filter','Filter project tasks by owner',ownerChoices,ui.ownerFilter||'',false)}
    ${adminSelect('project-status-filter','Filter project tasks by status',statusChoices,ui.taskStatus,false)}
    ${periodFilter('project')}
    ${['flow','list'].includes(ui.view)?'':adminSelect('project-sort','Sort project tasks',orders,ui.taskOrder,false)}
    <span class="filter-count" role="status">${matching.length}${matching.length!==items.length?' of '+items.length:''} tasks</span>
    ${ui.taskQuery||ui.ownerFilter||ui.taskStatus||ui.periods.project?iconButton('clear-project-filters','Clear task filters','close'):''}
  </div>`;
}
function matchesProjectTask(item) {
  if (!inPeriod(item,ui.periods.project)) return false;
  const owner=ui.ownerFilter;
  if (owner==='unassigned'&&item.owners.length) return false;
  if (owner&&owner!=='unassigned'&&!item.owners.includes(owner==='mine'?ui.actor:owner)) return false;
  if (ui.taskStatus && (ui.taskStatus==='blocked'?readableStatus(item)!=='Blocked':item.status!==ui.taskStatus||ui.view==='board'&&readableStatus(item)==='Blocked')) return false;
  const query=ui.taskQuery.trim().toLowerCase();
  return !query||item.title.toLowerCase().includes(query);
}
function sortProjectTasks(items) {
  if (ui.taskOrder==='name') return items.sort((a,b)=>a.title.localeCompare(b.title));
  if (ui.taskOrder==='due') return items.sort((a,b)=>(a.dueDate||'9999-99-99').localeCompare(b.dueDate||'9999-99-99')||ranked(a,b));
  return items.sort(ranked);
}
function completionDial(done,total,label) {
  const share=total?Math.round(done/total*100):0;
  return `<span class="completion-dial" style="--share:${share}%" role="img" aria-label="${esc(label)}" title="${esc(label)}">${symbol(done===total&&total?'check':'circle')}</span>`;
}

function stagesView(flow,items,filtered,{areaView=false}={}) {
  const links=projectNodes(flow).map(node=>linkShape(flow,node));
  const byId=new Map([...filtered,...links].map(item=>[item.id,item]));
  const stages=workflowStages(flow,[...items,...links]);
  return `<div class="stages-view" role="tabpanel" aria-label="Stages">
    ${!areaView?projectWorkflowActions(flow,items):''}
    ${byId.size?`<ol class="stage-rail">${stages.map((stage,index)=>{
      const rows=stage.ids.map(id=>byId.get(id)).filter(Boolean);
      if (!rows.length) return '';
      const count=rows.filter(item=>item.status==='done').length;
      const numbered=Number.isFinite(stage.rank);
      const heading=stage.label||(stage.ids.length>1?'Stage '+(stage.rank+1):'');
      return `<li class="stage-stop">
        <span class="stage-beacon ${count===rows.length?'complete':''}" ${numbered?`aria-label="Stage ${stage.rank+1}"`:'aria-hidden="true"'}>${numbered?stage.rank+1:symbol(stage.rank===null?'light':'alert')}</span>
        <section class="panel stage-panel" ${heading?`aria-labelledby="stage-${esc(flow.id)}-${index}"`:`aria-label="Stage ${stage.rank+1}"`}>
          ${heading?`<header class="panel-head"><h2 id="stage-${esc(flow.id)}-${index}">${esc(heading)}</h2>
            ${stage.rank===null?`<span class="stage-count">${rows.length} ${rows.length===1?'idea':'ideas'}</span>`:
              `<span class="stage-count">${completionDial(count,rows.length,count+' of '+rows.length+' tasks done')}${count}/${rows.length}</span>`}</header>`:''}
          <ul class="stage-tasks ${rows.length===1?'single-task':''}">${rows.map(item=>{
            const link=linkedNode(flow,item.id);
            if (link) return `<li class="stage-task linked-stage">${linkedReference(flow,link)}</li>`;
            const pending=blockers(item);
            const when=timing(item);
            const showBlocker=hasBlockers(item)&&isOpen(item);
            return `<li class="stage-task">
              <button type="button" class="stage-task-open cue-${cardCue(item)}" data-action="task" data-value="${esc(item.id)}">
              <span class="stage-task-title"><span class="stage-task-link"><span class="tile-icon">${symbol(item.icon)}</span>${esc(item.title)}</span>${statusChip(item)}</span>
              <span class="stage-task-meta"><span class="stage-owner">${item.owners.map(id=>`<span><i aria-hidden="true">${avatar(person(id),'small')}</i>${esc(ownerName(id))}</span>`).join('')||`<span class="dim">${symbol('user')}Unassigned</span>`}</span>
              ${item.dueDate?`<span class="table-deadline ${when.tone}">${symbol('clock')}${esc(when.due)}</span>`:''}</span></button>
              ${taskLocateIcon(item)}
              ${showBlocker?`<div class="stage-blockers" aria-label="Blockers"><span class="blocker-mark" title="Blocked by">${symbol('lock')}</span>
                ${pending.map(previous=>`<button type="button" data-action="${previous.targetProjectId?'view-project-node':'task'}" data-value="${esc(previous.id)}" class="text-link" aria-label="Blocker: ${esc(previous.title)}">${esc(previous.title)}</button>`).join('')||'<small>Waiting on a prerequisite</small>'}</div>`:''}
            </li>`;
          }).join('')}</ul>
        </section></li>`;
    }).join('')}</ol>`:`<section class="panel empty visual-empty"><span class="tile-icon">${symbol('list')}</span><h2>${items.length?'No matching tasks':'No workflow tasks yet'}</h2></section>`}
  </div>`;
}

function templateDiagram(template,stages) {
  const size=26, gap=68;
  const top=Math.max(1,...stages.map(stage=>stage.ids.length));
  const width=stages.length*gap+18, height=top*size+16;
  const points=new Map(stages.flatMap((stage,i)=>stage.ids.map((id,j)=>[
    id,{x:i*gap+43,y:(height-(stage.ids.length-1)*size)/2+j*size}
  ])));
  const edges=template.edges.map(([a,b])=>[points.get(a),points.get(b)]).filter(([a,b])=>a&&b);
  return `<svg viewBox="0 0 ${width} ${height}" class="template-diagram" aria-hidden="true">
    ${edges.map(([a,b])=>`<path d="M${a.x+7} ${a.y} C${(a.x+b.x)/2} ${a.y} ${(a.x+b.x)/2} ${b.y} ${b.x-7} ${b.y}"/>`).join('')}
    ${stages.map((stage,i)=>stage.ids.map(id=>{
      const p=points.get(id);
      return `<circle cx="${p.x}" cy="${p.y}" r="6" class="${i===0?'first':i===stages.length-1?'last':''}"/>`;
    }).join('')).join('')}
  </svg>`;
}

const templates = () => [...(data.templates||[]).map(entry=>{
  const tasks=entry.tasks.filter(item=>taskRecord(item.id)?.visibility!=='private');
  if (tasks.length===entry.tasks.length) return entry;
  const ids=new Set(tasks.map(item=>item.id));
  const groups=entry.groups.filter(group=>group.members.every(id=>ids.has(id)));
  const shapes=new Set([...ids,...groups.map(group=>groupKey(group.id)),...entry.frames.map(frame=>frameKey(frame.id))]);
  return {...entry,tasks,groups,edges:entry.edges.filter(edge=>edge.every(id=>ids.has(id))),
    loops:entry.loops.filter(loop=>ids.has(loop.from)&&ids.has(loop.to)),
    layoutArrows:entry.layoutArrows.filter(arrow=>shapes.has(arrow.from)&&shapes.has(arrow.to))};
}).filter(entry=>entry.tasks.length)];
let historicalTemplate;
const templateById = id => templates().find(entry=>entry.id===id) || (historicalTemplate?.id===id ? historicalTemplate : undefined);
const canManagePlan = flow => Boolean(flow?.canEdit && flow.state==='active' && (isAdmin()||flow.owner===ui.actor));
function templateOverview(template) {
  const layout=templateFlowLayout(template);
  const {width,height,positions,nodeWidth,nodeHeight,phases,marks,parallel,edges,loops}=layout;
  const taskMap=new Map(template.tasks.map(item=>[item.id,item]));
  const marker=(id)=>`<marker id="template-${id}" viewBox="0 0 10 10" markerWidth="6" markerHeight="6" refX="8" refY="5" orient="auto"><path d="m1 1 7 4-7 4"/></marker>`;
  return `<div class="template-overview" data-template-flow="${esc(template.id)}">
    <div class="template-flow-panel">
      <div class="template-flow-toolbar">
        <div class="template-flow-phases">${phases.map(phase=>button('template-phase',phase.title,'','ghost',String(phase.x))).join('')}</div>
        <div class="tools">
          ${iconButton('template-pan','Scroll workflow left','left','-1')}${iconButton('template-pan','Scroll workflow right','chevron','1')}
          ${button('template-fit','Fit','fit','ghost')}${button('template-reset','100%','','ghost')}
        </div>
      </div>
      <div class="template-flow-viewport" tabindex="0" aria-label="Workflow diagram. Scroll to explore." style="--preview-height:${Math.min(height+3,426)}px">
        <div class="template-flow-sheet" style="width:${width}px;height:${height}px">
          ${phases.map((phase,index)=>`<div class="template-flow-band" style="--phase-hue:${[202,160,264,39][index%4]};left:${phase.x}px;width:${phase.width}px"><strong>${esc(phase.title)}</strong></div>`).join('')}
          ${!phases.length?marks.map(mark=>`<small class="template-flow-stage" style="left:${mark.x}px">${esc(mark.title)}</small>`).join(''):''}
          ${parallel.map(group=>`<div class="template-flow-group" style="left:${group.x}px;top:${group.y}px;width:${group.width}px;height:${group.height}px"><small>${esc(group.title)}</small></div>`).join('')}
          <svg class="template-flow-wires" viewBox="0 0 ${width} ${height}" width="${width}" height="${height}" aria-hidden="true">
            <defs>${marker('next')}${marker('loop')}</defs>
            ${edges.map(d=>`<path class="template-edge" d="${d}" marker-end="url(#template-next)"/>`).join('')}
            ${loops.map(loop=>`<path class="template-loop" d="${loop.d}" marker-end="url(#template-loop)"/>`).join('')}
          </svg>
          ${[...positions].map(([id,point])=>{
            const item=taskMap.get(id),owners=item.suggestedOwners||[];
            return `<button type="button" class="template-flow-node" data-action="template-node" data-value="${esc(id)}" aria-pressed="false"
              style="left:${point.x}px;top:${point.y}px;width:${nodeWidth}px;min-height:${nodeHeight}px">
              <span class="template-node-icon">${symbol(item.icon)}</span>
              <span class="template-node-name">${esc(item.title)}</span>
              ${owners.length?`<span class="template-node-owners">${memberAvatars(owners)}</span>`:''}</button>`;
          }).join('')}
        </div>
      </div>
      <div class="template-flow-legend"><span class="template-key">${symbol('chevron')} Dependency</span>
        ${loops.length?`<span class="template-key review">${symbol('loop')} Review loop</span>`:''}
        ${parallel.length?`<span class="template-key">${symbol('rectangle')} Parallel work</span>`:''}</div>
    </div>
    <div class="template-node-detail" data-template-detail aria-live="polite" hidden></div>
  </div>`;
}
function templateControl(action,value,trigger) {
  const root=trigger.closest('[data-template-flow]');
  if (!root) return;
  const viewport=root.querySelector('.template-flow-viewport');
  const sheet=root.querySelector('.template-flow-sheet');
  const scale=()=>Number(sheet.style.zoom)||1;
  if (action==='template-fit') {
    sheet.style.zoom=Math.min(1,viewport.clientWidth/sheet.offsetWidth);
    viewport.scrollTo(0,0);
  } else if (action==='template-reset') {
    const left=viewport.scrollLeft/scale();
    const top=viewport.scrollTop/scale();
    sheet.style.zoom=1;viewport.scrollTo(left,top);
  } else if (action==='template-pan') viewport.scrollBy(Number(value)*viewport.clientWidth*.78,0);
  else if (action==='template-phase') {
    if (scale()<.72) sheet.style.zoom=1;
    viewport.scrollTo(Math.max(0,Number(value)*scale()-12),0);
  } else {
    const entry=templateById(root.dataset.templateFlow);
    const chosen=entry?.tasks.find(item=>item.id===value);
    if (!chosen) return;
    const details=root.querySelector('[data-template-detail]');
    const already=trigger.getAttribute('aria-pressed')==='true';
    root.querySelector('[aria-pressed="true"]')?.setAttribute('aria-pressed','false');
    details.hidden=already;
    if (already) return;
    trigger.setAttribute('aria-pressed','true');
    const review=entry.loops.filter(loop=>loop.from===value).map(loop=>{
      const target=entry.tasks.find(item=>item.id===loop.to);
      return target?`${esc(target.title)} · ${loop.target} ${loop.optional?'optional':'required'} passes`:'';
    }).filter(Boolean);
    details.innerHTML=`<strong>${esc(chosen.title)}</strong>
      ${chosen.description?`<p>${esc(chosen.description)}</p>`:''}
      ${review.length?`<p class="template-review-detail">${symbol('loop')} ${review.join(' · ')}</p>`:''}`;
  }
}

function previewTemplate(id) {
  const entry=templateById(id);
  if (!entry) return;
  const versions=entry.templateId?`<div class="form-actions template-preview-actions">
    ${entry.revision>1?button('template-version','Earlier version','left','ghost',String(entry.revision-1)):''}
    <span>Version ${entry.revision} of ${entry.latestRevision}</span>
    ${entry.revision<entry.latestRevision?button('template-version','Later version','right','ghost',String(entry.revision+1)):''}</div>`:'';
  showDialog(entry.name,`${versions}${templateOverview(entry)}<div class="form-actions template-preview-actions">
    ${button('close-dialog','Close','','ghost')}${isAdmin()?button('use-reviewed-template','Use template','plus','primary',id):''}</div>`,'flow');
  dialog.dataset.templatePreview=id;
  dialog.classList.add('template-preview-dialog');
}

async function previewTemplateVersion(number) {
  const current=dialog.dataset.templatePreview;
  const entry=templateById(current);
  if (!entry?.templateId) return;
  try {
    const {template}=await workspaceApi.templateVersion(entry.templateId,number);
    if (!dialog.open||dialog.dataset.templatePreview!==current) return;
    historicalTemplate=template;
    previewTemplate(template.id);
  } catch (error) {
    announce(error.message,'danger');
  }
}

function templatesPage() {
  const kind=ui.templateKind||'flows';
  const heading=hero('Team workspace','Templates','')+`<div class="views" role="tablist">
    ${tab('template-kind','flows','Workflows','flow',kind)}${tab('template-kind','presets','Task presets','checklist',kind)}</div>
    <label class="field">Search templates<input type="search" id="template-query" placeholder="Name, task or description"></label><p data-no-templates hidden>No matching templates</p>`;
  if(kind==='presets')return heading+presetLibrary();
  return heading+
    `<div class="form-actions">${button('workflow-md-import','Import workflow Markdown','file','primary')}</div><div class="template-grid">${templates().map(template=>{
      const stages=workflowStages(template,template.tasks.map(item=>({...item,status:item.idea?'idea':'backlog'})));
      const stageCount=stages.filter(stage=>stage.rank!==null).length;
      return `<section class="panel template-card" data-library-text="${esc(template.tasks.map(t=>t.title).join(' '))}">
        <div class="template-map">${templateDiagram(template,stages)}</div><h2>${esc(template.name)}</h2>
        ${template.description?`<p>${esc(template.description)}</p>`:''}
        ${template.revision?`<span class="dim">Version ${template.revision}</span>`:''}
        ${template.area?`<span class="template-scope">${symbol(area(template.area)?.icon)}${esc(area(template.area)?.title)} · ${esc(ownerName(template.owner))}</span>`:''}
        <div class="template-stats"><span>${template.tasks.length} ${template.tasks.length===1?'task':'tasks'}</span><span>${template.frames.length?`${template.frames.length} phases`:`${stageCount} ${stageCount===1?'stage':'stages'}`}</span></div>
        ${button('preview-template','Preview workflow','flow','template-preview-button',template.id)}
      </section>`;
    }).join('')}</div>`;
}
const basePresets = [
  {id:'preset-video-qa',area:'video',name:'Review cut',title:'Review the cut',
    checklist:['Watch the cut with captions','Verify claims, sources and credits','Log edits with timestamps'],
    dod:['Reviewer records approval or changes requested']},
  {id:'preset-essay-facts',area:'essays',name:'Fact-check',title:'Fact-check the draft',
    checklist:['Verify each citation against the source','Check figures and technical claims'],
    dod:['Claims have a traceable source and open questions are resolved']},
  {id:'preset-lab-qa',area:'lab',name:'Simulation QA',title:'Test the simulation',
    checklist:['Test controls, reset and replay','Check a narrow screen and keyboard navigation','Record the inputs for any unexpected result'],
    dod:['Test results and remaining issues are linked']},
  {id:'preset-pulsar-qa',area:'pulsar',name:'Answer review',title:'Review Pulsar answers',
    checklist:['Check references against the cited material','Review how Pulsar handles uncertainty'],
    dod:['Reviewer records the tested prompts and outcome']}
];
const taskPresets = areaId => [...basePresets,...(data.taskPresets||[])].filter(entry=>!areaId||entry.area===areaId);
const canManagePresets = areaId => isAdmin()||Boolean(areaId&&area(areaId)?.lead===ui.actor);
function presetLibrary() {
  const managed=data.areas.some(group=>group.id.startsWith('area-')&&canManagePresets(group.id));
  return `<section class="panel preset-library" aria-labelledby="preset-library-title">
    <header class="panel-head"><h2 id="preset-library-title">Task presets</h2>${managed?button('edit-preset','New preset','plus','ghost'):''}</header>
    <div class="preset-grid">${taskPresets().map(entry=>`<article class="preset-card" data-library-text="${esc(entry.title)}">
      <span class="tile-icon">${symbol(area(entry.area)?.icon)}</span><div><small class="dim">${esc(area(entry.area)?.title)}</small><h3>${esc(entry.name)}</h3></div>
      <details><summary>${entry.checklist.length} checklist · ${entry.dod.length} done criteria</summary>
      <ul>${[...entry.checklist,...entry.dod].map(label=>`<li>${esc(label)}</li>`).join('')}</ul></details>
      ${canManagePresets(entry.area)&&data.taskPresets?.includes(entry)?button('edit-preset','Edit','edit','ghost',entry.id)+button('delete-preset','Delete','trash','ghost',entry.id):''}
    </article>`).join('')}</div></section>`;
}
function editPreset(id='') {
  const entry=data.taskPresets?.find(preset=>preset.id===id);
  const areas=data.areas.filter(group=>group.id.startsWith('area-')&&canManagePresets(group.id)&&(!entry||entry.area===group.id));
  if (!areas.length||id&&!canManagePresets(entry?.area)) return;
  formDialog(entry?'Edit task preset':'New task preset','task-preset-form',
    `${entry?`<input type="hidden" name="id" value="${entry.id}">`:''}
    ${textField('name','Preset name',entry?.name,60)}
    ${selectField('area','Work area',areas.map(group=>option(group.id,group.title,entry?.area)).join(''))}
    ${textField('title','Suggested task name',entry?.title,80)}
    ${checkEditor('checklist','Checklist',(entry?.checklist||['']).map(label=>({label})))}
    ${checkEditor('dod','Definition of Done',(entry?.dod||['']).map(label=>({label})))}`,'Save preset');
}
function savePreset(form,fields) {
  const group=area(fields.get('area'));
  const entry=data.taskPresets?.find(item=>item.id===fields.get('id'));
  if (!group||!canManagePresets(group.id)||entry&&!canManagePresets(entry.area)) return;
  const name=fields.get('name').trim(),title=fields.get('title').trim();
  if (!name||!title) return formError(form,'Enter a preset name and a suggested task name.');
  if (taskPresets(group.id).some(item=>item!==entry&&item.name.toLowerCase()===name.toLowerCase())) return formError(form,'This work area already has a preset with that name.');
  const labels=key=>fields.getAll(key).map(value=>value.trim()).filter(Boolean);
  return runWrite(()=>workspaceApi.area(group.id,{action:'preset',preset_id:entry?.id,name,title,
    checklist:labels('checklist'),dod:labels('dod')}),()=>dialog.close(),form);
}
function presetPicker(flow, selected='') {
  const presets=taskPresets(flow?.area);
  if (!flow||!presets.length) return '';
  return selectField('preset','Task preset',option('','Start from scratch','')+
    presets.map(entry=>option(entry.id,entry.name,selected)).join(''));
}
function applyPreset(form) {
  const preset=taskPresets(currentProject()?.area).find(entry=>entry.id===form.elements.preset?.value);
  if (!preset) return;
  if (!form.elements.title.value.trim()) form.elements.title.value=preset.title;
  for (const key of ['checklist','dod']) {
    const rows=form.querySelector(`[data-items="${key}"]`);
    const present=new Set([...rows.querySelectorAll('input')].map(input=>input.value.trim()));
    for (const label of preset[key]) if (!present.has(label)) {
      rows.insertAdjacentHTML('beforeend',checkFieldRow(key,label));present.add(label);
    }
  }
  updateEditorPreview(form);
  announce('Preset checklist and done criteria added.');
}

function markdownWorkflowDialog(source='', replaceTarget='') {
  const flows=data.areas.filter(group=>/^area-\d+$/.test(group.id)&&canManageArea(group.id));
  const defaultArea=currentProject()?.area;
  const targets=data.projects.filter(flow=>flow.id!=='unassigned'&&canManageProject(flow));
  const defaultTarget=replaceTarget||currentProject()?.id||targets[0]?.id||'';
 const doc=source?parseWorkflowMarkdown(source):null;
 const tabs=[...(source?[['out','Export','download']]:[]),['in','Import','file'],['ai','AI prompt','spark']];
 formDialog('Workflow files','workflow-md-form',`
 <div class="switch23">${tabs.map(([k,t,i])=>`<button type="button" data-file23="${k}">${symbol(i)} ${t}</button>`).join('')}</div>
 ${source?`<section data-pane23="out">
 <div class="file23">${symbol('flow')}<div><small>MARKDOWN · .MD</small><h3>${esc(doc.name)}</h3><span>${doc.workflow.tasks.length} tasks · ${(new Blob([source]).size/1024).toFixed(1)} KB</span></div></div>
 <p>Includes tasks, dates, checklists, dependencies and sections. Project links, layout arrows and activity stay in the original project.</p>
 <details><summary>Preview Markdown</summary><textarea rows="7" readonly aria-label="Export preview">${esc(source)}</textarea></details>
 <div class="foot23"><button type="button" class="btn ghost" id="copy23">Copy Markdown</button>${button('workflow-json-download','Download .json','download','ghost')}${button('workflow-md-download','Download .md','download','primary')}</div>
 </section>`:''}
 <section data-pane23="in">
 <label class="workflow-upload upload23">${symbol('file')}<strong>Choose a workflow file</strong><small>Markdown or JSON</small><input type="file" name="file" accept=".md,.markdown,.json,text/markdown,application/json,text/plain"></label>
 <label class="field">Or paste Markdown or JSON<textarea name="source" rows="6" spellcheck="false" placeholder="Paste workflow content here"></textarea></label>
  <output data-workflow-validation aria-live="polite"></output>
  <div class="workflow-import-footer">
    ${selectField('mode','Import mode',option('create','Create new workflow')+option('replace','Replace existing workflow','create'))}
    <label class="field" data-workflow-target hidden>Replace workflow
      <select name="target">${targets.map(flow=>option(flow.id,flow.title,String(defaultTarget))).join('')}</select>
    </label>
    <label class="field" data-workflow-area>Import into
      <select name="area">${flows.map(group=>option(group.id,group.title,defaultArea)).join('')}</select>
    </label>
  </div>
  <section class="workflow-replacement-preview" data-workflow-replacement-preview hidden aria-live="polite"></section>
  <label class="workflow-replacement-confirm" data-workflow-replacement-confirm hidden><input type="checkbox" name="confirm"> I reviewed the changes and understand that unmatched tasks will be archived.</label>
  </section>
 <section data-pane23="ai">
 <h3>Generate a workflow with AI</h3><p>Copy these instructions into your AI chat and add your project brief. Paste the resulting JSON into Import.</p>
 <textarea id="workflow-ai-prompt" aria-label="AI prompt and workflow rules" rows="10" readonly>${esc(workflowPrompt)}</textarea>
 <div class="foot23"><button type="button" class="btn ghost" id="go23">Go to import</button>${button('workflow-copy-prompt','Copy prompt','file','primary')}</div>
 </section>`,'Create project');
  const form=dialog.querySelector('#workflow-md-form');
  const report=form.querySelector('[data-workflow-validation]');
  const submit=form.querySelector('[type="submit"]');
  const modeInput=form.elements.mode;
  const targetField=form.querySelector('[data-workflow-target]');
  const areaFieldNode=form.querySelector('[data-workflow-area]');
  const previewNode=form.querySelector('[data-workflow-replacement-preview]');
  const confirmNode=form.querySelector('[data-workflow-replacement-confirm]');
  function selectTransferPane(key) {
    form.dataset.pane=key;
    for(const pane of form.querySelectorAll('[data-pane23]')) pane.hidden=pane.dataset.pane23!==key;
    for(const tab of form.querySelectorAll('[data-file23]')) tab.setAttribute('aria-pressed',String(tab.dataset.file23===key));
    submit.hidden=key!=='in';
  }
  for(const tab of form.querySelectorAll('[data-file23]')) tab.onclick=()=>selectTransferPane(tab.dataset.file23);
  form.querySelector('#go23').onclick=()=>{selectTransferPane('in');form.elements.source.focus()};
  selectTransferPane(source?'out':'in');
  const copy=form.querySelector('#copy23');
  if(copy) copy.onclick=async()=>{
    try {await navigator.clipboard.writeText(source);announce('Markdown copied.','success')}
    catch {
      const field=form.querySelector('[aria-label="Export preview"]');
      field.closest('details').open=true;field.focus();field.select();
      announce('Press Ctrl+C or ⌘+C to copy the selected workflow.');
    }
  };
  const sourceInput=form.elements.source;
  let previewSerial=0;
  const renderPreview=(preview)=>{
    const row=(label,value)=>`<li><strong>${esc(label)}</strong><span>${esc(String(value))}</span></li>`;
    const list=(items,empty)=>items?.length?items.map(item=>{ const label=item.title||item.name||item.label||item.workflow_id||(item.from!==undefined||item.to!==undefined?`${item.from||''} → ${item.to||''}`:''); return `<li data-workflow-preview-item="${esc(label)}">${esc(label||'Unnamed workflow item')}</li>`; }).join(''):`<li class="dim">${esc(empty)}</li>`;
    previewNode.innerHTML=`<h3>Replacement preview</h3><ul class="workflow-preview-summary">
      ${row('Tasks to add',preview.added?.length||0)}${row('Tasks to update',preview.updated?.length||0)}${row('Tasks to archive',preview.removed?.length||0)}
      ${row('Dependency changes',preview.dependencies?.length||0)}${row('Sections',`${preview.sections?.from||0} → ${preview.sections?.to||0}`)}
      ${row('Parallel groups',`${preview.parallel?.from||0} → ${preview.parallel?.to||0}`)}${row('Checklist changes',preview.checklists||0)}${row('Review loops',`${preview.reviewLoops?.from||0} → ${preview.reviewLoops?.to||0}`)}
    </ul><div class="workflow-preview-columns"><div><h4>Added</h4><ul>${list(preview.added,'No tasks will be added.')}</ul></div><div><h4>Updated</h4><ul>${list(preview.updated,'No tasks will be updated.')}</ul></div><div><h4>Removed or archived</h4><ul>${list(preview.removed,'No tasks will be archived.')}</ul></div></div>
    ${preview.externalRelationships?.length?`<p class="workflow-preview-warning">External relationships remain attached to archived tasks. Review ${preview.externalRelationships.length} conflict(s) before confirming.</p>`:''}`;
    previewNode.hidden=false;
  };
  const validate=()=>{
    const serial=++previewSerial;
    delete form.dataset.replacementFingerprint;
    delete form.dataset.replacementRevision;
    form.elements.confirm.disabled=true;
    const mode=modeInput.value;
    targetField.hidden=mode!=='replace';
    areaFieldNode.hidden=mode==='replace';
    confirmNode.hidden=mode!=='replace';
    submit.textContent=mode==='replace'?'Replace workflow':'Create workflow';
    previewNode.hidden=true;
    form.elements.confirm.checked=false;
    try {
      const doc=parseWorkflowMarkdown(sourceInput.value);
      const count=doc.workflow.tasks.length;
      report.textContent=`${doc.name} · ${count} ${count===1?'task':'tasks'}`;
      const legacy=doc.schema==='graviquest.workflow/v1';
      if (mode==='replace') {
        if (legacy) throw new Error('Replace existing workflow supports graviquest.workflow/v2 only.');
        const target=project(form.elements.target.value);
        if (!canManageProject(target)) throw new Error('Choose a workflow you can edit.');
        submit.disabled=true;
        report.textContent='Calculating replacement preview…';
        workspaceApi.template({action:'preview_workflow_replacement',document:doc,project_id:Number(target.id)}).then(result=>{
          if (serial!==previewSerial||!form.isConnected) return;
          form.dataset.replacementFingerprint=result.fingerprint;
          form.dataset.replacementRevision=result.canvas_revision;
          renderPreview(result.preview);
          form.elements.confirm.disabled=false;
          report.textContent=`${doc.name} · ${count} ${count===1?'task':'tasks'}`;
          submit.disabled=!form.elements.confirm.checked;
        }).catch(error=>{
          if (serial!==previewSerial||!form.isConnected) return;
          report.textContent=error.message;
          report.dataset.ok='no';
          submit.disabled=true;
        });
      } else {
        submit.disabled=!legacy&&!flows.length;
      }
      report.dataset.ok='yes';
    } catch (error) {
      report.textContent=sourceInput.value.trim()?error.message:'Import creates a new project.';
      submit.disabled=true;
      report.dataset.ok=sourceInput.value.trim()?'no':'';
    }
  };
  sourceInput.addEventListener('input',validate);
  modeInput.addEventListener('change',validate);
  form.elements.target.addEventListener('change',validate);
  form.elements.confirm.addEventListener('change',()=>{
    if (modeInput.value==='replace'&&form.dataset.replacementFingerprint) submit.disabled=!form.elements.confirm.checked;
  });
  validate();
  form.elements.file.addEventListener('change',async()=>{
    const file=form.elements.file.files[0];
    if (!file) return;
    if (file.size>maxBytes) return formError(form,'Workflow file is too large.');
    try {const value=await file.text();if(form.isConnected){sourceInput.value=value;validate();}}
    catch(error){if(form.isConnected)formError(form,error.message);}
    finally{if(form.isConnected)form.elements.file.value='';}
  });
}
async function openWorkflowMarkdown(id) {
  const flow=project(id);
  if (!flow||!canEdit(flow.id)) return;
  if (flow.id==='unassigned'||!projectTasks(id).some(item=>item.status!=='idea'&&item.visibility!=='private')) return markdownWorkflowDialog();
  try {
    const {document}=await workspaceApi.template({action:'export_markdown',project_id:Number(id)});
    if (currentProject()?.id===id) markdownWorkflowDialog(workflowMarkdown(document),id);
  } catch(error){announce(error.message,'danger');}
}
function importWorkflowMarkdown(form,fields) {
  if (form.dataset.pane!=='in') return;
  let document;
  try {document=parseWorkflowMarkdown(fields.get('source'));}
  catch(error){return formError(form,error.message);}
  if(document.schema==='graviquest.workflow/v1')
    return runWrite(()=>workspaceApi.template({action:'import_markdown',document}),({id})=>previewTemplate(id),form);
  if(fields.get('mode')==='replace') {
    const target=project(fields.get('target'));
    const fingerprint=form.dataset.replacementFingerprint;
    const revision=Number(form.dataset.replacementRevision);
    if (!target||!fingerprint||!Number.isInteger(revision)||fields.get('confirm')!=='on') return formError(form,'Review the replacement preview and confirm the changes.');
    if (!window.confirm('Replace this workflow in place? Matching tasks keep their history, assignments and status. Unmatched tasks will be archived.')) return;
    return runWrite(()=>workspaceApi.template({action:'replace_workflow',document,project_id:Number(target.id),confirm:true,canvas_revision:revision,fingerprint}),
      result=>{dialog.close();openProject(String(result.project_id),null,'flow',true);},form);
  }
  const group=fields.get('area');
  if (!/^area-\d+$/.test(group)||!canManageArea(group)) return formError(form,'Choose a work area.');
  return runWrite(()=>workspaceApi.template({action:'import_workflow',document,process_id:Number(group.slice(5))}),
    ({id})=>openProject(String(id),null,'flow',true),form);
}
function exportWorkflowMarkdown(json=false) {
  const form=dialog.querySelector('#workflow-md-form');
  if (!form) return;
  try {const doc=parseWorkflowMarkdown(form.querySelector('[aria-label="Export preview"]').value);downloadWorkflow(json?JSON.stringify(doc):workflowMarkdown(doc),json);}
  catch(error){formError(form,error.message);}
}

function saveTemplateDialog() {
  const flow=currentProject();
  if (!flow||!canSaveWorkflowTemplate(flow,projectTasks(flow.id))) return;
  formDialog('Save workflow template','template-form',
    textField('name','Template name',(flow.title+' workflow').slice(0,100),100)+areaField('description','Description',flow.description)+
    '<p class="dim">New projects get the task structure and checklists. Assign owners and set dates when you plan the new project.</p>',
    'Save template');
}
function reviseTemplateDialog() {
  const flow=currentProject(), saved=templates().filter(entry=>entry.templateId);
  if (!flow||!saved.length||!(isAdmin()||flow.owner===ui.actor)) return;
  formDialog('Save template revision','template-form',
    selectField('template','Template',saved.map(entry=>option(entry.id,entry.name+' · v'+entry.revision)).join(''))+
    areaField('description','Revision description',flow.description),'Save revision');
}
function saveTemplate(form,fields,flow) {
  if (!flow || !(isAdmin()||flow.owner===ui.actor) || !projectTasks(flow.id).some(item=>item.visibility!=='private')) return;
  const entry=templateById(fields.get('template'));
  if (entry?.templateId) {
    return runWrite(()=>workspaceApi.template({project_id:Number(flow.id),template_id:entry.templateId,
      expected_revision:entry.revision,description:fields.get('description').trim()}),({id})=>previewTemplate(id),form);
  }
  const name=fields.get('name')?.trim();
  if (!name) return formError(form,'Enter a template name.');
  if (templates().some(item=>item.name.toLowerCase()===name.toLowerCase())) return formError(form,'A template with this name already exists.');
  return runWrite(()=>workspaceApi.template({project_id:Number(flow.id),name,description:fields.get('description').trim()}),()=>dialog.close(),form);
}

const decisionOutcomes = {
  recorded:{label:'Decision recorded',tone:'quiet',icon:'file'},
  approved:{label:'Approved',tone:'done',icon:'check'},
  changes:{label:'Changes requested',tone:'attention',icon:'edit'},
  rejected:{label:'Rejected',tone:'late',icon:'close'}
};
function milestoneResults(projectId,milestoneId) {
  return [...objectives,northStar].filter(Boolean).flatMap(objective=>objective.results.filter(result=>
    krData(result.id).links.some(link=>link.projectId===projectId&&link.milestoneId===milestoneId))
    .map(result=>({objective,result})));
}
function milestoneOkrPicker(flow,entry) {
  const linked=new Set(entry?milestoneResults(flow.id,entry.id).map(({result})=>result.id):[]);
  return `<details class="reference-shelf" ${linked.size?'open':''}>
    <summary>${symbol('target')} Linked OKRs ${linked.size?'· '+linked.size:''}</summary>
    <input type="search" data-reference-search aria-label="Find an OKR or key result" placeholder="Find a key result">
    ${referenceChoices('milestone-okr',[...objectives,northStar].filter(Boolean).flatMap(objective=>objective.results.map(result=>({
      value:result.id,label:objective.title+' · '+result.label,search:objective.title+' '+result.label,
      content:simpleReference(result.label,objective.title+' · '+metricValue(result.target,result.unit),'target')
    }))),[...linked])}
  </details>`;
}
function openMilestoneResult(value) {
  const [objectiveId,resultId]=value.split('|');
  const item=objectiveById(objectiveId);
  if (!item?.results.some(result=>result.id===resultId)) return;
  openOkr(objectiveId,resultId);
}
function projectUpdates(flow) {
  const editable=canManagePlan(flow)&&flow.id!=='unassigned';
  const milestones=flow.milestones||[];
  const deadline=flow.deadlineMode==='none'?'':flow.scheduleDeadline;
  return `<section class="panel project-milestones" role="tabpanel" aria-label="Project milestones">
    <header class="panel-head"><div><h2>${symbol('target')} Milestones</h2>
      <small class="dim">${deadline?'Project due '+asDate(deadline,true):'No project deadline'}</small></div>
      ${editable?button('add-project-milestone','Add milestone','plus','primary',flow.id):''}</header>
    ${milestones.length?`<ul class="planning-list">${milestones.map((entry,index)=>{
      const links=entry.tasks.map(task).filter(item=>item&&!item.archived);
      const complete=links.filter(item=>item.status==='done').length;
      const okrs=milestoneResults(flow.id,entry.id);
      return `<li class="milestone-row" data-milestone-id="${esc(entry.id)}" tabindex="-1">
        <span class="milestone-diamond ${entry.completed?'done':'doing'}" aria-hidden="true">${symbol(entry.completed?'check':'target')}</span>
        <div class="milestone-detail">
          <div class="planning-title"><h3>${esc(entry.title||'Milestone '+(index+1))}</h3>
            <span class="status ${entry.completed?'done':'quiet'}">${entry.completed?'Complete':'Open'}</span></div>
          ${links.length?`<details class="milestone-linked"><summary>${complete}/${links.length} linked tasks</summary>
            <div class="planning-links">${links.map(item=>button('task',item.title,item.icon,'ghost',item.id)).join('')}</div></details>`:''}
          ${okrs.length?`<div class="milestone-okr-links">${okrs.map(({objective,result})=>
            button('milestone-open-okr',result.label,'target','ghost',objective.id+'|'+result.id)).join('')}</div>`:''}
        </div>
        ${editable?iconButton('milestone','Edit milestone links','link',entry.id):''}
      </li>`;
    }).join('')}</ul>`:'<p class="detail-empty">No milestones yet.</p>'}
  </section>`;
}
function addProjectMilestone(id) {
  const flow=project(id);
  if (!canManagePlan(flow)||flow.id==='unassigned') return;
  return runWrite(()=>workspaceApi.milestone(flow,null,{}));
}
function milestoneDialog(id,flow=currentProject()) {
  if (!canManagePlan(flow)) return;
  if (!id) return addProjectMilestone(flow.id);
  const entry=(flow.milestones||[]).find(row=>row.id===id);
  if (!entry) return;
  const candidates=projectTasks(flow.id).filter(item=>item.status!=='idea'||entry.tasks.includes(item.id));
  formDialog('Edit milestone links','milestone-form',
    `<input type="hidden" name="id" value="${esc(id)}"><input type="hidden" name="project-id" value="${esc(flow.id)}">`+
    (candidates.length?visualTaskChoices('milestone-task','Linked tasks',candidates,entry.tasks):'')+
    milestoneOkrPicker(flow,entry),'Save links');
}
function saveMilestone(form,fields,flow) {
  if (!canManagePlan(flow)) return;
  const entry=(flow.milestones||[]).find(row=>row.id===fields.get('id'));
  if (!entry) return;
  const requested=fields.getAll('milestone-task');
  const tasks=projectTasks(flow.id).filter(item=>requested.includes(item.id)).map(item=>Number(item.id));
  return runWrite(()=>workspaceApi.milestone(flow,entry,{task_ids:tasks,
    result_ids:fields.getAll('milestone-okr').filter(resultById).map(Number)}),()=>dialog.close(),form);
}
const canResolveDecision = (flow,entry) => Boolean(flow?.state==='active'&&entry?.decision&&!entry.resolution&&
  (isAdmin()||flow.owner===ui.actor||entry.decider===ui.actor));
function resolveDecisionDialog(id,flow=currentProject()) {
  const entry=flow?.updates?.find(row=>row.id===id);
  if (!canResolveDecision(flow,entry)) return;
  formDialog('Record decision','decision-form',`<input type="hidden" name="id" value="${esc(id)}"><input type="hidden" name="project-id" value="${esc(flow.id)}">
    <p>${esc(entry.decision)}</p>
    ${selectField('outcome','Outcome',Object.entries(decisionOutcomes).map(([key,result])=>option(key,result.label,'recorded')).join(''))}
    <label class="field">Decision<textarea name="body" maxlength="500" required></textarea></label>`,'Record decision');
}
function resolveDecision(form,fields,flow) {
  const entry=flow?.updates?.find(row=>row.id===fields.get('id'));
  if (!canResolveDecision(flow,entry)) return;
  const body=fields.get('body').trim();
  if (!body) return formError(form,'Enter the decision before recording it.');
  const outcome=fields.get('outcome');
  if (!Object.hasOwn(decisionOutcomes,outcome)) return formError(form,'Choose a decision outcome.');
  runWrite(()=>workspaceApi.project(flow,'resolve_decision',{body,outcome,update_id:entry.id}),()=>dialog.close(),form);
}

function focusControl(action,value) {
  [...app.querySelectorAll('[data-action="'+action+'"]')].find(el=>el.dataset.value===value)?.focus({preventScroll:true});
}
const krData = id => data.okrs.results[id]||{checkIns:[],links:[]};
const krEdit = id => isAdmin()||data.okrs.owners[id]===ui.actor||
  [...objectives,northStar].filter(Boolean).some(objective=>objective.results.some(kr=>kr.id===id)&&data.okrs.owners[objective.id]===ui.actor);

const boardObjectives = () => [northStar,...objectives].filter(Boolean);

function revealObjective(id) {
  document.getElementById('okr-lane-'+id)?.scrollIntoView({block:'nearest',inline:'nearest'});
}
function openOkr(id, resultId='') {
  const item=objectiveById(id);
  Object.assign(ui,{okr:item?.id||'',kr:'',okrsView:'results',page:'okrs',task:null,editor:false,mobileOpen:false});
  render();
  if (item) revealObjective(item.id);
  if (resultId&&item?.results.some(result=>result.id===resultId)) openOkrResult(resultId);
  else app.querySelector('main h1')?.focus({preventScroll:true});
}

function okrEvidence(kr) {
  const count=krData(kr.id).checkIns.length;
  return count?`${count} check-in${count===1?'':'s'}`:'No check-ins';
}

function krSummary(kr) {
  const info=krData(kr.id);
  if (kr.target==null) return `<span class="okr-result-state">${okrEvidence(kr)}</span>`;
  if (info.current==null) return '<span class="okr-result-state">Awaiting measurement</span>';
  const percent=resultProgress(kr,info.current,info.baseline);
  return `<span class="okr-measure">
    <strong>${metricValue(info.current,kr.unit)} <small>/ ${metricValue(kr.target,kr.unit)}</small></strong>
    <progress max="100" value="${percent}" aria-label="${Math.round(percent)}% toward the numeric target"></progress>
  </span>`;
}


const reviewFilters={period:'',month:'',priority:'',status:'',progress:'',owner:'',order:'',query:''};
function monthlyMode({pending,objective,result}) {
  const owns=[data.okrs.owners[result.id],data.okrs.owners[objective.id]].includes(ui.actor);
  return reviewMode({pending,admin:isAdmin(),actor:ui.actor,owns});
}
function reviewPage(lanes) {
  const rows=reviewRows(lanes).map(item=>({...item,
    owner:data.okrs.owners[item.result.id]||data.okrs.owners[item.objective.id]||''}));
  const unique=values=>[...new Set(values.filter(Boolean))];
  const periods=unique(lanes.map(item=>item.quarter));
  const months=unique(rows.map(item=>String(item.row.month))).sort();
  const periodRows=visibleReviews(rows,{period:reviewFilters.period});
  const monthRows=visibleReviews(periodRows,{month:reviewFilters.month});
  const filtered=visibleReviews(rows,reviewFilters);
  const control=(name,label,values,format=value=>value)=>`<label class="field">${label}
    <select id="okr-filter-${name}" data-okr-filter="${name}">${option('',name==='order'?'Board order':'All',reviewFilters[name])}
      ${values.map(value=>option(value,format(value),reviewFilters[name])).join('')}</select></label>`;
  const summary=(name,list)=>{
    const {count,done,blocked,unreported,pending,average}=reviewSummary(list);
    return `<article class="panel okr-review-summary"><strong>${esc(name)}</strong>
      <span>${count?average+'%':'No plan'}</span>
      ${count?`<progress max="100" value="${average}" aria-label="${esc(name)} progress"></progress>
        <small>${done} of ${count} complete · ${blocked} blocked · ${unreported} unreported · ${pending} awaiting review</small>`:''}</article>`;
  };
  return `<div class="okr-page okr-review" dir="ltr">
    <header class="okr-board-header">
      <div class="okr-board-heading"><span class="okr-board-mark">${symbol('calendar')}</span><div>
        <h1 tabindex="-1">Monthly plan</h1><p>Each planned milestone has equal weight. Unreported milestones count as zero.</p>
      </div></div>${button('okr-review-view','Objectives board','left','ghost','results')}
    </header>
    <div class="okr-review-controls">
      ${control('period','Reporting period',periods)}
      ${control('month','Month',months,value=>'Month '+value)}
      ${control('owner','Owner',unique(rows.map(item=>item.owner)),ownerName)}
      ${control('priority','Priority',[...priorities,'None'])}
      ${control('status','Status',['Needs review','Changes requested','Blocked','In progress','Not started','Unreported','Complete'])}
      ${control('progress','Progress',['Missing','Below 50%','50% or more'])}
      ${control('order','Sort by',['Month','Priority','Lowest progress'])}
      <label class="field">Search<input type="search" data-okr-filter="query" id="okr-filter-query"
        placeholder="Objective, KR or milestone" value="${esc(reviewFilters.query)}"></label>
    </div>
    <div class="okr-overview">${summary(reviewFilters.period||'All periods',periodRows)}
      ${reviewFilters.month?summary('Month '+reviewFilters.month,monthRows):
        months.map(m=>summary('Month '+m,periodRows.filter(item=>String(item.row.month)===m))).join('')}</div>
    <div class="okr-card-header"><strong aria-live="polite">${filtered.length} of ${monthRows.length} milestones</strong>
      ${button('okr-review-clear','Clear filters','close','ghost')}</div>
    <div class="panel okr-review-list">${filtered.map(({objective,result,row,owner,progress,status,priority,pending,returned,official})=>`
      <article>
        <div><small>${esc([objective.quarter,objective.code,objective.title].filter(Boolean).join(' · '))}</small>
          <div>${esc([result.code,result.label].filter(Boolean).join(' · '))}</div>
          <strong>${esc(row.title)}</strong>
          <small>Month ${row.month} · ${esc(priority||'No priority')} · ${owner?esc(ownerName(owner)):'Unassigned'}${row.due_date?' · Due '+asDate(row.due_date,true):''}</small>
          ${official?.note?`<p dir="auto">${esc(official.note)}</p>`:''}</div>
        <div><strong>${status}${progress===null?'':' · '+progress+'%'}</strong>
          ${progress===null?'':`<progress value="${progress}" max="100" aria-label="Milestone progress"></progress>`}
          ${pending?`<small>Report awaiting review · ${pending.progress}%</small>`:returned?'<small>Changes requested</small>':''}</div>
        ${button('okr-review-open',({decide:'Review',submit:'Report',history:'History'})[monthlyMode({objective,result,pending})],'right','ghost',row.id)}
      </article>`).join('')||'<p class="empty">No milestones match these filters.</p>'}</div>
  </div>`;
}

function openMonthlyReview(id) {
  const item=reviewRows(boardObjectives()).find(entry=>String(entry.row.id)===id);
  if (!item) return;
  const {objective,result,row,history,official,pending,returned,progress,status,inherited}=item;
  const source=returned||official;
  const heading=`<div class="okr-review-context"><small>${esc([objective.quarter,objective.title,result.label].filter(Boolean).join(' · '))}</small>
    <h3>Month ${row.month} · ${esc(row.title)}</h3><p>Current progress · ${status}${progress===null?'':' · '+progress+'%'}</p></div>`;
  const log=`<section class="okr-history"><h3>Review history</h3>${history.map(entry=>`<article>
    <strong>${entry.kind==='report'?'Report':entry.kind==='review'?'Approved':entry.kind==='changes_requested'?'Changes requested':'Milestone edit'} · ${entry.progress==null?'Unreported':entry.progress+'%'}${entry.blocked?' · Blocked':''}${entry.priority?' · '+esc(entry.priority):''}</strong>
    <small>${entry.actor?esc(ownerName(String(entry.actor))):'Former member'} · ${shortTime(entry.at)} · ${esc(entry.quarter)} Month ${entry.month}</small>
    ${entry.note?`<p dir="auto">${esc(entry.note)}</p>`:''}</article>`).join('')||'<p>No reports or reviews yet.</p>'}</section>`;
  const mode=monthlyMode(item);
  if (mode==='history') return showDialog('Milestone history',heading+
    (pending?'<p class="help">Awaiting a decision from another administrator.</p>':'')+log,'target');
  const deciding=mode==='decide';
  const controls=deciding?
    `<p class="help">Review the submitted ${pending.progress}%. Only approval updates the board.</p>
     <label class="field">Decision<select name="decision" required>
       <option value="">Choose a decision</option>
       <option value="approve">Approve report</option>
       <option value="request_changes">Request corrections</option>
     </select></label>`:
    `<input type="hidden" name="decision" value="submit">
     <p class="help">Your report is saved under your name. A different administrator must approve it before the board changes.</p>
     ${returned?`<p dir="auto">Changes requested · ${esc(returned.note)}</p>`:''}`+
    okrInput('progress','Progress (%)',returned?.progress??progress??'','number','min="0" max="100" step="1" required')+
    selectField('priority','Monthly priority',option('','Use KR priority'+(inherited?' · '+inherited:''),source?.priority||'')+
      priorities.map(value=>option(value,value,source?.priority)).join(''))+
    `<label><input type="checkbox" name="blocked" ${source?.blocked?'checked':''}> Blocked</label>`;
  formDialog(deciding?'Review milestone':'Report progress','okr-review-form',heading+
    `<input type="hidden" name="milestone" value="${row.id}"><input type="hidden" name="version" value="${history[0]?.id||0}">
    <input type="hidden" name="month" value="${row.month}"><input type="hidden" name="quarter" value="${esc(objective.quarter)}">
    <input type="hidden" name="objective" value="${esc(objective.id)}"><input type="hidden" name="result" value="${esc(result.id)}">
    ${controls}<label class="field">${deciding?'Review note (required for corrections)':'Report and next steps'}
      <textarea name="note" dir="auto" maxlength="1600" ${deciding?'':'required'}></textarea></label>`+log,
    deciding?'Record decision':'Submit report');
}

function saveMonthlyReview(form,fields) {
  const decision=fields.get('decision'), note=fields.get('note').trim();
  if (!decision) return formError(form,'Choose a decision.');
  if (!note&&decision!=='approve') return formError(form,'Add a brief explanation before submitting.');
  const report={};
  if (decision==='submit') {
    report.progress_percent=Number(fields.get('progress'));
    report.priority=fields.get('priority');
    report.blocked=fields.has('blocked');
    if (report.blocked&&report.progress_percent===100) return formError(form,'Clear Blocked before marking this milestone complete.');
  }
  return runWrite(()=>workspaceApi.okrs({
    action:'milestone_review',id:Number(fields.get('milestone')),parent_id:okrItemId(fields.get('result')),
    objective_id:okrItemId(fields.get('objective')),month:Number(fields.get('month')),quarter:fields.get('quarter'),
    expected_review:Number(fields.get('version')),decision,note,...report,
  }),()=>dialog.close(),form,{scope:'okr-milestone:'+fields.get('milestone')});
}

function okrPage() {
  const lanes=boardObjectives();
  if (ui.okrsView==='monthly') return reviewPage(lanes);
  const actions=isAdmin()?button('okr-edit','New objective','plus','primary','objective')+
    button('okr-import','Import OKRs','upload','ghost'):'';
  return `<div class="okr-page okr-board-page" dir="ltr">
    <header class="okr-board-header">
      <div class="okr-board-heading"><span class="okr-board-mark">${symbol('target')}</span><div>
        <h1 tabindex="-1">OKRs</h1>
        <p>${lanes.length} ${lanes.length===1?'objective':'objectives'} <span aria-hidden="true">·</span> ${lanes.reduce((total,lane)=>total+lane.results.length,0)} key results</p>
      </div></div>
      <div class="okr-board-actions">${button('okr-review-view','Monthly plan','calendar','ghost','monthly')}${actions}</div>
    </header>
    ${lanes.length?`<div class="okr-board" role="region" aria-label="Objectives board" tabindex="0">
      ${lanes.map((lane,index)=>okrLane(lane,index)).join('')}
    </div>`:'<p class="empty panel">No objectives yet.</p>'}
  </div>`;
}

function okrLane(lane,index) {
  const owner=person(data.okrs.owners[lane.id]);
  return `<section id="okr-lane-${esc(lane.id)}" class="okr-lane okr-lane-${index%4}" aria-labelledby="okr-heading-${esc(lane.id)}">
    <header class="okr-lane-head">
      <div class="okr-lane-meta">
        <span class="okr-lane-code">${symbol('target')}${esc(lane===northStar?'North Star':lane.code||'Objective')}</span>
        ${iconButton('okr-objective-details','Details for '+lane.title,'more',lane.id)}
      </div>
      <h2 id="okr-heading-${esc(lane.id)}">${esc(lane.title)}</h2>
      ${owner?`<span class="okr-owner">${avatar(owner,'small')}${esc(owner.name)}</span>`:''}
    </header>
    <ul class="okr-lane-cards">
      ${lane.results.map(result=>`<li>${okrBoardCard(result)}</li>`).join('')||'<li class="okr-lane-empty">No key results yet</li>'}
    </ul>
  </section>`;
}

function okrBoardCard(result) {
  const owner=person(data.okrs.owners[result.id]);
  const priorities=[...new Set((result.priority||'').match(/\bP[0-2]\b/gi)||[])].map(code=>code.toUpperCase());
  const total=result.monthly.length;
  const complete=result.monthly.filter(row=>okrMilestoneProgress(row)===100).length;
  const milestones=result.monthly;
  const average=milestones.length?milestones.reduce((sum,row)=>sum+okrMilestoneProgress(row),0)/milestones.length:null;
  const percent=average===null?null:Math.round(average);
  return `<button type="button" class="okr-board-card" data-action="select-kr" data-value="${esc(result.id)}"
    aria-haspopup="dialog" aria-label="${esc(result.label+', milestones')}">
    <span class="okr-board-card-top"><span class="okr-code">${esc(result.code)}</span>
      ${priorities.map(code=>`<small class="okr-priority-label">${esc(code)}</small>`).join('')}
      ${symbol('list','okr-card-menu')}</span>
    <strong>${esc(result.label)}</strong>
    <span class="okr-milestone-average">${percent===null?'<small>No milestone progress</small>':
      `<span><small>Milestone progress</small><strong>${percent}%</strong></span>
      <progress value="${average}" max="100" aria-label="Average progress of ${milestones.length} ${milestones.length===1?'milestone':'milestones'}"></progress>`}</span>
    <span class="okr-board-card-footer"><span title="${complete} of ${total} milestones complete">${symbol('checklist')}
      ${total?complete+'/'+total+' milestones':'No milestones'}</span>
      ${owner?`<span title="${esc(owner.name)}">${avatar(owner,'small')}</span>`:''}</span>
  </button>`;
}

function openOkrObjectiveDetails(id) {
  const objective=objectiveById(id);
  if (!objective) return;
  Object.assign(ui,{okr:id,kr:''});
  updateStudioRoute();
  const owner=person(data.okrs.owners[id]);
  const index=objectives.indexOf(objective);
  showDialog(objective.title,`<div class="okr-objective-sheet">
    <div class="okr-objective-meta"><span class="okr-code">${esc(objective.code)}</span>
      ${owner?`<span class="okr-owner">${avatar(owner,'small')}${esc(owner.name)}</span>`:''}
      ${objective.dueDate?`<span>Due ${asDate(objective.dueDate,true)}</span>`:''}</div>
    ${objective.subtitle?`<p class="okr-text">${esc(objective.subtitle)}</p>`:''}
    ${isAdmin()?`<div class="okr-board-actions">
      ${button('okr-edit','Edit objective','edit','ghost','objective|'+id)}
      ${button('okr-edit','New key result','plus','primary','result')}
      ${index>=0?okrMoveButtons('objective',id,index,objectives.length):''}</div>`:''}</div>`,'target');
}

function openOkrResult(id,view='milestones') {
  const objective=boardObjectives().find(lane=>lane.results.some(result=>result.id===id));
  const result=objective?.results.find(kr=>kr.id===id);
  if (!result) return;
  Object.assign(ui,{okr:objective.id,kr:result.id,okrsView:view});
  updateStudioRoute();
  const info=krData(id);
  const owner=person(data.okrs.owners[objective.id]);
  const resultIndex=objective.results.indexOf(result);
  const section=view==='details'
    ? okrResultDetails(result,info,owner)+okrLinkedMilestones({results:[result]})+
      (isAdmin()?okrMoveButtons('result',id,resultIndex,objective.results.length):'')
    : view==='checkins'
      ? `<section class="okr-drawer-checkins"><h3>Check-ins</h3>
        ${info.checkIns.length?`<div class="okr-history">${info.checkIns.slice().reverse().map(check=>`<article>
          <strong>${check.value==null?'Qualitative update':metricValue(check.value,result.unit)}</strong>
          <small>${esc(ownerName(check.actor))} · ${shortTime(check.at)}</small>
          ${check.note?`<p>${richText(check.note)}</p>`:''}</article>`).join('')}</div>`:
          '<p class="detail-empty">No check-ins yet.</p>'}
        ${krEdit(id)?button('okr-check-in','Log check-in','edit','ghost',id):''}</section>`
      : okrMilestoneMenu(result);
  showDialog('Key result',`<div class="okr-result-drawer">
    <div class="okr-result-heading"><small>${esc(objective.code)} ${symbol('chevron')} ${esc(result.code)}</small>
      <h3>${esc(result.label)}</h3>${result.target!=null?krSummary(result):''}</div>
    <div class="okr-drawer-nav" role="group" aria-label="Key result menu">
      ${[['milestones','Milestones','checklist'],['details','Details','file'],['checkins','Check-ins','clock']].map(([key,label,icon])=>
        `<button type="button" data-action="okr-drawer-view" data-value="${key}" aria-pressed="${view===key}">${symbol(icon)}${label}</button>`).join('')}
    </div>${section}
  </div>`,'list');
  dialog.querySelector('[aria-pressed="true"][data-action="okr-drawer-view"]')?.focus({preventScroll:true});
}

function okrLinkedMilestones(objective) {
  const milestones=objective.results.flatMap(kr=>krData(kr.id).links).filter(link=>link.milestoneId)
    .map(link=>({flow:project(link.projectId),id:link.milestoneId}))
    .map(entry=>({...entry,milestone:entry.flow?.milestones?.find(m=>m.id===entry.id)}))
    .filter(entry=>entry.milestone);
  const timeline=[...new Map(milestones.map(item=>[item.flow.id+':'+item.id,item])).values()]
    .sort((a,b)=>(a.milestone.deadline||'').localeCompare(b.milestone.deadline||''));
  if (!timeline.length) return '';
  return `<section class="panel okr-milestones"><div class="panel-head"><h2>Linked project milestones</h2></div>
    <ol>${timeline.map(({flow,milestone})=>`<li><button class="okr-milestone" type="button" data-action="okr-project-milestone" data-value="${esc(flow.id+'|'+milestone.id)}">
      <span class="okr-diamond ${milestone.completed?'reached':milestone.deadline&&milestone.deadline<today()?'overdue':''}">${symbol(milestone.completed?'check':'target')}</span>
      <small>${milestone.deadline?asDate(milestone.deadline,true):'Unscheduled'}</small>
      <strong>${esc(milestone.title)}</strong><span>${esc(flow.title)}</span></button></li>`).join('')}</ol></section>`;
}

function okrPriority(value) {
  if (!value) return '';
  return `<div class="okr-priority">${value.split('\n').filter(Boolean).map(line=>{
    const codes=[...new Set(line.match(/\bP[0-2]\b/gi)||[])].map(code=>code.toUpperCase());
    const detail=line.replace(/^(?:P[0-2](?: and P[0-2])*)\s*(?:[—–:-]\s*)?/i,'').trim();
    return `<div>${codes.map(code=>`<span class="okr-priority-label">${code}</span>`).join('')}${detail?`<span>${esc(detail)}</span>`:''}</div>`;
  }).join('')}</div>`;
}

function okrResultDetails(selected,info,objectiveOwner) {
  const owner=person(data.okrs.owners[selected.id]);
  const links=info.links.map(okrLinkedWork).filter(Boolean);
  return `<aside class="panel okr-inspector" aria-label="Selected key result">
    ${selected.detail?`<p class="okr-text dim">${esc(selected.detail)}</p>`:''}
    ${selected.targetText?`<section class="okr-target"><h3>Month 6 target</h3><div class="okr-target-copy">${selected.targetText.split('\n').filter(Boolean).map(line=>`<p>${esc(line)}</p>`).join('')}</div></section>`:''}
    ${selected.priority?`<h3>Priority</h3>${okrPriority(selected.priority)}`:''}
    <dl><div><dt>Owner</dt><dd>${esc(owner?.name||objectiveOwner?.name||'Unassigned')}</dd></div>
      ${selected.dueDate?`<div><dt>Deadline</dt><dd>${asDate(selected.dueDate,true)}</dd></div>`:''}
      ${selected.target!=null?`
        ${selected.metricName?`<div><dt>Metric</dt><dd>${esc(selected.metricName)}</dd></div>`:''}
        <div><dt>Numeric target</dt><dd>${metricValue(selected.target,selected.unit)}</dd></div>
        <div><dt>Latest value</dt><dd>${info.current==null?'Awaiting measurement':metricValue(info.current,selected.unit)}</dd></div>
        ${info.baseline!=null?`<div><dt>Baseline</dt><dd>${metricValue(info.baseline,selected.unit)}</dd></div>`:''}`:
        `<div><dt>Progress evidence</dt><dd>${okrEvidence(selected)}</dd></div>`}</dl>
    <div class="okr-inspector-actions">${krEdit(selected.id)?button('okr-check-in','Log check-in','edit','primary',selected.id)+button('okr-link','Link work','link','ghost',selected.id):''}
      ${isAdmin()?button('okr-edit','Edit key result','edit','ghost','result|'+selected.id):''}</div>
    <h3>Linked work</h3>${links.length?links.map(({action,value,title,type,reference})=>`
      <div class="okr-link-row">
        <button type="button" class="reference-tile" data-action="${action}" data-value="${esc(value)}">
          ${simpleReference(title,type,'link')}
        </button>${krEdit(selected.id)?iconButton('okr-unlink','Remove OKR link','close',selected.id+'|'+reference):''}
      </div>`).join(''):'<p class="dim">No linked work yet.</p>'}</aside>`;
}
function okrCheckInDialog(id) {
  const result=resultById(id);
  if (!result||!krEdit(id)) return;
  formDialog('Log check-in','okr-check-in-form',`<input type="hidden" name="id" value="${esc(id)}">
    <p class="dim">${esc(result.label)}${result.target==null?'':' · Target '+metricValue(result.target,result.unit)}</p>
    ${result.target==null?'':`<label class="field">Current value${result.unit?' ('+esc(result.unit)+')':''}<input type="number" name="value" step="0.0001"></label>
    <details class="editor-disclosure"><summary>Baseline</summary>
      <label class="field">Starting value<input type="number" name="baseline" step="0.0001" value="${esc(krData(id).baseline)}"></label>
    </details>`}${areaField('note','Evidence or note')}`,'Save check-in');
}
function saveOkrCheckIn(form,fields) {
  const id=fields.get('id'),value=fields.get('value')||null,note=fields.get('note').trim();
  if (!resultById(id)||!krEdit(id)) return;
  if (value===null&&!note) return formError(form,'Enter a measurement or describe progress.');
  const baseline=fields.has('baseline')?{baseline:fields.get('baseline')||null}:{};
  return runWrite(()=>workspaceApi.result(id,'check_in',{value,...baseline,note}),()=>dialog.close(),form);
}
const okrLabel = row => [row.code,row.title||row.label].filter(Boolean).join(' · ');
const okrItemId = id => Number((id||'').replace('objective-',''))||null;
const selectedOkrResult = () => {
  const results=objectiveById(ui.okr)?.results||[];
  return results.find(row=>row.id===ui.kr)||results[0];
};
const okrParents = kind => kind==='objective'?{}:kind==='result'?{parent_id:okrItemId(ui.okr)}:
  {parent_id:okrItemId(selectedOkrResult()?.id),objective_id:okrItemId(ui.okr)};

function okrMoveButtons(kind,id,index,count) {
  return `<span class="okr-move-buttons">
    ${index>0?iconButton('okr-move','Move earlier','up',kind+'|'+id+'|-1'):''}
    ${index<count-1?iconButton('okr-move','Move later','down',kind+'|'+id+'|1'):''}</span>`;
}


function okrMilestoneProgress(row) {
  const value=row.progress_percent;
  return Number.isInteger(value)&&value>=0&&value<=100 ? value : row.completed?100:0;
}
function okrMilestoneMenu(result) {
  return `<section class="okr-milestone-menu" aria-label="Monthly milestones">
    <header><h3>Monthly milestones</h3>${isAdmin()?iconButton('okr-edit','Add milestone','plus','milestone'):''}</header>
    ${result.monthly.length?`<ol>${result.monthly.map(row=>{
      const progress=okrMilestoneProgress(row);
      return `<li><button type="button" data-action="okr-month-card" data-value="${esc(row.id)}"
        aria-label="${esc(row.title)}" aria-haspopup="dialog">
        <span class="okr-month-badge ${progress===100?'complete':''}">${progress===100?symbol('check'):'M'+esc(row.month)}</span>
        <span class="okr-month-label"><small>Month ${esc(row.month)}${row.due_date?' · '+asDate(row.due_date):''}</small><strong>${esc(row.title)}</strong></span>
        <span class="okr-month-percent">${progress}%</span>${symbol('chevron')}
      </button></li>`;
    }).join('')}</ol>`:'<p class="detail-empty">No monthly milestones yet.</p>'}
  </section>`;
}
function openOkrMonthCard(id) {
  const result=selectedOkrResult();
  const row=result?.monthly.find(item=>String(item.id)===id);
  if (!row) return;
  const value=okrMilestoneProgress(row);
  const admin=isAdmin()&&row.reviews?.[0]?.kind!=='report';
  const current=row.reviews?.find(entry=>['review','edit'].includes(entry.kind));
  const status=value===100?'Complete':current?.blocked?'Blocked':row.progress_percent==null?'Unreported':value===0?'Not started':'In progress';
  const indicator=`<div class="okr-progress-title">${admin?'<label for="okr-progress-slider">Milestone progress</label>':'<strong>Milestone progress</strong>'}
    <output id="okr-milestone-percent" ${admin?'for="okr-progress-slider"':''}>${value}%</output></div>
    ${admin?`<input class="okr-progress-slider" id="okr-progress-slider" type="range" name="percent" min="0" max="100" step="1"
      value="${value}" style="--okr-fill:${value}%" aria-valuetext="${value}%">`:
      `<progress max="100" value="${value}" aria-label="Milestone progress"></progress>`}`;
  showDialog('Milestone',`<article class="okr-month-card">
    <button class="okr-card-back" type="button" data-action="okr-back-to-milestones">${symbol('left')} Milestones</button>
    <div class="okr-month-card-meta"><span>Month ${esc(row.month)}</span>
      ${row.due_date?`<time datetime="${esc(row.due_date)}">Due ${asDate(row.due_date,true)}</time>`:''}
      <span class="okr-month-card-state">${status}</span></div>
    <h3>${esc(row.title)}</h3>
    ${row.description?`<p class="okr-text">${esc(row.description)}</p>`:''}
    ${button('okr-review-open',row.reviews?.[0]?.kind==='report'?'Report awaiting review':'Monthly review and history','calendar','ghost',id)}
    ${admin?`<form id="okr-progress-form" class="okr-progress-panel">
      <input type="hidden" name="milestone" value="${esc(id)}">
      <input type="hidden" name="result" value="${esc(result.id)}">
      <input type="hidden" name="objective" value="${esc(ui.okr)}">
      <input type="hidden" name="previous" value="${value}">
      ${indicator}
      <p class="form-error" role="alert" hidden></p>
      <div class="form-actions">
        ${button('okr-edit','Edit milestone','edit','ghost','milestone|'+id)}
        <button class="btn primary" type="submit" disabled>Save progress</button>
      </div>
    </form>`:`<div class="okr-progress-panel">${indicator}</div>`}
  </article>`,'target');
  const form=dialog.querySelector('#okr-progress-form');
  form?.addEventListener('input',event=>{
    const input=event.target;
    if (input.name!=='percent') return;
    input.style.setProperty('--okr-fill',input.value+'%');
    form.querySelector('output').value=input.value+'%';
    input.setAttribute('aria-valuetext',input.value+'%');
    form.querySelector('[type="submit"]').disabled=input.valueAsNumber===value;
  });
  dialog.querySelector('.okr-card-back')?.focus({preventScroll:true});
}
function saveOkrMilestoneProgress(form,fields) {
  if (!isAdmin()) return formError(form,'Only an admin can edit milestone progress.');
  const objective=objectiveById(fields.get('objective'));
  const result=objective?.results.find(item=>item.id===fields.get('result'));
  const row=result?.monthly.find(item=>String(item.id)===fields.get('milestone'));
  const value=Number(fields.get('percent')),previous=Number(fields.get('previous'));
  if (!row||!fields.has('percent')||!Number.isInteger(value)||value<0||value>100) {
    return formError(form,'Enter a percentage from 0 to 100.');
  }
  return runWrite(()=>workspaceApi.okrs({
    action:'milestone_progress',kind:'milestone',id:row.id,parent_id:okrItemId(result.id),
    objective_id:okrItemId(objective.id),progress_percent:value,expected_progress:previous,
  }),()=>openOkrMonthCard(String(row.id)),form,{scope:'okr-milestone:'+row.id});
}

const okrInput = (name,label,value='',type='text',attrs='') =>
  `<label class="field">${label}<input type="${type}" name="${name}" value="${esc(value)}" ${attrs}></label>`;
const okrTextArea = (name,label,value='',attrs='') =>
  `<label class="field">${label}<textarea name="${name}" maxlength="6000" dir="ltr" ${attrs}>${esc(value)}</textarea></label>`;

function okrManageDialog(value) {
  if (!isAdmin()) return;
  const [kind,id]=value.split('|'),selected=selectedOkrResult();
  const row=kind==='objective'?objectiveById(id):kind==='result'?resultById(id):selected?.monthly.find(item=>String(item.id)===id);
  if (id&&!row||kind==='milestone'&&!selected) return;
  const type={objective:'objective',result:'key result',milestone:'monthly milestone'}[kind];
  const ownerId=data.okrs.owners[id]||'';
  const base=kind==='milestone'?
    okrInput('month','Month',row?.month,'number','min="1" max="6" required')+
    okrTextArea('title','Milestone',row?.title,'required')+
    `<label class="field-inline"><input type="checkbox" name="completed" ${row?.completed?'checked':''}> Complete</label>`:
    textField('title','Title',row?.title||row?.label,240)+
    okrInput('code','Code',row?.code,'text','maxlength="32" pattern="[A-Z0-9][A-Z0-9._\\-]{0,31}" '+(row?.code?'readonly':''))+
    okrTextArea('description','Description',row?.subtitle||row?.detail)+
    selectField('owner_id','Owner',option('','Unassigned',ownerId)+data.team.map(member=>option(member.id,member.name,ownerId)).join(''));
  const detail=kind==='objective'?okrInput('quarter','Period',row?.quarter,'text','maxlength="32"')+
    okrInput('start_date','Start date',row?.startDate,'date'):kind==='result'?
    okrTextArea('target_text','Month 6 target',row?.targetText)+okrTextArea('priority','Priority',row?.priority)+
    okrInput('metric_name','Metric',row?.metricName,'text','maxlength="120"')+
    okrInput('unit','Measurement unit',row?.unit,'text','maxlength="32"')+
    okrInput('baseline_value','Starting value',row?krData(id).baseline:'','number','step="any"')+
    okrInput('target_value','Numeric target',row?.target,'number','step="any"'):'';
  formDialog((id?'Edit ':'New ')+type,'okr-manage-form',
    `<input type="hidden" name="kind" value="${kind}"><input type="hidden" name="id" value="${esc(id)}">
      ${base}${detail}${okrInput('due_date','Deadline',row?.dueDate||row?.due_date,'date')}
      ${id&&kind==='milestone'?okrMoveButtons(kind,id,selected.monthly.indexOf(row),selected.monthly.length):''}
      ${id?button('okr-archive',kind==='milestone'?'Remove milestone':'Archive '+type,'archive','ghost',value):''}`,
    'Save '+type);
}

function saveOkrManaged(form,fields) {
  if (!isAdmin()) return;
  const values=Object.fromEntries(fields.entries());
  const kind=values.kind;
  values.id=okrItemId(values.id);
  if (kind==='milestone') {
    values.month=Number(values.month);
    values.completed=fields.has('completed');
  } else {
    values.owner_id=Number(values.owner_id)||null;
  }
  return runWrite(()=>workspaceApi.okrs({...values,...okrParents(kind),action:'save'}),result=>{
    if (kind==='milestone') return openOkrMonthCard(String(result.id));
    dialog.close();
    if (kind==='objective') ui.okr='objective-'+result.id;
    if (kind==='result') ui.kr=String(result.id);
  },form);
}

function archiveOkr(value) {
  if (!isAdmin()) return;
  const [kind,id]=value.split('|');
  const message=kind==='milestone'?'Remove this monthly milestone?':'Archive this '+(kind==='result'?'key result?':'objective and hide its key results?');
  if (!window.confirm(message)) return;
  return runWrite(()=>workspaceApi.okrs({kind,id:okrItemId(id),...okrParents(kind),action:kind==='milestone'?'remove':'archive'}),
    ()=>{
      if (kind==='milestone') return openOkrResult(ui.kr);
      dialog.close();
      if (kind==='objective') ui.okr='';
      if (kind==='result') ui.kr='';
    },dialog.querySelector('form'));
}

function moveOkr(value) {
  if (!isAdmin()) return;
  const [kind,id,direction]=value.split('|');
  return runWrite(()=>workspaceApi.okrs({kind,id:okrItemId(id),direction:Number(direction),...okrParents(kind),action:'move'}),
    ()=>focusControl('okr-move',value),null,{scope:'okr-order'});
}

function okrImportDialog() {
  if (!isAdmin()) return;
  formDialog('Import OKRs','okr-import-form',
    `<p class="dim">Choose a JSON file or paste JSON with an objectives array. Use a unique code for each objective and each of its key results. Existing codes keep their saved values.</p>
    <label class="field">JSON file<input type="file" name="file" accept=".json,application/json"></label>
    <label class="field">OKR JSON<textarea name="json" rows="9" maxlength="512000" spellcheck="false"
      placeholder='{"objectives":[{"code":"O1","title":"Objective","key_results":[{"code":"KR1.1","title":"Key result","milestones":[{"month":4,"title":"Milestone"}]}]}]}'></textarea></label>
    <label class="field-inline"><input type="checkbox" name="replace"> Archive historical roadmap OKRs and disable legacy sync</label>
    <label class="field-inline"><input type="checkbox" name="localize"> Update the current roadmap with an English translation file</label>`,
    'Import OKRs');
}

async function saveOkrImport(form,fields) {
  if (!isAdmin()) return;
  const file=fields.get('file'), pasted=fields.get('json').trim();
  if (file.size>512000) return formError(form,'Choose a JSON file smaller than 512 KB.');
  if (file.size&&pasted) return formError(form,'Provide a file or paste JSON in the text field.');
  let payload;
  try { payload=JSON.parse(file.size?await file.text():pasted); } catch { return formError(form,'Enter valid JSON.'); }
  if (!Array.isArray(payload?.objectives)) return formError(form,'Add an objectives array.');
  const localize=fields.has('localize');
  if (localize&&fields.has('replace')) return formError(form,'Choose either translation or historical roadmap replacement.');
  return runWrite(()=>workspaceApi.okrs({action:localize?'localize':'import',objectives:payload.objectives,replace_roadmap:fields.has('replace')}),counts=>{
    dialog.close();
    setTimeout(()=>announce(`${localize?'Updated':'Imported'} ${counts.objectives} objectives, ${counts.key_results} key results and ${counts.milestones} milestones.`,'success'),0);
  },form);
}

function okrLinkedWork(entry) {
  const flow=project(entry.projectId);
  const group=area(entry.areaId),item=task(entry.taskId);
  const milestone=flow?.milestones?.find(row=>row.id===entry.milestoneId);
  if (entry.kind==='area') return group&&{action:'area',value:group.id,title:group.title,type:'Work area',reference:'area|'+group.id};
  if (entry.kind==='task') return item&&{action:'task',value:item.id,title:item.title,type:'Task',reference:'task|'+item.id};
  if (entry.milestoneId) return milestone&&{action:'okr-project-milestone',value:flow.id+'|'+milestone.id,
    title:milestone.title,type:'Milestone · '+flow.title,reference:'project|'+flow.id+'|'+milestone.id};
  return flow&&{action:'workflow',value:flow.id,title:flow.title,type:'Project',reference:'project|'+flow.id};
}

function okrLinkDialog(id) {
  if (!resultById(id)||!krEdit(id)) return;
  const areas=data.areas.filter(group=>group.id.startsWith('area-'));
  const flows=data.projects.filter(item=>!isArchivedProject(item));
  const tasks=data.tasks.filter(item=>!item.archived&&canSeeTask(item));
  const group=(label,choices)=>choices.length?`<optgroup label="${label}">${choices.join('')}</optgroup>`:'';
  const choices=group('Work areas',areas.map(item=>option('area|'+item.id,item.title)))+
    group('Projects',flows.map(flow=>option('project|'+flow.id,flow.title)))+
    group('Project milestones',flows.flatMap(flow=>(flow.milestones||[]).map(item=>
      option('project|'+flow.id+'|'+item.id,flow.title+' · '+item.title))))+
    group('Tasks',tasks.map(item=>option('task|'+item.id,(project(item.project)?.title||'My Work')+' · '+item.title)));
  formDialog('Link existing work','okr-link-form',`<input type="hidden" name="id" value="${esc(id)}">
    ${choices?`<label class="field">Work item<select name="reference" required>${option('','Choose linked work','')}${choices}</select></label>`:
      '<p class="empty">No work is available to link.</p>'}`,'Link work');
}

function okrLinkFields(reference) {
  const [kind,id,milestone]=reference.split('|');
  if (kind==='area') return {area_id:Number(id.slice(5))};
  if (kind==='task') return {task_id:Number(id)};
  return {project_id:Number(id),milestone_id:Number(milestone)||null};
}

function saveOkrLink(form,fields) {
  const id=fields.get('id'),reference=fields.get('reference');
  if (!resultById(id)||!krEdit(id)) return;
  if (!reference) return formError(form,'Choose an available work item.');
  return runWrite(()=>workspaceApi.result(id,'link',okrLinkFields(reference)),()=>dialog.close(),form);
}

function removeOkrLink(value) {
  const [id,...reference]=value.split('|');
  if (!resultById(id)||!krEdit(id)) return;
  return runWrite(()=>workspaceApi.result(id,'unlink',okrLinkFields(reference.join('|'))));
}


function openOkrMilestone(value) {
  const [id,milestone]=value.split('|');
  openProject(id,null,'updates');
  const row=[...app.querySelectorAll('[data-milestone-id]')].find(el=>el.dataset.milestoneId===milestone);
  row?.scrollIntoView({block:'center'});row?.focus({preventScroll:true});
}

const graphTypes={okr:['OKR','target'],area:['Work area','layout'],project:['Project','briefcase'],task:['Task','circle']};
function graphContent() {
  const state=networkState(), nodes=[],edges=[];
  const scope=areaGraph()?ui.area:null;
  const groups=scope?data.areas.filter(group=>group.id===scope):[ideaArea,...data.areas];
  for (const group of groups) nodes.push({key:'area:'+group.id,id:group.id,kind:'area',title:group.title,owners:group.lead?[group.lead]:[],area:group.id});
  const byProject=Map.groupBy(data.tasks.filter(item=>canSeeTask(item)&&(state.archived||!item.archived)),item=>item.project);
  for (const flow of data.projects) {
    if (!state.archived&&isArchivedProject(flow)) continue;
    const areaKey='area:'+flow.area;
    const projectKey='project:'+flow.id;
    if (!groups.some(group=>group.id===flow.area)) continue;
    nodes.push({key:projectKey,id:flow.id,kind:'project',title:flow.title,parent:areaKey,area:flow.area,
      owners:flow.owner?[flow.owner]:[],description:flow.description,status:flow.state});
    edges.push({from:areaKey,to:projectKey,type:'membership'});
    for (const item of byProject.get(flow.id)||[]) {
      const key='task:'+item.id;
      nodes.push({key,id:item.id,kind:'task',title:item.title,parent:projectKey,area:flow.area,
        owners:item.owners,description:item.description,context:flow.title,status:item.archived?'Archived':readableStatus(item)});
      edges.push({from:projectKey,to:key,type:'membership'});
    }
  }
  for (const objective of [northStar,...objectives].filter(Boolean)) {
    const linked=new Set(objective.results.flatMap(result=>krData(result.id).links).map(link=>link.projectId));
    const linkedAreas=[...linked].map(id=>project(id)?.area).filter(Boolean);
    if (scope&&!linkedAreas.includes(scope)) continue;
    nodes.push({key:'okr:'+objective.id,id:objective.id,kind:'okr',title:objective.title,
      owners:data.okrs.owners[objective.id]?[data.okrs.owners[objective.id]]:[],areas:linkedAreas,description:objective.subtitle});
    for (const id of linked) edges.push({from:'okr:'+objective.id,to:'project:'+id,type:'contribution'});
  }
  if(!scope&&ui.graphMode==='tasks'){
    for(const flow of data.projects)for(const [a,b] of flow.edges||[]){
      edges.push({from:'task:'+a,to:'task:'+b,type:'dependency'});
    }
    return {nodes:nodes.filter(node=>node.kind!=='okr'),edges};
  }
  if(!scope&&ui.graphMode==='goals')return {nodes:nodes.filter(node=>node.kind!=='task'),edges};
  return {nodes,edges};
}
function graphSelection(content) {
  const state=networkState();
  const matches=node=>(!state.area||node.area===state.area||node.areas?.includes(state.area))&&
    (!state.owner||node.owners.includes(state.owner))&&(!state.type||node.kind===state.type);
  const query=state.query.trim().toLocaleLowerCase();
  const matchesQuery=node=>!query||[node.title,graphTypes[node.kind][0],area(node.area)?.title].some(value=>value?.toLocaleLowerCase().includes(query));
  const matching=content.nodes.filter(node=>matches(node)&&matchesQuery(node));
  const focused=content.nodes.find(node=>node.key===state.focus);
  if (focused) {
    const related=new Set([focused.key]);
    for (const edge of content.edges) {
      if (edge.from===focused.key) related.add(edge.to);
      if (edge.to===focused.key) related.add(edge.from);
    }
    const nodes=content.nodes.filter(node=>related.has(node.key)&&(node.key===focused.key||matches(node)));
    return {nodes,matching,focused};
  }
  return {nodes:matching,matching};
}
function allGraphPage() {
  const view=ui.graphMode||'map';
  return hero('Team workspace','All work graph','')+tabs12('graph-mode',[['map','Project map'],['goals','Milestones & OKRs'],['tasks','Task network']],view)+networkPanel();
}
function networkPanel() {
  const state=networkState();
  const linked=ui.graphMode==='goals'&&!areaGraph()?boardObjectives().map(o=>{
    const list=okrLinkedMilestones(o);
    return list?`<details class="panel studio-goals"><summary>${esc(o.title)}</summary>${list}</details>`:'';
  }).join(''):'';
  return linked+`<section class="panel network-shell" aria-label="All work relationship graph">
      <div class="network-toolbar">
        <label class="sr-only" for="network-search">Search the graph</label><input type="search" id="network-search" value="${esc(state.query)}" placeholder="Search work">
        ${adminSelect('network-type','Filter graph by node type',[['','All types'],...Object.entries(graphTypes).map(([key,value])=>[key,value[0]])],state.type)}
        ${!areaGraph()?adminSelect('network-area','Filter graph by work area',[['','All areas'],...[ideaArea,...data.areas].map(group=>[group.id,group.title])],state.area):''}
        ${adminSelect('network-owner','Filter graph by owner',[['','All owners'],...data.team.map(member=>[member.id,member.name])],state.owner)}
        <label class="network-archived"><input type="checkbox" id="network-inspect" ${state.inspect?'checked':''}> Focus on click</label>
        <label class="network-archived"><input type="checkbox" id="network-archived" ${state.archived?'checked':''}> Include archive</label>
        <div class="network-zoom-tools">${button('network-fit','Fit graph','fit','ghost')}${iconButton('network-zoom','Zoom out','minus','-1')}${iconButton('network-zoom','Zoom in','plus','1')}</div>
      </div>
      <div id="network-content">${graphBody()}</div>
    </section>`;
}
function graphBody() {
  const content=graphContent(),state=networkState();
  const {nodes,matching,focused}=graphSelection(content);
  if (!nodes.length) return '<p class="detail-empty" role="status">No matching work.</p>';
  const subset=!focused&&nodes.length!==content.nodes.length;
  const layout=focused?focusedLayout(nodes,focused.key):subset?filterGraphLayout(nodes):relationshipLayout(nodes);
  const positions=new Map(layout.nodes.map(node=>[node.key,node]));
  const byKey=new Map(content.nodes.map(node=>[node.key,node]));
  const primary=focused||matching.find(node=>node.key===state.selected);
  const edges=content.edges.filter(edge=>positions.has(edge.from)&&positions.has(edge.to));
  const zoom=state.zoom/100;
  return `<div class="network-context">${focused?
      button('network-focus','Clear focus','close','ghost')+'<strong>'+esc(focused.title)+'</strong>':'<small>'+nodes.length+' nodes</small>'}
      <span>${state.zoom}%</span></div>
    ${state.query.trim()?`<div class="network-matches" aria-label="Graph search matches">${matching.slice(0,24).map(node=>
      button('network-reveal',[node.title,byKey.get(node.parent)?.title].filter(Boolean).join(' · '),graphTypes[node.kind][1],'ghost',node.key)).join('')||'<small>No search matches</small>'}</div>`:''}
    <div class="network-grid">
      <div class="network-viewport" tabindex="0" role="region" aria-label="Graph canvas. Scroll or drag empty space to explore.">
        <div class="network-space" style="width:${layout.width*zoom}px;height:${layout.height*zoom}px">
          <div class="network-world" style="width:${layout.width}px;height:${layout.height}px;transform:scale(${zoom})">
            ${layout.clusters.map(item=>`<div class="network-cluster" style="left:${item.left}px;top:${item.top}px;width:${item.width}px;height:${item.height}px"></div>`).join('')}
            <svg class="network-lines" width="${layout.width}" height="${layout.height}" aria-hidden="true">
              ${edges.map(edge=>{
                const from=positions.get(edge.from),to=positions.get(edge.to);
                return `<line class="${edge.type}" x1="${from.x}" y1="${from.y}" x2="${to.x}" y2="${to.y}"></line>`;
              }).join('')}</svg>
            ${layout.nodes.map(node=>`<button type="button" data-action="network-node" data-value="${esc(node.key)}"
              class="network-node kind-${node.kind} ${primary?.key===node.key?'selected':''}" style="left:${node.x}px;top:${node.y}px"
              aria-label="${esc([graphTypes[node.kind][0],node.title,node.context].filter(Boolean).join(' · '))}" title="${esc([node.title,node.context].filter(Boolean).join(' · '))}">
              <span class="network-node-mark">${symbol(graphTypes[node.kind][1])}</span><strong>${esc(node.title)}</strong>${node.context?`<small class="network-task-project">${esc(node.context)}</small>`:''}</button>`).join('')}
          </div>
        </div>
      </div>
      <aside class="network-inspector" aria-label="Graph selection">
        ${primary?`<div class="network-selection"><small>${graphTypes[primary.kind][0]}</small><h2>${esc(primary.title)}</h2>
          ${primary.context?`<small class="network-project-context">${symbol('briefcase')}${esc(primary.context)}</small>`:''}
          ${primary.status?`<span class="status">${esc(primary.status)}</span>`:''}
          ${primary.owners.length?`<div class="network-owners">${memberAvatars(primary.owners)} ${esc(primary.owners.map(ownerName).join(', '))}</div>`:''}
          ${primary.description?`<p class="dim">${esc(primary.description)}</p>`:''}
          ${edges.filter(edge=>edge.from===primary.key||edge.to===primary.key).map(edge=>{
            const outgoing=edge.from===primary.key,related=byKey.get(outgoing?edge.to:edge.from);
            const label=edge.type==='dependency'?(outgoing?'Precedes':'Depends on'):edge.type==='contribution'?(outgoing?'Supported by':'Supports'):(outgoing?'Includes':'Belongs to');
            return button('network-reveal',label+' · '+related.title,'chevron','ghost',related.key);
          }).join('')}
          ${button('network-open','Open '+graphTypes[primary.kind][0].toLowerCase(),graphTypes[primary.kind][1],'primary',primary.key)}
          ${primary.kind==='task'&&meetingProject(task(primary.id)?.project)?button('task-to-meeting','Add project to meeting','people','ghost',primary.id):''}
          ${!focused?button('network-focus','Focus connections','search','ghost',primary.key):''}</div>`:''}
        <div class="network-legend"><strong>Node types</strong>${Object.entries(graphTypes).map(([kind,[label,icon]])=>
          `<span class="kind-${kind}"><i>${symbol(icon)}</i>${label}</span>`).join('')}
          <strong>Connections</strong><span><i class="network-line-mark"></i>Belongs to</span>
          <span><i class="network-line-mark contribution"></i>Supports an OKR</span></div></aside>
    </div>`;
}
function filterGraphLayout(nodes) {
  const width=960, max=5;
  return {nodes:nodes.map((node,i)=>({...node,x:108+i%max*183,y:72+Math.floor(i/max)*88})),
    clusters:[],width,height:Math.max(410,Math.ceil(nodes.length/max)*88+70)};
}
function refreshNetwork({center=false}={}) {
  const parent=app.querySelector('#network-content');
  if (!parent) return;
  const old=parent.querySelector('.network-viewport'),xy=old&&[old.scrollLeft,old.scrollTop];
  parent.innerHTML=graphBody();
  const view=parent.querySelector('.network-viewport');
  if (!view) return;
  if (center) {
    const node=view.querySelector('.network-node.selected');
    if (node) {
      const box=node.getBoundingClientRect(),viewport=view.getBoundingClientRect();
      view.scrollBy(box.left+box.width/2-viewport.left-viewport.width/2,box.top+box.height/2-viewport.top-viewport.height/2);
      node.focus({preventScroll:true});
    }
  } else if (xy) view.scrollTo(...xy);
  bindNetwork(view);
}
function bindNetwork(view) {
  if (!view) return;
  let drag;
  view.addEventListener('pointerdown',event=>{
    if (event.button!==0||event.pointerType==='touch'||event.target.closest('button')) return;
    drag={x:event.clientX,y:event.clientY,left:view.scrollLeft,top:view.scrollTop};
    view.setPointerCapture(event.pointerId);
  });
  view.addEventListener('pointermove',event=>{
    if (drag) view.scrollTo(drag.left+drag.x-event.clientX,drag.top+drag.y-event.clientY);
  });
  view.addEventListener('lostpointercapture',()=>{drag=null;});
}
function openNetworkNode(key) {
  const node=graphContent().nodes.find(item=>item.key===key);
  if (!node) return;
  networkState().selected=key;
  if (node.kind==='task') showTask(node.id);
  else if (node.kind==='project') openProject(node.id);
  else if (node.kind==='area') chooseArea(node.id);
  else openOkr(node.id);
}
function fitNetwork() {
  const viewport=app.querySelector('.network-viewport'),world=viewport?.querySelector('.network-world');
  if (!world) return;
  networkState().zoom=Math.max(8,Math.min(100,Math.floor(100*Math.min(viewport.clientWidth/world.offsetWidth,viewport.clientHeight/world.offsetHeight))));
  refreshNetwork();
  app.querySelector('.network-viewport')?.scrollTo(0,0);
}

const hoursLabel=value=>value==null?'Not logged':(value/100).toLocaleString(undefined,{maximumFractionDigits:2})+' h';
function effortTotals(item,member=''){
  const source=item.effort?.totals||{};
  const rows=member?[source[member]||{}]:Object.values(source);
  const sum=key=>rows.reduce((n,r)=>n+(r[key]||0),0)||null;
  return {estimate:sum('estimate'),actual:sum('actual')};
}
function effortText(item,member=''){
  const {estimate,actual}=effortTotals(item,member);
  return 'Estimated '+hoursLabel(estimate)+' · Actual '+hoursLabel(actual);
}
function effortSection(item){
  const allowed=!item.archived&&isActiveProject(project(item.project))&&
    [...item.owners,...item.collaboratorIds].includes(ui.actor);
  return `<section class="detail-section"><h3>${symbol('clock')} Effort</h3><p>${esc(effortText(item))}</p>
    ${allowed?button('log-effort','Log time','clock','ghost',item.id):''}</section>`;
}
function effortDialog(id){
  const item=task(id);if(!item)return;
  const mine=item.effort?.mine||{},day=today();
  formDialog('Log time · '+item.title,'effort-form',`
    <input type="hidden" name="task" value="${esc(id)}"><input type="hidden" name="revision" value="${mine.revision||0}">
    <label class="field">Your estimated effort for the whole task (hours)<input type="number" step=".01" min="0" max="100000" name="estimate" value="${mine.estimate?mine.estimate/100:''}"></label>
    <label class="field">Work date<input type="date" name="day" required value="${day}" max="${day}"></label>
    <label class="field">Your actual hours on this date<input type="number" step=".01" min="0" max="24" name="actual"></label>
    <p class="dim">Saving replaces your daily total. Enter 0 to clear it. Dates use Tehran time.</p>`,'Save time');
  const fields=dialog.querySelector('#effort-form').elements;
  const fill=()=>{const value=mine.days?.[fields.day.value];fields.actual.value=value?value/100:'';};
  fields.day.onchange=fill;fill();
}
function saveEffort(form,fields){
  const id=fields.get('task'),amount=name=>Math.round(Number(fields.get(name))*100);
  return runWrite(()=>workspaceApi.effort(id,{estimate:amount('estimate')||null,day:fields.get('day'),actual:amount('actual'),revision:Number(fields.get('revision'))}),
    ()=>{if(dialog.contains(form))dialog.close();},form,{scope:'task:'+id});
}
function taskBookmarks(item,editable){
  const links=(item.links||[]).filter(link=>/^https?:\/\//i.test(link.url));
  return `<div class="studio-links">${links.map(link=>`<div class="detail-line">
    <a class="text-link" target="_blank" rel="noopener noreferrer" href="${esc(link.url)}">${symbol('link')} ${esc(link.title||link.url)}</a>
    ${editable?iconButton('unlink-resource','Remove link','trash',link.id):''}</div>`).join('')}
    ${editable?`<form id="task-link-form"><input type="hidden" name="task" value="${esc(item.id)}">
      <label class="field">URL<input name="url" type="url" maxlength="2000" placeholder="https://" required></label>
      <label class="field">Title (optional)<input name="title" maxlength="200"></label>
      <p class="form-error" role="alert" hidden></p><button class="btn" type="submit">Add link</button></form>`:''}</div>`;
}
function writeBookmark(form,fields){
  const id=fields.get('task');
  return runWrite(()=>workspaceApi.bookmark(id,fields.has('remove')?{link_id:Number(fields.get('remove'))}:{title:fields.get('title').trim(),url:fields.get('url').trim()}),
    ()=>{if(dialog.contains(form))dialog.close();},form,{scope:'task:'+id});
}
function workloadBreakdown(ids,mode=ui.loadView){
  const who=ui.loadMember||'',days=Number(ui.loadDays||30);
  const now=dayIndex(today()),since=dayAt(now-days+1);
  const all=data.tasks.filter(t=>ids.has(t.project)&&canSeeTask(t)&&t.status!=='idea'&&
    (!who||t.owners.includes(who)||t.collaboratorIds.includes(who)||t.effort?.totals?.[who]));
  const controls=`<div class="workload-filters">
    <label class="field">Member<select id="load-member">${option('','All members',who)}${data.team.map(m=>option(m.id,m.name,who)).join('')}</select></label>
    ${mode==='completed'?`<label class="field">Period<select id="load-days">${[[7,'Past week'],[30,'Past month'],[90,'Past three months'],[365,'Past year']].map(([n,name])=>option(String(n),name,String(days))).join('')}</select></label>`:''}</div>`;
  if(mode==='spans'){
    const flows=data.projects.filter(f=>ids.has(f.id)&&f.id!=='unassigned'&&(!who||f.owner===who||all.some(t=>t.project===f.id)));
    const dates=Array.from({length:28},(_,i)=>dayAt(now+i-7));
    const owners=data.team.filter(m=>flows.some(f=>f.owner===m.id));
    return controls+`<section class="panel studio-load"><div class="tools">${owners.map(m=>`<span class="load-key" style="--owner:${esc(m.color)}">${esc(m.name)}</span>`).join('')}</div>
      <div class="cal-stream"><div class="cal-spans load-span" style="--days:28"><strong>Project</strong>${dates.map(d=>`<small>${asDate(d)}</small>`).join('')}
      ${flows.map(f=>{
        const tasks=projectTasks(f.id);
        const first=[f.scheduleStart,...tasks.map(t=>t.startDate||t.dueDate)].filter(isScheduleDate).sort()[0];
        const last=[f.scheduleDeadline,...tasks.map(t=>t.dueDate||t.startDate)].filter(isScheduleDate).sort().at(-1);
        return button('load-project',f.title+(first&&last?'':' · Unscheduled'),'','load-title',f.id)+dates.map(d=>
          `<span class="${d===today()?'cal-now':''}" style="--owner:${esc(person(f.owner)?.color||'#8fcfe7')}" title="${esc(ownerName(f.owner))} · ${esc(first)} – ${esc(last)}" data-on="${Boolean(first&&last&&d>=first&&d<=last)}"></span>`).join('');
      }).join('')}</div></div></section>`;
  }
  const doneDate=t=>t.completedAt?today(t.completedAt):'';
  const rows=mode==='completed'?all.filter(t=>t.status==='done'&&doneDate(t)>=since&&doneDate(t)<=today()).sort((a,b)=>doneDate(b).localeCompare(doneDate(a))):all.filter(t=>!t.archived||t.status==='done');
  return controls+`<section class="panel studio-load"><h2>${rows.length} tasks</h2>
    ${rows.map(t=>{
      const first=t.startedAt?today(t.startedAt):null,last=doneDate(t)||today();
      const elapsed=first?Math.max(1,dayIndex(last)-dayIndex(first)+1):null;
      const planned=t.startDate&&t.dueDate?dayIndex(t.dueDate)-dayIndex(t.startDate)+1:t.durationDays;
      return `<article>${button('task',t.title,'checklist','ghost',t.id)}
        <small>${esc(project(t.project)?.title)} · ${esc(t.owners.map(ownerName).join(', '))}</small>
        <span>${mode==='completed'?asDate(doneDate(t),true):'Planned '+(planned?daysLabel(planned):'—')+' · Elapsed '+(elapsed?daysLabel(elapsed):'—')+(hasBlockers(t)?' · Waiting':'')}</span>
        <span>${esc(effortText(t,who))}</span></article>`;
    }).join('')||'<p>No matching tasks.</p>'}</section>`;
}

function workloadPage() {
  const flows=data.projects.filter(flow=>(!ui.workloadArea||flow.area===ui.workloadArea));
  const ids=new Set(flows.filter(flow=>!ui.workloadProject||flow.id===ui.workloadProject).map(flow=>flow.id));
  const view=ui.loadView||'workload';
  const heading=hero('Team workspace','Team workload','')+
    `<div class="views" role="tablist" aria-label="Workload views">${[['workload','Workload'],['compare','Estimated vs actual'],['spans','Project timeline'],['completed','Work completed']].map(([key,title])=>tab('load-mode',key,title,'',view)).join('')}</div>
    <div class="workload-filters">
      <label class="field">Work area<select id="workload-area">${option('','All work areas',ui.workloadArea)}${[ideaArea,...data.areas].map(g=>option(g.id,g.title,ui.workloadArea)).join('')}</select></label>
      <label class="field">Project<select id="workload-project">${option('','All projects',ui.workloadProject)}${flows.map(f=>option(f.id,f.title,ui.workloadProject)).join('')}</select></label>
      ${view==='workload'?periodFilter('workload'):''}
    </div>`;
  if(view!=='workload')return heading+workloadBreakdown(ids);
  const now=today(),period=ui.periods.workload||'';
  const statusLabels={ready:'Ready',doing:'Doing',blocked:'Waiting',done:'Done',overdue:'Overdue',unscheduled:'Unscheduled'};
  const recorded=new Map();
  for (const event of visibleActivity()) {
    if (event.task&&!recorded.has(event.task)&&event.kind==='status'&&event.text.endsWith(' to Done')) {
      recorded.set(event.task,event.at);
    }
  }
  const items=activeTasks().filter(item=>ids.has(item.project)&&(item.status==='done'||isOpen(item))).map(item=>{
    const stamp=item.completedAt||recorded.get(item.id);
    const completed=item.status==='done'&&stamp&&Number.isFinite(Date.parse(stamp))?today(stamp):'';
    return {item,...taskDayLoad(item,period,now,completed),status:item.status==='done'?'done':
      hasBlockers(item)?'blocked':item.status==='doing'?'doing':'ready'};
  }).filter(row=>row.included);
  const rows=[...data.team,{id:'_unassigned',name:'Unassigned'}].map(member=>{
    const owned=items.filter(({item})=>member.id==='_unassigned'?!item.owners.length:item.owners.includes(member.id));
    const segments={ready:0,doing:0,blocked:0,done:0,overdue:0};
    for (const row of owned) {
      segments[row.status]+=row.planDays;
      segments.overdue+=row.overdueDays;
    }
    return {member,owned,segments,total:segments.ready+segments.doing+segments.done+segments.overdue};
  });
  const scale=Math.max(1,...rows.map(row=>row.total));
  const selected=rows.find(({member})=>member.id===ui.workloadOwner)||
    rows.find(row=>row.member.id===ui.actor&&row.owned.length)||rows.find(row=>row.owned.length)||rows[0];
  const selectedTasks=selected.owned.filter(row=>!ui.workloadStatus||
    (ui.workloadStatus==='overdue'?row.overdueDays:ui.workloadStatus==='unscheduled'?!row.scheduled:row.status===ui.workloadStatus))
    .sort((a,b)=>b.overdueDays-a.overdueDays||b.planDays-a.planDays||ranked(a.item,b.item));
  const metric=(icon,label,value,tone='')=>`<div class="panel workload-metric ${tone}"><span class="tile-icon">${symbol(icon)}</span><strong>${value}</strong><span>${label}</span></div>`;
  const indicator=(member,type,label)=>`<button type="button" class="workload-waiting ${type}" data-action="workload-segment"
    data-value="${esc(member.id+':'+type)}" aria-pressed="${member.id===selected.member.id&&ui.workloadStatus===type}">${esc(label)}</button>`;
  return heading+`
    <div class="workload-overview">
      ${metric('timeline','Scheduled task-days',items.reduce((sum,row)=>sum+row.planDays,0))}
      ${metric('alert','Overdue task-days',items.reduce((sum,row)=>sum+row.overdueDays,0),'due')}
      ${metric('check','Tasks done',items.filter(row=>row.completed).length)}
      ${metric('clock','Unscheduled tasks',items.filter(row=>!row.scheduled).length)}
    </div>
    <div class="workload-grid"><section class="panel workload-panel" aria-labelledby="workload-heading">
      <div class="panel-head"><h2 id="workload-heading">Task-days by owner</h2>
        <details class="workload-info"><summary aria-label="How task-days are calculated">${symbol('alert')}</summary>
          <p>Scheduled days = end date − start date + 1, within the selected period. A single date counts as one day. Red adds days after the planned finish through today for open tasks. Green shows the scheduled days of completed work. Planned waiting days are beside the bar. Each owner sees the full schedule of a shared task. Workspace totals count the task once.</p></details></div>
      <div class="workload-chart-key" aria-label="Workload chart key">${Object.entries({ready:'circle',doing:'play',done:'check',overdue:'alert',blocked:'lock'}).map(([key,icon])=>
        `<span class="${key}">${symbol(icon)}${statusLabels[key]}</span>`).join('')}</div>
      <div class="workload-chart">${rows.map(({member,owned,segments,total})=>`
        <div class="workload-chart-row hours-row ${member.id===selected.member.id?'selected':''}">
          <button type="button" class="workload-person" data-action="workload-owner" data-value="${esc(member.id)}" aria-label="${esc(member.name)}" aria-expanded="${member.id===selected.member.id}">${member.color?avatar(member,'small'):symbol('user')}${esc(member.name)}</button>
          <div class="assignment-bar" role="group" aria-label="${esc(member.name)} task-days">
            ${['ready','doing','done','overdue'].filter(type=>segments[type]>0).map(type=>`<button type="button" class="${type}" style="width:${segments[type]/scale*100}%"
              data-action="workload-segment" data-value="${esc(member.id+':'+type)}" aria-pressed="${member.id===selected.member.id&&ui.workloadStatus===type}"
              aria-label="${esc(member.name+': '+daysLabel(segments[type])+' '+statusLabels[type])}" title="${daysLabel(segments[type])} ${statusLabels[type]}">${segments[type]}d</button>`).join('')}
          </div>
          <strong class="assignment-total" title="Total task-days">${total}d</strong>
          <span class="workload-side">
            ${owned.some(row=>row.status==='blocked')?indicator(member,'blocked',segments.blocked?segments.blocked+'d waiting':'Waiting'):''}
            ${owned.some(row=>row.completed)?indicator(member,'done',owned.filter(row=>row.completed).length+' done'):''}
            ${owned.some(row=>!row.scheduled)?indicator(member,'unscheduled',owned.filter(row=>!row.scheduled).length+' undated'):''}
          </span>
        </div>`).join('')}</div>
    </section>
    <section id="workload-tasks" class="panel workload-tasks"><header class="panel-head"><h2>${selected.member.id==='_unassigned'?'Unassigned tasks':esc(selected.member.name)+'’s tasks'}</h2>
      ${ui.workloadStatus?button('workload-owner','Clear '+statusLabels[ui.workloadStatus].toLowerCase(),'close','ghost',selected.member.id):''}</header>
      <div class="workload-task-links">${selectedTasks.length?selectedTasks.map(workloadTask).join(''):
        '<p class="detail-empty">No tasks in this selection.</p>'}</div>
    </section></div>`;
}
function workloadTask(row) {
  const {item,scheduled,total,planDays,overdueDays,lateDays,deadlineDelta,completed,finished,range}=row;
  const schedule=scheduled?(range[0]===range[1]?asDate(range[0],true):asDate(range[0])+' – '+asDate(range[1],true)):'No scheduled dates';
  const timingText=completed?(finished?'Finished '+asDate(finished,true)+(item.dueDate?(lateDays?' · '+daysLabel(lateDays)+' after planned finish':' · On time'):''):'Completion date unavailable'):
    deadlineDelta===null?'No planned finish':deadlineDelta<0?daysLabel(lateDays)+' past plan':deadlineDelta===0?'Planned finish today':daysLabel(deadlineDelta)+' until planned finish';
  return `<article class="effort-task">
    ${taskLinkCard(item)}
    <div class="workload-day-details">
      <span>${symbol('timeline')}${esc(schedule)}</span>
      <strong>${scheduled?daysLabel(planDays)+' of '+daysLabel(total)+' in view':'Outside the day bar'}</strong>
      <span class="${completed?'done':lateDays?'overdue':''}">${symbol(completed?'check':lateDays?'alert':'clock')}${esc(timingText)}</span>
      ${overdueDays?`<strong class="overdue">+${daysLabel(overdueDays)} overdue in view</strong>`:''}
      ${row.status==='blocked'?'<small class="workload-waiting-description">Waiting on prerequisites · scheduled days shown separately</small>':''}
    </div></article>`;
}

function canvas(flow,items) {
  const graphical=flow.frames.length||projectNodes(flow).length||items.some(item=>item.status!=='idea');
  const enabled=flow.deadlineMode!=='none';
  const schedule=enabled&&ui.timeView==='schedule';
  const canAuthor=canEdit(flow.id);
  const now=items.find(t=>t.status==='doing'&&!hasBlockers(t))||items.find(t=>t.status==='backlog'&&!hasBlockers(t));
  return `<section class="panel canvas-panel workflow-surface wf9 ${ui.editor?'wf9-editor':''}" aria-label="Workflow canvas" data-note-region="workflow-canvas">
    <div class="workflow-header" data-note-region="workflow-controls" data-note-label="Workflow controls">
      ${ui.editor&&!schedule?builderToolbar(flow):''}
      ${ui.editor&&!schedule?'':`<div class="segmented workflow-views" role="group" aria-label="Workflow view">
        <button type="button" data-action="time-view" data-value="layout" aria-pressed="${!schedule}">${symbol('flow')} Flow</button>
        <button type="button" data-action="time-view" data-value="schedule" aria-pressed="${schedule}" ${enabled?'':'disabled'}>${symbol('timeline')} Timeline</button>
      </div>`}
      ${now&&!ui.editor&&!schedule&&isActiveProject(flow)?`<button class="jump-now" data-action="open-project-task" data-value="${esc(now.id)}" title="Open ${esc(now.title)}"><i></i><b>${now.status==='doing'?'In progress':'Up next'}</b><span>${esc(now.title)}</span>${now.dueDate?`<small>${asDate(now.dueDate)}</small>`:''}${symbol('chevron')}</button>`:''}
      ${ui.editor&&!schedule?'':`<div class="workflow-utilities">
        ${canAuthor&&flow.id!=='unassigned'?button('workflow-schedule',enabled?'Deadlines':'No deadlines','clock','ghost',flow.id).replace('<button','<button aria-label="Edit deadlines" title="Edit deadlines"'):''}
        ${iconButton('wf9-options','Workflow options','more')}
      </div>`}
    </div>
    ${!schedule&&graphical?wf9Legend(flow,items):''}
    ${ui.editor&&!schedule?'<div class="builder-layout">':''}
    ${schedule?workflowScheduleTimeline(flow,items):`<div class="canvas-shell canvas-space">
      <canvas class="canvas-sky" aria-hidden="true"></canvas>
      ${graphical||ui.editor?`<div class="canvas ${ui.editor?'builder-canvas '+ui.builderTool:''}" tabindex="0"
        aria-label="Workflow diagram. Scroll to see more."><div class="graph-space"><div class="graph"></div></div></div>`:
        `<div class="canvas empty visual-empty"><span class="tile-icon">${symbol('flow')}</span><h2>No work in this workflow yet</h2>
          ${canAuthor?button('editor','Build workflow','plus','primary'):''}</div>`}
      ${ui.editor&&!graphical&&!ui.placement&&ui.builderTool==='select'?`<div class="canvas-starter"><button class="canvas-seed-circle" type="button"
        data-action="workflow-add" aria-label="Add first workflow item">${symbol('plus')}</button><strong>Add the first step</strong></div>`:''}
      ${graphical||ui.editor?`<div class="workflow-zoom">
        ${iconButton('zoom-out','Zoom out','minus','','toolbar-btn')}<span class="zoom-text mono">100%</span>${iconButton('zoom-in','Zoom in','plus','','toolbar-btn')}${iconButton('fit','Fit workflow to canvas','fit','','toolbar-btn')}
      </div><div class="canvas-minimap" hidden><button type="button" aria-label="Workflow map. Press Enter to center the view." title="Click the map to pan"></button></div>`:''}
      ${ui.editor?`<div class="parallel-drop" data-parallel-drop="" hidden>${symbol('board')} Drop to group in parallel</div>`:''}
    </div>`}
    ${ui.editor&&!schedule?`<aside data-builder-inspector>${builderInspector(flow)}</aside></div>${workflowAddMenu()}`:''}
    ${ui.editor&&!schedule&&graphical?`<footer class="workflow-footer"><span><kbd>Ctrl</kbd> / <kbd>⌘</kbd> + click to select tasks</span><span>Drag selected tasks to group them</span></footer>`:''}
  </section>`;
}

function nextWork(items) {
  const next = items.filter(item => item.status === 'backlog' && !hasBlockers(item));
  const blocked = items.filter(item => item.status === 'backlog' && hasBlockers(item));
  if (!next.length && !blocked.length) return '';
  return `<section class="next"><div class="detail-line"><h2 class="section-title">Next handoffs</h2><small class="dim">${next.length} ready · ${blocked.length} blocked</small></div><div class="handoffs">
    ${[...next.sort(ranked),...blocked.sort(ranked)].map(item=>`<button type="button" class="handoff" data-action="task" data-value="${item.id}">
      <span class="lead">${symbol(hasBlockers(item)?'lock':item.icon)}</span><span><strong>${esc(item.title)}</strong><small>${esc(hasBlockers(item)?'Waiting on prerequisites':`Ready to start · ${item.owners.map(ownerName).join(', ') || 'Unassigned'}`)}</small></span>${symbol('chevron')}</button>`).join('')}
    </div></section>`;
}
const tableColumns=[['title','Task'],['status','Status'],['owners','Owners'],['duration','Duration'],['deadline','Planned finish']];
const defaultTableSort={column:'deadline',direction:'ascending'};
const tableScope=()=>ui.page==='area'?'project:'+ui.project:ui.page;
const tableSort=()=>ui.tableSort.get(tableScope())||defaultTableSort;
function taskTable(items, withProject = false) {
  if (!items.length) return '<div class="panel empty"><h2>No tasks here yet</h2><p>Tasks will appear here as they are added or assigned.</p></div>';
  const sort=tableSort();
  const rows=orderedTaskRows(items,sort,item=>item.archived?'Archived':readableStatus(item),ownerName);
  return `<div class="panel task-table task-table-scroll" tabindex="0" role="region" aria-label="Task list">
    <table aria-label="Tasks"><thead><tr>
      ${tableColumns.map(([key,label])=>{
        const selected=sort.column===key;
        const direction=selected?sort.direction:'';
        return `<th scope="col" ${selected?`aria-sort="${direction}"`:''}><button type="button" class="task-sort" data-action="task-sort" data-value="${key}">
          ${label}<span class="task-sort-arrow ${direction}" aria-hidden="true">${symbol(selected?'down':'sort')}</span></button></th>`;
      }).join('')}
    </tr></thead><tbody>
    ${rows.map(item=>`<tr class="task-table-row" data-action="task" data-value="${esc(item.id)}">
      <td><button type="button" class="task-title task-title-link" data-action="task" data-value="${esc(item.id)}">${esc(item.title)}${withProject ? `<small>${esc(project(item.project)?.title)}</small>` : ''}</button></td>
      <td>${statusChip(item)}</td>
      <td>${memberAvatars(item.owners)}</td><td>${taskDurationText(item)}</td><td>${taskFinish(item)}${taskScheduleIcon(item)}</td></tr>`).join('')}
    </tbody></table></div>`;
}
function sortTaskTable(column) {
  if (!tableColumns.some(([key])=>key===column)) return;
  const previous=tableSort();
  const direction=previous.column===column&&previous.direction==='ascending'?'descending':'ascending';
  const left=app.querySelector('.task-table-scroll')?.scrollLeft;
  ui.tableSort.set(tableScope(),{column,direction});
  render();
  if (left) app.querySelector('.task-table-scroll').scrollLeft=left;
  app.querySelector(`.task-sort[data-value="${column}"]`)?.focus({preventScroll:true});
}
function goToFlowTask(id) {
  const item=task(id);
  if (!item||!project(item.project)) return;
  ui.taskTrail=[];ui.taskReturn=null;ui.focusNote=null;ui.periods.project='';
  openProject(item.project,null,'flow',false,id);
  focusGraphTask(id);
}
function focusGraphTask(id) {
  const node=[...app.querySelectorAll('.canvas .node[data-value]')].find(element=>element.dataset.value===id);
  if (!node) return false;
  node.focus({preventScroll:true});
  node.scrollIntoView({block:'nearest',inline:'center'});
  return true;
}
function taskLocateIcon(item) {
  return iconButton('locate-task','Show '+item.title+' in flowchart','flow',item.id,'icon-btn task-locate-button');
}
function taskMeetingIcon(item) {
  const flow=meetingProject(item.project);
  return flow?iconButton('task-to-meeting','Add '+item.title+' to meeting','people',item.id,'icon-btn task-meeting-button'):'';
}
function taskScheduleIcon(item) {
  return canChange(item) ? iconButton('schedule-task','Schedule '+item.title,'clock',item.id,'icon-btn task-schedule-button') : '';
}

function taskBoard(items,{areaView=false}={}) {
  return `<div class="board" aria-label="Task status board">${Object.entries({backlog:statuses.backlog,doing:statuses.doing,blocked:'Blocked',done:statuses.done,idea:statuses.idea}).map(([key,label])=>{
    const lane=items.filter(item=>(readableStatus(item)==='Blocked'?'blocked':item.status)===key);
    const mark={idea:'light',backlog:'circle',doing:'play',done:'check',blocked:'lock'}[key];
    return `<section class="lane lane-${key}" data-board-lane="${key}" aria-label="${label}"><div class="detail-line lane-head"><h2>${symbol(mark)}${label} <small>${lane.length}</small></h2>
      ${canCreateTask(ui.project)&&(key==='idea'||key==='backlog')?iconButton('new-task',`Add to ${label}`,'plus',key):''}</div>
      ${key==='idea'&&!areaView&&canCreateTask(ui.project)&&ui.project!=='unassigned'?button('bank-pick-material','Add from content bank','link','ghost bank-pick-material',ui.project):''}
      ${lane.map(item=>{
        const checks=item.checklist.length, completed=item.checklist.filter(entry=>entry.done).length;
        const blocked=isOpen(item)&&hasBlockers(item);
        return `<div class="board-task-actions"><button class="task-card cue-${cardCue(item)}" type="button" data-action="task" data-value="${item.id}" draggable="${canChange(item)}">
          <span class="board-card-title">${symbol(item.icon)}<strong>${esc(item.title)}</strong>${blocked?`<span class="board-blockers" title="Waiting on prerequisites" aria-label="Waiting on prerequisites">${symbol('lock')}</span>`:''}</span>
          ${areaView?`<small class="board-project-context">${symbol('briefcase')}${esc(project(item.project)?.title)}</small>`:''}
          <span class="task-reference-state">${taskFinish(item)}</span>
          <span class="task-reference-footer">${compactTaskOwners(item)}
            ${checks?`<small class="reference-progress">${symbol('checklist')}${completed}/${checks}</small>`:''}</span>
          ${checks?`<span class="tile-meter ${completed===checks?'complete':''}" role="progressbar" aria-label="Checklist" aria-valuemin="0" aria-valuemax="${checks}" aria-valuenow="${completed}"><span style="width:${completed/checks*100}%"></span></span>`:''}
        </button>${taskLocateIcon(item)}${taskMeetingIcon(item)}${taskScheduleIcon(item)}</div>`;
      }).join('')}
    </section>`;
  }).join('')}</div>`;
}
function bindBoard() {
  const board=app.querySelector('.board');
  if (!board) return;
  let dragged=null;
  const clear=()=>{
    dragged=null;
    board.classList.remove('dragging-board');
    board.querySelectorAll('.drop-target,.drop-denied,.dragged-card').forEach(node=>node.classList.remove('drop-target','drop-denied','dragged-card'));
  };
  board.addEventListener('dragstart',event=>{
    const card=event.target.closest('.task-card[draggable="true"]');
    const item=task(card?.dataset.value);
    if (!item||!canChange(item)) {event.preventDefault();return;}
    dragged=item;
    event.dataTransfer.setData('application/x-graviquest-board-task',item.id);
    event.dataTransfer.effectAllowed='move';
    board.classList.add('dragging-board');
    card.classList.add('dragged-card');
    for (const lane of board.querySelectorAll('.lane')) {
      lane.classList.toggle('drop-denied',Boolean(taskMoveError(item,lane.dataset.boardLane)));
    }
  });
  board.addEventListener('dragover',event=>{
    const lane=event.target.closest('[data-board-lane]');
    if (!dragged||!lane) return;
    event.preventDefault();
    event.dataTransfer.dropEffect='move';
    if (board.querySelector('.drop-target')!==lane) {
      board.querySelector('.drop-target')?.classList.remove('drop-target');
      lane.classList.add('drop-target');
    }
  });
  board.addEventListener('drop',event=>{
    const lane=event.target.closest('[data-board-lane]');
    if (!dragged||!lane) return;
    event.preventDefault();
    const item=dragged,target=lane.dataset.boardLane;
    clear();
    if(readableStatus(item)==='Blocked'&&item.status===target)return announce('Resolve the blockers on this task first.','danger');
    changeStatus(item,target);
  });
  board.addEventListener('dragend',clear);
}
function taskModal(item) {
  const pending = blockers(item);
  const ownRounds = rounds(item).filter(visibleLoop);
  const loop = rounds(item).find(entry => !entry.optional && entry.count < entry.target);
  const revision = ownRounds.find(entry=>entry.optional&&entry.count<entry.target);
  const canWork = !hasBlockers(item);
  const editable = canChange(item);
  const clock = timing(item);
  const flow = project(item.project);
  const primaryAction = {
    idea: button('status','Move to backlog','inbox','primary','backlog'),
    backlog: `<button type="button" class="btn primary" data-action="status" data-value="doing" ${canWork?'':'disabled'}>${symbol('play')}Start task</button>`,
    doing: loop
      ? `<button type="button" class="btn primary" data-action="run-loop" data-value="${loop.id}" ${checklistReady(item)&&visibleLoop(loop)&&canWork?'':'disabled'}>${symbol('loop')}${!visibleLoop(loop)?'Restricted review step':loop.from===loop.to?'Record pass':'Send back to '+esc(task(loop.to)?.title)}</button>`
      : `<button type="button" class="btn primary approval" data-action="status" data-value="done" ${checklistReady(item)&&canWork?'':'disabled'}>${symbol('check')}Mark done</button>`,
    done: button('reopen','Reopen task','loop')
  }[item.status];
  const statusAction=item.workflowState==='pending'
    ? button('detail','Review steps','flow','primary','workflow')
    : primaryAction;
  return `<div class="task-modal-head task-hero" style="--task-tone:${esc(person(item.owners[0])?.color||'#78bee8')}">${dialogGrip()}
    <div class="task-hero-mark" aria-hidden="true">${symbol(item.icon)}</div>
    <div class="task-modal-title">
      <div class="task-hero-crumb">${esc(area(flow.area)?.title)} ${symbol('chevron')} ${esc(flow.title)}</div>
      <h2 id="task-dialog-title">${esc(item.title)}</h2>
      <div class="task-hero-state">${statusChip(item)}${item.visibility==='private'?'<span class="status private-badge">'+symbol('lock')+'Private</span>':''}
      </div>
    </div>
    <div class="tools task-hero-tools">${ui.taskTrail?.length?iconButton('task-back','Go back to previous task','left'): ''}
      ${editable?iconButton('edit-task','Edit task','edit',item.id):''}
      ${item.workflowPosition==null&&(isAdmin()||item.owners.includes(ui.actor))?trashButton('task',item.id,'Delete task'):''}
      ${iconButton('close-task','Close task details','close')}</div>
  </div>
  <div class="task-facts">
    <section class="task-fact">
      <h3>${symbol('people')} ${item.owners.length===1?'Owner':'Owners'}</h3>
      <div class="task-fact-owners">${item.owners.length?item.owners.map(id=>`<span><i aria-hidden="true">${avatar(person(id),'small')}</i>${esc(ownerName(id))}</span>`).join(''):'<strong>Unassigned</strong>'}</div>
    </section>
    <section class="task-fact">
      <h3>${symbol('timeline')} Dates</h3>
      <strong class="task-planned-range">${taskScheduleRange(item)}</strong>
      ${item.handoffDate&&item.handoffDate!==item.dueDate?`<small>Reviews through ${asDate(item.handoffDate)}</small>`:taskFinish(item,true)}
    </section>
    <section class="task-fact task-priority">
      <h3>${symbol('spark')} Importance</h3>
      <div><strong>${clock.importance}<small> / 10</small></strong><span class="task-priority-track" aria-hidden="true"><i style="--importance:${clock.importance*10}%"></i></span></div>
    </section>
  </div>
  <div class="task-card-actions">
    ${!ui.myWork.peer?button('plan-link','Add to my checklist','checklist','ghost','task:'+item.id):''}
    ${button('locate-task','Show in flowchart','flow','ghost',item.id)}
    ${item.bankSource?.thread?button('bank-source-thread','Open source thread','link','ghost',item.bankSource.id):''}
    ${item.bankSource&&!item.bankSource.thread&&data.contentBank[item.bankSource.scope]?.cards.some(card=>card.id===item.bankSource.id)?
      button('bank-source-card','Open source material','link','ghost',JSON.stringify([item.bankSource.scope,item.bankSource.id])):''}
    ${canRemindTask(flow,item)?button('remind-assigned-task','Remind assignee','clock','ghost',item.id):''}
    ${meetingProject(item.project)?button('task-to-meeting','Add project to meeting','people','ghost',item.id):''}
    ${editable&&flow.deadlineMode!=='none'?button('schedule-task','Edit dates','clock','ghost',item.id):''}
  </div>
  <div class="views task-tabs" role="tablist" aria-label="Task views">${tab('detail','details','Overview','',ui.detail)}${tab('detail','notes',`Notes (${item.notes.length})`,'message',ui.detail)}${tab('detail','history','History','clock',ui.detail)}</div>
  <div class="task-scroll">${studioTaskBody(item,pending,ownRounds,editable)}</div>
  ${ui.detail === 'details' && editable ? `<div class="task-modal-footer">
    ${item.status==='doing'&&!checklistReady(item)?'<p>Complete the checklist and Definition of Done.</p>':'<span></span>'}
    <div class="tools">${item.status==='doing' ? button('status','Return to backlog','','ghost','backlog') : ''}
      ${item.status==='doing'&&revision&&canWork?`<button type="button" class="btn" data-action="run-loop" data-value="${esc(revision.id)}" ${checklistReady(item)?'':'disabled'}>${symbol('loop')}Request revision</button>`:''}${statusAction}</div>
  </div>` : item.archived && item.canEdit ? `<div class="task-modal-footer">${button('restore-task','Restore task','loop')}</div>` : ''}`;
}
function checkRows(item, key, editable) {
  const canEditChecklist=editable&&item.status!=='done';
  return `<ul class="checks check-items">${item[key].map((entry,i)=>`<li class="check-collaboration-row">
    <label for="${key}-${i}"><input type="checkbox" id="${key}-${i}" data-check="${key}" data-index="${i}" ${entry.done?'checked':''} ${canEditChecklist?'':'disabled'}><span>${markMentions(entry.label)}</span></label>
    ${checklistAttribution(entry)}
    ${canEditChecklist&&entry.id?`<details class="check-collaboration-edit"><summary aria-label="Edit checklist item" title="Edit checklist item">${symbol('more')}</summary>
      <form data-workspace-form="checklist-edit-form" aria-label="Edit checklist item" data-checklist-id="${esc(entry.id)}">
        <label class="field">Item<input name="title" data-mentions maxlength="500" required value="${esc(entry.label)}"></label>
        <label class="field">Assigned to<select name="assignee">${option('','Unassigned',entry.assignedTo)}${data.team.map(member=>option(member.id,member.name,entry.assignedTo)).join('')}</select></label>
        <p class="form-error" role="alert" hidden></p>
        <div class="tools"><button type="submit" class="btn primary">Save item</button>
          ${i?button('move-checklist-item','Move up','','ghost',entry.id+':up'):''}
          ${i<item[key].length-1?button('move-checklist-item','Move down','','ghost',entry.id+':down'):''}
          ${button('studio-trash-record','Delete','trash','ghost',JSON.stringify({kind:'checklist',id:Number(entry.id)}))}</div>
      </form></details>`:''}</li>`).join('')}</ul>`;
}
function checklistAttribution(entry) {
  const joined=(name,at)=>[name,localReportTime(at)].filter(Boolean).join(' · ');
  const captions=[entry.author||entry.createdAt?`Added ${joined(entry.author,entry.createdAt)}`:'',
    entry.assignedName?`Assigned to ${entry.assignedName}`:'',
    entry.done&&(entry.completedBy||entry.completedAt)?`Completed ${joined(entry.completedBy,entry.completedAt)}`:'',
    entry.editedBy||entry.editedAt?`Edited ${joined(entry.editedBy,entry.editedAt)}`:''].filter(Boolean);
  return captions.length?`<small class="dim check-attribution">${captions.map(esc).join(' · ')}</small>`:'';
}
function taskDetails(item,pending,ownRounds,editable) {
  const entryCount = item.checklist.filter(entry=>entry.done).length;
  return `<div class="task-overview">
    <div>
      <section class="detail-section"><h3>Description</h3><p>${richText(item.description || 'No description yet.')}</p></section>
      ${hasBlockers(item) ? `<section class="detail-section"><h3>${symbol('lock')} Waiting on</h3><div class="blocklist">${pending.map(dependencyReference).join('')||'<p>A prerequisite is still open.</p>'}</div></section>` : ''}
      ${ownRounds.length ? `<section class="detail-section"><h3>${symbol('loop')} Review loops</h3><div class="blocklist">${ownRounds.map(loop=>`<button type="button" data-action="loop-info" data-value="${loop.id}">${esc(task(loop.to)?.title)} · ${loop.count}/${loop.target}</button>`).join('')}</div></section>` : ''}
      ${taskRelationships(item,pending)}
      ${studioAttachments(item,editable)}
      ${effortSection(item)}
      <details class="detail-section" ${item.workflowState==='pending'?'open':''}><summary>Workflow review</summary>${studioWorkflow(item)}</details>
      ${item.collaboratorIds.length?`<section class="detail-section"><h3>${symbol('people')} Collaborators</h3>
        <p>${esc(item.collaboratorIds.map(ownerName).join(', '))}</p></section>`:''}
    </div>
    <div>
      <section class="detail-section"><div class="detail-line"><h3>Checklist</h3><small class="dim mono">${entryCount}/${item.checklist.length}</small></div>
        ${item.checklist.length ? '<div class="check-progress"><span style="width:'+entryCount/item.checklist.length*100+'%"></span></div>'+checkRows(item,'checklist',editable) : '<p>No items yet.</p>'}
        ${editable&&item.status!=='done' ? `<form class="inline-check-form" id="quick-check-form">
          <input type="text" name="label" data-mentions aria-label="New checklist item" placeholder="Add a checklist item" maxlength="160" required>
          <button type="submit" class="icon-btn" aria-label="Add checklist item" title="Add checklist item">${symbol('plus')}</button><p class="form-error" hidden role="alert"></p></form>` : ''}
      </section>
      <section class="detail-section"><h3>Definition of Done</h3><div class="dod-box">${item.dod.length ? `<p>${item.dod.map(entry=>esc(entry.label)).join('<br>')}</p>` : '<p>No criteria added.</p>'}</div></section>
    </div></div>`;
}
function markMentions(text) {
  return esc(text).replace(/(^|[\s(])(@[a-z0-9-]+)/gi,(all,before,handle) => data.team.some(member=>member.handle===handle.slice(1).toLowerCase()) ? before + `<span class="mention">${handle}</span>` : all);
}
const noteSubmissions = new Map();
const noteDraftKey = (scope,parent='') => ui.actor+'/'+scope+'/'+(parent||'');
function noteComposer(scope,parent) {
  const projectNote=scope.startsWith('project/');
  const label=parent?'Reply to '+ownerName(parent.actor):projectNote?'Add a project note':'Add a note';
  return `<form class="note-form ${parent?'reply-composer':''}" id="${projectNote?'project-note-form':'note-form'}">
    <input type="hidden" name="parentId" value="${esc(parent?.id)}">
    <label class="field">${esc(label)}<textarea name="body" data-mentions data-mention-scope="${esc(scope)}" data-note-scope="${esc(scope)}" id="${projectNote?'project-note-text':'note-text'}" placeholder="${parent?'Write your reply':'Write a note or @mention someone'}" required maxlength="1500">${esc(noteDrafts.get(noteDraftKey(scope,parent?.id)))}</textarea></label>
    <p class="form-error" role="alert" hidden></p>
    <div class="note-compose-actions">
      ${parent?button(projectNote?'cancel-project-reply':'cancel-reply','Cancel','', 'ghost'):''}
      <button type="submit" class="btn primary">${symbol('send')}${parent?'Post reply':'Post note'}</button>
    </div></form>`;
}
function noteThread(entries,{scope,replyId,focusId,canPost,canManage=()=>false}) {
  const replying=entries.find(note=>note.id===replyId);
  const projectNote=scope.startsWith('project/');
  const replyAction=projectNote?'reply-project-note':'reply-note';
  const ranked=[...entries].sort((left,right)=>Number(Boolean(right.pinnedAt))-Number(Boolean(left.pinnedAt)));
  return `<div class="task-notes">${threadNotes(ranked).map(({note,depth,parent})=>`<div class="note-thread-row ${parent?'thread-reply':''}" style="--depth:${Math.min(depth,3)}">
    <article class="note ${focusId===note.id?'focused-note':''} ${note.pinnedAt?'is-pinned':''}" data-note-id="${esc(note.id)}" tabindex="-1">
      <div class="detail-line">${avatar(person(note.actor),'small')}<strong>${esc(ownerName(note.actor))}</strong><time datetime="${esc(note.at)}">${shortTime(note.at)}</time>
        ${note.updatedAt&&note.updatedAt!==note.at?`<small title="${esc(localReportTime(note.updatedAt))}">Edited</small>`:''}
        ${note.pinnedAt?'<small class="note-pin-label">Kept at top</small>':''}</div>
      ${parent?`<small class="reply-to">${symbol('reply')} ${esc(ownerName(parent.actor))}</small>`:''}
      <div class="note-markup" dir="auto">${renderNoteMarkup(note.body,text=>richText(text,true))}</div>
      ${canPost?button(replyAction,'Reply','reply','ghost reply-button',note.id):''}
      ${canPost&&(note.actor===ui.actor||canManage())?`<details class="check-collaboration-edit"><summary>Edit note</summary>
        <form data-workspace-form="existing-note-edit" data-note-id="${esc(note.id)}" data-edit-scope="${esc(scope)}">
          <label class="field">Note<textarea data-mentions data-mention-scope="${esc(scope)}" name="body" required maxlength="${projectNote?1500:10000}">${esc(note.body)}</textarea></label>
          <p class="form-error" role="alert" hidden></p><button class="btn primary" type="submit">Save note</button>
          ${button('studio-trash-record','Delete','trash','ghost',JSON.stringify({kind:projectNote?'project-note':'comment',id:Number(note.id)}))}
        </form></details>`:''}
    </article>
    ${canPost&&replying===note?noteComposer(scope,note):''}
  </div>`).join('') || '<p class="detail-section dim">No notes yet.</p>'}
  ${canPost&&!replying?noteComposer(scope,null):''}</div>`;
}
function annotationEntry(type,id,title) {
  const route=type==='project'?studioRoute():null;
  if (route) route.delete('view');
  return `<button type="button" class="btn ghost" data-context-notes data-note-type="${type}" data-note-id="${esc(id)}"
    data-note-title="${esc(title)}" data-note-mode="pin" ${route?`data-note-route="${esc(route)}"`:''}>${symbol('pin')} Pin on page</button>`;
}
function notes(item) {
  const canPost=item.canComment&&isActiveProject(project(item.project));
  return (canPost?annotationEntry('task',item.id,item.title):'')+
    noteThread(item.notes,{scope:'task/'+item.id,replyId:ui.replyNote,focusId:ui.focusNote,canPost,canManage:isAdmin});
}
function projectNotes(flow) {
  const entries=flow.notes||[];
  return `<section class="panel project-notes" aria-label="Project notes">
    <header class="panel-head"><span class="tile-icon">${symbol('message')}</span><h2>Project notes</h2>
      ${isActiveProject(flow)?annotationEntry('project',flow.id,flow.title):''}</header>
    ${noteThread(entries,{scope:'project/'+flow.id,replyId:ui.projectReply,focusId:ui.focusProjectNote,
      canPost:isActiveProject(flow),canManage:()=>flow.canManageAccess})}</section>`;
}
function saveProjectNote(form,fields,flow) {
  if (!flow||ui.page!=='area'||ui.view!=='project-notes'||!isActiveProject(flow)) return;
  const body=fields.get('body').trim(),parentId=fields.get('parentId');
  if (!body||body.length>1500) return formError(form,'Write a note up to 1,500 characters.');
  const key=noteDraftKey('project/'+flow.id,parentId);
  let submission=noteSubmissions.get(key);
  if (!submission||submission.body!==body) {
    submission={body,id:newId()};
    noteSubmissions.set(key,submission);
  }
  return runWrite(()=>workspaceApi.projectNote(flow,body,parentId,submission.id),result=>{
    noteSubmissions.delete(key);
    const cleared=clearConfirmedNoteDraft(noteDrafts,key,body);
    if (ui.project===flow.id) {
      if (cleared&&(ui.projectReply||'')===parentId) ui.projectReply=null;
      ui.focusProjectNote=String(result.id);
    }
  },form,{
    scope:'project-note:'+flow.id,
    reconcile:false,
    apply:result=>{
      const notes=project(flow.id)?.notes;
      if (notes&&!notes.some(note=>note.id===result.note.id)) notes.push(result.note);
      return true;
    },
    renderConfirmation:()=>{
      if (ui.project!==flow.id || ui.page!=='area' || ui.view!=='project-notes') return;
      const panel=app.querySelector('.project-notes');
      const current=currentProject();
      if (!panel||!current) return render();
      panel.outerHTML=projectNotes(current);
    },
  });
}
function focusProjectNote() {
  const note=app.querySelector('.project-notes .focused-note');
  note?.scrollIntoView({block:'nearest'});note?.focus({preventScroll:true});
}
function workspaceCards() {
  return `<div class="workspace-cards">${data.areas.map(group=>`<button type="button" class="workspace-card" data-action="area" data-value="${group.id}">
    ${symbol(group.icon)}<strong>${esc(group.title)}</strong><small>${data.projects.filter(flow=>flow.area===group.id&&projectInWork(flow)).length} workflows · ${esc(ownerName(group.lead))}</small></button>`).join('')}</div>`;
}
function projectList(flows,label='Projects') {
  return `<section class="panel project-list" aria-label="${label}">
    <div class="panel-head"><h2>${label}</h2><small class="dim">${flows.length}</small></div>
    ${flows.map(flow=>{
      const items=projectTasks(flow.id);
      const done=items.filter(item=>item.status==='done').length;
      const owner=person(flow.owner);
      return `<button class="project-row" type="button" data-action="${isArchivedProject(flow)?'open-project-summary':'workflow'}" data-value="${esc(flow.id)}">
        <span class="tile-icon">${symbol('flow')}</span><span class="project-row-name"><strong>${esc(flow.title)}</strong>${flow.description?`<small>${esc(flow.description)}</small>`:''}${isArchivedProject(flow)?`<small>${esc(area(flow.area)?.title)}${flow.completions.at(-1)?.closedAt?' · '+esc(shortTime(flow.completions.at(-1).closedAt)):''}</small>`:''}</span>
        <span class="project-row-owner">${avatar(owner,'small')}${owner?esc(owner.name):'Unassigned'}</span>
        <span class="project-count">${flow.state!=='active'?projectStateChip(flow):items.length?`<span class="progress-track" aria-hidden="true"><span style="width:${done/items.length*100}%"></span></span><small>${done}/${items.length}</small>`:'<small>No tasks</small>'}</span>${symbol('chevron','project-row-icon')}
      </button>`;
    }).join('')}
  </section>`;
}
const ranked = (a,b) => timing(b).score-timing(a).score || (timing(a).days ?? Infinity)-(timing(b).days ?? Infinity) || a.title.localeCompare(b.title);
const cardCues = {
  ready:{label:'Ready / doing',icon:'play'},
  attention:{label:'Needs attention',icon:'alert'},
  overdue:{label:'Overdue',icon:'clock'},
  closed:{label:'Closed',icon:'lock'},
  done:{label:'Completed',icon:'check'}
};
function cardCue(item) {
  if (item.status==='done') return 'done';
  if (!isActiveProject(project(item.project))) return 'closed';
  if (!isOpen(item)) return 'idea';
  const {tone}=timing(item);
  if (tone==='late') return 'overdue';
  return tone==='near'||hasBlockers(item)?'attention':'ready';
}

function miniWorkflow(flow, relevant) {
  const items=projectTasks(flow.id).filter(item=>item.status!=='idea');
  const diagramItems=canvasItems(flow,items);
  const model=graphParts(flow,diagramItems);
  const completed=items.filter(item=>item.status==='done').length;
  const focused=new Set(relevant.map(item=>item.id));
  return `<button type="button" class="bento-flow" data-action="workflow" data-value="${flow.id}">
    <span class="bento-top"><span class="tile-icon">${symbol('flow')}</span><strong>${esc(flow.title)}</strong></span>
    <span class="mini-map"><svg aria-hidden="true" viewBox="0 0 ${model.width} ${model.height}">
      ${model.frames.map(({frame})=>`<rect x="${frame.x}" y="${frame.y}" width="${frame.width}" height="${frame.height}" rx="12" class="mini-frame"/>`).join('')}
      ${model.groups.map(g=>`<rect x="${g.x}" y="${g.y}" width="${g.right-g.x}" height="${g.bottom-g.y}" rx="12" class="mini-group"/>`).join('')}
      ${[...model.visEdges.values()].map(edge=>`<path d="${edge.d}" class="mini-wire"/>`).join('')}
      ${model.loops.map(loop=>`<path d="${loop.d}" class="mini-wire mini-loop"/>`).join('')}
      ${diagramItems.filter(item=>item.targetProjectId).map(item=>`<rect x="${item.x-31}" y="${item.y-19}" width="62" height="38" rx="6" class="mini-linked-project"/>`).join('')}
      ${items.map(item=>`<circle cx="${item.x}" cy="${item.y}" r="${focused.has(item.id)?29:23}" class="mini-node ${focused.has(item.id)?'focused':''} ${item.status==='doing'&&!item.owners.includes(ui.actor)?'':item.status}" style="--task-accent:${person(item.owners[0])?.color || 'var(--accent)'}"/>`).join('')}
    </svg>${diagramItems.length||flow.frames.length?'':'<span>No scheduled tasks</span>'}</span>
    <span class="bento-bottom">${completionDial(completed,items.length,completed+' of '+items.length+' tasks done')}<span>${completed}/${items.length} complete</span></span>
  </button>`;
}
function focusRow(item,context='') {
  return `<button class="focus-task" type="button" data-action="task" data-value="${esc(item.id)}">
    <span class="reference-icon cue-${cardCue(item)}">${symbol(item.icon)}</span>
    <span class="focus-task-copy"><strong>${esc(item.title)}</strong><small>${esc(project(item.project)?.title)}</small>
      ${context||''}</span>
    <span class="focus-task-meta">${statusChip(item)}${taskFinish(item)}</span>
  </button>`;
}
function focusSection(title,icon,items,empty,tone='',context=()=>'',limit=4) {
  return `<section class="panel focus-section ${tone}" aria-label="${title}">
    <header class="panel-head"><span class="tile-icon">${symbol(icon)}</span><h2>${title}</h2><small>${items.length}</small></header>
    <div class="focus-rows">${items.slice(0,limit).map(item=>focusRow(item,context(item))).join('')||`<p class="focus-empty">${empty}</p>`}
      ${items.length>limit?`<details class="focus-more"><summary>Show ${items.length-limit} more</summary>
        ${items.slice(limit).map(item=>focusRow(item,context(item))).join('')}</details>`:''}
    </div></section>`;
}
function focusView() {
  const now=today();
  const open=workingTasks().filter(isOpen);
  const owned=open.filter(item=>item.owners.includes(ui.actor));
  const mine=open.filter(involved);
  const blocked=new Map(open.map(item=>[item.id,waitingSteps(item)]));
  const actionable=owned.filter(item=>!blocked.get(item.id).length);
  const order=(a,b)=>(a.dueDate||'9999').localeCompare(b.dueDate||'9999')||(b.importance??5)-(a.importance??5)||a.title.localeCompare(b.title);
  const todayList=actionable.filter(item=>needsSchedule(item)||item.status==='doing'||item.dueDate&&item.dueDate<=now||item.startDate===now).sort(order);
  const next=actionable.filter(item=>!todayList.includes(item)).sort(order);
  const waiting=mine.filter(item=>blocked.get(item.id).length).sort(order);
  const ownIds=new Set(owned.map(item=>item.id));
  const holds=new Map();
  for (const downstream of open) {
    for (const step of blocked.get(downstream.id)) {
      if (!ownIds.has(step)) continue;
      if (!holds.has(step)) holds.set(step,[]);
      holds.get(step).push(downstream);
    }
  }
  const impact=owned.filter(item=>holds.has(item.id)).sort((a,b)=>holds.get(b.id).length-holds.get(a.id).length||order(a,b));
  const candidate=todayList[0]||next.find(item=>!item.startDate||item.startDate<=now);
  const handoffs=candidate?(holds.get(candidate.id)?.length||0):0;
  const blockersCopy=item=>{
    const visible=blockers(item),labels=visible.slice(0,2).map(step=>step.title+' · '+(step.owners.map(ownerName).join(', ')||'Unassigned'));
    if (visible.length>2) labels.push('+'+(visible.length-2)+' more');
    if (blocked.get(item.id).length>visible.length) labels.push('Restricted prerequisite');
    return `<small class="focus-context">${symbol('lock')}<span>Waiting on ${esc(labels.join(' / '))}</span></small>`;
  };
  const holdingCopy=item=>{
    const tasks=holds.get(item.id);
    const first=tasks[0];
    return `<small class="focus-context">${symbol('flow')}<span>Blocks ${esc(first.title)}${tasks.length>1?' and '+(tasks.length-1)+' more':''}</span></small>`;
  };
  return `<section class="focus-lead" aria-label="Next action">
    <span class="focus-lead-icon">${symbol(candidate?.icon||'check')}</span><div class="focus-lead-copy">
      <h2>Next action</h2>
      ${candidate?`<strong>${esc(candidate.title)}</strong><p>${esc(project(candidate.project)?.title)} · ${candidate.status==='doing'?'In progress':'Ready to start'}</p>
        <div class="focus-lead-signals">${needsSchedule(candidate)?'':taskFinish(candidate)}
          ${handoffs?`<span>${symbol('flow')} ${handoffs} ${handoffs===1?'task':'tasks'} waiting on this</span>`:''}</div>`:
        `<strong>${waiting.length?'Your work is waiting on prerequisites':'Nothing ready to start right now'}</strong>`}
    </div>
    ${candidate?button('task',candidate.status==='doing'?'Continue task':'Open task','', 'focus-lead-action',candidate.id):''}
  </section>
  <div class="focus-grid">
    ${focusSection('Today','timeline',todayList,'No active or due tasks.','focus-today')}
    ${focusSection('Next','play',next,'No upcoming tasks are ready.')}
    ${focusSection('Waiting','lock',waiting,'No work is waiting on prerequisites.','focus-waiting',blockersCopy)}
    ${focusSection('Blocked by your work','flow',impact,'No tasks are waiting on you.','focus-impact',holdingCopy)}
  </div>`;
}
function agendaStrip13(actor){
 const week=meetingsInWindow(data,today(),dayAt(dayIndex(today())+6)).filter(m=>meetingParticipant(m,actor)&&!m.completedAt&&!m.google?.cancelled&&meetingStart(m)+(meetingDuration(m)||30)*60000>Date.now()).sort((a,b)=>meetingStart(a)-meetingStart(b));
 if(!week.length)return '';
 return `<details class="week13 panel"><summary>${symbol('people')}<b>Next 7 days · ${week.length} meetings</b><span>${esc(week[0].title)}</span><small>${esc(meetingWhen(week[0]))}</small>${symbol('down')}</summary>${week.map(m=>button('my-work-meeting-agenda',asDate(m.date)+' · '+m.time+'  '+m.title,'calendar','ghost lens-link',m.id)).join('')}</details>`
}
function meetingDuration(meeting) {
  const minutes=time=>{const [hour,minute]=String(time||'').split(':').map(Number);return hour*60+minute;};
  return minutes(meeting.end)-minutes(meeting.time);
}
const tones=['#42bbde','#f1ad46','#f07188','#4ccba0','#af98f1','#6596f3','#dc799e'];
const average=(a,b)=>b?Math.round(a/b*100):0;
function metricRow(list){return `<div class="metrics12">${list.map(([l,v])=>`<div><small>${l}</small><b>${v}</b></div>`).join('')}</div>`}
function tabs12(act,opts,val){return `<div class="tabs12">${opts.map(([id,l])=>button(act,l,'',String(id)===String(val)?'primary':'ghost',id)).join('')}</div>`}
function card13(t){
 const waiting=hasBlockers(t),late=t.dueDate&&t.dueDate<today();
 return `<button class="mini13" data-action="task" data-value="${esc(t.id)}" style="--ink:${waiting?tones[1]:late?tones[2]:t.status==='doing'?tones[0]:tones[3]}"><strong>${esc(t.title)}</strong><small>${esc(project(t.project)?.title||'Standalone')} · ${t.dueDate?asDate(t.dueDate):'Undated'}</small></button>`
}
function period13(){return tabs12('span13',[[7,'Week'],[30,'Month'],[90,'3 months'],[365,'Year']],ui.span13||7)}
function trend13(events,label){
 const n=ui.span13||7,start=dayIndex(today())-n+1,step=Math.ceil(n/12),bins=Array.from({length:Math.ceil(n/step)},(_,i)=>{
 const l=start+i*step,r=Math.min(l+step-1,start+n-1);
 return {label:asDate(dayAt(l))+(l===r?'':' – '+asDate(dayAt(r))),list:events.filter(e=>e.date>=dayAt(l)&&e.date<=dayAt(r))}});
 const peak=Math.max(1,...bins.map(x=>x.list.length));
 return `<section><h3>${label}</h3><div class="trend12">${bins.map(x=>`<button title="${x.label}" data-action="breakdown" data-value="${esc(JSON.stringify([x.label,x.list.map(e=>e.id)]))}"><small>${x.list.length}</small><i style="height:${x.list.length/peak*80}%"></i></button>`).join('')}</div><header><small>${asDate(dayAt(start))}</small><small>${asDate(today())}</small></header></section>`
}
function mix13(tasks,by,name){
 const sets=[...tasks.reduce((groups,t)=>{const key=by(t);if(!groups.has(key))groups.set(key,[]);groups.get(key).push(t);return groups},new Map())].sort((a,b)=>b[1].length-a[1].length);
 return `<section><h3>${name}</h3><div class="list13">${sets.map(([k,ts],i)=>`<button class="range12" data-action="breakdown" data-value="${esc(JSON.stringify([k,ts.map(t=>t.id)]))}"><span>${esc(k)}</span><i><i style="background:${tones[i%7]};width:${100*ts.length/sets[0][1].length}%"></i></i><b>${ts.length}</b></button>`).join('')||'<small>No tasks in this period.</small>'}</div></section>`
}
const done13=ts=>ts.filter(t=>!t.cloneDone&&t.status==='done'&&t.completedAt&&today(t.completedAt)<=today()&&dayIndex(today(t.completedAt))>dayIndex(today())-(ui.span13||7));
function mine13(){
 const ts=workingTasks().filter(t=>t.owners.includes(ui.actor)&&isOpen(t)).sort((a,b)=>(a.dueDate||'9999').localeCompare(b.dueDate||'9999')||ranked(a,b)),ready=ts.filter(t=>!hasBlockers(t)),late=ready.filter(t=>t.dueDate&&t.dueDate<today());
 const high=t=>['p0','p1'].includes(t.priority),soon=t=>t.dueDate&&dayIndex(t.dueDate)<=dayIndex(today())+2;
 if(ui.myView==='plan'){
 const groups=[['Do first',ready.filter(t=>soon(t)&&high(t))],['Schedule',ready.filter(t=>!soon(t)&&high(t))],['Due soon',ready.filter(t=>soon(t)&&!high(t))],['Later',ready.filter(t=>!soon(t)&&!high(t))]];
 return `<section class="lab12 panel"><header><h2>Priority matrix</h2><small>Actionable tasks · Due soon includes overdue and the next two days</small></header><div class="matrix13">${groups.map(([l,rows],i)=>`<section style="--ink:${tones[[2,0,1,3][i]]}"><header><b>${l} · ${rows.length}</b><small>${i<2?'High priority':'Normal or low'}</small></header><div class="list13">${rows.map(card13).join('')||'<small>Clear</small>'}</div></section>`).join('')}</div>
 <details><summary>Waiting on others or blocked · ${ts.length-ready.length}</summary>${ts.filter(hasBlockers).map(card13).join('')}</details></section>`
 }
 const done=done13(data.tasks.filter(t=>canSeeTask(t)&&t.owners.includes(ui.actor))),dated=done.filter(t=>t.dueDate),rate=average(dated.filter(t=>today(t.completedAt)<=t.dueDate).length,dated.length);
 return `<section class="lab12 panel"><header><h2>My progress</h2>${period13()}</header>${metricRow([['Completed',done.length],['On time',dated.length?rate+'%':'—'],['Ready now',ready.length],['Overdue · ready',late.length],['Blocked',ts.length-ready.length]])}
 <div class="pair12">${trend13(done.map(t=>({id:t.id,date:today(t.completedAt)})),'Completed by date')}${mix13(done,t=>project(t.project)?.title||'Standalone','Completed by project')}</div><small>Completed work includes archived projects. Open counts show today’s queue.</small></section>
 <section class="lab12 panel"><div class="pair12">${mix13(ts,t=>area(project(t.project)?.area)?.title||'Standalone','Open by work area')}${mix13(ts,t=>hasBlockers(t)?'Blocked':!t.dueDate?'Undated':t.dueDate<today()?'Overdue':soon(t)?'Due soon':'Later','Estimated deadline outlook')}</div></section>`
}
function phase16(t){return t.status==='done'?'Done':hasBlockers(t)?'Blocked':t.status==='doing'?'In progress':t.status==='idea'?'Inbox':'To do'}
function areas16(){
 const order=['To do','In progress','Inbox','Blocked','Done'],mode=ui.sort16||'Status';
 const group=new Map(),filter=ui.filter16||'All tasks';
 for(const t of workingTasks().filter(t=>t.owners.includes(ui.actor))){
 const p=project(t.project),a=area(p?.area)?.title||'Personal work',s=phase16(t);
 if(filter==='Open'&&s==='Done'||filter!=='All tasks'&&filter!=='Open'&&filter!==s)continue;
 if(!group.has(a))group.set(a,[]);group.get(a).push(t)
 }
 const cmp=(a,b)=>{const d=(a.dueDate||'9999').localeCompare(b.dueDate||'9999'),s=order.indexOf(phase16(a))-order.indexOf(phase16(b));return (mode==='Estimated deadline'?d:mode==='Priority'?a.priority.localeCompare(b.priority):s)||s||d};
 return `<div class="line15 work16"><input type="search" id="areaQ16" placeholder="Find tasks, projects or work areas" aria-label="Find work"><label>Show <select id="filter16">${['All tasks','Open',...order].map(k=>option(k,k,filter)).join('')}</select></label><label>Sort by <select id="sort16">${['Status','Estimated deadline','Priority'].map(k=>option(k,k,mode)).join('')}</select></label></div>
 <div class="areas16">${[...group].sort((a,b)=>b[1].length-a[1].length).map(([name,ts])=>`<section><header><strong>${esc(name)}</strong><small>${ts.length}</small></header>${ts.sort(cmp).map(t=>`<article data-my-work-task="${esc(t.id)}" class="my-work-card unit16" data-phase="${phase16(t)}"><small>${esc(project(t.project)?.title||'Personal')}</small><button data-action="task" data-value="${esc(t.id)}" class="my-work-title">${esc(t.title)}</button><footer><span>${phase16(t)}</span>${t.dueDate?asDate(t.dueDate):'No estimated deadline'}</footer></article>`).join('')}</section>`).join('')||'No tasks in this filter.'}</div><p hidden id="no16">No matching work.</p>`
}
app.addEventListener('input',e=>{if(e.target.id!=='areaQ16')return;
 const term=e.target.value.toLowerCase();let total=0;
 for(const lane of app.querySelectorAll('.areas16 section')){
 let n=0;for(const c of lane.querySelectorAll('article')){c.hidden=!(lane.querySelector('strong').innerText+c.textContent).toLowerCase().includes(term);if(!c.hidden)n++}
 lane.querySelector('header small').textContent=n;lane.hidden=!n;total+=n
 }app.querySelector('#no16').hidden=!!total
});
function focus15(){
 const list=workingTasks().filter(t=>isOpen(t)&&t.owners.includes(ui.actor)&&!hasBlockers(t)).sort((a,b)=>(a.dueDate||'9999').localeCompare(b.dueDate||'9999'));
 const t=list.find(x=>x.id===ui.focus15)||list[0];if(!t)return `<section class="panel studio15">No ready tasks assigned to you. ${button('my-view','Back to board','board','ghost','board')}</section>`;
 if(ui.focus15!==t.id){ui.focus15=t.id;resetSession()}
 const next=list.find(x=>x!==t);
 return `<section class="panel studio15"><div class="line15"><small>FOCUS SESSION</small>${button('isolate15',ui.isolate15?'Exit focus':'Hide distractions','layout','ghost')}</div>
 <select id="focusPick15" aria-label="Choose task">${list.map(x=>option(x.id,x.title,t.id)).join('')}</select>
 <h2>${esc(t.title)}</h2><p>${esc(t.description||project(t.project)?.title||'')}</p>
 <div class="session22"><span>${symbol('clock')} Estimated deadline · <b>${t.dueDate?asDate(t.dueDate,true):'Unscheduled'}</b></span><label>Session <input type="number" id="minutes22" min="1" max="480" step="1" aria-label="Focus minutes" value="${duration22()/60}"> min</label></div><div class="clock15"><strong id="clock15"></strong>${button('timer15',ui.until15?'Pause':'Start','play','primary')}${button('reset15','Reset','loop','ghost')}</div>
 <div class="line15">${button('task','Checklist & DoD','check','ghost',t.id)}${button('focusDetail15','Files & links','link','ghost',t.id)}${button('focusNotes15','Notes','message','ghost',t.id)}${canChange(t)&&!taskMoveError(t,'done')?button('finish15','Mark done','check','primary',t.id):''}</div>
 ${(t.workflowChecklist||[]).map(x=>`<p>${x.is_completed?'✓':'○'} ${esc(x.title||x.label||'')}</p>`).join('')}
 ${next?button('next15','Next · '+next.title,'chevron','ghost',next.id):''}
</section>`
}

function duration22() {
  let minutes;
  try { minutes=Number(localStorage.getItem('gq-focus-minutes:'+ui.actor)); } catch {}
  return (Number.isInteger(minutes)&&minutes>0&&minutes<=480?minutes:25)*60;
}
function resetSession() {
  ui.until15=null;
  ui.seconds15=duration22();
}
let focusInterval;
function tickFocus() {
  const clock=app.querySelector('#clock15');
  if (!clock) return clearInterval(focusInterval);
  const remaining=ui.until15?Math.max(0,Math.ceil((ui.until15-Date.now())/1000)):ui.seconds15;
  clock.textContent=String(Math.floor(remaining/60)).padStart(2,'0')+':'+String(remaining%60).padStart(2,'0');
  if (ui.until15&&!remaining) {
    resetSession();
    clearInterval(focusInterval);
    announce('Focus session complete.');
    render();
  }
}
function selectFocus(id) {
  ui.focus15=id;
  ui.myView='focus';
  ui.myWork.peer=null;
  resetSession();
  render();
}
function myWork() {
  const date=asDate(today(),true);
  const dateChip=`<time class="date-chip" datetime="${today()}" title="Workspace time · Tehran">${symbol('timeline')}${date}</time>`;
  const views=`<div class="views my-work-views" role="tablist" aria-label="My work views">${tab('my-view','board','Board','board',ui.myView)}${tab('my-view','areas16','Work areas','layout',ui.myView)}${tab('my-view','plan','Plan','timeline',ui.myView)}${tab('my-view','insights','Insights','layout',ui.myView)}${tab('my-view','focus','Focus','target',ui.myView)}${tab('my-view','tasks','List','checklist',ui.myView)}${tab('my-view','calendar','Calendar','timeline',ui.myView)}${tab('my-view','showroom','Showroom','layout',ui.myView)}</div>`;
  const peer=isAdmin()&&ui.myView==='board'?ui.myWork.peer:null;
  const heading=hero('Personal workspace','My work','',`<div class="personal23">
 <button type="button" class="btn ghost" title="My checklist" aria-label="My checklist" data-action="personal-checklist">${symbol('checklist')}<span>My checklist</span></button>
 <button type="button" class="btn ghost" title="My notes" aria-label="My notes" data-context-notes data-note-type="personal" data-note-id="${esc(ui.actor)}" data-note-title="My private notes">${symbol('journal')}<span>My notes</span></button></div>`+dateChip)+views+
    (ui.myView==='board'?agendaStrip13(peer?.id||ui.actor):'');
  if(ui.myView==='areas16')return heading+areas16();if(['insights','plan'].includes(ui.myView))return heading+mine13();
  if (ui.myView==='focus') return heading+focus15()+(ui.isolate15?'':focusView());
  if (ui.myView==='board') return heading+personalWork.page();
  if (ui.myView==='calendar') return heading+calendar.page(ui.calendars.mine,'mine');
  if (ui.myView==='showroom') return heading+showroomPage();
  const own = workingTasks().filter(item=>item.owners.includes(ui.actor));
  const included = workingTasks().filter(item=>involved(item)&&!item.owners.includes(ui.actor));
  const relevant = ui.own==='all'?[...own,...included]:ui.own==='assigned'?own:included;
  const projects=data.projects.filter(projectInWork).filter(flow=>[...own,...included].some(item=>item.project===flow.id)||flow.owner===ui.actor);
  const selected = relevant.filter(item=>(!ui.myProject||item.project===ui.myProject)&&inPeriod(item,ui.periods.mine)).sort(ranked);
  const flows=projects.filter(flow=>(!ui.myProject||flow.id===ui.myProject)&&(selected.some(item=>item.project===flow.id)||flow.owner===ui.actor&&ui.own==='all'));
  return heading+`<div class="views my-work-filters" role="tablist" aria-label="My work filters">${tab('own','all',`All work (${own.length+included.length})`,'board',ui.own)}${tab('own','assigned',`Assigned (${own.length})`,'user',ui.own)}${tab('own','involved',`Involved (${included.length})`,'people',ui.own)}</div>
    <div class="my-work-filter">${projects.length>1?adminSelect('my-project-filter','Filter My work by project',[['','All projects'],...projects.map(flow=>[flow.id,flow.title])],ui.myProject,false):''}${periodFilter('mine')}</div>
    ${taskTable(selected,true)}
    ${flows.length?`<section class="work-card-section"><h2>${symbol('flow')} Workflows</h2><div class="work-card-grid">${flows.map(flow=>miniWorkflow(flow,selected.filter(item=>item.project===flow.id))).join('')}</div></section>`:''}`;
}
const inboxReasons = {
  'personal-reminder':['clock','Reminder'],
  'task-nudge':['clock','Sent a task reminder'],
  'context-note':['message','Added contextual feedback'],
  'studio.checklist':['check','Sent a checklist update'],
  mention:['message','Mentioned you'],
  'owned-note':['message','Added a note to your task'],
  'project-note':['message','Added a note to your project'],
  reply:['reply','Replied to your note'],
  assigned:['user','Assigned you a task'],
  done:['check','Completed your task'],
  'idea-referral':['light','Sent you an idea'],
  'idea-accepted':['check','Brought your idea into a work area']
};
const inboxKinds = {assigned:'Assigned',ready:'Ready to start',done:'Completed',notes:'Notes & mentions',
  reminders:'Reminders',projects:'Projects',okr:'OKRs',ideas:'Ideas',dm:'Messages',other:'Other'};
function notificationCategory({reason='',text=''}) {
  if (['task.created','task.contributor_assigned'].includes(reason)||(reason==='task.updated'&&text==='Task reassigned')) return 'assigned';
  if (reason==='task.comment_added') return 'notes';
  if (reason==='task.moved'&&text==='Task completed') return 'done';
  if (systemReminderTypes[reason] || reason.includes('reminder') || reason==='task-nudge') return 'reminders';
  if (reason.startsWith('idea-')) return 'ideas';
  if (/note|mention|reply/.test(reason)) return 'notes';
  return ({'task.assigned':'assigned','task.completed':'done','task.ready':'ready',wrap:'projects','okr-review':'okr'})[reason]
    || (Object.hasOwn(inboxKinds,reason)?reason:'other');
}
const inboxBadgeCategories=()=>new Set(data.inboxPreferences.badge_categories??Object.keys(inboxKinds));
function matchesCategory(event,key) {
  const category=notificationCategory(event);
  if(category===key)return true;
  if(key!=='ready'||category!=='assigned')return false;
  const item=task(event.task);
  return Boolean(item&&item.owners.includes(ui.actor)&&item.canonicalStatus==='ready'&&isOpen(item)&&!hasBlockers(item));
}
function badgeCount(categories=inboxBadgeCategories()) {
  return inboxEvents().filter(event=>!event.read&&[...categories].some(key=>matchesCategory(event,key))).length;
}
const isSavedNotice=event=>data.inboxPreferences.saved_ids?.includes(Number(event.id));
function saveInboxPreferences(update,form) {
  const inbox={saved_ids:data.inboxPreferences.saved_ids||[],badge_categories:[...inboxBadgeCategories()],...update};
  return runWrite(()=>workspaceApi.inboxPreferences(inbox),result=>{
    data.inboxPreferences=result.inbox;
    if(form&&dialog.contains(form)) dialog.close();
  },form,{scope:'inbox-preferences'});
}
function toggleInboxSaved(id) {
  const ids=new Set(data.inboxPreferences.saved_ids);
  if(!ids.delete(Number(id))) ids.add(Number(id));
  return saveInboxPreferences({saved_ids:[...ids]});
}
function inboxBadgeDialog() {
  const selected=inboxBadgeCategories();
  formDialog('Sidebar badge','inbox-badge-form',Object.entries(inboxKinds).map(([key,label])=>
    `<label class="field"><input type="checkbox" name="category" value="${key}" ${selected.has(key)?'checked':''}>${label}</label>`).join('')+
    '<output aria-live="polite"></output>','Save');
  const form=dialog.querySelector('form');
  const preview=()=>form.querySelector('output').value=badgeCount(new Set(new FormData(form).getAll('category')))+' unread';
  form.addEventListener('change',preview);preview();
}

// Saturday-first half-hour cells, in the member's own IANA time zone.
const week20=['Sat','Sun','Mon','Tue','Wed','Thu','Fri'];
const labels20={A:'Available',M:'Maybe',B:'Busy',U:'Unspecified',E:'Meeting'};
const acceptedZones=new Map();
function zone20(m){
 const name=m?.timeZone||'Asia/Tehran';
 if(!acceptedZones.has(name)){
   try{new Intl.DateTimeFormat('en',{timeZone:name});acceptedZones.set(name,name);}
   catch{acceptedZones.set(name,'Asia/Tehran');}
 }
 return acceptedZones.get(name);
}
const zones19=[...new Set(['Asia/Tehran','UTC',...(Intl.supportedValuesOf?.('timeZone')||[])])];
const schedules=new WeakMap();
function slots20(m) {
  const schedule=m.availability;
  if(!schedule)return 'U'.repeat(336);
  if(schedule.slots)return schedule.slots;
  if(!schedules.has(schedule)){
    const slots=Array(336).fill('U');
    const minutes=value=>Number(value.slice(0,2))*60+Number(value.slice(3));
    for(let i=0;i<7;i++){
      const row=schedule[(i+6)%7];
      if(!row?.start||!row.end)continue;
      const start=minutes(row.start),end=minutes(row.end);
      const code={available:'A',maybe:'M',busy:'B'}[row.status]||'U';
      for(let j=0;j<48;j++){
        const included=code==='B'?j*30<end&&j*30+30>start:j*30>=start&&j*30+30<=end;
        if(included)slots[48*i+j]=code;
      }
    }
    schedules.set(schedule,slots.join(''));
  }
  return schedules.get(schedule);
}
const tag20=m=>`<div class="tag20">${avatar(m)}<span><b>${esc(m.name)}</b><small>${esc(zone20(m))}</small></span></div>`;
const clock19=z=>local20(Date.now(),z).time;
let cache21={};
function meetings21(start,end){
 const from=dayAt(Math.floor(start/86400000)-2),to=dayAt(Math.ceil(end/86400000)+2);
 if(cache21.a!==data.meetings||cache21.b!==data.meetingSeries||cache21.from>from||cache21.to<to){
 const lo=dayAt(dayIndex(from)-10),hi=dayAt(dayIndex(to)+14);
 cache21={a:data.meetings,b:data.meetingSeries,from:lo,to:hi,list:meetingsInWindow(data,lo,hi).filter(m=>!m.completedAt&&!m.google?.cancelled).map(m=>{
 const t=meetingStart(m),dur=Number(m.durationMinutes)||meetingDuration(m);
 return {m,t,end:t+(dur>0?dur:30)*minute20}
 }).filter(x=>Number.isFinite(x.t)).sort((a,b)=>a.t-b.t)}
 }
 return cache21.list.filter(x=>x.t<end&&x.end>start)
}
function busy21(m,start,end){
 return meetings21(start,end).filter(x=>meetingParticipant(x.m,m.id))
}
function personalWeek21(m){
 const z=zone20(m),now=local20(Date.now(),z),date=ui.page==='availability'&&ui.date20?ui.date20:now.d;
 const first=dayIndex(date)-local20(start20(date,z),z).day;
 const rows=busy21(m,start20(dayAt(first),z),start20(dayAt(first+7),z));
 const hits=new Map();
 for(const x of rows){
 for(let time=x.t;time<x.end;){
 const a=local20(time,z),day=dayIndex(a.d)-first,n=day*48+Math.floor(a.min/30);
 if(day>=0&&day<7)hits.set(n,[...(hits.get(n)||[]),x.m.title]);
 time+=Math.max(1,30-a.min%30)*minute20-time%minute20
 }}
 return {first,hits,html:`<div class="when21"><span>${asDate(dayAt(first))} – ${asDate(dayAt(first+6))}</span><b>Now · <span data-clock19="${z}">${clock19(z)}</span></b></div>`,list:rows.length?`<div class="events21">${rows.map(x=>{const a=local20(x.t,z),b=local20(x.end,z);return `<div><i></i><span>${esc(x.m.title)}<small>${String(x.m.owner)===String(m.id)?'Organizer':'Participant'}</small></span><b>${week20[a.day]} · ${a.time}–${b.time}</b></div>`}).join('')}</div>`:''}
}
const formatters20=new Map(),minute20=60000;
function local20(ms,z){
 if(!formatters20.has(z))formatters20.set(z,new Intl.DateTimeFormat('sv-SE',{timeZone:z,year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}));
 const str=formatters20.get(z).format(ms),d=str.slice(0,10),time=str.slice(-5),min=+time.slice(0,2)*60+ +time.slice(-2);
 return {d,time,min,day:(new Date(d+'T12:00Z').getUTCDay()+1)%7}
}
function start20(d,z){
 const t=Date.parse(d+'T00:00Z');let x=t;
 for(let i=0;i<4;i++){const a=local20(x,z);x+=((dayIndex(d)-dayIndex(a.d))*1440-a.min)*minute20}
 return x
}
const at20=(m,ms=Date.now(),check=true)=>{if(check&&busy21(m,ms,ms+1).length)return 'E';const a=local20(ms,zone20(m));return slots20(m)[a.day*48+Math.floor(a.min/30)]||'U'};
const status20=m=>labels20[at20(m)];
const time20=n=>String(Math.floor(n/60)).padStart(2,'0')+':'+String(n%60).padStart(2,'0');
const dot20=m=>`<span class="dot20" data-member20="${m.id}" data-s20="${at20(m)}"><i></i>${status20(m)}</span>`;
function refresh20(){
 for(const m of data.team){
 const v=at20(m);
 document.querySelectorAll('[data-member20="'+m.id+'"]').forEach(el=>{el.dataset.s20=v;el.innerHTML='<i></i>'+labels20[v];if(el.classList.contains('state19'))el.dataset.state=labels20[v]});
 document.querySelectorAll('[data-profile20="'+m.id+'"]').forEach(el=>{el.dataset.presence=labels20[v];el.title=m.name+' · '+labels20[v]+' · View profile'});
 }
}
function updateNow21(){
 const now=Date.now();
 for(const node of document.querySelectorAll('[data-time21]')){
 const f=(now-Number(node.dataset.time21))/(Number(node.dataset.until21)-Number(node.dataset.time21));node.hidden=f<0||f>=1;node.style.left=(100*f)+'%'
 }
 for(const g of document.querySelectorAll('[data-week21]')){
 const a=local20(now,g.dataset.zone21),n=(dayIndex(a.d)-Number(g.dataset.week21))*48+Math.floor(a.min/30);
 g.querySelectorAll('.now20').forEach(e=>e.classList.remove('now20'));g.querySelector('[data-n21="'+n+'"]')?.classList.add('now20')
 }
}
const legend20=()=>`<div class="legend20">${Object.entries(labels20).map(([v,n])=>`<button type="button" class="dot20" data-s20="${v}" aria-label="Highlight ${n}"><i></i>${n}</button>`).join('')}</div>`;
function personal20(m,editing=false){
 const z=zone20(m),s=editing?draft20:slots20(m),now=local20(Date.now(),z),h=s.split('A').length-1;
 const first=0,wk=personalWeek21(m);
 return `<section class="week20"><header><div><h3>Weekly availability</h3><small>${esc(z)} · ${h/2}h available per week</small></div>${!editing&&m.id===ui.actor?button('edit20','Edit schedule','edit','ghost'):''}</header>
 ${editing?`<p>Pick a status, then click or drag across half-hour slots. Your schedule repeats each week.</p><div class="brush20">${Object.entries(labels20).filter(([k])=>k!=="E").map(([k,v])=>`<button type="button" class="btn ghost dot20" data-s20="${k}" data-brush20="${k}" aria-pressed="${brush20===k}"><i></i>${v}</button>`).join('')}</div>`:legend20()}
 ${wk.html}<div class="scroll20"><div data-week21="${wk.first}" data-zone21="${z}" class="matrix20 ${editing?'editing20':''}" style="--cells:${48-first}"><div></div>${Array.from({length:(48-first)/4},(_,i)=>`<small style="grid-column:span 4">${time20(first*30+i*120).slice(0,2)}</small>`).join('')}
 ${week20.map((d,i)=>`<b class="${i===now.day?'today20':''}">${d}</b>`+Array.from({length:48-first},(_,j)=>{
 const n=48*i+j+first,v=s[n],meet=wk.hits.get(n),attrs=`data-n21="${n}" ${meet?'data-meeting21="yes"':''}`,label=d+' '+time20((j+first)*30)+' – '+time20((j+first+1)*30)+' · '+labels20[v]+(meet?' · Meeting · '+esc(meet.join(', ')):'');
 return editing?`<button type="button" ${attrs} data-cell20="${n}" data-s20="${v}" title="${label}" aria-label="${label}"></button>`:`<span ${attrs} data-s20="${v}" title="${label}"></span>`
 }).join('')).join('')}</div></div>${wk.list}</section>`
}
let brush20='A',draft20='',paint20=false;
function edit20(){
 if(dialog.open)dialog.close();
 draft20=slots20(currentActor());brush20='A';
 formDialog('My availability','schedule20',personal20(currentActor(),true)+`<div class="row20"><small>${zone20(currentActor())} · 30 min per cell</small></div>`,'Save schedule');timeBand20(Math.floor(local20(Date.now(),zone20(currentActor())).min/480)*16);updateNow21()
}
function paintCell20(b){
 const i=+b.dataset.cell20;
 draft20=draft20.slice(0,i)+brush20+draft20.slice(i+1);b.dataset.s20=brush20;b.title=b.title.split(' · ').map((v,i)=>i===1?labels20[brush20]:v).join(' · ');b.setAttribute('aria-label',b.title);
 dialog.querySelector('.week20 header small').textContent=zone20(currentActor())+' · '+(draft20.split('A').length-1)/2+'h available per week'
}
document.addEventListener('pointerdown',e=>{const b=e.target.closest('[data-cell20]');if(!b||e.button)return;paint20=true;paintCell20(b)});
document.addEventListener('pointermove',e=>{if(paint20&&e.buttons){const b=document.elementFromPoint(e.clientX,e.clientY)?.closest('[data-cell20]');if(b)paintCell20(b)}});
for(const k of ['pointerup','pointercancel','blur'])window.addEventListener(k,()=>paint20=false);
document.addEventListener('click',e=>{
 const b=e.target.closest('[data-brush20]');if(b){brush20=b.dataset.brush20;dialog.querySelectorAll('[data-brush20]').forEach(x=>x.setAttribute('aria-pressed',String(x===b)))}
 if(!e.detail&&e.target.matches('[data-cell20]'))paintCell20(e.target)
});
function bands20(list){
 const bins=[];list.forEach((v,i)=>{if(v===bins.at(-1)?.v)bins.at(-1).end=i+1;else bins.push({v,start:i,end:i+1})});return bins
}
function availabilityPage(){
 cache21={};
 const team=data.team.filter(p=>!isMeetingServiceAccount(p)),z=ui.zone20||zone20(currentActor()),now=Date.now(),here=local20(now,z),d=ui.date20||here.d;
 const picked=team.filter(m=>!ui.picks20||ui.picks20.includes(m.id)||m.id===ui.actor),week=dayIndex(d)-local20(start20(d,z),z).day;
 const span=(day)=>{
 const t=start20(day,z),end=start20(dayAt(dayIndex(day)+1),z),step=15*minute20,n=Math.round((end-t)/step),points=Array.from({length:n},(_,i)=>t+i*step);
 const rows=team.map(m=>{const events=busy21(m,t,end);return {m,events,values:points.map(p=>events.some(x=>x.t<p+step&&x.end>p)?'E':at20(m,p,false))}});
 const selected=rows.filter(r=>picked.includes(r.m));
 const common=points.map((_,i)=>!selected.length?'U':selected.every(r=>r.values[i]==='A')?'A':selected.every(r=>'AM'.includes(r.values[i]))?'M':'U');
 return {t,end,rows,n,step,points,common}
 };
 const day=span(d);
 const slots=Array.from({length:7},(_,i)=>i?span(dayAt(dayIndex(d)+i)):day).flatMap(a=>bands20(a.common).map(b=>({...b,from:a.t+b.start*a.step,to:a.t+b.end*a.step}))).map(b=>({...b,from:Math.max(b.from,Math.ceil(now/(15*minute20))*15*minute20)})).filter(b=>b.to>now&&b.to-b.from>=30*minute20&&(b.v==='A'||ui.maybe20&&b.v==='M'));
 function track(values,events=[]){
 const t=i=>i===day.n?'24:00':local20(day.points[i],z).time;
 return `<div class="track20">${bands20(values).map(b=>`<span data-s20="${b.v}" style="width:${(b.end-b.start)/day.n*100}%" title="${t(b.start)} – ${t(b.end)} · ${labels20[b.v]}${b.v==='E'?' · '+esc(events.filter(x=>x.t<day.t+b.end*day.step&&x.end>day.t+b.start*day.step).map(x=>x.m.title).join(', ')):''}">${b.end-b.start>=13&&b.v!=='U'?labels20[b.v]:''}</span>`).join('')}<i data-time21="${day.t}" data-until21="${day.end}" hidden></i></div>`
 }
 return `<div class="av20"><header class="top19"><div><h1>Team availability</h1></div><div><select id="zone20" aria-label="View time zone">${[...new Set([z,...zones19])].map(k=>option(k,k.replaceAll('_',' '),z)).join('')}</select>${button('edit20','My schedule','edit','primary')}</div></header>
 <section class="panel map20"><header class="row20"><div class="tools20">${iconButton('date20','Previous week','left',dayAt(week-7))}<strong>${asDate(dayAt(week))} – ${asDate(dayAt(week+6),true)}</strong>${iconButton('date20','Next week','chevron',dayAt(week+7))}${button('date20','Today','','ghost',here.d)}</div>${legend20()}</header>
 <div class="days20">${week20.map((v,i)=>{const date=dayAt(week+i);return `<button type="button" aria-pressed="${date===d}" data-action="date20" data-value="${date}">${v}<b>${Number(date.slice(-2))}</b></button>`}).join('')}</div>
 <div class="scroll20"><div class="ruler20"><span>Now · <b data-clock19="${z}">${clock19(z)}</b></span><div class="ticks20">${day.points.map((ms,i)=>{const a=local20(ms,z);return a.min%180===0?`<small style="left:${i/day.n*100}%">${a.time}</small>`:''}).join('')}</div>
 ${day.rows.map(({m,values,events})=>`<div class="member20">${tag20(m)}<div>${dot20(m)}<small data-clock19="${zone20(m)}">${clock19(zone20(m))}</small></div></div>${track(values,events)}`).join('')}
 <strong>${picked.length} selected · overlap</strong>${track(day.common)}</div></div>
 <div class="session21">${[...new Set(day.rows.flatMap(r=>r.events))].sort((a,b)=>a.t-b.t).map(x=>`<button type="button" data-action="open-meeting" data-value="${esc(x.m.id)}">${symbol('people')}<b>${local20(x.t,z).time}–${local20(x.end,z).time}</b> ${esc(x.m.title)}<small>${esc(team.filter(m=>meetingParticipant(x.m,m.id)).map(m=>m.name.replace('Dr. ','').split(' ')[0]).join(' · '))}</small></button>`).join('')}</div><small>Bars use ${esc(z)}. Status and local clocks show now. Meetings and unspecified hours are excluded from shared time.</small></section>
 <section class="panel sync20"><header class="row20"><h2>Find shared time</h2><label><input id="maybe20" type="checkbox" ${ui.maybe20?'checked':''}> Include Maybe</label></header>
 <div class="picks20">${team.map(m=>`<button type="button" data-action="pick20" data-value="${m.id}" ${m.id===ui.actor?'disabled title="Organizer"':''} aria-pressed="${picked.includes(m)}">${avatar(m,'small')}${esc(m.name.replace('Dr. ','').split(' ')[0])}${picked.includes(m)?symbol('check'):''}</button>`).join('')}</div>
 <p>Upcoming windows of 30 minutes or more over seven days from ${asDate(d)} · ${esc(z)}</p>
 <div class="windows20">${slots.map(b=>{const a=local20(b.from,z),end=local20(b.to,z);return `<button type="button" class="window20" data-action="book20" data-value="${b.from}|${b.to}|${picked.map(m=>m.id).join(',')}"><small>${week20[a.day]} · ${asDate(a.d)}</small><b>${a.time} – ${end.time}${a.d!==end.d?' +1':''}</b><span class="dot20" data-s20="${b.v}"><i></i>${b.v==='A'?'Confirmed':'Maybe'}</span><small>Plan meeting ↗</small></button>`}).join('')||'<p>No matching time. Try fewer members or include Maybe.</p>'}</div></section>
 <div class="teamGrid20">${team.map(m=>`<section class="panel memberCard20">${tag20(m)}${personal20(m)}</section>`).join('')}</div></div>`
}
function book20(k){
 const [a,b,people]=k.split('|'),t=Math.max(+a,Math.ceil(Date.now()/(15*minute20))*15*minute20);
 if(t+30*minute20>+b)return announce('This window has passed. Choose another time.');
 const start=local20(t,'Asia/Tehran'),end=local20(Math.min(t+30*minute20,+b),'Asia/Tehran');
 if(start.d!==end.d)return announce('Choose a window that ends on the same Tehran date.');
 editMeetingDialog('');const f=dialog.querySelector('#meeting-form');f.elements.date.value=start.d;f.elements.time.value=start.time;f.elements.end.value=end.d===start.d?end.time:'';
 for(const c of f.querySelectorAll('[name=participants]'))c.checked=people.split(',').includes(c.value);
 updateMeetingOwnerParticipant(f);updateRepeatFields(f);
 f.querySelector('.meeting-fields').insertAdjacentHTML('beforebegin','<p class="dim">Meeting times use Tehran time. Check the participants before saving.</p>')
}
document.addEventListener('change',e=>{
 if(e.target.id==='zone20'){ui.zone20=e.target.value;render()}
 if(e.target.id==='maybe20'){ui.maybe20=e.target.checked;render()}
});

function timeBand20(first=16){
 const matrix=dialog.querySelector('.editing20');if(!matrix)return;
 let nav=dialog.querySelector('#shift20');
 if(!nav){nav=document.createElement('div');nav.className='tools20';nav.id='shift20';matrix.parentElement.before(nav)}
 nav.innerHTML='';
 const narrow=innerWidth<=720;
 if(narrow)for(const h of [0,16,32]){
 const b=document.createElement('button');b.type='button';b.className='btn ghost';b.textContent=time20(h*30)+'–'+time20((h+16)*30).slice(0,2);b.setAttribute('aria-pressed',String(h===first));b.onclick=()=>timeBand20(h);nav.append(b)
 }
 matrix.querySelectorAll('small').forEach((el,i)=>el.hidden=narrow&&(i*4<first||i*4>=first+16));
 matrix.querySelectorAll('[data-cell20]').forEach(el=>{const h=+el.dataset.cell20%48;el.hidden=narrow&&(h<first||h>=first+16)})
}
matchMedia('(max-width:720px)').addEventListener('change',()=>timeBand20());

function refreshAvailability(){
  updateNow21();
  refresh20();
  for(const node of document.querySelectorAll('[data-clock19]'))node.textContent=clock19(node.dataset.clock19);
}
setInterval(()=>{
  if(!document.hidden&&stateLoaded&&(ui.page==='availability'||dialog.querySelector('#schedule20')))refreshAvailability();
},30000);
let mailbox=null;
const talkDrafts=new Map();
const mailboxTabs={chats:'Chats',received:'Received',unread:'Unread',sent:'Sent',shared:'Files & links',saved:'Saved'};
async function loadMailbox() {
  if(talkLoading) return;
  talkLoading=true;talkError='';
  try {
    const result=await workspaceApi.talk();
    mailbox={rooms:result.conversations,rows:result.messages.sort((a,b)=>Number(a.id)-Number(b.id))};
  } catch(error) { talkError=error.message; }
  finally {talkLoading=false;if(ui.page==='messages')render();}
}
const ownMessage=row=>String(row.sender?.id)===ui.actor;
const chatRows=id=>mailbox.rows.filter(row=>row.conversation_id===id);
async function openChat(id) {
  ui.messagePeer=id;render();
  const room=mailbox?.rooms.find(item=>item.id===id);
  if(!room?.unread) return;
  const last=chatRows(id).at(-1);
  if(!last) return;
  try {
    await workspaceApi.talk({action:'read',conversation:id,message_id:last.id},'POST');
    room.unread=0;room.last_read=Number(last.id);
  } catch(error) {announce(error.message,'danger');}
}
function mailboxPage() {
  const head=hero('Personal workspace','Direct messages','',button('refresh-talk','Refresh','refresh')+button('new-direct-message','New message','plus','primary'));
  if(!mailbox&&!talkError&&!talkLoading) void loadMailbox();
  const status=talkError?`<p role="alert">${esc(talkError)}</p>`:'';
  if(!mailbox) return head+(status||'<p role="status">Loading conversations…</p>');
  const room=mailbox.rooms.find(item=>item.id===ui.messagePeer);
  if(!room) {
    const box=ui.messageBox||'chats';
    const tabs=Object.entries(mailboxTabs).map(([key,label])=>tab('message-box',key,label,'',box)).join('');
    const letter=(item,row)=>`<button type="button" class="letter13 chat16" data-action="message-peer" data-value="${esc(item.id)}">
      <strong>${esc(item.name)} ${item.unread?' · '+Number(item.unread)+' unread':''}</strong>
      <span dir="auto">${esc(row?.body||item.last_message?.message||'')}</span></button>`;
    const list=box==='chats'?mailbox.rooms.map(item=>letter(item,chatRows(item.id).at(-1))):
      [...mailbox.rows].reverse().map(row=>{
        const item=mailbox.rooms.find(r=>r.id===row.conversation_id);
        if(!item) return '';
        const match={received:!ownMessage(row),sent:ownMessage(row),saved:row.saved,
          unread:!ownMessage(row)&&item.unread&&Number(row.id)>item.last_read,shared:row.file||/https?:\/\//i.test(row.body)};
        return match[box]?letter(item,row):'';
      }).filter(Boolean);
    return head+status+`<section class="letters13 inbox16 panel"><div class="views" role="tablist">${tabs}</div>${list.join('')||'<p class="empty">No messages here</p>'}</section>`;
  }
  return head+status+`<section class="panel direct-conversation"><header class="panel-head">${button('message-peer','Chats','left')}<h2>${esc(room.name)}</h2></header>
    <div class="direct-message-list">${chatRows(room.id).map(row=>`<article class="direct-message ${ownMessage(row)?'mine':''}"><strong>${esc(row.sender?.name)}</strong>
      <p dir="auto">${esc(row.body)}</p>${button('direct-message-save',row.saved?'Remove from saved':'Save for later','journal','ghost',row.id)}</article>`).join('')}</div>
    <form class="direct-composer" id="direct-message-form"><input type="hidden" name="room" value="${esc(room.id)}">
      <textarea name="body" aria-label="Message" maxlength="10000" required dir="auto">${esc(talkDrafts.get(room.id)||'')}</textarea>
      <p class="form-error" role="alert" hidden></p><button class="btn primary" type="submit">Send</button></form></section>`;
}
function newDirectMessage() {
  formDialog('New message','start-talk-form',`<label class="field">To<select required name="peer">${data.team.filter(p=>p.id!==ui.actor).map(p=>option(p.id,p.name,'')).join('')}</select></label>`,'Open conversation');
}
async function submitTalk(form,fields) {
  const submit=form.querySelector('[type=submit]');
  if(submit.disabled) return;
  submit.disabled=true;
  const room=fields.get('room');
  const body=form.elements.body;
  if(body) body.readOnly=true;
  try {
    const result=await workspaceApi.talk(room?{action:'send',conversation:room,body:fields.get('body')}:{action:'start',peer:Number(fields.get('peer'))},'POST');
    if(room) {
      talkDrafts.delete(room);
      if(mailbox&&!mailbox.rows.some(row=>row.id===result.message.id))mailbox.rows.push(result.message);
      if(ui.messagePeer===room&&ui.page==='messages')render();
    } else if(dialog.contains(form)&&dialog.open) {
      dialog.close();ui.messagePeer=result.conversation.id;await loadMailbox();
    }
  } catch(error) {formError(form,error.message);}
  finally {submit.disabled=false;if(body)body.readOnly=false;}
}
async function saveTalkMessage(id) {
  const row=mailbox?.rows.find(item=>item.id===id&&item.conversation_id===ui.messagePeer);
  if(!row)return;
  try {
    const result=await workspaceApi.talk({action:'save',conversation:row.conversation_id,message_id:id,saved:!row.saved},'POST');
    row.saved=result.saved;
    if(ui.page==='messages')render();
  } catch(error) {announce(error.message,'danger');}
}
app.addEventListener('input',event=>{
  if(event.target.form?.id==='direct-message-form')talkDrafts.set(ui.messagePeer,event.target.value);
});

function inbox() {
  const all = inboxEvents();
  const unread=all.filter(event=>!event.read);
  const entries=ui.inboxFilter==='unread'?unread:ui.inboxFilter==='all'?all:
    all.filter(event=>ui.inboxFilter==='saved'?isSavedNotice(event):matchesCategory(event,ui.inboxFilter));
  return hero('Personal workspace','Inbox','',button('inbox-badge-settings','Sidebar badge','settings')+(unread.length?button('inbox-read-all','Mark all read','check'):''))+
    `<div class="views" role="tablist" aria-label="Inbox filters">${tab('inbox-filter','all',`All (${all.length})`,'inbox',ui.inboxFilter)}${tab('inbox-filter','unread',`Unread (${unread.length})`,'circle',ui.inboxFilter)}
    ${Object.entries({...inboxKinds,saved:'Saved'}).map(([key,label])=>tab('inbox-filter',key,label,'',ui.inboxFilter)).join('')}</div>
    <section class="panel inbox-feed" aria-label="Notifications">
      ${entries.map(event=>{
        const automatic=systemReminderTypes[event.reason];
        const [icon,label]=automatic?[automatic.icon,automatic.label]:inboxReasons[event.reason]||['inbox',''];
        const item=task(event.task),idea=ideaRecord(event.idea);
        const context=project(event.project||item?.project);
        const copy=inboxCopy(event,person(event.actor),[
          idea?area(idea.area)?.title:item?context?.title:area(context?.area)?.title,
          idea?.title||item?.title||context?.title],label);
        return `<article class="inbox-event ${event.read?'read':'unread'}">
          ${automatic?`<a class="inbox-open inbox-system" href="${esc(systemReminderLink(event))}" data-action="inbox-open" data-value="${event.id}">`:
            `<button type="button" class="inbox-open" data-action="inbox-open" data-value="${event.id}">`}
            <span class="inbox-mark">${symbol(icon)}</span><span class="inbox-event-copy">
              ${automatic?`<strong>${esc(event.text)}</strong><span class="inbox-reference">${esc(label)}${event.reason==='meeting-agenda'?' · '+esc(ownerName(event.actor)):''}</span>`:
              event.reason==='personal-reminder'?`<strong>${esc(event.text)}</strong><span class="inbox-reference">Reminder · ${reminderTypes[event.reminderType]||'Personal'}</span>`:
              `<strong>${esc(copy.title)}</strong>
              ${copy.reference?`<span class="inbox-reference">${esc(copy.reference)}</span>`:''}
              ${copy.action?`<span class="inbox-cta">${esc(copy.action)} ${symbol('chevron')}</span>`:''}`}
              ${event.body?`<span class="inbox-snippet">${markMentions(event.body)}</span>`:''}
              ${automatic?`<span class="inbox-cta">${esc(automatic.action)} ${symbol('chevron')}</span>`:''}</span>
            <time datetime="${event.at}">${shortTime(event.at)}</time>
          ${automatic?'</a>':'</button>'}
          ${button('inbox-save',isSavedNotice(event)?'Unsave':'Save','journal','ghost',event.id)}
          ${event.read?'':iconButton('inbox-read','Mark notification read','check',event.id)}
        </article>`;
      }).join('') || `<div class="empty inbox-empty">${symbol('inbox')}<h2>${ui.inboxFilter==='unread'?'You’re caught up':'No notifications yet'}</h2></div>`}
    </section>`;
}
const projectNotebook=()=>ui.page==='area'&&ui.view==='project-report'&&currentProject();
const canEditNotebook=()=>ui.page==='daily'||Boolean(projectNotebook()&&canManagePlan(currentProject()));
function currentLog(actor=ui.actor,date=ui.dailyDate) {
  if (arguments.length===0&&projectNotebook()) return currentProject().workReport;
  return data.dailyLogs[actor]?.[date];
}
function editLog(actor=ui.actor,date=ui.dailyDate) {
  if (arguments.length===0&&projectNotebook()) return currentProject().workReport||={blocks:[],author:ui.actor,revision:0};
  data.dailyLogs[actor] ||= {};
  return data.dailyLogs[actor][date] ||= {blocks:[],revision:0};
}
function logBlock(id) {
  return currentLog()?.blocks.find(block=>block.id===id);
}
const notebookKey=(flow,day,actor=ui.actor)=>flow?'project:'+flow.id:actor+'/'+day;
function notebookSaveStatus(draft,report) {
  if (draft?.error) return draft.error.code==='notebook_changed_elsewhere'
    ? 'Unsaved. Another editor changed this notebook. Copy your draft before reloading.'
    : 'Unsaved. '+draft.error.message;
  return draft?'Saving…':report?.updatedAt?'Saved':'';
}
const notebookWrites=notebookSaves(fields=>workspaceApi.notebook(fields),(key,draft)=>{
  if (!draft) writes.invalidate();
  if (notebookWrites.drafts.size) window.addEventListener('beforeunload',warnAboutNotebookDrafts);
  else window.removeEventListener('beforeunload',warnAboutNotebookDrafts);
  if (!canEditNotebook()||key!==notebookKey(projectNotebook(),ui.dailyDate)) return;
  const status=document.getElementById('daily-save-status');
  const retry=document.getElementById('daily-save-retry');
  if (status) status.textContent=notebookSaveStatus(draft,currentLog());
  if (retry) retry.hidden=!draft?.error||draft.error.code==='notebook_changed_elsewhere';
});
function warnAboutNotebookDrafts(event) {
  if (!notebookWrites.drafts.size) return;
  event.preventDefault();
  event.returnValue='';
}
function saveLog(report=currentLog(),flow=projectNotebook(),day=ui.dailyDate) {
  report.blocks=uniqueDailyBlocks(report.blocks);
  const descriptor=flow?{project_id:Number(flow.id)}:{date:day};
  notebookWrites.queue(notebookKey(flow,day),report,descriptor);
  return true;
}

function appendLogBlock(type, attributes={}) {
  if (!canEditNotebook()) return;
  const report=editLog();
  const block={id:newId(),type,addedAt:new Date().toISOString(),...attributes};
  report.blocks.push(block);
  saveLog(report);
  render();
  const added=document.getElementById('block-'+block.id);
  added?.querySelector('textarea,input[type="text"]')?.focus();
  return block;
}
function taskReference(id) {
  const item=task(id);
  if (!item) return '<span class="dim">Task unavailable</span>';
  return `<button type="button" class="daily-reference" data-action="task" data-value="${item.id}">
    ${symbol(item.icon)}<span><strong>${esc(item.title)}</strong><small>${esc(project(item.project)?.title)}</small></span>
    ${symbol('chevron')}</button>`;
}
const logIcons={heading:'file',meeting:'people',text:'file',note:'message',checklist:'checklist',image:'image',task:'link',activity:'clock'};
const logNames={heading:'Heading',meeting:'Meeting follow-up',text:'Text',note:'Note',checklist:'Checklist',image:'Image',task:'Task link',activity:'Task activity'};
function dailyBlock(block,editable=true) {
  let content='';
  if (block.type==='heading') {
    content=`<input class="notebook-heading" ${editable?'':'readonly'} aria-label="Section heading" data-daily-field="text" data-block="${block.id}" maxlength="120" value="${esc(block.text)}" placeholder="Section heading">`;
  } else if (block.type==='text'||block.type==='note') {
    const label=block.type==='note'?'Note':'Work summary';
    content=`<textarea ${editable?'data-mentions '+(ui.project?'data-mention-scope="project/'+esc(ui.project)+'"':''):'readonly'} aria-label="${label}" data-daily-field="text" data-block="${block.id}" rows="3" maxlength="6000" placeholder="${block.type==='note'?'Add context, findings, or follow-up':'Write what you worked on'}">${esc(block.text)}</textarea>`;
  } else if (block.type==='checklist') {
    const count=block.items.filter(item=>item.done).length;
    content=`<div class="daily-check-summary"><span>Checklist</span><small class="dim mono" data-daily-check-count>${count}/${block.items.length}</small></div>
      <div class="check-progress"><span style="width:${block.items.length?100*count/block.items.length:0}%"></span></div>
      <div class="daily-checks">${block.items.map((item,i)=>`<div class="daily-check">
      <input type="checkbox" aria-label="${esc('Complete '+(item.text || 'checklist item '+(i+1)))}" data-daily-check data-block="${block.id}" data-index="${i}" ${item.done?'checked':''} ${editable?'':'disabled'}>
      <input type="text" ${editable?'data-mentions '+(ui.project?'data-mention-scope="project/'+esc(ui.project)+'"':''):'readonly'} aria-label="Checklist item ${i+1}" placeholder="Checklist item" maxlength="180" data-daily-field="item" data-block="${block.id}" data-index="${i}" value="${esc(item.text)}">
      ${editable?iconButton('daily-remove-check','Remove checklist item','close',block.id+':'+i):''}
    </div>`).join('')}${editable?button('daily-add-check','Add item','plus','ghost',block.id):''}</div>`;
  } else if (block.type==='image') {
    content=`<div class="daily-image">
      <img data-daily-image="${block.id}" alt="${esc(block.caption || block.filename)}" hidden>
      <div class="daily-image-fallback">${symbol('image')} <span>Loading image</span></div>
      <input type="text" ${editable?'':'readonly'} aria-label="Image caption" data-daily-field="caption" data-block="${block.id}" value="${esc(block.caption)}" maxlength="180" placeholder="Add a caption">
    </div>`;
  } else if (block.type==='task'||block.type==='meeting') {
    content=block.projectRef?objectLink(block.projectRef):task(block.task)?taskLinkCard(task(block.task)):taskReference(block.task);
    if (block.type==='meeting') content=`<p class="notebook-source">${symbol('people')}${esc(meetingRecord(block.meeting)?.title||'Meeting follow-up')}</p>`+content;
  } else if (block.type==='activity') {
    const event=visibleActivity().find(item=>item.id===block.event);
    content=event ? `<div class="daily-import"><strong>${esc(event.text)}</strong>
      ${event.body?`<p>${markMentions(event.body)}</p>`:''}
      ${taskReference(event.task)}<time datetime="${event.at}">${dayTime(event.at)}</time></div>` : '<span class="dim">Activity unavailable</span>';
  }
  return `<section class="log-block ${block.type}" id="block-${block.id}">
    <div class="log-block-bar">${editable?`<span class="notebook-handle" data-log-drag="${block.id}" aria-label="Drag ${logNames[block.type]} to reorder" title="Drag to reorder">⠿</span>`:''}
      <span>${symbol(logIcons[block.type])}${logNames[block.type]}</span>
      ${editable?`<details class="notebook-menu"><summary aria-label="Block options">${symbol('more')}</summary><div>
        ${button('daily-move','Move up','left','ghost',block.id+':-1')}${button('daily-move','Move down','down','ghost',block.id+':1')}
        ${button('daily-remove-block','Remove block','trash','ghost',block.id)}</div></details>`:''}</div>${content}
  </section>`;
}
function dailyPage() {
  return hero('Personal workspace','Daily log','',
    `<div class="daily-date-switch">${iconButton('daily-day','Previous day','left','-1')}
      <input type="date" id="daily-date" aria-label="Daily log date" value="${ui.dailyDate}">
      ${iconButton('daily-day','Next day','chevron','1')}
      ${ui.dailyDate!==today()?button('daily-today','Today','clock','ghost'):''}</div>`)+notebook();
}
function notebook(flow=null) {
  const editable=canEditNotebook();
  const source=flow?'project-notebook':'daily';
  const report=currentLog();
  const draft=notebookWrites.drafts.get(notebookKey(flow,ui.dailyDate));
  const visibleLog=new Set(visibleActivity().map(entry=>entry.id));
  const blocks=(report?.blocks||[]).map((block,index)=>({block,index})).filter(({block})=>
    (!block.task||Boolean(task(block.task)))&&(!block.event||visibleLog.has(block.event)));
  const entries=dailyEvents();
  const alreadyAdded=new Set(report?.blocks.filter(block=>block.type==='activity').map(block=>block.event));
  const author=person(flow?report?.author||flow.owner:ui.actor);
  return `<div class="daily-layout ${!editable?'notebook-readonly':''}">
      <section class="panel daily-doc" aria-label="${flow?'Project work report':'Daily work document'}">
        <div class="daily-doc-heading"><div class="daily-document-meta">${avatar(author,'large')}
          <div><h2>${esc(flow?'Project report':asDate(ui.dailyDate,true))}</h2><small>${esc(author?.name||'Unassigned')}${flow&&report?.updatedAt?' · '+shortTime(report.updatedAt):''}</small></div></div>
          <div class="daily-export"><span class="daily-save" id="daily-save-status" role="status">${esc(notebookSaveStatus(draft,report))}</span>
            ${editable?`<button type="button" class="btn ghost" id="daily-save-retry" data-action="daily-save-retry" ${!draft?.error||draft.error.code==='notebook_changed_elsewhere'?'hidden':''}>Retry save</button>`:''}
            ${blocks.length?reportControls(source):''}</div>
        </div>
        ${editable?`<div class="daily-toolbar" aria-label="Add to report">
          ${button('daily-block','Heading','file','ghost','heading')}${button('daily-block','Text','file','ghost','text')}${button('daily-block','Note','message','ghost','note')}
          ${button('daily-block','Checklist','checklist','ghost','checklist')}
          ${button('daily-image','Image','image','ghost')}${button('daily-task','Link task','link','ghost')}
          <input type="file" id="daily-image-input" accept="image/png,image/jpeg,image/webp,image/gif,image/avif" hidden>
        </div>`:''}
        ${!flow?(data.confirmedReports[ui.dailyDate]||[]).map(entry=>dailyBlock({id:entry.id,type:'text',text:entry.text},false)).join(''):''}
        <div class="daily-blocks">${blocks.length ? blocks.map(({block,index})=>(editable?dailyDrop(index):'')+dailyBlock(block,editable)).join('')+ (editable?dailyDrop(report.blocks.length):'') : dailyDrop(report?.blocks.length||0)+
          `<div class="daily-blank">${symbol('journal')}<h3>${flow?'Project progress and evidence':'What did you work on?'}</h3>${editable?button('daily-block','Write a summary','plus','primary','text'):'<p>No report entries yet.</p>'}</div>`}</div>
      </section>
      ${editable?`<section class="panel daily-activity" aria-label="Task activity">
        <div class="panel-head"><h2>${symbol('clock')} Task activity <small class="dim">${entries.length}</small></h2>
          ${entries.some(entry=>!alreadyAdded.has(entry.id))?button('daily-import-all','Add all','plus','ghost'):''}
        </div>
        ${entries.map(entry=>{
          const added=alreadyAdded.has(entry.id);
          const icon=entry.kind==='reply'?'reply':entry.kind==='note'||entry.kind==='review'?'message':entry.kind==='checklist'?'checklist':'flow';
          return `<article class="daily-event"><span class="daily-event-icon" ${added?'':`data-activity-drag="${entry.id}" title="Drag into the report"`}>${symbol(added?icon:'menu')}</span><div>
            <small>${esc(project(entry.project)?.title)} · <time datetime="${entry.at}">${flow?shortTime(entry.at):dayTime(entry.at)}</time></small>
            <strong>${esc(entry.text)}</strong>${entry.body?`<p>${markMentions(entry.body)}</p>`:''}
          </div>${added?`<span class="daily-added" title="Added to report" aria-label="Added to report">${symbol('check')}</span>`:
              iconButton('daily-import','Add this activity to report','plus',entry.id)}</article>`;
        }).join('')||'<div class="empty daily-activity-empty"><p>No task activity to show.</p></div>'}
      </section>`:''}
    </div>`;
}
function dailyDrop(index) {return `<div class="notebook-drop" data-daily-drop="${index}" aria-hidden="true"></div>`;}
function importDaily(ids,index) {
  if (!canEditNotebook()) return;
  const available=dailyEvents().filter(entry=>ids.includes(entry.id));
  if (!available.length) return;
  const report=editLog();
  const recorded=new Set(report.blocks.filter(block=>block.type==='activity').map(block=>block.event));
  for (const entry of available.slice().reverse()) {
    if (!recorded.has(entry.id)) {
      report.blocks.splice(index??report.blocks.length,0,{id:newId(),type:'activity',event:entry.id,addedAt:new Date().toISOString()});
      if (index!==undefined) index++;
    }
  }
  saveLog(report);
  render();
}
function dailyTaskDialog() {
  if (!canEditNotebook()) return;
  const linked=new Set(currentLog()?.blocks.filter(block=>block.type==='task'||block.type==='meeting').map(block=>block.task));
  const choices=activeTasks().filter(item=>(!projectNotebook()||item.project===ui.project)&&!linked.has(item.id)).sort((a,b)=>Number(involved(b))-Number(involved(a)) || a.title.localeCompare(b.title));
  if (!choices.length) {
    showDialog('Link a task','<p class="dim">All available tasks are already linked.</p>');
    return;
  }
  showDialog('Link a task',`<div class="reference-shelf"><input type="search" data-reference-search placeholder="Find a task" aria-label="Find a task to link">
    <div class="reference-picker">${choices.map(item=>`<div data-ref-search="${esc(item.title+' '+project(item.project)?.title+' '+item.owners.map(ownerName).join(' '))}">${taskLinkCard(item,'daily-link-task')}</div>`).join('')}</div></div>`);
  dialog.classList.add('workspace-picker-dialog');
}
async function getImage(id) {
  const response=await fetch('/api/workspace-v2/notebook/images/'+encodeURIComponent(id)+'/',{cache:'no-store'});
  if (!response.ok) return null;
  return response.blob();
}

function hydrateDailyImages() {
  for (const image of app.querySelectorAll('[data-daily-image]')) {
    const fallback=image.parentElement.querySelector('.daily-image-fallback');
    getImage(image.dataset.dailyImage).then(blob=>{
      if (!image.isConnected) return;
      if (!blob) throw new Error('Image unavailable');
      const url=URL.createObjectURL(blob);
      imageUrls.add(url);
      image.src=url;
      image.hidden=false;
      fallback.hidden=true;
    }).catch(()=>{
      if (image.isConnected) fallback.querySelector('span').textContent='Image unavailable';
    });
  }
}
async function attachDailyImage(file) {
  if (!file||!canEditNotebook()) return;
  const actor=ui.actor,date=ui.dailyDate,flow=projectNotebook();
  let upload;
  try { upload=await workspaceApi.notebookImage(file,flow?{project_id:Number(flow.id)}:{date}); }
  catch (error) { announce(error.message || 'The image could not be attached.'); return; }
  const report=flow?(flow.workReport||={blocks:[],author:actor}):editLog(actor,date);
  report.blocks.push({id:upload.id,type:'image',filename:upload.filename,caption:'',addedAt:new Date().toISOString()});
  if (flow) report.lastEditor=actor;
  saveLog(report,flow,date);
  if (currentLog()===report) render();
  announce(flow?'Image added to the project report.':'Image added to '+asDate(date)+'.');
}

function resizeLogFields() {
  for (const input of app.querySelectorAll('textarea[data-daily-field]')) {
    input.style.height='auto';
    input.style.height=Math.min(720,input.scrollHeight+2)+'px';
  }
}

function activity(entries, inside = false) {
  if (!entries.length) return '<p class="detail-empty">No activity yet.</p>';
  return `<div class="admin-list">${entries.map(entry=>`<article class="activity-line">${avatar(person(entry.actor),'small')}
    <div><strong>${esc(entry.text)}</strong><small>${esc(ownerName(entry.actor))}${!inside && project(entry.project)?' · '+esc(project(entry.project).title):''}</small>
    ${!inside && task(entry.task) ? `<button type="button" class="btn ghost" data-action="open-project-task" data-value="${entry.task}">Open task</button>` : ''}</div>
    <time datetime="${entry.at}">${shortTime(entry.at)}</time></article>`).join('')}</div>`;
}
const adminTaskFilters = [
  ['','All statuses'],['open','Open'],['idea','Idea basket'],['backlog','Backlog'],['doing','Doing'],['done','Done'],
  ['blocked','Blocked'],['late','Overdue'],['schedule','Needs duration'],['unassigned','Unassigned'],['archived','Archived']
];
const adminProjectStates = [['','Current projects'],['active','Active'],['done','Done'],['failed','Failed'],['unassigned','Unassigned'],['report','Report ready']];
const isOpen = item => isActiveProject(project(item.project))&&['backlog','doing'].includes(item.status);
const isOverdue = item => isOpen(item) && timing(item).tone==='late';
const isBlocked = item => isOpen(item)&&hasBlockers(item);
function adminSelect(id,label,values,selected,admin=true) {
  return `<select id="${id}" aria-label="${label}" ${admin?'data-admin-filter':'data-work-filter'}>${values.map(([key,title])=>option(key,title,selected)).join('')}</select>`;
}
function adminProjects() {
  const flows=data.projects.filter(flow=>(!ui.adminAreaFilter||flow.area===ui.adminAreaFilter)&&(ui.adminStateFilter?true:projectInWork(flow))&&(
    !ui.adminStateFilter||flow.state===ui.adminStateFilter||ui.adminStateFilter==='unassigned'&&!flow.owner||
    ui.adminStateFilter==='report'&&reportReady(flow)));
  return `<section class="panel">
    <div class="panel-head admin-filter-bar"><h2>${flows.length} ${flows.length===1?'project':'projects'}</h2><div>
      ${adminSelect('admin-area','Filter projects by work area',[['','All work areas'],...data.areas.map(group=>[group.id,group.title])],ui.adminAreaFilter)}
      ${adminSelect('admin-state','Filter projects by state',adminProjectStates,ui.adminStateFilter)}
    </div></div>
    ${flows.map(flow=>{
      const owner=person(flow.owner);
      const all=projectTasks(flow.id);
      const complete=all.filter(item=>item.status==='done').length;
      const {lastUpdate,needsUpdate}=adminUI.signals(flow,all,today());
      const updated=lastUpdate?shortTime(lastUpdate):'No update yet';
      return `<article class="admin-project-row">
        <div class="admin-project-name"><span class="tile-icon">${symbol(area(flow.area)?.icon)}</span><div><button class="text-button" data-action="workflow" data-value="${flow.id}" type="button">${esc(flow.title)}</button><small>${esc(area(flow.area)?.title)}</small></div></div>
        <div class="project-row-owner">${avatar(owner,'small')}${owner?esc(owner.name):'Unassigned'}</div>
        <div>${projectStateChip(flow)}<small class="project-task-count">${complete}/${all.length} tasks done</small>
          ${flow.state==='active'?`<small class="project-task-count ${needsUpdate?'admin-update-due':''}" title="${esc(updated)}">${lastUpdate&&needsUpdate?'Update due':esc(updated)}</small>`:''}</div>
        <div class="admin-project-actions">
          ${button('open-project-summary',flow.state!=='active'?'Closing report':reportReady(flow)?'Review report':'KPIs & report','journal','ghost',flow.id)}
          ${iconButton('admin-open-updates','Milestones for '+flow.title,'timeline',flow.id)}
          ${iconButton('admin-project-tasks','Tasks for '+flow.title,'checklist',flow.id)}
          ${flow.canManageAccess&&flow.area!==ideaArea.id?iconButton('project-access','Manage access for '+flow.title,'admin',flow.id):''}
          ${isActiveProject(flow)&&flow.area!==ideaArea.id?iconButton('project-settings','Project settings for '+flow.title,'edit',flow.id):''}
        </div></article>`;
    }).join('')||'<p class="detail-empty">No projects match these filters.</p>'}
  </section>`;
}
function adminTasks() {
  const rows=data.tasks.filter(item=>{
    if (!canSeeTask(item)||!inPeriod(item,ui.periods.admin)) return false;
    const status=ui.adminTaskFilter;
    if (Boolean(item.archived||isArchivedProject(project(item.project)))!==(status==='archived')) return false;
    return (!ui.adminProjectFilter||item.project===ui.adminProjectFilter) &&
      (!ui.adminOwnerFilter||item.owners.includes(ui.adminOwnerFilter)||ui.adminOwnerFilter==='unassigned'&&!item.owners.length) &&
      (!status||status==='archived'||item.status===status||status==='open'&&isOpen(item)||status==='late'&&isOverdue(item)||status==='schedule'&&isOpen(item)&&needsSchedule(item)||status==='blocked'&&isBlocked(item)||status==='unassigned'&&!item.owners.length);
  }).sort(ranked);
  return `<div class="admin-filter-bar"><h2>${rows.length} ${rows.length===1?'task':'tasks'}</h2><div>
    ${adminSelect('admin-task-status','Filter tasks by status',adminTaskFilters,ui.adminTaskFilter)}
    ${adminSelect('admin-task-owner','Filter tasks by owner',[['','All owners'],['unassigned','Unassigned'],...data.team.map(member=>[member.id,member.name])],ui.adminOwnerFilter)}
    ${adminSelect('admin-task-project','Filter tasks by project',[['','All projects'],...data.projects.map(flow=>[flow.id,flow.title])],ui.adminProjectFilter)}${periodFilter('admin')}
  </div></div>${taskTable(rows,true)}`;
}
function projectReportIndex() {
  const flows=data.projects.filter(flow=>flow.id!=='unassigned'&&!flow.ideaId)
    .sort((a,b)=>Number(isArchivedProject(a))-Number(isArchivedProject(b))||a.title.localeCompare(b.title));
  return `<section class="admin-story-index" aria-label="Project reports">
    <header><h2>Project reports</h2><p>Review the work, decisions, and milestones recorded for each project.</p></header>
    <div class="admin-story-grid">${flows.map(flow=>{
      const steps=projectTasks(flow.id).filter(item=>item.status!=='idea');
      const done=steps.filter(item=>item.status==='done').length;
      const reached=flow.milestones.filter(item=>item.completed).length;
      return `<article class="panel admin-story-card"><header><span class="tile-icon">${symbol(area(flow.area)?.icon||'flow')}</span>
        <div><small>${esc(area(flow.area)?.title)}</small><h3>${esc(flow.title)}</h3></div>${projectStateChip(flow)}</header>
        <div class="admin-story-stats">${completionDial(done,steps.length,done+' of '+steps.length+' steps done')}
          <span><strong>${done}/${steps.length}</strong> steps done</span><span><strong>${reached}/${flow.milestones.length}</strong> milestones</span></div>
        ${reportControls('project-story/'+flow.id)}</article>`;
    }).join('')||'<p class="dim">No projects to report yet.</p>'}</div></section>`;
}
function admin() {
  const view=ui.admin;
  const actions = view==='people' ? (stagingAccounts()?button('manage-staging-accounts','Manage access','people','ghost'):'')+
    button('new-person','Add teammate','plus','primary') :
    view==='areas' ? button('new-area','Add work area','plus','primary') : view==='projects'||view==='overview'?button('admin-new-project','New project','plus','primary'):
    view==='meetings'?button('edit-meeting','New meeting','plus','primary'):'';
  return `<header class="admin-hero"><div><div class="eyebrow">Workspace administration</div><h1>Admin</h1>
    <div class="admin-hero-meta">${avatar(currentActor(),'small')}${esc(currentActor().name)} <span>·</span> ${data.team.length} teammates <span>·</span> ${data.areas.length} work areas</div>
    </div><div class="admin-hero-tools">${actions}</div></header>` +
    `<div class="admin-groups">
      <div class="views admin-tabs" role="tablist" aria-label="Monitor"><strong>Monitor</strong>
      ${tab('admin','overview','Overview','admin',view)}
      ${tab('admin','workflow-reviews','Workflow Review · '+data.projects.filter(p=>p.workflowReview?.state==='pending').length,'check',view)}
      ${tab('admin','team-reports','Team reports','people',view)}${tab('admin','reports','Project reports','journal',view)}
      ${tab('admin','activity','Activity log','clock',view)}</div>
      <div class="views admin-tabs" role="tablist" aria-label="Manage"><strong>Manage</strong>
      ${tab('admin','projects','Projects','flow',view)}${tab('admin','tasks','Tasks','checklist',view)}
      ${tab('admin','planning','Planning','target',view)}${tab('admin','meetings','Meetings','people',view)}
      ${tab('admin','people','People','user',view)}${tab('admin','areas','Work areas','layout',view)}</div>
      <div class="views admin-tabs" role="tablist" aria-label="Settings"><strong>Settings</strong>
      ${tab('admin','data-management','Data Management','trash',view)}
      ${data.pulsarControl?tab('admin','pulsar','Pulsar','pulsar',view):''}</div></div>`+
    (view==='overview'?adminUI.overview():view==='projects'?adminProjects():view==='tasks'?adminTasks():
      view==='planning'?adminUI.planning():view==='meetings'?adminUI.meetingIndex():view==='reports'?projectReportIndex():
      view==='team-reports'?workloadBreakdown(new Set(data.projects.map(p=>p.id)),'completed'):
      view==='activity'?'<studio-admin-activity></studio-admin-activity>':view==='workflow-reviews'?'<studio-workflow-review-queue></studio-workflow-review-queue>':
      view==='data-management'?'<section class="panel admin-index" data-studio-data-management="admin"></section>':
      view==='pulsar'&&data.pulsarControl?'<pulsar-control></pulsar-control>':`<section class="panel">
      ${view==='people'?data.team.map(member=>`<div class="person-line">${avatar(member,'large')}<div><strong>${esc(member.name)}</strong><small>@${esc(member.handle)} · ${esc(roleTitle(member))}${member.roleTitle?' · '+esc(member.role)+' access':''}</small></div>
          ${button('admin-member-tasks',`${activeTasks().filter(item=>item.owners.includes(member.id)&&isOpen(item)).length} open`,'checklist','ghost',member.id)}
          ${iconButton('edit-person',`Edit ${member.name}`,'edit',member.id)}</div>`).join('') :
        data.areas.map(group=>`<div class="person-line">${symbol(group.icon)}<div><strong>${esc(group.title)}</strong><small>Lead · ${esc(ownerName(group.lead))}</small></div>
          ${button('admin-area-projects',`${data.projects.filter(flow=>flow.area===group.id).length} projects`,'flow','ghost',group.id)}
          ${group.id.startsWith('area-')?iconButton('edit-area',`Edit ${group.title}`,'edit',group.id)+
            trashButton('area',group.id.slice(5),'Delete '+group.title):''}</div>`).join('')}
      </section>`);
}
function viewPage() {
  if (ui.page==='mine') return myWork();
  if (ui.page==='calendar') {
    const {scope,state}=activeCalendar();
    return hero('Workspace','Calendar','',calendarPicker(scope))+calendar.page(state,scope);
  }
  if (ui.page==='profile') return profilePage();
  if (ui.page==='ideas') return ideasPage();
  if (ui.page==='archive') return archivePage();
  if (ui.page==='meetings') return meetingsPage();
  if (ui.page==='okrs') return okrPage();
  if (ui.page==='allgraph') return allGraphPage();
  if (ui.page==='messages') return mailboxPage();
  if (ui.page==='availability') return availabilityPage();
  if (ui.page==='inbox') return inbox();
  if (ui.page==='daily') return dailyPage();
  if (ui.page==='workload') return workloadPage();
  if (ui.page==='templates') return templatesPage();
  if (ui.page==='admin' && isAdmin()) return admin();
  if (ui.page==='areas') return hero('Team workspace','Work areas','Choose a work area to see its workflows and tasks.') + workspaceCards();
  return area(ui.area) ? areaPage() : myWork();
}
let boardObserver;
function boardNavigation(){
  boardObserver?.disconnect();
  const selector='.my-work-board,.content-bank-board,.okr-board,.board';
  const board=app.querySelector(selector);
  if(!board)return;
  const host=app.querySelector('.my-work-toolbar,.bank-head,.okr-board-header,.project-viewbar,.work-area-views');
  if(!host)return;
  const group=document.createElement('div');
  group.className='lane-pager';
  group.innerHTML=['Previous','Next'].map(label=>`<button type="button" class="icon-btn" title="${label} column" aria-label="${label} column">${symbol('chevron')}</button>`).join('');
  if(board.matches('.board')){
    group.classList.add('project-pager');
    board.before(group);
    if(board.clientWidth<600){
      const lane=board.querySelector('.lane:has(.task-card)');
      if(lane)board.scrollLeft=lane.getBoundingClientRect().left-board.getBoundingClientRect().left;
    }
  }else host.append(group);
  const [prev,next]=group.children;
  const update=()=>{
    const track=app.querySelector(selector);
    if(!track)return;
    const max=track.scrollWidth-track.clientWidth;
    group.hidden=max<2;
    prev.disabled=track.scrollLeft<=1;
    next.disabled=max-track.scrollLeft<=1;
  };
  group.onclick=e=>{
    const track=app.querySelector(selector);
    if(!track||!e.target.closest('button'))return;
    const step=track.firstElementChild.offsetWidth+(parseFloat(getComputedStyle(track).columnGap)||0);
    track.scrollBy({left:(prev.contains(e.target)?-1:1)*step,behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'});
  };
  boardObserver=new ResizeObserver(update);
  boardObserver.observe(board.closest('[data-my-work-results]')||board);
  board.parentElement.addEventListener('scroll',update,true);
  update();
}
function render() {
  if (!stateLoaded) return;
  if (ui.page!=='archive') archiveSource=undefined;
  guardBuilderDrafts();
  refreshDerivedSchedule();
  hideBlockerTip();
  const route=ui.page==='area'?`${ui.area}/${ui.project || ''}`:ui.page;
  const navigate=renderedRoute!==undefined && renderedRoute!==route;
  renderedRoute=route;
  const focused = document.activeElement;
  const previousNetwork=app.querySelector('.network-viewport');
  const okrScroll=!navigate&&app.querySelector('.okr-board')?.scrollLeft;
  const networkScroll=!navigate&&previousNetwork&&[previousNetwork.scrollLeft,previousNetwork.scrollTop];
  const graphScroll = document.querySelector('.canvas');
  const previousScroll = graphScroll && [graphScroll.scrollLeft,graphScroll.scrollTop];
  const navScroll=app.querySelector('.sidebar nav')?.scrollTop || 0;
  for (const url of imageUrls) URL.revokeObjectURL(url);
  imageUrls.clear();
  if (observer) observer.disconnect();
  resizeWorkflowGraph=undefined;
  unmountGravityGrid?.();
  const toolbar = document.getElementById('ws-studio-tools');
  if (toolbar) toolbar.innerHTML = header('div');
  app.innerHTML = sidebar() + (toolbar ? '' : header()) + `<main class="main" id="main" tabindex="-1">${viewPage()}</main>`;
  if(ui.page==='availability')refreshAvailability();
  mountSidebar();
  boardNavigation();
  for(const tab of app.querySelectorAll('.views .tab[aria-selected=true]')){
    const tabs=tab.parentElement;
    if(tabs.scrollWidth>tabs.clientWidth)tabs.scrollLeft=tab.getBoundingClientRect().left-tabs.getBoundingClientRect().left-(tabs.clientWidth-tab.offsetWidth)/2;
  }
  if (okrScroll) app.querySelector('.okr-board').scrollLeft=okrScroll;
  const activityView=app.querySelector('studio-admin-activity');
  if (activityView) activityView.directory={team:data.team,areas:data.areas,projects:data.projects};
  const workflowReview=app.querySelector('studio-workflow-review');
  if (workflowReview) workflowReview.names=new Map(data.team.map(member=>[member.id,member.name]));
  dataManager.mount(app.querySelector('[data-studio-data-management]'));
  app.querySelector('.sidebar nav').scrollTop=navScroll;
  if (app.querySelector('pulsar-control')) import('./pulsar-control.js').catch(() => {
    const control = app.querySelector('pulsar-control');
    if (control) control.textContent = 'Pulsar Control Center could not load. Refresh to try again.';
  });
  const grids=[...app.querySelectorAll('.project-gravity,.canvas-sky')].map(grid=>mountGravityGrid(grid,{sky:grid.classList.contains('canvas-sky')}));
  unmountGravityGrid=()=>grids.forEach(unmount=>unmount());
  contentBank?.populateImages(app);
  if (dialog.open&&dialog.querySelector('.bank-card-detail')) contentBank?.populateImages(dialog);
  if (ui.page==='daily'||projectNotebook()) {hydrateDailyImages();resizeLogFields();}
  if (ui.page==='allgraph'||areaGraph()) {
    const viewport=app.querySelector('.network-viewport');
    bindNetwork(viewport);
    if (networkScroll) viewport?.scrollTo(...networkScroll);
  }
  if (ui.page==='mine'&&ui.myView==='showroom') bindShowroom();
  clearInterval(focusInterval);
  if (ui.page==='mine'&&ui.myView==='focus'&&app.querySelector('#clock15')) {
    if(ui.until15) focusInterval=setInterval(tickFocus,500);
    tickFocus();
  }
  if (ui.page==='mine'&&ui.myView==='board') personalWork.bind();
  if (ui.page==='area' && currentProject() && ui.view==='flow') setupGraph(navigate?null:previousScroll);
  bindWorkflowTimeline(app.querySelector('[data-timeline]'),(id,days,date)=>{
    if (id==='workflow') workflowScheduleDialog(ui.project,days);
    else scheduleTaskDialog(id,'',days,date);
  });
  if (ui.page==='area' && currentProject() && ui.view==='board' && isActiveProject(currentProject()) ||
    areaDashboard()&&ui.areaViews.get(ui.area)==='board') bindBoard();
  renderTaskDialog();
  if (navigate) (document.getElementById('ws-view') || window).scrollTo(0,0);
  studioContextNotes.syncHost();
  updateStudioRoute();
  markUnsupported(app);
  if (focused?.matches('[data-check]')) document.getElementById(focused.id)?.focus({preventScroll:true});
  else if (focused?.closest('.extra-view-menu')) app.querySelector('.extra-views summary')?.focus({preventScroll:true});
  else if (focused?.matches('.tab,.node,.legend-btn,.wire-hit,.frame-label,.parallel-shape,.toolbar-btn,.segmented button')) {
    const controlArea = focused.closest('#task-dialog') ? taskDialog : app;
    const match = [...controlArea.querySelectorAll('[data-action]')].find(element=>element.dataset.action===focused.dataset.action && element.dataset.value===focused.dataset.value);
    match?.focus({preventScroll:true});
  }
}
function renderTaskDialog() {
  const item=task(ui.task);
  if (!item) {
    if (taskDialog.open) taskDialog.close();
    taskDialog.replaceChildren();
    return;
  }
  if (!availableDetails.has(item.id)&&!detailsErrors.has(item.id)) loadTaskDetails(item);
  const focused=taskDialog.contains(document.activeElement)?document.activeElement:null;
  const taskScroll=taskDialog.querySelector('.task-scroll')?.scrollTop;
  taskDialog.innerHTML=taskModal(item);
  if (!taskDialog.open) taskDialog.showModal();
  studioContextNotes.syncHost();
  const scroll=taskDialog.querySelector('.task-scroll');
  if (scroll&&taskScroll) scroll.scrollTop=taskScroll;
  markUnsupported(taskDialog);
  if (focused?.matches('[data-check]')) document.getElementById(focused.id)?.focus({preventScroll:true});
}
const bounds = (group, nodes) => {
  const members = group.members.map(id=>nodes.get(id)).filter(Boolean);
  if (!members.length) return null;
  return { x: Math.min(...members.map(n=>n.x))-78, y: Math.min(...members.map(n=>n.y))-61,
    right:Math.max(...members.map(n=>n.x))+78, bottom:Math.max(...members.map(n=>n.y))+103,
    middle:(Math.min(...members.map(n=>n.y)) + Math.max(...members.map(n=>n.y))) / 2,
    members:group.members,title:group.title,id:group.id };
};
function flowPath(from,to,fromGroup,toGroup) {
  const dir = Math.sign(to.x - from.x) || 1;
  if (!fromGroup && !toGroup && Math.abs(from.x-to.x)<60) {
    const step = Math.sign(to.y-from.y)||1;
    const y1 = from.y + step*39;
    const y2 = to.y - step*42;
    return `M${from.x} ${y1} C${from.x} ${(y1+y2)/2} ${to.x} ${(y1+y2)/2} ${to.x} ${y2}`;
  }
  const x1=fromGroup?(dir>0?fromGroup.right:fromGroup.x):from.x+dir*(from.targetProjectId?linkedHalfWidth:39);
  const y1=fromGroup?.middle ?? from.y;
  const x2=toGroup?(dir>0?toGroup.x-4:toGroup.right+4):to.x-dir*(to.targetProjectId?linkedHalfWidth+3:42);
  const y2=toGroup?.middle ?? to.y;
  const center = x1+(x2-x1)*.5;
  if (Math.abs(y1-y2)<3) return `M${x1} ${y1} L${x2} ${y2}`;
  const stepY = Math.sign(y2-y1);
  const curve = Math.max(2,Math.min(13,Math.abs(x1-x2)*.23,Math.abs(y2-y1)/2));
  return `M${x1} ${y1} H${center-dir*curve} Q${center} ${y1} ${center} ${y1+stepY*curve} V${y2-stepY*curve} Q${center} ${y2} ${center+dir*curve} ${y2} H${x2}`;
}
function loopPath(from,to,offset,groups) {
  if (from.id===to.id) {
    const startX=from.x+16, endX=from.x-25, y=from.y+68+offset*14;
    return {d:`M${startX} ${from.y+35} V${y-13} Q${startX} ${y} ${startX-13} ${y} H${endX-12} Q${endX-26} ${y} ${endX-26} ${y-14} V${from.y+43} Q${endX-26} ${from.y+26} ${endX-10} ${from.y+26} H${endX-6}`,x:from.x-11,y:y+16};
  }
  const y=Math.max(from.y+87,to.y+87,...groups.filter(group=>group.x<Math.max(from.x,to.x)&&group.right>Math.min(from.x,to.x)).map(group=>group.bottom+25))+offset*15;
  const x1=from.x, x2=to.x;
  const dir = Math.sign(x2-x1)||1;
  return {d:`M${x1} ${from.y+39} V${y-13} Q${x1} ${y} ${x1+13*dir} ${y} H${x2-13*dir} Q${x2} ${y} ${x2} ${y-13} V${to.y+43}`,x:(x1+x2)/2,y};
}
function graphParts(flow,items,showFrames=true) {
  const frames=showFrames?frameHierarchy(flow.frames):[];
  const placement=showFrames?ui.placement:null;
  const nodes = new Map(items.map(item=>[item.id,item]));
  const groups = flow.groups.filter(visibleGroup).map(group=>bounds(group,nodes)).filter(Boolean);
  const groupsByMember=new Map();
  for (const group of groups) for (const id of group.members) {
    if (!groupsByMember.has(id)) groupsByMember.set(id,group);
  }
  const edgePairs=new Set(flow.edges.map(([from,to])=>from+'/'+to));
  const visEdges = new Map();
  for (const [start,end] of flow.edges) {
    const from = nodes.get(start), to = nodes.get(end);
    if (!from || !to) continue;
    const sourceGroup=groupsByMember.get(start), destinationGroup=groupsByMember.get(end);
    if (sourceGroup && sourceGroup===destinationGroup) continue;
    const fromGroup=sourceGroup?.members.every(id=>edgePairs.has(id+'/'+end)) ? sourceGroup : null;
    const toGroup=destinationGroup?.members.every(id=>edgePairs.has(start+'/'+id)) ? destinationGroup : null;
    const id = `${fromGroup?.id || start}/${toGroup?.id || end}`;
    const hot = from.status==='done' && to.status==='doing' && to.owners.includes(ui.actor);
    const entry=visEdges.get(id);
    if (entry) {entry.hot ||= hot;entry.edges.push([start,end]);}
    else visEdges.set(id,{d:flowPath(from,to,fromGroup,toGroup),hot,edges:[[start,end]],
      annotation:{x:((fromGroup?.right??from.x+39)+(toGroup?.x??to.x-39))/2,
        y:((fromGroup?.middle??from.y)+(toGroup?.middle??to.y))/2},
      fromTitle:fromGroup?.title || from.title,toTitle:toGroup?.title || to.title});
  }
  const loops = flow.loops.filter(loop=>nodes.has(loop.from)&&nodes.has(loop.to)).map((loop,i)=>({ ...loop,...loopPath(nodes.get(loop.from),nodes.get(loop.to),flow.id==='video1'&&i<2?0:i,groups) }));
  const width = Math.max(870,...items.map(item=>item.x+(item.targetProjectId?linkedHalfWidth+18:57)),(placement?.x||0)+(placement?.width||40)+17,...frames.map(({frame})=>frame.x+frame.width+16),...groups.map(group=>group.right+16));
  const height = Math.max(478,...items.map(item=>item.y+99),(placement?.y||0)+(placement?.height||45)+16,...frames.map(({frame})=>frame.y+frame.height+16),...groups.map(group=>group.bottom+16),...loops.map(loop=>loop.y+21));
  return { frames,groups,visEdges,loops,width,height };
}
function nodeView(item) {
  const owners = item.owners.map(person).filter(Boolean);
  const identity=wf9Owner(item);
  const tints = owners.map(member=>`color-mix(in srgb,${member.color} 30%,var(--surface))`);
  const fill = tints.length>1 ? `conic-gradient(from 0deg,${tints.map((tint,i)=>`${tint} ${i/tints.length*100}% ${(i+1)/tints.length*100}%`).join(',')})` : tints[0] || 'var(--surface)';
  const state = readableStatus(item);
  const clock=timing(item);
  const blocked=isOpen(item)&&hasBlockers(item);
  const signal=item.status==='done'?'check':clock.tone==='late'?'clock':blocked?'lock':clock.tone==='near'?'alert':item.status==='doing'?'play':'';
  const tone=item.status==='done'?'done':blocked?'blocked':item.status;
  const stateLabel=blocked&&item.status==='doing'?state+', blocked by dependencies':state;
  const located=item.id===ui.locatedTask&&!ui.editor;
  if (!ui.editor&&!located&&!matchesProjectTask(item)) {
    return `<span class="node node-context" style="left:${item.x-39}px;top:${item.y-39}px" aria-hidden="true"></span>`;
  }
  const active=isActiveProject(project(item.project))&&item.status==='doing';
  const shiny=active;
  const mine=active&&item.owners.includes(ui.actor);
  const classes = ['node','workflow-orbit','orbit-'+tone,clock.tone,shiny?'active-node':'',mine?'mission-mine':'',state==='Blocked'?'blocked-node':'',item.id===ui.task?'selected':'',located?'located-task':'',
    ui.editor?'in-editor':'',ui.editor&&ui.builderTool!=='select'?'connecting':'',
    ui.editor&&(ui.linkStart===item.id||ui.builderSelection.has(item.id))?'connect-source':''].join(' ');
  return `<button type="button" class="${classes}" data-wf-owner="${esc(identity.id)}" data-action="task" data-value="${item.id}" aria-label="${esc(item.title+', '+stateLabel+', '+(owners.map(member=>member.name).join(', ')||'unassigned')+(item.dueDate?', due '+asDate(item.dueDate):''))}" title="${esc(item.title+' · '+identity.full+' · '+stateLabel)}" aria-pressed="${item.id===ui.task||ui.builderSelection.has(item.id)}"
    style="left:${item.x-39}px;top:${item.y-39}px;--wf-color:${identity.color};--wf-ink:${identity.ink};--node-fill:${fill};--node-owner-stroke:${owners.length?owners[0].color+'99':'var(--border-strong)'}">
    ${active?`<span class="node-dial" aria-hidden="true"></span><span class="node-now" aria-hidden="true">Now</span>`:''}
    ${located?`<span class="located-task-flag">${item.archived?'Archived':item.status==='idea'?'Idea basket':'Selected task'}</span>`:''}
    ${symbol(signal||item.icon,'node-type')}
    <span class="tiny-owners" aria-hidden="true">${esc(identity.short)}</span>
    <span class="node-label">${esc(item.title)}${item.dueDate?`<small>${asDate(item.dueDate)}</small>`:''}</span></button>`+
    (ui.editor?shapePort(item.id,item.title,`left:${item.x+35}px;top:${item.y-8}px`)+workflowPlus(item):'');
}
function workflowPlus(item,half=39) {
  const label='Add after '+item.title;
  return `<button type="button" class="node-add-next" data-action="workflow-add" data-value="${esc(item.id)}"
    style="left:${item.x+half-10}px;top:${item.y-40}px" aria-label="${esc(label)}" title="${esc(label)}">${symbol('plus')}</button>`;
}
function rectangleStyle(frame) {
  return `left:${frame.x}px;top:${frame.y}px;width:${frame.width}px;height:${frame.height}px`;
}
function shapePort(id,title,style='') {
  return `<button type="button" class="graph-port" data-action="builder-port" data-value="${esc(id)}" ${style?`style="${style}"`:''} aria-label="${esc('Connect from '+title)}" title="Drag to a destination or press Enter to select a destination"></button>`;
}
function frameView({frame,parent}) {
  const key=frameKey(frame.id);
  return `<div class="workflow-frame ${parent?'is-nested':''} ${ui.linkStart===key||ui.builderSelection.has(key)?'shape-source':''}" data-frame-id="${frame.id}" data-frame-parent="${parent}" style="${rectangleStyle(frame)}">
    ${ui.editor?`<button class="frame-label" type="button" data-action="builder-shape" data-value="${key}" aria-label="${esc('Rectangle '+frame.title)}">${symbol('rectangle')}${esc(frame.title)}</button>${shapePort(key,frame.title)}
      <button type="button" class="frame-resize" data-action="edit-frame" data-value="${frame.id}" aria-label="${esc('Resize '+frame.title)}" title="Drag to resize">${symbol('fit')}</button>`:
      `<span class="frame-label">${esc(frame.title)}</span>`}
  </div>`;
}
function parallelView(group) {
  const key=groupKey(group.id);
  return `<div class="parallel ${ui.linkStart===key||ui.builderSelection.has(key)?'shape-source':''}" style="left:${group.x}px;top:${group.y}px;width:${group.right-group.x}px;height:${group.bottom-group.y}px">
    <div class="parallel-drop-layer" data-parallel-drop="${esc(group.id)}" aria-hidden="true"></div>
    ${ui.editor?`<button class="parallel-title parallel-shape" data-action="builder-shape" data-value="${key}" type="button">${esc(group.title)}</button>${shapePort(key,group.title)}`:
      `<span class="parallel-title">${esc(group.title)}</span>`}</div>`;
}
function diagramPaths(flow,model,items) {
  const shapes=new Map(items.map(item=>[item.id,item.targetProjectId?{...item,width:linkedHalfWidth*2,height:78}:{...item,radius:41}]));
  for (const {frame} of model.frames) {
    shapes.set(frameKey(frame.id),{x:frame.x+frame.width/2,y:frame.y+frame.height/2,width:frame.width,height:frame.height});
  }
  for (const group of model.groups) {
    shapes.set(groupKey(group.id),{x:(group.x+group.right)/2,y:(group.y+group.bottom)/2,width:group.right-group.x,height:group.bottom-group.y});
  }
  return flow.layoutArrows.map(({id,from,to})=>({
    id,label:`${shapeTitle(flow,from)} to ${shapeTitle(flow,to)}`,
    d:shapes.has(from)&&shapes.has(to)?shapeArrow(shapes.get(from),shapes.get(to)):''
  })).filter(arrow=>arrow.d);
}
function arrowNameKeys(flow,key) {
  if(!flow||!key)return [];
  if(key.startsWith('dependency:')) {
    return (graphParts(flow,canvasItems(flow)).visEdges.get(key.slice(11))?.edges||[]).map(([a,b])=>'dependency:'+a+'/'+b);
  }
  if(key.startsWith('layout:')&&flow.layoutArrows.some(a=>a.id===key.slice(7)))return [key];
  if(key.startsWith('loop:')&&flow.loops.some(a=>a.id===key.slice(5)))return [key];
  return [];
}
function arrowName(flow,key) {
  return [...new Set(arrowNameKeys(flow,key).map(id=>flow.arrowLabels?.[id]).filter(Boolean))].join(' / ');
}
function arrowNameDialog(key) {
  const flow=currentProject();
  if(!ui.editor||!canEdit(flow?.id)||!arrowNameKeys(flow,key).length)return;
  formDialog('Name connection','arrow-name-form',`<div class="arrow-edit-context">${symbol('link')}<span>${esc(selectionName(flow,key))}</span></div>
    <input type="hidden" name="key" value="${esc(key)}">
    <label class="field">Connection name <small class="dim">Optional</small><input type="text" name="name" maxlength="60" placeholder="e.g. Approved for production" value="${esc(arrowName(flow,key))}" autocomplete="off"></label>
    <p class="arrow-edit-hint">Leave blank to remove the name. Checklist and Definition of Done appear below a named connection.</p>`,'Save name');
}
function saveArrowName(form,fields,flow) {
  const key=fields.get('key'), name=String(fields.get('name')||'').trim();
  if(!ui.editor||!canEdit(flow?.id)||name.length>60)return formError(form,'Enter a name of up to 60 characters.');
  const keys=arrowNameKeys(flow,key);
  if(!keys.length)return formError(form,'This connection is no longer available.');
  const arrowLabels={...flow.arrowLabels};
  for(const id of keys){if(name)arrowLabels[id]=name;else delete arrowLabels[id];}
  const previous=flow.arrowLabels;
  flow.arrowLabels=arrowLabels;
  if(builderDrafts.has(builderKey(flow.id))){flow.arrowLabels=previous;return formError(form,'Finish saving the layout first.');}
  persistCanvas(flow,()=>dialog.close(),form);
}
function wireNameTag(name,key) {
  if(name&&ui.editor)return `<button type="button" class="wire-name" data-action="select-arrow" data-value="${esc(key)}" title="${esc(name)}" aria-label="Select connection ${esc(name)}">${esc(name)}</button>`;
  return name?`<span class="wire-name" title="${esc(name)}">${esc(name)}</span>`:'';
}
function handoffBadge(flow,key,edge,schedule) {
  const name=[...new Set(edge.edges.map(([a,b])=>flow.arrowLabels?.['dependency:'+a+'/'+b]).filter(Boolean))].join(' / ');
  if (!name&&(schedule||!arrowDisplay.checklist&&!arrowDisplay.dod)) return '';
  const from=[...new Set(edge.edges.map(([start])=>start))];
  const to=[...new Set(edge.edges.map(([,end])=>end))];
  const sources=from.map(task).filter(Boolean);
  const checks=sources.flatMap(item=>item.workflowChecklist||[]);
  const criteria=sources.flatMap(item=>item.dod);
  const signature=esc(JSON.stringify([from,to]));
  const label=esc('Handoff from '+edge.fromTitle+' to '+edge.toTitle);
  const badge=(entries,position,icon,title)=>entries.length?`<button type="button" class="handoff-badge ${position}"
    data-action="workflow-handoff" data-value="${signature}" title="${title}" aria-label="${title}. ${label}">
    ${symbol(icon)}<span>${entries.length}</span></button>`:'';
  const check=!schedule&&arrowDisplay.checklist?badge(checks,name?'named-check':'above','checklist','Checklist'):'';
  const dod=!schedule&&arrowDisplay.dod?badge(criteria,name?'named-dod':'below','target','Definition of Done'):'';
  return `<div class="handoff-annotations ${name?'named-handoff':''}" data-wire-anchor="${esc('dependency:'+key)}" style="left:${edge.annotation.x}px;top:${edge.annotation.y}px">
    ${wireNameTag(name,'dependency:'+key)}${name?`<div class="handoff-badges-below">${check}${dod}</div>`:check+dod}</div>`;
}
function otherArrowAnnotation(flow,key) {
  const name=flow.arrowLabels?.[key];
  return name?`<div class="handoff-annotations named-handoff" data-wire-anchor="${esc(key)}">${wireNameTag(name,key)}</div>`:'';
}
function drawGraph(flow,items,graph,schedule=null) {
  const visibleItems=schedule?.items || items;
  const model = graphParts(flow,visibleItems,!schedule);
  if (schedule) model.height=Math.max(510,model.height);
  if (schedule?.ticks.length) model.width=Math.max(model.width,Math.max(...schedule.ticks.map(tick=>tick.x))+65);
  if (schedule) model.width=Math.max(model.width,schedule.xToday+95);
  const located=task(ui.locatedTask);
  const detached=located?.project===flow.id&&!ui.editor&&!visibleItems.some(item=>item.id===located.id);
  const detachedNode=detached?{...located,x:model.width-25,y:100}:null;
  if (detachedNode) model.width+=72;
  const { frames,groups,visEdges,loops,width,height } = model;
  graph.style.width = width+'px';
  graph.style.height = height+'px';
  const pointer = (id,paint) => `<marker id="${id}" viewBox="0 0 10 10" markerWidth="5.5" markerHeight="5.5" refX="8" refY="5" orient="auto"><path d="m1 1 7 4-7 4" fill="none" stroke="${paint}" stroke-width="1.55" stroke-linecap="round"/></marker>`;
  const axis = schedule ? `<div class="time-axis" aria-hidden="true">
    ${schedule.ticks.map(tick=>`<div class="date-tick" style="--axis-x:${tick.x}px"><span>${asDate(tick.date)}</span></div>`).join('')}
    <div class="date-tick now-tick" style="--axis-x:${schedule.xToday}px"><span>Today · ${asDate(schedule.date)}</span></div>
    ${schedule.unplannedAt?`<div class="date-tick undated" style="--axis-x:${schedule.unplannedAt}px"><span>Unscheduled</span></div>`:''}</div>` : '';
  const arrowMarkup=(key,d,category,marker,label)=>`<path data-wire-key="${esc(key)}" class="wire ${category} ${ui.builderSelection.has(key)?'wire-selected':''}" marker-end="url(#${marker})" d="${d}"/>
    ${ui.editor?`<path class="wire-hit" d="${d}" role="button" tabindex="0" data-action="select-arrow" data-value="${key}" aria-label="${esc(label)}" aria-pressed="${ui.builderSelection.has(key)}"/>`:''}`;
  graph.innerHTML = axis + frames.map(frameView).join('') + groups.map(parallelView).join('') + `<svg class="wires" ${ui.editor?'aria-label="Workflow arrows"':'aria-hidden="true"'} width="${width}" height="${height}" viewBox="0 0 ${width} ${height}"><defs>
      ${pointer('arrow','var(--wire)')}${pointer('hot-arrow','var(--accent)')}${pointer('loop-arrow','var(--loop)')}${pointer('layout-arrow','var(--layout-wire)')}</defs>
      ${[...visEdges.entries()].map(([key,edge])=>arrowMarkup('dependency:'+key,edge.d,edge.hot?'hot':'',edge.hot?'hot-arrow':'arrow',`Task arrow from ${edge.fromTitle} to ${edge.toTitle}`)).join('')}
      ${schedule?'':diagramPaths(flow,model,visibleItems).map(arrow=>arrowMarkup('layout:'+arrow.id,arrow.d,'diagram-wire','layout-arrow','Layout arrow from '+arrow.label)).join('')}
      ${loops.map(loop=>arrowMarkup('loop:'+loop.id,loop.d,'loop','loop-arrow','Review loop from '+task(loop.from)?.title)).join('')}</svg>
      ${[...visEdges.entries()].map(([key,edge])=>handoffBadge(flow,key,edge,schedule)).join('')}
      ${schedule?'':diagramPaths(flow,model,visibleItems).map(a=>otherArrowAnnotation(flow,'layout:'+a.id)).join('')}
      ${loops.map(loop=>otherArrowAnnotation(flow,'loop:'+loop.id)).join('')}
      ${visibleItems.map(item=>item.targetProjectId?projectNodeView(flow,item):nodeView(item)).join('')}${detachedNode?nodeView(detachedNode):''}
      ${ui.editor&&ui.placement?.kind==='frame'?`<span class="draft-frame" aria-hidden="true" style="${rectangleStyle(ui.placement)}">${symbol('rectangle')}</span>`:''}
      ${ui.editor&&ui.placement?.kind==='circle'?`<span class="node draft-node" style="left:${ui.placement.x-39}px;top:${ui.placement.y-39}px" aria-hidden="true">${symbol('plus')}</span>`:''}
      ${loops.map(loop=>`<button type="button" class="loop-chip" data-action="${ui.editor?'select-arrow':'loop-info'}" data-value="${ui.editor?'loop:'+loop.id:loop.id}" aria-label="${esc(task(loop.from)?.title+' review loop, '+loop.count+' of '+loop.target+' passes')} " style="left:${loop.x}px;top:${loop.y}px">${symbol('loop')}${loop.count}/${loop.target} passes</button>`).join('')}`;
  const highlighted=graph.closest('.wf9')?.querySelector('.wf9-owner[aria-pressed="true"]');
  if(highlighted)for(const node of graph.querySelectorAll('[data-wf-owner]')){
    node.classList.toggle('wf9-dim',node.dataset.wfOwner!==highlighted.dataset.value);
    node.classList.toggle('wf9-focused',node.dataset.wfOwner===highlighted.dataset.value);
  }
  const paths=new Map([...graph.querySelectorAll('[data-wire-key]')].map(path=>[path.dataset.wireKey,path]));
  for(const annotation of graph.querySelectorAll('[data-wire-anchor]')){
    const path=paths.get(annotation.dataset.wireAnchor);
    if(!path)continue;
    const midpoint=path.getPointAtLength(path.getTotalLength()/2);
    // Keep vertical labels to the side of the line, without obscuring it.
    const before=path.getPointAtLength(Math.max(0,path.getTotalLength()/2-5));
    const after=path.getPointAtLength(Math.min(path.getTotalLength(),path.getTotalLength()/2+5));
    annotation.classList.toggle('vertical-wire',Math.abs(after.y-before.y)>Math.abs(after.x-before.x)*2);
    annotation.style.left=midpoint.x+'px';annotation.style.top=midpoint.y+'px';
    const title=annotation.querySelector('.wire-name');
    if(title&&!annotation.classList.contains('vertical-wire'))title.style.maxWidth=Math.max(65,Math.min(145,path.getTotalLength()-12))+'px';
  }
  return model;
}
function renderCanvasMap(container,viewport,items,layout) {
  if (!container) return null;
  const control=container.querySelector('button');
  const {width,height}=layout;
  control.innerHTML=`<svg viewBox="0 0 ${width} ${height}" aria-hidden="true" preserveAspectRatio="none">
    ${[...layout.visEdges.values()].map(edge=>`<path d="${edge.d}"/>`).join('')}
    ${items.map(item=>item.targetProjectId?`<rect x="${item.x-25}" y="${item.y-12}" width="50" height="24" rx="4" class="mini-linked-project"/>`:`<circle cx="${item.x}" cy="${item.y}" r="15" class="${item.status}"/>`).join('')}
    <rect class="minimap-window" rx="15" vector-effect="non-scaling-stroke"/>
  </svg>`;
  const windowMark=control.querySelector('.minimap-window');
  let scale,xOffset,yOffset;
  function updateWindow() {
    windowMark.setAttribute('x',Math.max(0,(viewport.scrollLeft-xOffset)/scale));
    windowMark.setAttribute('y',Math.max(0,(viewport.scrollTop-yOffset)/scale));
    windowMark.setAttribute('width',Math.min(width,viewport.clientWidth/scale));
    windowMark.setAttribute('height',Math.min(height,viewport.clientHeight/scale));
  }
  viewport.addEventListener('scroll',updateWindow,{passive:true});
  control.addEventListener('click',event=>{
    const rect=control.getBoundingClientRect();
    const x=event.detail?(event.clientX-rect.left)/rect.width:.5;
    const y=event.detail?(event.clientY-rect.top)/rect.height:.5;
    viewport.scrollTo(xOffset+x*width*scale-viewport.clientWidth/2,yOffset+y*height*scale-viewport.clientHeight/2);
  });
  return (zoom,x,y)=>{
    scale=zoom;xOffset=x;yOffset=y;
    container.hidden=viewport.scrollWidth<=viewport.clientWidth+2&&viewport.scrollHeight<=viewport.clientHeight+2;
    updateWindow();
  };
}

function setupGraph(previousScroll) {
  const graph = document.querySelector('.graph');
  if (!graph) return;
  const flow = currentProject();
  const items = canvasItems(flow);
  const canvasNode = graph.closest('.canvas');
  const spacer = graph.parentElement;
  const zoomText = document.querySelector('.zoom-text');
  const schedule=null;
  const layout = drawGraph(flow,items,graph,schedule);
  const minimap=canvasNode.parentElement.querySelector('.canvas-minimap');
  const map=renderCanvasMap(minimap,canvasNode,schedule?.items||items,layout);
  const resize = () => {
    const fit = Math.min(1,canvasNode.clientWidth/layout.width,canvasNode.clientHeight/layout.height);
    const scale = ui.zoom ?? Math.max(.73,fit);
    const offset = Math.max(0,(canvasNode.clientWidth-layout.width*scale)/2);
    const yOffset = schedule ? 0 : Math.max(0,(canvasNode.clientHeight-layout.height*scale)/2);
    graph.style.transform = `translate(${offset}px,${yOffset}px) scale(${scale})`;
    spacer.style.width = Math.ceil(Math.max(canvasNode.clientWidth,layout.width*scale))+'px';
    spacer.style.height = Math.ceil(Math.max(canvasNode.clientHeight,layout.height*scale))+'px';
    canvasNode.dataset.scale = scale;
    canvasNode.dataset.fit = fit;
    if (schedule) canvasNode.dataset.today = offset+schedule.xToday*scale;
    if (zoomText) zoomText.textContent = Math.round(scale*100)+'%';
    map?.(scale,offset,yOffset);
  };
  observer = new ResizeObserver(resize);
  observer.observe(canvasNode);
  resizeWorkflowGraph=resize;
  resize();
  if (previousScroll) [canvasNode.scrollLeft,canvasNode.scrollTop] = previousScroll;
  else if (schedule && canvasNode.clientWidth < 700) jumpToday();
  if (ui.editor) bindBuilder(canvasNode,graph,flow,items);
}
const shapeMime = 'application/x-graviquest-workflow-shape';
function bindBuilder(canvasNode,graph,flow,items) {
  canvasNode.addEventListener('contextmenu',selectionMenu);
  let gesture=null;
  let skipClick=false;
  const dropZone=canvasNode.closest('.canvas-shell').querySelector('.parallel-drop');
  const pickTarget=event=>document.elementsFromPoint(event.clientX,event.clientY)
    .find(element=>element.hasAttribute('data-parallel-drop'));
  const pointerWire=document.createElementNS('http://www.w3.org/2000/svg','path');
  pointerWire.classList.add('builder-preview-wire');
  const marquee=document.createElement('div');
  marquee.className='builder-marquee';
  const point=event=>{
    const bounds=graph.getBoundingClientRect();
    const scale=Number(canvasNode.dataset.scale);
    return {x:(event.clientX-bounds.left)/scale,y:(event.clientY-bounds.top)/scale};
  };
  const index=(selector,field)=>new Map([...graph.querySelectorAll(selector)].map(element=>[element.dataset[field],element]));
  const nodeElements=index('.node[data-value]','value');
  const frameElements=index('[data-frame-id]','frameId');
  const ports=index('.graph-port','value');
  const addButtons=index('.node-add-next','value');
  const place=(kind,p)=>{
    if (kind==='project') return editProjectNode('',p);
    if (kind==='frame') return startRectangle(frameBox({x:p.x-105,y:p.y-66},{x:p.x+105,y:p.y+66}));
    startCircle(p);
  };
  for (const palette of canvasNode.closest('.canvas-panel').querySelectorAll('.builder-palette [draggable]')) {
    palette.addEventListener('dragstart',event=>{
      event.dataTransfer.setData(shapeMime,palette.dataset.value);
      event.dataTransfer.effectAllowed='copy';
      canvasNode.classList.add('palette-drag');
    });
    palette.addEventListener('dragend',()=>canvasNode.classList.remove('palette-drag'));
  }
  canvasNode.addEventListener('dragover',event=>{
    if (!event.dataTransfer.types.includes(shapeMime)) return;
    event.preventDefault();
    event.dataTransfer.dropEffect='copy';
  });
  canvasNode.addEventListener('drop',event=>{
    if (!event.dataTransfer.types.includes(shapeMime)) return;
    event.preventDefault();
    place(event.dataTransfer.getData(shapeMime),point(event));
  });
  canvasNode.addEventListener('keydown',event=>{
    if (event.target!==canvasNode||!['place','frame','project'].includes(ui.builderTool)||event.key!=='Enter') return;
    event.preventDefault();
    place(ui.builderTool,freeTaskPosition(flow.id));
  });
  canvasNode.addEventListener('click',event=>{
    if (skipClick) {
      event.preventDefault();event.stopPropagation();
      return;
    }
    if (!event.target.closest('button,.wire-hit')&&['place','frame','project'].includes(ui.builderTool)) {
      place(ui.builderTool,point(event));
    } else if (ui.builderTool==='select'&&!event.target.closest('button,.wire-hit')&&ui.builderSelection.size) {
      ui.builderSelection.clear();refreshBuilderSelection();
    }
  },true);
  graph.addEventListener('pointerdown',event=>{
    if (event.button===1 || event.button===0&&ui.builderTool==='pan') {
      event.preventDefault();
      gesture={mode:'pan',id:event.pointerId,x:event.clientX,y:event.clientY,left:canvasNode.scrollLeft,top:canvasNode.scrollTop,started:true};
      graph.setPointerCapture(event.pointerId);
      canvasNode.classList.add('builder-panning');
      return;
    }
    if (event.button!==0 || builderDrafts.has(builderKey(flow.id))) return;
    const node=event.target.closest('.node[data-value]');
    const port=event.target.closest('.graph-port');
    const label=event.target.closest('.workflow-frame button.frame-label');
    const handle=event.target.closest('.frame-resize');
    const p=point(event);
    if (port) gesture={mode:'wire',from:port.dataset.value,p};
    else if (handle&&ui.builderTool==='select') {
      const frame=flow.frames.find(frame=>frame.id===handle.dataset.value);
      gesture={mode:'resize',frame,p,base:{width:frame.width,height:frame.height}};
    } else if (label&&ui.builderTool==='select') {
      const frame=flow.frames.find(frame=>frame.id===shapeId(label.dataset.value));
      const carry=frameContents(flow,frame).map(item=>({item,x:item.x,y:item.y}));
      gesture={mode:'frame-move',frame,carry,p,base:{x:frame.x,y:frame.y}};
    } else if (ui.builderTool==='select'&&node) {
      const item=linkedNode(flow,node.dataset.value)||task(node.dataset.value);
      if (!item) return;
      const selected=ui.builderSelection.has(item.id)?[...ui.builderSelection]:[item.id];
      const entries=selected.map(id=>linkedNode(flow,id)||task(id)).filter(Boolean).map(item=>({item,x:item.x,y:item.y}));
      gesture={mode:'move',node,p,entries,anchor:entries.find(entry=>entry.item===item)};
    } else if (['select','group','frame'].includes(ui.builderTool)&&!event.target.closest('button,.wire-hit')) {
      gesture={mode:ui.builderTool==='frame'?'draw-frame':'box',p};
    } else return;
    gesture.id=event.pointerId;
  });
  function moveTaskNode(item) {
    const node=nodeElements.get(item.id);
    const half=item.targetProjectId?linkedHalfWidth:39;
    if (node) {node.style.left=item.x-half+'px';node.style.top=item.y-39+'px';}
    const handle=ports.get(item.id);
    if (handle) {handle.style.left=item.x+half-4+'px';handle.style.top=item.y-8+'px';}
    const add=addButtons.get(item.id);
    if (add) {add.style.left=item.x+half-10+'px';add.style.top=item.y-40+'px';}
  }
  graph.addEventListener('pointermove',event=>{
    if (!gesture||event.pointerId!==gesture.id) return;
    if (gesture.mode==='pan') {
      canvasNode.scrollTo(gesture.left+gesture.x-event.clientX,gesture.top+gesture.y-event.clientY);
      return;
    }
    if (!(event.buttons&1)) return;
    const p=point(event),dx=p.x-gesture.p.x,dy=p.y-gesture.p.y;
    if (!gesture.started&&Math.hypot(dx,dy)<5) return;
    if (!gesture.started) {
      gesture.started=true;
      graph.setPointerCapture(event.pointerId);
      if (gesture.mode==='wire') graph.querySelector('.wires').append(pointerWire);
      if (['box','draw-frame'].includes(gesture.mode)) graph.append(marquee);
      if (gesture.mode==='move') {
        gesture.node.classList.add('moving');
        gesture.canGroup=gesture.entries.length>1&&gesture.entries.every(entry=>task(entry.item.id)?.project===flow.id);
        if (gesture.canGroup) {
          dropZone.hidden=false;
          graph.classList.add('parallel-drag');
        }
      }
    }
    if (gesture.mode==='move') {
      if (gesture.canGroup) {
        const target=pickTarget(event);
        for (const highlight of canvasNode.closest('.canvas-shell').querySelectorAll('[data-parallel-drop].drop-hover')) {
          highlight.classList.toggle('drop-hover',highlight===target);
        }
        target?.classList.add('drop-hover');
      }
      for (const {item,x,y} of moveSelection(gesture.entries,gesture.anchor,dx,dy,ui.builderSnap&&!event.altKey)) {
        Object.assign(item,{x,y});
        moveTaskNode(item);
      }
    }
    if (gesture.mode==='frame-move') {
      const frame=gesture.frame;
      const x=gridCoordinate(gesture.base.x+dx,16,3900-frame.width,ui.builderSnap&&!event.altKey);
      const y=gridCoordinate(gesture.base.y+dy,16,3900-frame.height,ui.builderSnap&&!event.altKey);
      for (const entry of gesture.carry) {
        entry.item.x=entry.x+x-gesture.base.x;entry.item.y=entry.y+y-gesture.base.y;
        const rect=frameElements.get(entry.item.id);
        if (rect) rect.style.cssText=rectangleStyle(entry.item);
        else moveTaskNode(entry.item);
      }
    }
    if (gesture.mode==='resize') {
      Object.assign(gesture.frame,resizeBox(gesture.frame,p));
      frameElements.get(gesture.frame.id).style.cssText=rectangleStyle(gesture.frame);
    }
    if (gesture.mode==='wire') {
      const start=gesture.p,offset=Math.max(26,Math.abs(p.x-start.x)*.38);
      pointerWire.setAttribute('d',`M${start.x} ${start.y} C${start.x+offset} ${start.y} ${p.x-offset} ${p.y} ${p.x} ${p.y}`);
    }
    if (['box','draw-frame'].includes(gesture.mode)) {
      marquee.style.left=Math.min(p.x,gesture.p.x)+'px';
      marquee.style.top=Math.min(p.y,gesture.p.y)+'px';
      marquee.style.width=Math.abs(dx)+'px';
      marquee.style.height=Math.abs(dy)+'px';
    }
  });
  graph.addEventListener('pointerup',event=>{
    const action=gesture;
    if (event.pointerId!==action?.id) return;
    gesture=null;
    if (!action?.started) return;
    skipClick=true;
    setTimeout(()=>{skipClick=false;},0);
    pointerWire.remove();marquee.remove();
    canvasNode.classList.remove('builder-panning');
    if (action.mode==='move') {
      action.node.classList.remove('moving');
      ui.builderSelection=new Set(action.entries.map(entry=>entry.item.id));
      const target=action.canGroup?pickTarget(event):null;
      dropZone.hidden=true;
      dropZone.classList.remove('drop-hover');
      graph.classList.remove('parallel-drag');
      if (target) {
        for (const {item,x,y} of action.entries) Object.assign(item,{x,y});
        if (!builderGroup(target.dataset.parallelDrop)) render();
      } else persistCanvas(flow);
    }
    if (action.mode==='frame-move'||action.mode==='resize') {
      ui.builderSelection=new Set([frameKey(action.frame.id)]);
      persistCanvas(flow);
    }
    if (action.mode==='wire') {
      const hit=document.elementFromPoint(event.clientX,event.clientY);
      const target=hit?.closest('.node[data-value],.graph-port,.parallel-shape,button.frame-label');
      const key=target?.dataset.value || frameAtPoint(flow,point(event));
      if (key&&key!==action.from) connectShapes(flow,action.from,key);
    }
    if (action.mode==='draw-frame') startRectangle(frameBox(action.p,point(event)));
    if (action.mode==='box') {
      const p=point(event);
      const selected=items.filter(item=>item.x>=Math.min(p.x,action.p.x)&&item.x<=Math.max(p.x,action.p.x)&&
        item.y>=Math.min(p.y,action.p.y)&&item.y<=Math.max(p.y,action.p.y));
      ui.builderSelection=new Set(selected.map(item=>item.id));
      refreshBuilderSelection();
    }
  });
  graph.addEventListener('pointercancel',()=>{
    if (gesture?.mode==='move') for (const {item,x,y} of gesture.entries) Object.assign(item,{x,y});
    if (gesture?.mode==='resize') Object.assign(gesture.frame,gesture.base);
    if (gesture?.mode==='frame-move') for (const {item,x,y} of gesture.carry) Object.assign(item,{x,y});
    gesture=null;pointerWire.remove();marquee.remove();
    dropZone.hidden=true;graph.classList.remove('parallel-drag');
    canvasNode.classList.remove('builder-panning');
    render();
  });
  graph.addEventListener('dblclick',event=>{
    const id=event.target.closest('.node.in-editor')?.dataset.value;
    if (!id||ui.builderTool!=='select'||!canChange(task(id))) return;
    setBuilderSelection(id);
    app.querySelector('#builder-task-properties [name="title"]')?.select();
  });
}
function showDialog(title,content,editorIcon='') {
  if (!dialog.open) lastFocus=document.activeElement;
  clearReportPreview();
  dialog.classList.remove('workspace-picker-dialog','template-preview-dialog','report-preview-dialog','project-access-dialog','personal-check-dialog');
  delete dialog.dataset.templatePreview;
  dialog.classList.toggle('editor-dialog',Boolean(editorIcon));
  dialog.innerHTML=`<div class="dialog-head">${dialogGrip()}<div class="dialog-heading">${editorIcon?`<span class="editor-mark">${symbol(editorIcon)}</span>`:''}
    <h2 id="dialog-title">${esc(title)}</h2></div>${iconButton('close-dialog','Close dialog','close')}</div><div class="dialog-body">${content}</div>`;
  markUnsupported(dialog);
  if (!dialog.open) dialog.showModal();
  studioContextNotes.syncHost();
  dialog.querySelector('[autofocus],input[type="text"],input[type="search"],select')?.focus();
}
dialog.addEventListener('close',()=>{
  if (dialog.open) return;
  dataManager.cancel();
  clearReportPreview();
  const closingOkrResult=ui.page==='okrs'&&dialog.querySelector('.okr-result-drawer,.okr-month-card,#okr-review-form,.okr-review-context');
  dialog.replaceChildren();
  if (closingOkrResult&&ui.kr) {
    const resultId=ui.kr;
    ui.kr='';
    const route=new URLSearchParams(location.hash.slice(1));
    route.delete('result');
    history.replaceState(null,'',location.pathname+location.search+'#'+route);
    focusControl('select-kr',resultId);
  } else if (lastFocus?.isConnected) lastFocus.focus({preventScroll:true});
});
const option = (value,label,selected) => `<option value="${esc(value)}" ${value===selected?'selected':''}>${esc(label)}</option>`;
const textField = (name,label,value='',max=80) => `<label class="field">${label}<input type="text" name="${name}" value="${esc(value)}" maxlength="${max}" required></label>`;
const areaField = (name,label,value='',hint='') => `<label class="field">${label}<textarea name="${name}" ${['note','notes','findings'].includes(name)?'data-mentions':''} maxlength="1600">${esc(value)}</textarea>${hint?'<span class="help">'+esc(hint)+'</span>':''}</label>`;
const selectField = (name,label,choices) => `<label class="field">${label}<select name="${name}">${choices}</select></label>`;

function formDialog(title,id,content,submit) {
  showDialog(title,`<form id="${id}">${content}<p role="alert" class="form-error" hidden></p>
  <div class="form-actions">${button('close-dialog','Cancel','')}<button type="submit" class="btn primary">${esc(submit)}</button></div></form>`);
}
function formError(form,message) {
  const element = form.querySelector('.form-error');
  element.textContent=message; element.hidden=false;
}
function checkFieldRow(key,value='',previous) {
  const label=key==='agenda'?'Discussion item':key==='checklist'?'Checklist item':'Acceptance criterion';
  return `<div class="check-field-row">${symbol('circle')}<input type="text" name="${key}" ${['agenda','checklist'].includes(key)?'data-mentions':''} aria-label="${label}" value="${esc(value)}" placeholder="${label}" maxlength="160" ${previous===undefined?'':`data-agenda-previous="${esc(previous)}"`}>
    ${iconButton('row-remove',`Remove ${label.toLowerCase()}`,'close')}</div>`;
}
function checkEditor(key,label,items) {
  return `<fieldset class="check-editor"><legend>${label}</legend>
    <div class="check-fields" data-items="${key}">${items.map(entry=>checkFieldRow(key,entry.label,entry.previous)).join('')}</div>
    ${button('row-add',key==='agenda'?'Add discussion item':key==='checklist'?'Add checklist item':'Add criterion','plus','ghost',key)}</fieldset>`;
}
function editorDialog(title,formId,icon,fields,submit,{navigation='',kickoff=false,status=''}={}) {
  showDialog(title,`<form id="${formId}" class="editor-form" data-preview-status="${status}" ${formId==='frame-form'?'':'novalidate'}>
    ${navigation}<div class="editor-layout"><div class="editor-fields">${fields}</div>
      <section class="editor-preview" aria-label="Preview"><div data-editor-preview></div></section></div>
    <div class="editor-footer"><p role="alert" class="form-error" hidden></p><div class="form-actions">
      ${kickoff?button('project-back','Back','left','ghost')+button('close-dialog','Cancel','','ghost'):button('close-dialog','Cancel','','ghost')}
      <button type="submit" class="btn primary">${esc(submit)}${kickoff?symbol('chevron'):''}</button>
    </div></div></form>`,icon);
  updateEditorPreview(dialog.querySelector('form'));
}
function personTiles(name,label,selected,single=false) {
  const eligible=['owners','contributors'].includes(name) ? taskAssignmentPeople(selected) : data.team;
  const members=single?[...eligible,{id:'',name:'Unassigned'}]:eligible;
  return `<fieldset class="editor-people"><legend>${label}</legend><div class="person-tiles">
    ${members.map(member=>`<label class="person-tile">
      <input type="${single?'radio':'checkbox'}" name="${name}" value="${esc(member.id)}" ${selected.includes(member.id)?'checked':''}>
      ${member.id?`<span class="person-tile-avatar" aria-hidden="true">${avatar(member)}</span>`:`<span class="avatar unassigned" aria-hidden="true">${symbol('user')}</span>`}
      <span class="person-tile-name">${esc(member.name)}</span><span class="person-tile-check" aria-hidden="true">${symbol('check')}</span>
    </label>`).join('')}</div></fieldset>`;
}
const taskSections=[['details','Details','file'],['schedule','Schedule','clock'],['checklist','Checklist','checklist'],['access','Access','lock']];
function taskEditorSection(key,content) {
  return `<section class="editor-section" data-editor-section="${key}" id="task-editor-${key}" role="tabpanel" aria-labelledby="task-tab-${key}" ${key==='details'?'':'hidden'}>${content}</section>`;
}
function durationField(value='',required=true) {
  return `<label class="field duration-field">Duration (days)<input type="number" name="durationDays" min="1" max="${maxTaskDays}" step="1"
    inputmode="numeric" value="${esc(value)}" ${required?'required':''}></label>`;
}
function calendarProjects(){
  const current=selectedCalendar(),refs=current&&new Set(current.refs);
  return data.projects.filter(flow=>canCreateTask(flow.id)&&projectInWork(flow)&&calendarIncludes(flow,refs)&&
    (activeCalendar().scope!=='project'||ui.project===flow.id));
}
function editTaskDialog(item,startingStatus = 'backlog',date='') {
  const destinations=date?calendarProjects():[];
  if(date&&!destinations.length)return;
  if (item ? !canChange(item) : !date&&!canCreateTask(ui.project)) return;
  const navigation=`<div class="editor-tabs" role="tablist" aria-label="Task fields">
    ${taskSections.map(([key,label,icon],i)=>`<button type="button" role="tab" id="task-tab-${key}" aria-controls="task-editor-${key}"
      aria-selected="${i===0}" tabindex="${i===0?0:-1}" data-action="task-editor-tab" data-value="${key}">${symbol(icon)}${label}</button>`).join('')}
  </div>`;
  if (item && !availableDetails.has(item.id)) return announce('Wait for task details to load.');
  editorDialog(item?'Edit task':'New task','task-form',item?.icon||'circle',
    `${item?`<input type="hidden" name="id" value="${item.id}">
      <input type="hidden" name="expectedUpdatedAt" value="${esc(item.updatedAt)}">`:`<input type="hidden" name="startingStatus" value="${startingStatus}">`}
    ${taskEditorSection('details',`${!date&&!item&&taskPresets(currentProject()?.area).length?`<div class="preset-apply">${presetPicker(currentProject())}${button('apply-preset','Apply','plus','ghost')}</div>`:''}
      ${textField('title','Task name',item?.title)}
      ${date?`${selectField('calendarProject','Project',destinations.map(p=>option(p.id,p.title,ui.project)).join(''))}
        <label class="field">Start<input type="date" name="calendarStart" value="${date}" required></label>
        <label class="field">Estimated deadline<input type="date" name="calendarDue" value="${date}" required></label>`:''}
      ${areaField('description','Description',item?.description)}
      ${personTiles('owners','Owner',item?.owners || [ui.actor],true)}
      ${personTiles('contributors','Contributors',item?.collaboratorIds || [])}
      `)}
    ${taskEditorSection('schedule',`
      <label class="field importance-field"><span>Importance <output for="task-importance">${item?.importance ?? 5} / 10</output></span>
      <input id="task-importance" type="range" name="importance" min="1" max="10" value="${item?.importance ?? 5}">
      <span class="importance-ends"><small>Low</small><small>Critical</small></span></label>
      <div data-schedule-impact hidden></div>`)}
    ${taskEditorSection('checklist',checkEditor('checklist','Checklist',item?.checklist || [])+checkEditor('dod','Definition of Done',item?.dod || []))}
    ${taskEditorSection('access',!item||item.canEditAccess?taskAccessSection(item):'<p class="dim">Task access follows GraviQuest permissions.</p>')}`,
    item?'Save changes':'Create task',{navigation,status:item?.status || startingStatus});
}
function taskAccessSection(item) {
  const privateTask=item?.visibility==='private';
  return `<label class="field">Visibility<select name="visibility">
      ${option('workspace','Public · Workspace members',privateTask?'private':'workspace')}
      ${option('private','Private · Selected members',privateTask?'private':'workspace')}
    </select></label>
    <div class="task-access-scope" data-private-members ${privateTask?'':'hidden'}>
      <p class="dim">Task owners, collaborators, the person who set access, and people selected here can see the task.</p>
      ${personTiles('allowedMembers','Additional access',item?.allowedMembers||[])}
    </div>`;
}
function showEditorSection(form,key) {
  form.dataset.section=key;
  form.querySelectorAll('[data-editor-section]').forEach(panel=>{panel.hidden=panel.dataset.editorSection!==key;});
  form.querySelectorAll('[role="tab"]').forEach(control=>{
    const selected=control.dataset.value===key;
    control.setAttribute('aria-selected',String(selected));
    control.tabIndex=selected?0:-1;
  });
  form.querySelector('.form-error').hidden=true;
}
function editorError(form,section,message,field) {
  if (section) showEditorSection(form,section);
  field?.focus();
  formError(form,message);
}
function kickoffRow() {
  return `<div class="kickoff-row">
    <label class="field">Metric<input type="text" name="kpi-label" placeholder="Videos passing QA" maxlength="90"></label>
    <label class="field">Target<input type="text" name="kpi-target" placeholder="100% before release" maxlength="140"></label>
    ${iconButton('kickoff-remove','Remove KPI','trash')}
  </div>`;
}
function kickoffMetrics(fields) {
  const targets=fields.getAll('kpi-target');
  return fields.getAll('kpi-label').map((label,i)=>({label:label.trim(),target:targets[i].trim()}));
}
function setKickoffStep(form,step) {
  showEditorSection(form,step);
  const kpis=step==='kpis',review=step==='template-preview';
  const scheduled=form.querySelector('[data-template-duration]');
  if (scheduled) scheduled.hidden=!kpis||!templateById(form.elements.template.value)?.tasks.some(item=>!item.idea&&!isDuration(item.durationDays));
  form.querySelectorAll('[data-kickoff-step]').forEach(entry=>{
    if (entry.dataset.kickoffStep===step) entry.setAttribute('aria-current','step');
    else entry.removeAttribute('aria-current');
  });
  form.querySelector('[data-action="project-back"]').hidden=step==='details';
  form.querySelector('.editor-footer [data-action="close-dialog"]').hidden=step!=='details';
  form.querySelector('[type="submit"]').innerHTML=kpis?'Create project'+symbol('check'):review?'Use template'+symbol('check'):'Continue'+symbol('chevron');
  form.querySelector(kpis?'[name="kpi-label"],[data-action="kickoff-add"]':review?'[type=submit]':'[name="title"]')?.focus();
}
const canManageArea = id => id!==ideaArea.id && Boolean(area(id)) && (isAdmin() || area(id)?.lead===ui.actor);
function newFlowDialog(id,flow=null,templateId='') {
  if ((flow || !id) && !isAdmin() || id&&!canManageArea(id) || flow&&!isActiveProject(flow)) return;
  const chosenTemplate=flow?null:templateById(templateId);
  const choices=templates();
  if (chosenTemplate&&!choices.some(entry=>entry.id===chosenTemplate.id)) choices.unshift(chosenTemplate);
  const navigation=flow?'':`<ol class="kickoff-steps" aria-label="Project setup">
    <li data-kickoff-step="details" aria-current="step">${symbol('briefcase')}<span>Project details</span></li>
    <li data-kickoff-step="kpis">${symbol('target')}<span>Kickoff KPIs</span></li></ol>`;
  editorDialog(flow?'Project settings':'New project','workflow-form','briefcase',
    `<input type="hidden" name="id" value="${flow?.id || ''}">
    <section class="editor-section" data-editor-section="details">
      ${textField('title','Project name',flow?.title)}
      ${flow?'':selectField('template','Workflow template',option('','Start empty',templateId)+choices.map(template=>
        option(template.id,template.name+(template.revision?' · v'+template.revision:''),templateId)).join(''))}
      ${id&&!flow?`<input type="hidden" name="area" value="${esc(id)}">`:selectField('area','Work area',data.areas.map(group=>option(group.id,group.title,flow?.area||chosenTemplate?.area)).join(''))}
      ${areaField('description','Description',flow?.description)}
      ${flow?'':`<label class="field">Project start date<input type="date" name="scheduleStart" value="${today()}" required></label>`}
      ${flow?`<input type="hidden" name="owner" value="${esc(flow.owner)}"><p class="dim">Project owner · ${esc(ownerName(flow.owner))}</p>`:
        personTiles('owner','Project owner',[chosenTemplate?.owner || area(id)?.lead || ui.actor],true)}
    </section>
    ${flow?'':`<section class="editor-section" data-editor-section="template-preview" hidden></section>
    <section class="editor-section" data-editor-section="kpis" hidden>
      <div class="kickoff-intro"><h3>How will you measure success?</h3><p>Set a metric and target. You can leave this blank and let the project owner add KPIs later.</p></div>
      <label class="field" data-template-duration hidden>Default duration for template tasks (days)
        <input type="number" name="templateDuration" min="1" max="${maxTaskDays}" step="1" inputmode="numeric" value="1"><small>Used for tasks without an estimate. You can change each task individually.</small>
      </label>
      <div class="kickoff-metrics">${kickoffRow()}</div>
      ${button('kickoff-add','Add KPI','plus','ghost')}</section>`}`,flow?'Save project':'Continue',{navigation,kickoff:!flow});
  if (!flow) {
    const form=dialog.querySelector('form');
    form.dataset.reviewedTemplate=chosenTemplate?.id||'';
    setKickoffStep(form,'details');
  }
}
function updateEditorPreview(form) {
  const fields=new FormData(form);
  const title=fields.get('title')?.trim();
  const box=form.querySelector('[data-editor-preview]');
  switch (form.getAttribute('id')) {
    case 'workflow-form': {
      const edited=project(fields.get('id'));
      const group=area(fields.get('area'));
      const owner=person(fields.get('owner'));
      const metrics=(edited?.kpis || kickoffMetrics(fields)).filter(({label,target})=>label||target);
      const template=templateById(fields.get('template'));
      box.innerHTML=`<div class="preview-context">${symbol(group?.icon || 'briefcase')}${esc(group?.title || 'Project')}</div>
        <h3>${esc(title || 'Untitled project')}</h3>
        ${fields.get('description').trim()?`<p class="preview-description">${esc(fields.get('description').trim())}</p>`:''}
        <div class="preview-person">${avatar(owner)}<span>${owner?esc(owner.name):'Owner unassigned'}</span></div>
        ${template?`<p class="preview-template">${esc(template.name)} · ${template.tasks.length} ${template.tasks.length===1?'task':'tasks'}</p>`:''}
        ${metrics.length?`<ul class="preview-metrics">${metrics.slice(0,3).map(entry=>`<li>
          <span>${symbol('target')}${esc(entry.label || 'Metric')}</span><strong>${esc(entry.target || 'Target')}</strong></li>`).join('')}</ul>
          ${metrics.length>3?`<small>+${metrics.length-3} more KPIs</small>`:''}`:''}`;
      break;
    }
    case 'kpi-form': {
      box.innerHTML=`<div class="preview-context">${symbol('briefcase')}${esc(currentProject()?.title)}</div>
        <h3>${esc(fields.get('label').trim() || 'Untitled KPI')}</h3>
        <ul class="preview-metrics"><li><span>${symbol('target')}Target</span><strong>${esc(fields.get('target').trim() || 'Set a target')}</strong></li>
          <li><span>${symbol('checklist')}Result</span><strong>${esc(fields.get('result').trim() || 'Pending')}</strong></li></ul>`;
      break;
    }
    case 'task-form': {
      const item=task(fields.get('id'));
      const flow=item?project(item.project):currentProject();
      const status=form.dataset.previewStatus;
      const duration=fields.get('durationDays');
      const importance=Number(fields.get('importance'));
      const owners=fields.getAll('owners');
      const checks=[...fields.getAll('checklist'),...fields.getAll('dod')].filter(label=>label.trim()).length;
      box.innerHTML=`<div class="preview-context">${symbol('briefcase')}${esc(flow?.title || 'Project')}</div>
        <h3>${esc(title || 'Untitled task')}</h3>
        <div class="preview-person">${memberAvatars(owners)}${owners.length?`<span>${esc(owners.map(ownerName).join(', '))}</span>`:''}</div>
        <div class="preview-task-meta">${statusChip(item || {status,project:flow?.id})}
          ${fields.get('visibility')==='private'?'<span class="status private-badge">'+symbol('lock')+'Private</span>':''}
          ${isDuration(duration)?`<span>${symbol('clock')}${daysLabel(Number(duration))}</span>`:''}
          ${checks?`<span>${symbol('checklist')}${checks} ${checks===1?'item':'items'}</span>`:''}</div>
        <div class="preview-importance"><span>Importance</span><strong>${importance}/10</strong><meter min="0" max="10" value="${importance}" aria-label="Importance"></meter></div>`;
      form.querySelector('output').value=`${importance} / 10`;
      break;
    }
    case 'frame-form': {
      const width=Number(fields.get('width')),height=Number(fields.get('height'));
      const aspect=height>0?Math.max(.75,Math.min(3,width/height)):1.7;
      box.innerHTML=`<div class="preview-context">${symbol('rectangle')}Workflow rectangle</div>
        <div class="preview-frame" style="--frame-ratio:${aspect}"><strong>${esc(title || 'Untitled rectangle')}</strong></div>
        <p class="preview-frame-size">${width} × ${height}</p>`;
      break;
    }
  }
}
function editGroupDialog(flow,id) {
  const existing=flow.groups.find(group=>group.id===id);
  if (id&&(!existing||!visibleGroup(existing))) return;
  const available=projectTasks(flow.id).filter(item=>item.status!=='idea' && !flow.groups.some(group=>group!==existing && group.members.includes(item.id)));
  if (!available.length) { announce('Add tasks before creating a parallel group.'); return; }
  formDialog(existing?'Edit parallel group':'New parallel group','group-form',
    `<input type="hidden" name="id" value="${existing?.id || ''}">${textField('title','Group name',existing?.title || '',40)}
    ${visualTaskChoices('members','Parallel tasks',available,existing?.members)}`, 'Save parallel group');
  dialog.classList.add('workspace-picker-dialog');
}
function showGroups(flow) {
  showDialog('Parallel groups', `<div class="search-results">${flow.groups.filter(visibleGroup).map(group=>`<div class="detail-line"><div><strong>${esc(group.title)}</strong><div class="parallel-list-preview">${group.members.map(task).filter(Boolean).map(item=>`<span title="${esc(item.title)}">${symbol(item.icon)}${esc(item.title)}</span>`).join('')}</div></div>
    ${button('edit-group','Edit','edit','',group.id)}${iconButton('remove-group','Remove parallel group','close',group.id)}</div>`).join('') || '<p class="dim">Create a group to show tasks that can run in parallel.</p>'}</div>
    <div class="form-actions" style="margin-top:11px">${button('edit-group','Add parallel group','plus','primary')}</div>`);
}
function endpointChoices(flow, selected='') {
  const groups=flow.groups.filter(visibleGroup).map(group=>option('group:'+group.id,group.title+' (all tasks)',selected));
  const children=canvasItems(flow).map(item=>option(item.id,item.title+(item.targetProjectId?' · Linked project':''),selected));
  return option('','Choose an endpoint',selected)+groups.join('')+children.join('');
}
function endpointMembers(flow,id) {
  return id.startsWith('group:') ? flow.groups.find(group=>group.id===id.slice(6)&&visibleGroup(group))?.members || [] : workflowShape(flow,id)?.project===flow.id ? [id] : [];
}
function dependencyDialog(flow,start='',end='') {
  const removals=flow.edges.flatMap(([from,to],i)=>{
    const a=workflowShape(flow,from),b=workflowShape(flow,to);
    return a&&b?[option(String(i),`${a.title} → ${b.title}`)]:[];
  });
  formDialog('Workflow dependencies','dependency-form',`${selectField('from','Prerequisite',endpointChoices(flow,start))}${selectField('to','Step that waits',endpointChoices(flow,end))}
    <small class="dim">Selecting a group connects every task in that group.</small>
    ${removals.length?`${selectField('remove','Remove an existing dependency',option('','Keep existing dependencies','')+removals.join(''))}`:''}
    <div data-endpoint-preview></div>`,'Save dependency');
  dialog.classList.add('workspace-picker-dialog');
  updateEndpoints(dialog.querySelector('form'),flow);
}
function showLoops(flow) {
  showDialog('Review loops', `<div class="search-results">${flow.loops.filter(visibleLoop).map(loop=>`<div class="detail-line"><div><strong>${esc(task(loop.from)?.title)} to ${esc(task(loop.to)?.title)}</strong><p class="dim">${loop.count} of ${loop.target} passes</p></div>
    ${button('edit-loop','Edit','edit','',loop.id)}${iconButton('remove-loop','Remove review loop','close',loop.id)}</div>`).join('') || '<p class="dim">Set how many times a task repeats or returns to an earlier task.</p>'}</div>
    <div class="form-actions" style="margin-top:11px">${button('edit-loop','Add review loop','plus','primary')}</div>`);
}
function editLoopDialog(flow,id,preset=null) {
  const existing=flow.loops.find(loop=>loop.id===id);
  if (id&&(!existing||!visibleLoop(existing))) return;
  const items=projectTasks(flow.id).filter(item=>item.status!=='idea');
  if (!items.length) { announce('Add a task before creating a review loop.'); return; }
  const from=items.map(item=>option(item.id,item.title,existing?.from || preset?.from)).join('');
  const to=items.map(item=>option(item.id,item.title,existing?.to || preset?.to)).join('');
  formDialog(existing?'Edit review loop':'New review loop','loop-form',
    `<input type="hidden" name="id" value="${existing?.id || ''}">${selectField('from','Review task',from)}${selectField('to','Return to',to)}
    <label class="field">Repeat passes<input type="number" name="target" required min="${Math.max(1,existing?.count||0)}" max="20" value="${existing?.target || 2}"></label>
    <label class="calendar-done"><input type="checkbox" name="optional" ${existing?.optional?'checked':''}> Request revisions only when needed</label><div data-endpoint-preview></div>`, 'Save review loop');
  dialog.classList.add('workspace-picker-dialog');
  updateEndpoints(dialog.querySelector('form'),flow);
}
function showLoopInfo(flow,id) {
  const loop=flow?.loops.find(entry=>entry.id===id);
  if (!loop||!visibleLoop(loop)) return;
  const from=task(loop.from), to=task(loop.to);
  showDialog('Review loop',`<p><strong>${esc(from.title)}${from!==to?' to '+esc(to.title):''}</strong></p>
    <p class="dim">${loop.count} of ${loop.target} ${loop.optional?'optional revisions':'required passes'} recorded.</p>
    <p class="detail-section dim">${from===to?'Recording a pass resets this task’s checklist and acceptance criteria.':'Sending a pass back reopens the earlier task and resets the dependent tasks on the route back to review.'}</p>
    <div class="form-actions">${ui.editor?button('edit-loop','Edit loop','edit','',id):''}${button('open-project-task','Open review task','flow','primary',from.id)}</div>`);
}
function moveTaskDialog(flow) {
  const items=projectTasks(flow.id).filter(item=>item.status!=='idea');
  const selected=items.find(item=>item.id===ui.task) ?? items[0];
  if (!selected) { announce('Add a task first.'); return; }
  formDialog('Move task','move-form',`${selectField('id','Task',items.map(item=>option(item.id,item.title,selected.id)).join(''))}
    <label class="field">Horizontal position<input type="number" name="x" required min="48" max="3900" value="${selected.x}"></label>
    <label class="field">Vertical position<input type="number" name="y" required min="55" max="3900" value="${selected.y}"></label>`, 'Move task');
}
const temporaryPasswordField = '<label class="field">Temporary staging password<input name="password" type="password" autocomplete="new-password" required></label>';

function newStagingAccountDialog() {
  if (!stagingAccounts()) return;
  formDialog('Create staging account','create-staging-account-form',
    textField('name','Display name','',150)+
    '<label class="field">Email address<input name="email" type="email" autocomplete="off" maxlength="254" required></label>'+
    selectField('role','Access level',option('member','Member','member')+option('admin','Admin'))+
    temporaryPasswordField+
    '<p class="dim">Share the temporary password through the team’s secure channel.</p>', 'Create account');
}

async function manageStagingAccounts() {
  if (!stagingAccounts()) return;
  showDialog('Manage staging access','<p role="status" data-staging-account-loading>Loading accounts…</p>');
  const loading = dialog.querySelector('[data-staging-account-loading]');
  try {
    const {members,viewer} = await workspaceApi.teamAccounts();
    if (!dialog.open || !loading.isConnected) return;
    formDialog('Manage staging access','choose-staging-account-form',
      selectField('id','Core account',members.map(member=>
        option(member.id,member.name+' · '+member.email+(member.is_active?'':' · Inactive'))).join('')), 'Open account');
    dialog.querySelector('form').onchooseaccount = id => {
      const member=members.find(account=>String(account.id)===id);
      if (member) stagingAccountDialog(member,viewer);
    };
  } catch (error) {
    if (dialog.open && loading.isConnected) loading.textContent=error.message;
  }
}

function stagingAccountDialog(member,viewer) {
  const canSetRole = member.role!=='owner' && (viewer.role==='owner'||viewer.is_superuser);
  const title = 'Access for '+member.name;
  formDialog(title,'staging-account-access-form',`
    <input type="hidden" name="id" value="${Number(member.id)}">
    <p class="dim">${esc(member.email)}</p>
    ${canSetRole?selectField('role','Access level',option('member','Member',member.role)+option('admin','Admin',member.role)):
      '<p class="dim">Access level · '+esc(member.role)+'</p>'}
    <label class="field"><span><input type="checkbox" name="active" ${member.is_active?'checked':''}> Account active</span></label>
    ${button('reset-staging-account','Set temporary password','edit','ghost',member.id)}`, 'Save access');
}

function resetStagingAccountDialog(id) {
  if (!stagingAccounts()) return;
  formDialog('Set temporary password','reset-staging-account-form',
    `<input type="hidden" name="id" value="${Number(id)}">`+temporaryPasswordField, 'Set password');
}

function personDialog(member) {
  if (!member && stagingAccounts()) return showDialog('Add teammate',
    '<div class="form-actions">'+button('add-existing-staging-account','Add existing account','plus')+
    button('create-staging-account','Create staging account','user','primary')+'</div>');
  if (!member) return addExistingAccountDialog();
  formDialog('Edit teammate','person-form',`<input type="hidden" name="id" value="${member.id}">
    ${textField('name','Display name',member.name,38)}${textField('handle','Mention handle',member.handle,25)}
    <label class="field">Role title<input type="text" name="roleTitle" maxlength="60" value="${esc(member.roleTitle)}" placeholder="e.g. Video Editor"></label>
    ${selectField('role','Access level',option('Member','Member',member.role)+option('Admin','Admin',member.role))}
    <label class="field">Owner color<input type="color" name="color" value="${member.color || '#d6a3b0'}"></label>`, 'Save teammate');
}
function addExistingAccountDialog() {
  return formDialog('Add teammate','add-member-form',
    '<label class="field">GraviQuest account email<input name="email" type="email" autocomplete="off" required></label>'+
    selectField('role','Access level',option('member','Member','member')+option('admin','Admin')),'Add teammate');
}
function areaDialog(group) {
  formDialog(group?'Edit work area':'Add work area','area-form',`<input type="hidden" name="id" value="${group?.id || ''}">
    <input type="hidden" name="updatedAt" value="${esc(group?.updatedAt)}">
    ${textField('title','Work area name',group?.title,180)}
    ${selectField('lead','Work area lead',option('','Unassigned',group?.lead||'')+data.team.map(member=>option(member.id,member.name,group?.lead)).join(''))}`,'Save work area');
}
const root19=document.documentElement;
const sideMax19=()=>Math.min(460,Math.floor(innerWidth*.42));
let side19=264;try{side19=Number(localStorage.getItem('gqWidth19'))||264}catch{}
function size19(v,save=false){
 const width=Math.min(sideMax19(),Math.max(216,Math.round(v)));
 root19.style.setProperty('--width19',width+'px');
 const b=document.querySelector('#grip19');if(b){b.setAttribute('aria-valuenow',width);b.setAttribute('aria-valuemax',sideMax19())}
 if(save){side19=width;try{localStorage.setItem('gqWidth19',width)}catch{}window.dispatchEvent(new Event('resize'))}
}

window.addEventListener('resize',()=>size19(side19));
function mountSidebar(){
 const rail=app.querySelector('.sidebar'),g=app.querySelector('#grip19');
 if(!rail||!g)return;
 for(const b of rail.querySelectorAll('.nav-button')){
   if(!b.hasAttribute('aria-label'))b.setAttribute('aria-label',b.querySelector('span')?.textContent||'');
   b.title=b.getAttribute('aria-label');
 }
 const toggle=app.querySelector('.wide-switch');toggle.setAttribute('aria-controls','rail19');toggle.setAttribute('aria-expanded',!root19.classList.contains('wide-mode'));
 size19(side19);
 rail.querySelectorAll('.project-nav-button').forEach(b=>b.title=[b.getAttribute('aria-label'),b.getAttribute('aria-description')].filter(Boolean).join(' · '));
 rail.querySelectorAll('.area-nav-main .nav-button').forEach(b=>b.title=b.getAttribute('aria-label'));
 g.onpointerdown=e=>{if(e.button)return;e.preventDefault();g.setPointerCapture(e.pointerId);root19.classList.add('sizing19')};
 g.onpointermove=e=>{if(g.hasPointerCapture(e.pointerId))size19(e.clientX-rail.getBoundingClientRect().left)};
 g.onlostpointercapture=()=>{root19.classList.remove('sizing19');size19(+g.getAttribute('aria-valuenow'),true)};
 g.ondblclick=()=>size19(264,true);
 g.onkeydown=e=>{
 const x=+g.getAttribute('aria-valuenow'),n={ArrowLeft:x-12,ArrowRight:x+12,Home:216,End:sideMax19()}[e.key];if(n){e.preventDefault();size19(n,true)}
 if(e.key==='Enter'){e.preventDefault();app.querySelector('.wide-switch').click();app.querySelector('.wide-switch').focus()}
 };
}

function navigationIds(name, next) {
  const key='gq-studio:'+data.workspace.id+':'+ui.actor+':'+name;
  try {
    if(next) localStorage.setItem(key,JSON.stringify(next));
    const ids=JSON.parse(localStorage.getItem(key)||'[]');
    return Array.isArray(ids)?ids.filter(id=>typeof id==='string'):[];
  } catch {return []}
}
function favoriteNavigation(){
  const pins=navigationIds('pins'), recent=navigationIds('recent');
  if(!pins.length&&!recent.length)return '';
  const index=pins.length?index15():new Map();
  const quick=pins.filter(k=>index.has(k)).map(k=>navButton('peek15',k,index.get(k).title,'pin',false)).join('')+
    recent.filter(id=>project(id)&&projectInWork(project(id))&&!pins.includes('p:'+id)).slice(0,3)
      .map(id=>navButton('workflow',id,project(id).title,'clock',false)).join('');
  return quick?`<div class="nav-group"><div class="eyebrow">Favorites & recent</div>${quick}</div>`:'';
}
const pinLabel15=k=>navigationIds('pins').includes(k)?'Unpin':'Pin';
function index15(){
 const visibleTasks=workingTasks();
 const tasksByProject=new Map();
 for(const t of visibleTasks){
   if(!tasksByProject.has(t.project))tasksByProject.set(t.project,[]);
   tasksByProject.get(t.project).push(t);
 }
 const a=new Map(),add=(k,title,blurb,action,id,links=[])=>a.set(k,{k,title,blurb,action,id,links});
 for(const f of data.projects.filter(f=>f.area!==ideaArea.id&&projectInWork(f))){
 const ts=tasksByProject.get(f.id)||[];
 add('p:'+f.id,f.title,[area(f.area)?.title,ownerName(f.owner),ts.filter(x=>x.status==='done').length+' / '+ts.length+' tasks done',f.description].filter(Boolean).join(' · '),'workflow',f.id,[...(f.milestones||[]).map(m=>'ms:'+f.id+':'+m.id),...ts.map(t=>'t:'+t.id)]);
 for(const m of f.milestones||[])add('ms:'+f.id+':'+m.id,m.title,(m.completed?'Reached':'Milestone')+' · '+f.title,'okr-project-milestone',f.id+'|'+m.id,['p:'+f.id,...(m.tasks||[]).map(i=>'t:'+i)]);
 }
 for(const t of visibleTasks)add('t:'+t.id,t.title,[project(t.project)?.title,t.status,t.dueDate,t.description].filter(Boolean).join(' · '),'task',t.id,['p:'+t.project,...t.predecessorIds.map(i=>'t:'+i)]);
 for(const m of data.meetings)add('m:'+m.id,m.title,[m.date,m.time,m.note].filter(Boolean).join(' · '),'open-meeting',m.id,(m.refs||[]).map(k=>String(k).replace('workflow:','p:').replace('task:','t:')));
 for(const n of data.calendarNotes)if(getCalendarNote(n.id))add('n:'+n.id,n.text.slice(0,55),n.date+' · '+n.text,'calendar-note',n.id);

 for(const x of a.values())x.links=new Set(x.links);
 for(const x of a.values())for(const key of x.links){
   const other=a.get(key);
   if(other)other.links.add(x.k);
 }
 return a;
}
let trail15=[],at15=-1,side15;
function peek15(k){
 if(!side15){
 side15=document.createElement('dialog');side15.id='panel15';side15.setAttribute('aria-label','Explore workspace');document.body.append(side15);
 side15.addEventListener('input',e=>{if(e.target.type==='search')for(const b of side15.querySelectorAll('.jump15'))b.hidden=!b.textContent.toLowerCase().includes(e.target.value.toLowerCase())})
 }
 if(!side15.open){trail15=[];at15=-1}
 trail15=trail15.slice(0,++at15);trail15.push(k);paint15();if(!side15.open)side15.showModal()
}
function paint15(){
 const map=index15(),x=map.get(trail15[at15]);
 const jump=y=>`<button class="jump15" data-action="peek15" data-value="${esc(y.k)}"><small>${({p:'Project',t:'Task',m:'Meeting',n:'Note',ms:'Milestone',dm:'Messages',kr:'Key result',cn:'Calendar note'})[y.k.split(':')[0]]}</small>${esc(y.title)}</button>`;
 side15.innerHTML=`<div class="line15">${iconButton('trail15','Back','left','-1')}${iconButton('trail15','Forward','chevron','1')}${button('peek15','Browse','search','ghost','home')}${button('wide15',side15.classList.contains('big15')?'Shrink':'Expand','layout','ghost')}${iconButton('hide15','Close','close')}</div><div class="scrollSide15">
 ${x?`<h2>${esc(x.title)}</h2><p>${esc(x.blurb||'')}</p><div class="line15">${x.action?button('go15','Open','chevron','primary',x.k):''}${button('pin15',pinLabel15(x.k),'pin','ghost',x.k)}</div><h3>Related work</h3>${[...new Set(x.links)].map(k=>map.get(k)).filter(Boolean).map(jump).join('')||'No linked items.'}`:`<h2>Explore workspace</h2><input type="search" placeholder="Find projects, tasks, meetings or notes" aria-label="Filter workspace" autofocus>${[...map.values()].map(jump).join('')}`}</div>`;
 side15.querySelectorAll('[data-action=trail15]').forEach((b,i)=>b.disabled=i?at15===trail15.length-1:!at15)
}
function searchDialog() {
  if(dialog.open||taskDialog.open||side15?.open)return;
  showDialog('Search & actions',`<input id="search-field" type="search" aria-label="Find pages, projects and tasks" autofocus placeholder="Find pages, projects, tasks and actions…"><div class="search-results" id="search-results"></div>`);
  updateSearch('');
  const input=dialog.querySelector('#search-field');
  input.addEventListener('keydown',e=>{
    if(!['ArrowDown','ArrowUp','Enter'].includes(e.key))return;
    e.preventDefault();
    const rows=[...dialog.querySelectorAll('#search-results button')];
    if(!rows.length)return;
    const i=rows.findIndex(x=>x.classList.contains('picked'));
    if(e.key==='Enter')return rows[i]?.click();
    rows[i]?.classList.remove('picked');
    const next=rows[(i+(e.key==='ArrowDown'?1:-1)+rows.length)%rows.length];
    next.classList.add('picked'); next.scrollIntoView({block:'nearest'});
  });
}
function updateSearch(query) {
  const match=title=>title?.toLowerCase().includes(query.trim().toLowerCase());
  const row=(action,id,title,mark,meta='')=>`<button type="button" data-action="${action}" data-value="${esc(id)}">${symbol(mark)}<span>${esc(title)}</span><small>${esc(meta||'')}</small></button>`;
  const group=(title,rows)=>rows.length?`<div class="eyebrow">${title}</div>`+rows.join(''):'';
  const pages=[...document.querySelectorAll('.sidebar nav [data-action=page],.identity [data-action=page].nav-button')].map(btn=>[btn.dataset.value,btn.dataset.value==='profile'?'My profile':btn.querySelector('span').textContent.trim()]).filter(([,title])=>match(title)).map(([id,title])=>row('page',id,title,pageSymbols[id]||'layout'));
  const areas=[ideaArea,...data.areas].filter(a=>match(a.title)).map(a=>row('area',a.id,a.title,a.icon));
  const projects=data.projects.filter(f=>f.area!==ideaArea.id&&projectInWork(f)&&match(f.title)).map(f=>row('workflow',f.id,f.title,'flow',area(f.area)?.title));
  const tasks=workingTasks().filter(t=>[t.title,project(t.project)?.title,area(project(t.project)?.area)?.title].some(match)).map(t=>row('open-project-task',t.id,t.title,'checklist',project(t.project)?.title));
  const box=dialog.querySelector('#search-results');
  const commands=[['peek15','home','Explore workspace','layout'],['edit-meeting','','New meeting','people'],
    ['command-view','focus','Focus mode','target'],['command-view','insights','My progress','layout'],
    ['page','templates','Create workflow from template','flow'],['page','calendar','Open calendar','timeline'],
    ['command-list','today','Today’s upcoming meetings','people'],['command-list','late','Overdue projects','clock'],
    ['command-list','blocked','Blocked tasks','lock'],['command-list','assign','Assign task or change deadline','user']];
  if(!ui.myWork.peer)commands.push(['personal-checklist','','My checklist','checklist']);
  if(data.projects.some(f=>canCreateTask(f.id)&&f.area!==ideaArea.id))commands.unshift(['command-list','create','Create task','plus']);
  const actions=commands.filter(([, ,title])=>match(title)).map(args=>row(...args));
  box.innerHTML=group('Actions',actions)+group('Projects',projects)+group('Pages',pages)+group('Work areas',areas)+group('Tasks',tasks)||'<p class="empty">No results. Try a shorter search.</p>';
  box.querySelector('button')?.classList.add('picked');
  box.onclick=e=>{if(e.target.closest('button'))dialog.close()};
}
function chooseArea(id) {
  if (!area(id)) return;
  resetBuilder();ui.canvasUndo=[];ui.idea=null;
  ui.expandedAreas.add(id);
  Object.assign(ui,{page:'area',area:id,project:null,task:null,locatedTask:null,view:'flow',editor:false,mobileOpen:false,ownerFilter:null,zoom:null,taskQuery:'',taskStatus:'',taskOrder:'priority',linkStart:null});
  render();
}
function openProject(id,item=null,view='',startBuilding=false,locatedTask=null) {
  const flow=project(id);
  if (!flow) return;
  if (flow.area===ideaArea.id) return openIdea(flow.ideaId);
  navigationIds('recent',[id,...navigationIds('recent').filter(value=>value!==id)].slice(0,6));
  resetBuilder();
  if (ui.project!==id) {ui.canvasUndo=[];ui.periods.project='';ui.calendars.project=calendarState();}
  ui.replyNote=null;ui.projectReply=null;ui.focusProjectNote=null;
  ui.expandedAreas.add(flow.area);
  const preserveView=ui.project===id && ui.page==='area';
  const building=startBuilding&&canEdit(id);
  if (building) ui.viewBeforeEdit='flow';
  ui.initialBuilder=building&&flow.owner!==ui.actor?id:null;
  Object.assign(ui,{page:'area',area:flow.area,project:id,task:item?.id || null,locatedTask,view:startBuilding?'flow':view||(preserveView?ui.view:isArchivedProject(flow)?'summary':'flow'),detail:'details',editor:building,mobileOpen:false,ownerFilter:null,zoom:null,taskQuery:'',taskStatus:'',taskOrder:'priority',timeView:'layout',linkStart:null});
  if (building) {
    ui.builderView='graph';
    ui.placement=builderPlacements.get(builderKey(id))||null;
  }
  if (dialog.open) dialog.close();
  if (item) showTask(item.id);
  else render();
}
function closeTask() {
  const opener=ui.taskReturn;
  ui.task=null;ui.taskReturn=null;ui.taskTrail=[];ui.focusNote=null;ui.replyNote=null;render();
  if (!opener) return;
  [...app.querySelectorAll('[data-action]')].find(node=>node.dataset.action===opener.action&&node.dataset.value===opener.value)?.focus({preventScroll:true});
}
taskDialog.addEventListener('cancel',event=>{event.preventDefault();closeTask();});
function showTask(id,detail='details') {
  if (!task(id)) return;
  if (!taskDialog.open) {
    ui.taskTrail=[];
    const trigger=document.activeElement?.closest('[data-action]');
    ui.taskReturn=trigger ? {action:trigger.dataset.action,value:trigger.dataset.value} : null;
  }
  const different=ui.task!==id || ui.detail!==detail;
  if (different && taskDialog.querySelector('.task-scroll')) taskDialog.querySelector('.task-scroll').scrollTop=0;
  if (ui.task!==id) ui.replyNote=null;
  ui.task=id; ui.detail=detail;
  render();
  if (different) taskDialog.querySelector('[data-action="close-task"]')?.focus({preventScroll:true});
}
const canChange = item => Boolean(item?.canEdit && !item.archived && isActiveProject(project(item.project)));
function taskMoveError(item,target) {
  if(target==='blocked')return 'Tasks appear here automatically while they have unresolved blockers.';
  if (!canChange(item)) return 'Only a task owner, project owner or admin can move this task.';
  const flow=project(item.project);
  if (!Object.hasOwn(statuses,target)) return 'Choose a valid status.';
  if (item.status===target) return '';
  if (item.status==='idea' && target!=='backlog') return 'Move the idea to Backlog first.';
  if (target==='idea' && (item.status!=='backlog'||flow.edges.some(edge=>edge.includes(item.id))||
      flow.loops.some(loop=>loop.from===item.id||loop.to===item.id)||flow.layoutArrows.some(arrow=>arrow.from===item.id||arrow.to===item.id)||flow.groups.some(group=>group.members.includes(item.id)))) {
    return 'Ideas need to be in Backlog with no workflow connections.';
  }
  if (item.status==='done') {
    if (target!=='backlog') return 'Reopen this task in Backlog first.';
    const downstream=[...reachable(flow,item.id)].slice(1).map(taskRecord);
    if (downstream.some(dependent=>['doing','done'].includes(dependent?.status))) return 'Reopen the downstream work before reopening this task.';
  }
  if ((target==='doing'||target==='done') && hasBlockers(item)) return 'Finish the prerequisite tasks first.';
  if (target==='done') {
    if (!availableDetails.has(item.id) && ui.task===item.id) return 'Wait for task details to load.';
    if (item.status!=='doing') return 'Start this task before moving it to Done.';
    if (!checklistReady(item)||rounds(item).some(loop=>!loop.optional&&loop.count<loop.target)) {
      return 'Complete the checklist, Definition of Done and review rounds first.';
    }
  }
  return '';
}
function changeStatus(item,target) {
  if (!item||item.status===target) return;
  const error=taskMoveError(item,target);
  if (error) return announce(error,'danger');
  runWrite(()=>workspaceApi.patch(item,{status:canonicalStatus[target]}),null,null,{scope:'task:'+item.id});
}
function passDialog(item,loop) {
  formDialog(loop.from===loop.to?'Record review pass':'Send back for review changes','pass-form',
    `<input type="hidden" name="id" value="${loop.id}"><p class="dim">Pass ${loop.count+1} of ${loop.target}. A note will be added to ${esc(item.title)}.</p>
    <label class="field">Review findings<textarea name="findings" required maxlength="1500" placeholder="What changed or what should the next pass address?"></textarea></label>`,'Record pass');
}
function mentionIds(body) {
  return data.team.filter(member=>[...body.matchAll(/(^|[\s(])@([a-z0-9-]+)/gi)].some(match=>match[2].toLowerCase()===member.handle)).map(member=>member.id);
}
function addNote(item,body,parentId=null) {
  const note={id:newId(),actor:ui.actor,body,at:new Date().toISOString(),mentions:mentionIds(body),parentId};
  item.notes.push(note);
  return note;
}
function repeatedTasks(flow,loop) {
  const backwards=reachable(flow,loop.from,true);
  return [...reachable(flow,loop.to)].filter(id=>backwards.has(id)).map(taskRecord).filter(Boolean);
}
function recordPass(form,fields) {
  const item=task(ui.task);
  const loop=rounds(item).find(candidate=>candidate.id===fields.get('id'));
  const findings=fields.get('findings').trim();
  if (!canChange(item) || !loop || !visibleLoop(loop) || item.status!=='doing' || hasBlockers(item) || !checklistReady(item) || loop.count>=loop.target) return formError(form,'This pass can no longer be recorded.');
  if (!findings) return formError(form,'Write the review findings.');
  const flow=project(item.project);
  return runWrite(()=>workspaceApi.review(flow,loop.id,findings),result=>{dialog.close();showTask(String(result.task_id));},form);
}
function reopenTask(item) {
  changeStatus(item,'backlog');
}
function selectionName(flow,key) {
  if (key.startsWith('dependency:')) {
    const edge=graphParts(flow,canvasItems(flow)).visEdges.get(key.slice(11));
    return edge?`${edge.fromTitle} → ${edge.toTitle}`:'Task arrow';
  }
  if (key.startsWith('layout:')) {
    const arrow=flow.layoutArrows.find(arrow=>arrow.id===key.slice(7));
    return arrow?`${shapeTitle(flow,arrow.from)} → ${shapeTitle(flow,arrow.to)}`:'Layout arrow';
  }
  if (key.startsWith('loop:')) return 'Review loop';
  return shapeTitle(flow,key) || 'Workflow item';
}
function setBuilderSelection(key,extend=false) {
  if (!extend) ui.builderSelection.clear();
  if (key) {
    if (extend&&ui.builderSelection.has(key)) ui.builderSelection.delete(key);
    else ui.builderSelection.add(key);
  }
  refreshBuilderSelection();
}
function refreshBuilderSelection() {
  const panel=app.querySelector('.canvas-panel');
  const flow=currentProject();
  if (!panel||!flow) return;
  for (const element of panel.querySelectorAll('.node[data-value],.builder-list-item')) {
    const marked=ui.builderSelection.has(element.dataset.value);
    element.classList.toggle('connect-source',marked||ui.linkStart===element.dataset.value);
    element.setAttribute('aria-pressed',String(marked));
  }
  for (const element of panel.querySelectorAll('.frame-label[data-value],.parallel-shape')) {
    element.parentElement.classList.toggle('shape-source',ui.builderSelection.has(element.dataset.value)||ui.linkStart===element.dataset.value);
  }
  for (const wire of panel.querySelectorAll('.wire-hit')) {
    const marked=ui.builderSelection.has(wire.dataset.value);
    wire.setAttribute('aria-pressed',String(marked));
    wire.previousElementSibling.classList.toggle('wire-selected',marked);
  }
  const inspector=panel.querySelector('[data-builder-inspector]');
  if(!inspector)return;
  inspector.innerHTML=builderInspector(flow);
  if(ui.builderSelection.size===1&&innerWidth<721)requestAnimationFrame(()=>inspector.scrollIntoView({block:'nearest'}));
  refreshBuilderSaveIndicator();
}
function editBuilderSelection() {
  const [key]=ui.builderSelection;
  const flow=currentProject();
  if (!key||ui.builderSelection.size!==1||!canEdit(flow?.id)) return;
  const kind=shapeKind(key);
  if (kind==='frame') editFrameDialog(shapeId(key));
  else if (kind==='group') editGroupDialog(flow,shapeId(key));
  else if (linkedNode(flow,key)) editProjectNode(key);
  else if (task(key)) editTaskDialog(task(key));
}
function canvasVersionTasks(flow) {
  return canvasItems(flow);
}
function versionPreview(snapshot,flow) {
  const available=new Set(canvasVersionTasks(flow).map(item=>item.id));
  const nodes=new Map(snapshot.nodes.filter(node=>available.has(node.id)).map(node=>[node.id,node]));
  const points=[...nodes.values()];
  const boxes=[...points.map(point=>({...point,width:0,height:0})),...snapshot.frames];
  if (!boxes.length) return '<p class="detail-empty">This canvas was empty.</p>';
  const x=Math.min(...boxes.map(point=>point.x))-56,y=Math.min(...boxes.map(point=>point.y))-56;
  const w=Math.max(...boxes.map(point=>point.x+point.width))-x+56,h=Math.max(...boxes.map(point=>point.y+point.height))-y+56;
  const position=box=>'<rect x="'+box.x+'" y="'+box.y+'" width="'+box.width+'" height="'+box.height+'" rx="10"/>';
  return `<svg class="canvas-version-map" viewBox="${x} ${y} ${w} ${h}" role="img" aria-label="Saved positions of ${points.length} visible task circles and ${snapshot.frames.length} frames">
    ${snapshot.frames.map(position).join('')}
    ${snapshot.edges.filter(([a,b])=>nodes.has(a)&&nodes.has(b)).map(([a,b])=>{
      const from=nodes.get(a),to=nodes.get(b);
      return `<path d="M${from.x} ${from.y} L${to.x} ${to.y}"/>`;
    }).join('')}
    ${points.map(point=>`<circle cx="${point.x}" cy="${point.y}" r="29"><title>${esc(workflowShape(flow,point.id)?.title)}</title></circle>`).join('')}
  </svg>`;
}
function showCanvasVersions(id='') {
  const flow=currentProject();
  if (!canEdit(flow?.id)) return;
  const versions=flow.canvasVersions||[];
  const version=versions.find(entry=>entry.id===id)||versions[0];
  showDialog('Canvas versions',`<form id="canvas-version-form" class="canvas-version-save">
    ${textField('name','Name this layout','',70)}<button type="submit" class="btn primary">${symbol('plus')} Save version</button>
    <p class="form-error" role="alert" hidden></p></form>
    ${version?`<div class="canvas-version-list">${versions.map(entry=>`<button type="button" class="version-choice" data-action="canvas-versions" data-value="${entry.id}" aria-pressed="${version.id===entry.id}"><strong>${esc(entry.name)}</strong><small>${esc(ownerName(entry.actor))} · ${esc(shortTime(entry.at))}</small></button>`).join('')}</div>
      <div class="canvas-version-preview">${versionPreview(version.snapshot,flow)}</div>
      <p class="dim version-scope">Restore the layout, arrows and groups. Task details, progress and access stay current.</p>
      <div class="form-actions">${button('restore-canvas-version','Review restore','undo','',version.id)}</div>`:'<div class="detail-empty">Save a version to preview or restore this layout later.</div>'}`);
  if (id) dialog.querySelector(`[data-action="canvas-versions"][data-value="${version?.id}"]`)?.focus({preventScroll:true});
}
function saveCanvasVersion(form,fields,flow) {
  if (!canEdit(flow?.id)) return;
  const name=fields.get('name').trim();
  if (!name) return formError(form,'Enter a version name.');
  return runWrite(()=>workspaceApi.canvasVersion(flow,'version',{name}),result=>showCanvasVersions(result.id),form);

}
function confirmCanvasRestore(id) {
  const flow=currentProject();
  const version=flow?.canvasVersions?.find(entry=>entry.id===id);
  if (!canEdit(flow?.id)||!version) return;
  formDialog('Restore canvas layout?','canvas-restore-form',
    `<input type="hidden" name="id" value="${version.id}">
      <p class="version-scope">Restore <strong>${esc(version.name)}</strong> for tasks still on this canvas. A backup of the current version will be saved first.</p>`,'Restore layout');
}
function applyCanvasRestore(form,fields,flow) {
  const version=flow?.canvasVersions?.find(entry=>entry.id===fields.get('id'));
  if (!canEdit(flow?.id)||!version) return;
  return runWrite(()=>workspaceApi.canvasVersion(flow,'restore',{version_id:version.id}),()=>dialog.close(),form);
}

function canvasSnapshot(flow) {
  ui.canvasUndo.push({
    flow:flow.id,
    shape:structuredClone({edges:flow.edges,groups:flow.groups,frames:flow.frames,loops:flow.loops,projectNodes:projectNodes(flow),
      layoutArrows:flow.layoutArrows,removedLoops:flow.removedLoops || [],layoutReady:Boolean(flow.layoutReady)}),
    nodes:data.tasks.filter(item=>item.project===flow.id).map(item=>({id:item.id,x:item.x,y:item.y,archived:Boolean(item.archived)}))
  });
}
function restoreBuilderHistory(direction) {
  const flow=currentProject();
  if (!ui.editor||!canEdit(flow?.id)||builderDrafts.has(builderKey(flow.id))) return;
  const canvas=builderHistory.get(builderKey(flow.id))?.previous(direction,flow.canvasRevision);
  if (!canvas) return;
  // Schedule changes use the project scheduler. Geometry history tracks only the layout.
  const pending={...canvas,start_date:flow.savedCanvas?.start_date||'',end_time:projectCutoff(flow)};
  saveBuilderCanvas(flow,pending,direction,()=>{ui.builderSelection.clear();});
}
function removeBuilderSelection() {
  const flow=currentProject();
  if (!ui.editor||!canEdit(flow?.id)||!ui.builderSelection.size) return;
  const keys=[...ui.builderSelection];
  const nodes=projectTasks(flow.id).filter(item=>keys.includes(item.id));
  const edgeKeys=new Set();
  const model=graphParts(flow,canvasItems(flow));
  for (const key of keys.filter(key=>key.startsWith('dependency:'))) {
    for (const edge of model.visEdges.get(key.slice(11))?.edges || []) edgeKeys.add(edge.join('/'));
  }
  canvasSnapshot(flow);
  for (const node of nodes) node.archived=true;
  if (flow.projectNodes) flow.projectNodes=flow.projectNodes.filter(node=>!ui.builderSelection.has(node.id));
  flow.edges=flow.edges.filter(edge=>!edgeKeys.has(edge.join('/'))&&!edge.some(id=>ui.builderSelection.has(id)));
  flow.groups=flow.groups.filter(group=>!ui.builderSelection.has(groupKey(group.id))).map(group=>({
    ...group,members:group.members.filter(id=>!ui.builderSelection.has(id))
  })).filter(group=>group.members.length>=2);
  flow.frames=flow.frames.filter(frame=>!ui.builderSelection.has(frameKey(frame.id)));
  flow.layoutArrows=flow.layoutArrows.filter(arrow=>!ui.builderSelection.has('layout:'+arrow.id)&&shapeExists(flow,arrow.from)&&shapeExists(flow,arrow.to));
  const removedLoops=flow.loops.filter(loop=>ui.builderSelection.has('loop:'+loop.id)||ui.builderSelection.has(loop.from)||
    ui.builderSelection.has(loop.to)||loop.from!==loop.to&&!reachable(flow,loop.to).has(loop.from));
  if (removedLoops.length) {
    flow.removedLoops ||= [];
    flow.removedLoops.push(...removedLoops);
    flow.loops=flow.loops.filter(loop=>!removedLoops.includes(loop));
  }
  resetBuilder();
  record(nodes.length===1?'Removed task '+nodes[0].title:'Removed workflow items',nodes.length===1?nodes[0]:null,flow.id,{relatedTasks:nodes.map(item=>item.id)},true);
  render();announce(nodes.length?'Task removed from the workflow and archived.':'Removed from the workflow.');
  document.querySelector('[data-action="undo-canvas"]')?.focus({preventScroll:true});
}
function tidyCanvas() {
  const flow=currentProject();
  if (!canEdit(flow?.id)) return false;
  const changed=arrangeCanvas(flow);
  if (changed) persistCanvas(flow);
  ui.timeView='layout';ui.zoom=null;
  document.querySelector('.canvas')?.scrollTo(0,0);
  return changed;
}
function arrangeCanvas(flow) {
  const items=[...rawProjectTasks(flow.id),...projectNodes(flow)];
  const improved=tidyWorkflow(flow,items);
  const changes=[
    ...[...improved.tasks].map(([id,box])=>[linkedNode(flow,id)||taskRecord(id),box]),
    ...[...improved.frames].map(([id,box])=>[flow.frames.find(item=>item.id===id),box])
  ].filter(([item,box])=>Object.entries(box).some(([field,value])=>item[field]!==value));
  for (const [item,box] of changes) Object.assign(item,box);
  return changes.length>0;
}

function resetBuilder() {
  ui.placement=null;
  ui.builderTool='select';
  ui.builderSelection.clear();
  ui.linkStart=null;
}
function freeTaskPosition(projectId, preferred) {
  const used=[...rawProjectTasks(projectId),...projectNodes(project(projectId))];
  if (preferred&&preferred.x<=3900&&preferred.y<=3900&&
      used.every(other=>Math.hypot(preferred.x-other.x,preferred.y-other.y)>=86)) return preferred;
  let index=0,x=90,y=100;
  while (used.some(other=>Math.hypot(x-other.x,y-other.y)<85)) {
    index++;x=90+index%7*111;y=100+Math.floor(index/7)*99;
  }
  return {x,y};
}
function startCircle(point, {predecessorId='',copy=null}={}) {
  if (!ui.editor || !canCreateTask(ui.project)) return;
  if (builderDrafts.has(builderKey(ui.project))) return announce('Finish saving the layout before adding a task.','danger');
  const existing=builderPlacements.get(builderKey(ui.project));
  if (existing?.input&&Object.values(existing.input).some(Boolean)) {
    ui.placement=existing;
    render();
    app.querySelector('#canvas-task-form [name="title"]')?.focus();
    return;
  }
  resetBuilder();
  ui.placement={kind:'circle',id:newId(),predecessorId,copy,
    x:gridCoordinate(point.x,53,3900,ui.builderSnap),
    y:gridCoordinate(point.y,56,3900,ui.builderSnap),
    input:copy?{title:('Copy of '+copy.title).slice(0,80),
      checklist:(copy.workflowChecklist||[]).map(entry=>entry.title).join('\n'), definition:copy.dod.map(entry=>entry.label).join('\n')}:{}};
  builderPlacements.set(builderKey(ui.project),ui.placement);
  render();
  app.querySelector('#canvas-task-form [name="title"]')?.focus();
}
function frameContents(flow,frame,items=[...rawProjectTasks(flow.id).filter(item=>item.status!=='idea'),...projectNodes(flow)]) {
  return [frame,...flow.frames.filter(other=>containsFrame(frame,other)),...items.filter(item=>containsPoint(frame,item))];
}
function frameAtPoint(flow,point) {
  const nearest=frameHierarchy(flow.frames).slice().reverse().find(({frame})=>containsPoint(frame,point));
  return nearest ? frameKey(nearest.frame.id) : '';
}
function startRectangle(box,predecessorId='') {
  if (!ui.editor||!canEdit(ui.project)) return;
  if (builderDrafts.has(builderKey(ui.project))) return announce('Finish saving the layout before adding a rectangle.','danger');
  const existing=builderPlacements.get(builderKey(ui.project));
  if (existing?.input&&Object.values(existing.input).some(Boolean)) {
    ui.placement=existing;
    render();
    return app.querySelector('#canvas-task-form [name="title"]')?.focus();
  }
  resetBuilder();
  ui.placement={kind:'frame',id:newId(),predecessorId,input:{},...box};
  builderPlacements.set(builderKey(ui.project),ui.placement);
  render();
  document.querySelector('#canvas-task-form input')?.focus();
}
function editFrameDialog(id) {
  const flow=currentProject();
  if (!ui.editor||!canEdit(flow?.id)) return;
  const frame=flow.frames.find(item=>item.id===id);
  if (!frame) return;
  editorDialog('Edit rectangle','frame-form','rectangle',`<input type="hidden" name="id" value="${frame.id}">
    <div class="editor-section">${textField('title','Rectangle name',frame.title,80)}
    <div class="frame-fields">${[['x','Left',16,3790],['y','Top',16,3824],['width','Width',110,3884],['height','Height',76,3884]].map(([key,label,min,max])=>
      `<label class="field">${label}<input type="number" name="${key}" required min="${min}" max="${max}" value="${frame[key]}"></label>`).join('')}</div>
    ${button('remove-frame','Remove rectangle','trash','ghost',frame.id)}</div>`,'Save rectangle');
}
function saveFrame(form,fields,flow) {
  if (!ui.editor||!canEdit(flow.id)) return;
  const frame=flow.frames.find(item=>item.id===fields.get('id'));
  if (!frame) return;
  const title=fields.get('title').trim();
  if (!title) return formError(form,'Name the rectangle.');
  const x=Number(fields.get('x')),y=Number(fields.get('y'));
  const resized=frameBox({x,y},{x:x+Number(fields.get('width')),y:y+Number(fields.get('height'))});
  const dx=resized.x-frame.x,dy=resized.y-frame.y;
  for (const item of frameContents(flow,frame)) {item.x+=dx;item.y+=dy;}
  Object.assign(frame,resized,{title});
  persistCanvas(flow,()=>dialog.close(),form);
}
function shapeTitle(flow,key) {
  if (shapeKind(key)==='frame') return flow.frames.find(item=>item.id===shapeId(key))?.title;
  if (shapeKind(key)==='group') return flow.groups.find(item=>item.id===shapeId(key)&&visibleGroup(item))?.title;
  const item=workflowShape(flow,key);
  return item?.project===flow.id&&!item.archived&&item.status!=='idea'?item.title:undefined;
}
function connectShapes(flow,from,to) {
  if (!canEdit(flow.id)||!shapeTitle(flow,from)||!shapeTitle(flow,to)) return;
  if (shapeKind(from)==='frame'||shapeKind(to)==='frame') {
    if (from===to || flow.layoutArrows.some(arrow=>arrow.from===from&&arrow.to===to)) return;
    flow.layoutArrows.push({id:newId(),from,to});
    return persistCanvas(flow,()=>{ui.linkStart=null;});
  }
  const result=connectEdges(flow,endpointMembers(flow,from),endpointMembers(flow,to));
  if (result.error) return announce(result.error,'danger');
  if (linkedNode(flow,from)||linkedNode(flow,to)) {
    flow.edges=result.edges;
    return persistCanvas(flow,()=>{ui.linkStart=null;});
  }
  const edges=result.edges.filter(([a,b])=>!flow.edges.some(([prior,next])=>prior===a&&next===b));
  runWrite(()=>workspaceApi.dependencies(edges.map(([a,b])=>({from:a,to:b,action:'add'}))),()=>{
    ui.linkStart=null;
  });
}
function showLayoutArrows() {
  const flow=currentProject();
  if (!canEdit(flow?.id)) return;
  showDialog('Layout arrows',`<div class="search-results">${flow.layoutArrows.filter(arrow=>shapeTitle(flow,arrow.from)&&shapeTitle(flow,arrow.to)).map(arrow=>`<div class="detail-line">
    <span>${esc(shapeTitle(flow,arrow.from))} → ${esc(shapeTitle(flow,arrow.to))}</span>
    ${iconButton('remove-layout-arrow','Remove layout arrow','close',arrow.id)}</div>`).join('')||'<p class="dim">Draw an arrow from or to a rectangle.</p>'}</div>`);
}

function createWorkflowTask(flow,status,point,fields) {
  const created={id:idFor('task',data.tasks),project:flow.id,icon:'circle',status,x:point.x,y:point.y,notes:[],...fields};
  data.tasks.push(created);
  recordTask('Created '+created.title,created,{kind:'create',recipients:recipientsFor(created.owners,'assigned')});
  return created;
}
function saveCanvasTask(form,fields,flow) {
  if (!flow||!canEdit(flow.id)||!ui.placement) return;
  const preset=taskPresets(flow.area).find(entry=>entry.id===fields.get('preset'));
  const title=fields.get('title').trim()||preset?.title;
  if (!title) return formError(form,ui.placement.kind==='frame'?'Name the rectangle.':'Enter a task name.');
  if (ui.placement.kind==='frame') {
    const {x,y,width,height}=ui.placement;
    const frame={id:idFor('rectangle',flow.frames),title,x,y,width,height};
    flow.frames.push(frame);
    resetBuilder();ui.builderSelection.add(frameKey(frame.id));ui.timeView='layout';
    record('Drew rectangle '+title,null,flow.id);
    render();announce('Rectangle added.');
    return;
  }
  const duration=fields.get('durationDays');
  const issue=durationIssue(duration);
  if (issue) return formError(form,issue);
  const created=createWorkflowTask(flow,'backlog',ui.placement,{
    title,description:'', owners:[flow.owner||ui.actor],collaboratorIds:[],durationDays:Number(duration),importance:5,
    checklist:(preset?.checklist||[]).map(label=>({label,done:false})),
    dod:(preset?.dod||[]).map(label=>({label,done:false}))
  });
  resetBuilder();ui.builderSelection.add(created.id);
  render();
  document.querySelector(`.node[data-value="${created.id}"]`)?.focus({preventScroll:true});
  announce('Task circle added.');
}
function connectEdges(flow,from,to) {
  const next={...flow,edges:flow.edges.slice()};
  for (const start of from) for (const end of to) {
    const fromItem=workflowShape(flow,start),toItem=workflowShape(flow,end);
    if (fromItem?.project!==flow.id||toItem?.project!==flow.id) return {error:'Choose two steps in this workflow.'};
    if (reachable(next,end).has(start)) return {error:'This dependency would create a cycle. Use a review loop for repeated work.'};
    if (next.edges.some(([a,b])=>a===start&&b===end)) continue;
    if (!toItem.targetProjectId&&['doing','done'].includes(toItem.status)&&(fromItem.status!=='done'||hasBlockers(fromItem))) return {error:'A task already started cannot gain an unfinished prerequisite.'};
    next.edges.push([start,end]);
  }
  if (next.edges.length===flow.edges.length) return {error:'These tasks are already connected.'};
  if (flow.groups.some(group=>group.members.some(id=>group.members.some(other=>other!==id&&reachable(next,id).has(other))))) {
    return {error:'This dependency makes two tasks in a parallel group wait on one another.'};
  }
  return {edges:next.edges};
}
function selectBuilderShape(id,extend=false) {
  const flow=currentProject();
  const tool=ui.builderTool;
  const kind=shapeKind(id);
  if (tool==='select') {setBuilderSelection(id,extend);return;}
  if (tool==='group') {
    if (kind!=='task'||linkedNode(flow,id)) return;
    if (ui.builderSelection.has(id)) ui.builderSelection.delete(id);
    else ui.builderSelection.add(id);
    refreshBuilderSelection();
    return;
  }
  if (['frame','place','project'].includes(tool)) return;
  if (tool==='loop'&&(kind!=='task'||linkedNode(flow,id))) {announce('Select a task circle for the review loop.');return;}
  if (!ui.linkStart) {ui.linkStart=id;render();return;}
  if (tool==='connect') {
    if (ui.linkStart===id) {ui.linkStart=null;render();return;}
    connectShapes(flow,ui.linkStart,id);
  }
  if (tool==='loop') {
    const from=ui.linkStart;
    if (from!==id&&!reachable(flow,id).has(from)) {
      announce('Choose an earlier task that leads to the review task.');
      return;
    }
    ui.linkStart=null;render();
    editLoopDialog(flow,'',{from,to:id});
  }
}

function saveBuilderTaskProperties(form, fields, flow) {
  const item=task(form.dataset.task);
  if (!ui.editor||!canChange(item)||flow?.id!==item.project) return;
  const title=fields.get('title').trim();
  const owner=fields.get('owner');
  if (!title) return formError(form,'Enter a task name.');
  if (owner!==item.owners[0]&&!person(owner)) return formError(form,'Select an active workspace member.');
  const changes={};
  if (title!==item.title) changes.title=title;
  if (owner!==item.owners[0]) changes.owner_id=Number(owner);
  const key=builderKey('task/'+item.id);
  if (!Object.keys(changes).length) {
    builderEdits.delete(key);
    refreshBuilderSelection();
    return refreshBuilderSaveIndicator();
  }
  builderSavingTasks.add(item.id);
  refreshBuilderSaveIndicator();
  const submitted={...builderEdits.get(key)?.fields};
  const done=()=>{
    builderSavingTasks.delete(item.id);
    const draft=builderEdits.get(key);
    if (!draft||sameCanvas(submitted,draft.fields)) builderEdits.delete(key);
    else draft.revision=task(item.id)?.updatedAt||draft.revision;
  };
  return runWrite(()=>workspaceApi.patch({id:item.id, updatedAt:form.dataset.revision},changes),done,form,{
    scope:'task:'+item.id,
    apply:result=>updateConfirmedTask(data,result),
    reconcile:'fallback',
    onFailure:message=>{
      const draft=builderEdits.get(key);
      if (draft) draft.error=message;
    },
  }).finally(()=>{
    builderSavingTasks.delete(item.id);
    refreshBuilderSaveIndicator();
    if (!form.isConnected && ui.project===item.project && ui.builderSelection.has(item.id)) refreshBuilderSelection();
  });
}
function builderGroup(target='') {
  const flow=currentProject();
  if (!flow||!canEdit(flow.id)||builderDrafts.has(builderKey(flow.id))) return false;
  const existing=flow.groups.find(group=>group.id===target);
  const selected=[...ui.builderSelection];
  const members=[...new Set([...(existing?.members||[]),...selected])];
  if (members.length<2||members.some(id=>task(id)?.project!==flow.id)) return false;
  if (flow.groups.some(group=>group!==existing&&group.members.some(id=>members.includes(id)))) {
    announce('A task can belong to one parallel group.','danger');
    return false;
  }
  if (members.some(id=>members.some(other=>other!==id&&reachable(flow,id).has(other)))) {
    announce('Parallel tasks must be independent.','danger');
    return false;
  }
  const visibleFrames=frameHierarchy(flow.frames).slice().reverse();
  const destination=visibleFrames.find(({frame})=>containsPoint(frame,task(members[0])))?.frame;
  const home=id=>visibleFrames.find(({frame})=>containsPoint(frame,task(id)))?.frame;
  if (members.some(id=>home(id)!==destination)) {
    announce('Move the selected tasks into the same section before grouping.','danger');
    return false;
  }
  const group=existing||{id:newId(),title:flow.groups.length?'Parallel tasks '+(flow.groups.length+1):'Parallel tasks'};
  group.members=members;
  if (!existing) flow.groups.push(group);
  resetBuilder();
  ui.builderSelection.add(groupKey(group.id));
  arrangeCanvas(flow);
  persistCanvas(flow);
  return true;
}

function builderOptions(){if(canEdit(ui.project))wf9Menu(true);}
function wf9Menu(edit){
  const flow=currentProject();
  const group=(title,body)=>body?`<section><h3>${title}</h3>${body}</section>`:'';
  const fit=button('fit','Fit to canvas','fit');
  const view=(!edit&&ui.timeView==='schedule'?'':button('workflow-arrow-options','Arrow visibility','checklist'))+
    (edit&&flow.deadlineMode!=='none'?button('wf9-timeline','Timeline','timeline'):'')+
    (edit&&flow.id!=='unassigned'?button('workflow-schedule','Edit deadlines','clock','',flow.id):'')+
    (canEdit(flow.id)?button('workflow-md-text','Import, export & AI prompt','file','',flow.id):'');
  showDialog(edit?'Workflow tools':'Workflow options',`<div class="wf9-menu">
    ${edit?group('Draw and arrange',button('builder-tool','Pan canvas','pointer','','pan')+button('builder-tool','Draw section','rectangle','','frame')+button('builder-tool','Draw review loop','loop','','loop')+`<button type="button" class="btn" data-action="builder-snap" aria-pressed="${ui.builderSnap}">${symbol('layout')}Snap to grid</button>`+button('move-task','Move by coordinates','fit')):''}
    ${edit?group('Manage',button('canvas-versions','Canvas versions','clock')+button('dependencies','Task dependencies','link')+button('layout-arrows','Layout arrows','flow')+button('groups','Parallel groups','board')+button('loops','Review loops','loop')):''}
    ${group('View and sharing',view||fit)}</div>`);
}
function displayDateChange(previous,next) {
  const label=date=>date?asDate(date,true):'Unscheduled';
  return `<span class="date-comparison"><span class="date-before"><small>Current</small><del>${label(previous)}</del></span>${symbol('chevron')}<span class="date-after"><small>Proposed</small><strong>${label(next)}</strong></span></span>`;
}
function impactRows(title,rows,conflicts,dateFor) {
  if (!rows.length) return '';
  const conflictIds=new Set(conflicts.map(item=>item.id));
  return `<div class="impact-group"><h4>${title} <span>${rows.length}</span></h4><ul>
    ${rows.map(row=>{
      const date=dateFor(row);
      const conflict=conflictIds.has(row.id);
      return `<li class="${conflict?'impact-warning':''}"><span>${esc(row.title)}</span>
        <span>${conflict?symbol('alert')+' Conflict · ':''}${date?asDate(date,true):'Unscheduled'}</span></li>`;
    }).join('')}</ul></div>`;
}
function scheduleImpactMarkup(flow,nextPlans,changedTask=null,durationDays=null) {
  const before=projectSchedules.get(flow.id),after=nextPlans.get(flow.id);
  const moved=projectTasks(flow.id).filter(item=>{
    const from=before.dates.get(item.id), to=after.dates.get(item.id);
    return item!==changedTask&&(from?.startDate!==to?.startDate||from?.dueDate!==to?.dueDate);
  });
  const affected=[...(flow.milestones||[])].filter(entry=>!entry.completed && entry.tasks.some(id=>{
    const next=after.dates.get(id)?.handoffDate;
    return next>entry.deadline&&next!==before.dates.get(id)?.handoffDate;
  }));
  const linkedProjects=data.projects.filter(other=>other!==flow&&isActiveProject(other)&&
    projectSchedules.get(other.id)?.finish!==nextPlans.get(other.id)?.finish);
  const deferred=affected.length?`<p class="impact-warning">${symbol('alert')} Planned work would finish after ${affected.length} milestone ${affected.length===1?'target':'targets'}.</p>`:'';
  return `<div class="impact-dates">
    ${changedTask?`<p><span>Task duration</span> <strong>${durationDays?daysLabel(durationDays):'Not estimated'}</strong></p>`:''}
    <p><span>Estimated project finish</span> ${displayDateChange(before.finish,after.finish)}</p>
    </div>
    ${impactRows('Tasks with shifted dates',moved,[],item=>after.dates.get(item.id)?.dueDate)}
    ${impactRows('Milestone targets',affected,affected,entry=>entry.deadline)}
    ${impactRows('Linked projects with shifted finishes',linkedProjects,[],other=>nextPlans.get(other.id)?.finish)}
    ${deferred}`;
}
function scheduleDateInput(name,label,date,required=false) {
  return `<label class="field">${esc(label)}<input type="date" name="${name}" lang="${esc(navigator.language)}"
    value="${esc(date)}" min="0001-01-01" max="9999-12-31" ${required?'required':''}></label>`;
}
function quickScheduleDates() {
  return `<div class="schedule-quick-dates" aria-label="Quick dates">
    ${button('schedule-preset','Today','','ghost','0')}
    ${button('schedule-preset','Tomorrow','','ghost','1')}
    ${button('schedule-preset','Next week','','ghost','7')}
    ${button('schedule-preset','Use duration','','ghost','duration')}
  </div>`;
}
function applySchedulePreset(mode,trigger) {
  const form=trigger.closest('form');
  const start=form?.elements?.startDate||form?.elements?.scheduleStart;
  const due=form?.elements?.dueDate||form?.elements?.deadline;
  const estimate=form?.elements?.durationDays||form?.elements?.scheduleDuration;
  if (!start||!due||!estimate) return;
  const next=mode==='duration' ? start.value||today() : offsetScheduleDate(today(),Number(mode));
  if (!next) return;
  if (mode==='duration'&&!isDuration(estimate.value)) return formError(form,'Enter a duration to calculate the deadline.');
  start.value=next;
  if (isDuration(estimate.value)) due.value=offsetScheduleDate(next,Number(estimate.value)-1);
  start.dispatchEvent(new Event('input',{bubbles:true}));
}
function scheduleTaskDialog(id,_target='',shift=0,newDue='') {
  const item=task(id);
  if (!canChange(item)) return;
  const flow=project(item.project);
  if (flow?.deadlineMode==='none') return workflowScheduleDialog(flow.id);
  formDialog('Task dates','task-schedule-form',`<input type="hidden" name="id" value="${esc(item.id)}">
    <input type="hidden" name="scheduleRevision" value="${esc(item.updatedAt)}">
    <p class="schedule-task-name">${symbol(item.icon)} <strong>${esc(item.title)}</strong></p>
    <div class="schedule-date-fields">
      ${scheduleDateInput('startDate','Start date',offsetScheduleDate(item.recordedStart,shift))}
      ${scheduleDateInput('dueDate','Deadline',newDue||offsetScheduleDate(item.recordedDue,shift))}
    </div>
    <div class="form-actions">
      ${button('quick-due','Tomorrow','','ghost','1')}${button('quick-due','In one week','','ghost','7')}
      ${button('quick-due','Clear deadline','','ghost','clear')}
    </div>`,'Save dates');
  dialog.querySelector('[name="dueDate"]').focus();
}
function saveTaskSchedule(form,fields) {
  const item=task(fields.get('id'));
  if (!canChange(item)||project(item.project)?.deadlineMode==='none') return;
  const startDate=fields.get('startDate'),dueDate=fields.get('dueDate');
  if (startDate&&!isScheduleDate(startDate)||dueDate&&!isScheduleDate(dueDate)||
      startDate&&dueDate&&startDate>dueDate) return formError(form,'Choose a deadline on or after the start date.');
  const updates=[{id:Number(item.id),expected_updated_at:fields.get('scheduleRevision'),
    start_date:startDate||null,due_date:dueDate||null,duration_days:item.durationDays}];
  return runWrite(()=>workspaceApi.taskSchedule(updates),()=>dialog.close(),form,{scope:'task:'+item.id});
}
function workflowScheduleDialog(id,shift=0) {
  const flow=project(id);
  if (!canManageProject(flow)||flow.id==='unassigned') return;
  const mode=flow.deadlineMode||'optional';
  formDialog('Workflow deadlines','workflow-schedule-form',`<input type="hidden" name="id" value="${esc(id)}">
    <input type="hidden" name="scheduleRevision" value="${flow.canvasRevision}">
    <fieldset class="deadline-modes"><legend class="sr-only">Deadline mode</legend>
      <label>${symbol('flow')}<span><strong>No deadlines</strong><small>Plan with dependencies.</small></span>
        <input type="radio" name="mode" value="none" ${mode==='none'?'checked':''}></label>
      <label>${symbol('clock')}<span><strong>Optional deadlines</strong><small>Date the workflow or individual tasks.</small></span>
        <input type="radio" name="mode" value="optional" ${mode==='optional'?'checked':''}></label>
    </fieldset>
    <div class="workflow-deadline-date" ${mode==='none'?'hidden':''}>
      ${scheduleDateInput('deadline','Workflow deadline',offsetScheduleDate(flow.scheduleDeadline,shift))}
      <div class="form-actions">${button('quick-due','In one week','','ghost','7')}${button('quick-due','Clear deadline','','ghost','clear')}</div>
    </div>`,'Save deadlines');
  const form=dialog.querySelector('#workflow-schedule-form');
  form.addEventListener('change',event=>{
    if (event.target.name==='mode') form.querySelector('.workflow-deadline-date').hidden=event.target.value==='none';
  });
}
function saveWorkflowSchedule(form,fields) {
  const flow=project(fields.get('id'));
  if (!canManageProject(flow)||flow.id==='unassigned') return;
  const mode=fields.get('mode');
  const deadline=mode==='none'?flow.scheduleDeadline:fields.get('deadline');
  if (deadline&&!isScheduleDate(deadline)) return formError(form,'Choose a valid deadline.');
  const revision=Number(fields.get('scheduleRevision'));
  return runWrite(()=>workspaceApi.workflowSchedule({...flow,canvasRevision:revision},{
    deadline,deadline_mode:mode,
  }),()=>{
    if (mode==='none') ui.timeView='layout';
    dialog.close();
  },form);
}

function reviewSchedule(form,values,content) {
  const signature=JSON.stringify(values);
  if (form.dataset.approvedImpact===signature) return false;
  const preview=form.querySelector('[data-schedule-impact]');
  if (form.getAttribute('id')==='task-form') showEditorSection(form,'schedule');
  form.dataset.reviewImpact=signature;
  form.querySelector('[type="submit"]').hidden=true;
  form.querySelector('.form-error').hidden=true;
  preview.hidden=false;
  preview.className='schedule-impact';
  preview.innerHTML=`<h3 tabindex="-1">Schedule impact preview</h3>
    ${typeof content==='function'?content():content}
    <div class="impact-actions">${button('apply-schedule','Apply schedule change','check','primary')}</div>`;
  preview.querySelector('h3').focus();
  return true;
}
function resetScheduleReview(form) {
  delete form.dataset.reviewImpact;
  delete form.dataset.approvedImpact;
  form.querySelector('[data-schedule-impact]').hidden=true;
  form.querySelector('[type="submit"]').hidden=false;
}

function saveTask(form,fields) {
  const item=task(fields.get('id'));
  const flow=item ? project(item.project) : fields.has('calendarProject')?
    calendarProjects().find(p=>p.id===fields.get('calendarProject')):currentProject();
  if (item ? !canChange(item) : !canCreateTask(flow?.id)) return;
  const title=fields.get('title').trim();
  const owners=fields.getAll('owners');
  const status=fields.get('startingStatus')||'backlog';
  const definition=fields.getAll('dod').map(label=>label.trim()).filter(Boolean).join('\n');
  if (!title) return editorError(form,'details','Enter a task name.',form.elements.title);
  if (owners.length!==1) return editorError(form,'details','Select one accountable owner.');
  const changes={
    title,description:fields.get('description').trim(),owner_id:Number(owners[0]),
    contributor_ids:fields.getAll('contributors').map(Number),
    priority:priorityByImportance(Number(fields.get('importance'))),
    definition_of_done:definition,
    checklist:fields.getAll('checklist').map(text=>text.trim()).filter(Boolean),
  };
  if(!item&&fields.has('calendarProject')){
    changes.start_date=fields.get('calendarStart');
    changes.due_date=fields.get('calendarDue');
    if(changes.due_date<changes.start_date)return editorError(form,'details','Deadline must follow or match the start.',form.elements.calendarDue);
  }
  if (fields.has('visibility')) {
    const visibility=fields.get('visibility');
    const allowed=visibility==='private'?fields.getAll('allowedMembers').map(Number):[];
    const current=item?.visibility==='private'?'private':'workspace';
    const currentAllowed=current==='private'?(item.allowedMembers||[]).map(Number):[];
    if (!item || visibility!==current || allowed.length!==currentAllowed.length ||
        allowed.some(id=>!currentAllowed.includes(id))) {
      changes.visibility=visibility;
      changes.allowed_members=allowed;
    }
  }
  if (item && item.updatedAt === fields.get('expectedUpdatedAt')) {
    if (changes.owner_id === Number(item.owners[0])) delete changes.owner_id;
    const currentContributors = new Set(item.collaboratorIds.map(Number));
    if (currentContributors.size === changes.contributor_ids.length &&
        changes.contributor_ids.every(member => currentContributors.has(member))) delete changes.contributor_ids;
  }
  const createId=item ? null : (form.dataset.createId ||= newId());
  const request=()=>item
    ? workspaceApi.patch({id:item.id, updatedAt:fields.get('expectedUpdatedAt')}, changes)
    : workspaceApi.create({...changes,
        project_id:flow.id==='unassigned'?null:Number(flow.id), status:canonicalStatus[status], duration_days:null,
        client_create_id:createId,
      });
  return runWrite(request,result=>{
    if (!dialog.open || !dialog.contains(form)) return;
    dialog.close();
    ui.task=String(result.id);
    ui.detail='details';
  },form,{
    scope:item ? 'task:'+item.id : 'create:'+createId,
    reconcile:item ? 'fallback' : true,
    apply:item ? result=>{
      if (!updateConfirmedTask(data,result)) return false;
      availableDetails.delete(item.id);
      detailsErrors.delete(item.id);
      return true;
    } : result=>insertConfirmedTask(data,result),
  });
}
function saveWorkflow(form,fields) {
  const areaId=fields.get('area');
  if (!canManageArea(areaId)) return;
  const title=fields.get('title').trim();
  const draft=project(fields.get('id'));
  if (draft && !isAdmin()) return;
  const owner=person(fields.get('owner'))?.id || '';
  const error=!title?'Enter a project name.':data.projects.some(flow=>flow!==draft&&flow.area===areaId&&flow.title.toLowerCase()===title.toLowerCase())?'A project with this name already exists in this area.':'';
  if (error) {
    if (!draft) setKickoffStep(form,'details');
    return editorError(form,'details',error,form.elements.title);
  }
  const template=draft?null:templateById(fields.get('template'));
  if (!draft&&template&&form.dataset.reviewedTemplate!==template.id) {
    if (form.dataset.section==='template-preview') {
      form.dataset.reviewedTemplate=template.id;
      return setKickoffStep(form,'kpis');
    }
    form.querySelector('[data-editor-section="template-preview"]').innerHTML=templateOverview(template);
    return setKickoffStep(form,'template-preview');
  }
  if (!draft && form.dataset.section!=='kpis') return setKickoffStep(form,'kpis');
  const scheduleStart=fields.get('scheduleStart'),templateDuration=fields.get('templateDuration');
  if (!draft&&!isScheduleDate(scheduleStart)) {
    setKickoffStep(form,'details');
    return editorError(form,'details','Set the project start date.',form.elements.scheduleStart);
  }
  if (template?.tasks.some(item=>!item.idea&&!isDuration(item.durationDays))&&!isDuration(templateDuration))
    return editorError(form,'kpis','Set a default duration in days for the template tasks.',form.elements.templateDuration);
  const kpis=[];
  if (!draft) {
    const names=new Set();
    for (const [i,{label,target}] of kickoffMetrics(fields).entries()) {
      if (!label&&!target) continue;
      const name=label.toLowerCase();
      const row=form.querySelectorAll('.kickoff-row')[i];
      if (!label||!target) return editorError(form,null,'Enter both a metric and its target.',row.querySelector(label?'[name="kpi-target"]':'[name="kpi-label"]'));
      if (names.has(name)) return editorError(form,null,'This metric already exists.',row.querySelector('[name="kpi-label"]'));
      names.add(name);kpis.push({label,target,id:newId(),result:''});
    }
  }
  if (!owner) return editorError(form,'details','Choose a project owner.');
  const changes={
    title,description:fields.get('description').trim(),owner_id:Number(owner),
    process_id:areaId.startsWith('area-')?Number(areaId.slice(5)):null,
    start_date:scheduleStart,kpis,template:template?.id,duration:Number(templateDuration)||1,
  };
  const action=!draft?'create':(title===draft.title&&changes.description===(draft.description||'')?'move_area':'edit');
  return runWrite(()=>workspaceApi.project(draft,action,changes),result=>{
    dialog.close();
    openProject(String(result.id),null,'',!draft&&!template);
  },form);
}

function saveGroup(form,fields,flow) {
  const title=fields.get('title').trim();
  const members=fields.getAll('members');
  const existing=flow.groups.find(item=>item.id===fields.get('id'));
  if (!title) return formError(form,'Enter a group name.');
  if ((existing&&!visibleGroup(existing))||members.some(id=>task(id)?.project!==flow.id)) return formError(form,'Choose visible tasks in this workflow.');
  if (members.length<2) return formError(form,'Select at least two parallel tasks.');
  if (members.some(id=>members.some(other=>other!==id&&reachable(flow,id).has(other)))) return formError(form,'These tasks depend on one another. Parallel tasks must be independent.');
  const group={id:existing?.id||newId(),title,members};
  if (existing) Object.assign(existing,group);
  else flow.groups.push(group);
  arrangeCanvas(flow);
  persistCanvas(flow,()=>dialog.close(),form);
}
function saveDependency(form,fields,flow) {
  const remove=fields.get('remove');
  const from=endpointMembers(flow,fields.get('from'));
  const to=endpointMembers(flow,fields.get('to'));
  if (remove && (from.length || to.length)) return formError(form,'Add or remove a dependency in a single change.');
  const edge=remove ? flow.edges[Number(remove)] : null;
  if (!edge && (!from.length || !to.length)) return formError(form,'Choose both endpoints or an existing dependency to remove.');
  const changes=edge ? [{from:edge[0],to:edge[1],action:'remove'}]
    : from.flatMap(a=>to.map(b=>({from:a,to:b,action:'add'})));
  if (changes.every(change=>linkedNode(flow,change.from)||linkedNode(flow,change.to))) {
    if (edge) flow.edges=flow.edges.filter(item=>item!==edge);
    else flow.edges=[...flow.edges,...changes.map(change=>[change.from,change.to])];
    return persistCanvas(flow,()=>{ui.linkStart=null;dialog.close();},form);
  }
  return runWrite(()=>workspaceApi.dependencies(changes),()=>{ui.linkStart=null;dialog.close();},form);
}
function saveLoop(form,fields,flow) {
  const existing=flow.loops.find(loop=>loop.id===fields.get('id'));
  const from=fields.get('from'), to=fields.get('to'), target=Number(fields.get('target'));
  const count=existing?.count || 0;
  if (task(from)?.project!==flow.id||task(to)?.project!==flow.id||(existing&&!visibleLoop(existing))) return formError(form,'Choose visible tasks in this workflow.');
  if (from!==to&&!reachable(flow,to).has(from)) return formError(form,'Choose an earlier task that has a dependency path to the review task.');
  if (flow.loops.some(loop=>loop!==existing&&loop.from===from&&loop.to===to)) return formError(form,'This review loop already exists.');
  if (count>0&&(from!==existing.from||to!==existing.to)) return formError(form,'Keep the endpoints of a review loop once a pass has been recorded.');
  const optional=fields.has('optional');
  if (!optional&&task(from)?.status==='done'&&target>count) return formError(form,'Reopen the review task before requiring another pass.');
  const loop={ id:existing?.id||idFor('loop',flow.loops),from,to,target,count,optional };
  if (existing) Object.assign(existing,loop);
  else flow.loops.push(loop);
  return persistCanvas(flow,()=>dialog.close(),form);
}
function savePerson(form,fields) {
  if (!isAdmin()) return;
  const member=person(fields.get('id'));
  const name=fields.get('name').trim(), handle=fields.get('handle').trim().toLowerCase();
  const role=fields.get('role'), roleTitle=fields.get('roleTitle').trim(), color=fields.get('color');
  if (!name||!/^[a-z0-9-]+$/.test(handle)) return formError(form,'Enter a name and a handle using letters, digits or hyphens.');
  if (!['Admin','Member'].includes(role)) return formError(form,'Choose an available access level.');
  if (data.team.some(item=>item!==member&&item.handle===handle)) return formError(form,'That mention handle is already in use.');
  if (member?.id===ui.actor&&role!=='Admin') return formError(form,'Switch to another admin before changing your own admin role.');
  if (!member) return formError(form,'Choose an existing member.');
  return runWrite(()=>workspaceApi.profile(member.id,{name,handle,roleTitle,color,role:role.toLowerCase()}),()=>dialog.close(),form);
}
function saveArea(form,fields) {
  if (!isAdmin()) return formError(form,'Only Core administrators can save work areas.');
  const id=fields.get('id');
  const title=fields.get('title').trim(), lead=fields.get('lead');
  if (!title) return formError(form,'Enter a work area name.');
  if (id && (!id.startsWith('area-') || !area(id))) return formError(form,'This work area is no longer available.');
  return runWrite(()=>workspaceApi.area(id,{
    action:'area', title, owner_id:lead?Number(lead):null, expected_updated_at:fields.get('updatedAt')||undefined,
  }),()=>{if (dialog.contains(form)) dialog.close();},form,{
    apply:({area:row})=>{
      applyConfirmedWorkArea(data.areas,row);
      return true;
    },
    reconcile:false,
  });
}
function periodFilter(scope) {
  return `<label class="period-control"><span class="sr-only">Filter by period</span><select data-period-filter="${scope}">${(scope==='meetings'?[['next7','Next 7 days'],...periodChoices]:periodChoices).map(([id,label])=>option(id,label,ui.periods[scope]||'')).join('')}</select></label>`;
}
function selectedCalendar() {
  if (ui.page==='calendar' && ui.calendarScope==='team') return data.sharedCalendars.find(row=>row.id===ui.sharedId);
}
function calendarPicker(scope) {
  const current=selectedCalendar(),value=current?.id||scope;
  return `<select aria-label="Calendar picker" data-calendar-picker>
    ${option('mine','My calendar',value)}${option('team','Team calendar',value)}
    ${data.sharedCalendars.map(row=>option(row.id,row.name,value)).join('')}
    ${isAdmin()?`<optgroup label="Manage">${current?option('@edit','Edit calendar'):''}${option('@new','+ New calendar')}</optgroup>`:''}</select>`;
}
function sharedNoteRow(note={}) {
  return `<div class="shared-note"><input type="date" name="day" required aria-label="Note date" value="${esc(note.date||activeCalendar().state.date)}">
    <input name="note" aria-label="Note text" maxlength="500" placeholder="Add a note or clear to remove" value="${esc(note.title||'')}"></div>`;
}
function editSharedCalendar(row) {
  if (!isAdmin()) return;
  const selected=new Set(row?.refs);
  const group=(title,items)=>`<details class="shared-source"><summary>${title} · ${items.length}</summary>${items.map(([key,label])=>
    `<label><input type="checkbox" name="refs" value="${esc(key)}" ${selected.has(key)?'checked':''}>${esc(label)}</label>`).join('')}</details>`;
  formDialog(row?'Edit calendar':'New team calendar','shared-calendar-form',`
    <input type="hidden" name="id" value="${esc(row?.id||'')}"><input type="hidden" name="revision" value="${esc(row?.revision||'')}">
    ${textField('name','Calendar name',row?.name||'')}
    <p>Visible to the team. Areas include their projects, tasks and milestones. Choose individual items below to add more.</p>
    ${group('Work areas',data.areas.map(a=>['a:'+a.id,a.title]))}
    ${group('Projects',data.projects.filter(projectInWork).map(p=>['p:'+p.id,p.title]))}
    ${group('Tasks',workingTasks().filter(t=>t.visibility!=='private').map(t=>['t:'+t.id,t.title+' · '+(project(t.project)?.title||'')]))}
    ${group('Meetings',data.meetings.map(m=>['m:'+m.id,m.title+' · '+asDate(m.date)]))}
    ${group('Team notes',data.calendarNotes.filter(n=>n.visibility==='team').map(n=>['n:'+n.id,n.text.slice(0,100)]))}
    <h3>Calendar notes</h3><div id="shared-notes">${(row?.notes||[]).map(sharedNoteRow).join('')}${sharedNoteRow()}</div>
    ${button('shared-add','Another note','plus','ghost')}${row?button('shared-remove','Delete calendar','trash','ghost'):''}`,'Save calendar');
}
function saveSharedCalendar(form,remove=false) {
  if (!isAdmin()||!form) return;
  const fields=new FormData(form),days=fields.getAll('day');
  const notes=fields.getAll('note').map((title,i)=>({title:title.trim(),date:days[i]})).filter(n=>n.title);
  const payload={id:fields.get('id'),revision:fields.get('revision'),name:fields.get('name').trim(),refs:fields.getAll('refs'),notes,remove};
  if (remove&&!confirm('Delete this calendar and its calendar notes? Linked records will be kept.')) return;
  runWrite(()=>workspaceApi.sharedCalendar(payload),result=>{
    dialog.close();
    selectCalendar(remove?'team':result.id);
  },form);
}
function selectCalendar(value) {
  const date=activeCalendar().state.date;
  ui.sharedId=data.sharedCalendars.find(row=>row.id===value)?.id;
  ui.calendarScope=value==='mine'?'mine':'team';
  Object.assign(activeCalendar().state,{date,area:'',owner:'',kind:'',dayView:'all',search:''});
}
function calendarIncludes(flow,refs) {
  return !refs||refs.has('p:'+flow.id)||refs.has('a:'+flow.area);
}
function activeCalendar() {
  const scope=ui.page==='calendar'?(ui.calendarScope||'mine'):ui.page==='mine'&&ui.myView==='calendar'?'mine':'project';
  return {scope,state:ui.calendars[scope]};
}
function calendarSource(scope,start,end) {
  const own=scope==='mine',specific=scope==='project';
  const current=selectedCalendar(),keys=current&&new Set(current.refs);
  const flows=data.projects.filter(flow=>specific?flow.id===ui.project:projectInWork(flow)&&calendarIncludes(flow,keys));
  const included=new Set(flows.map(flow=>flow.id));
  const tasks=activeTasks().filter(item=>(included.has(item.project)||keys?.has('t:'+item.id))&&(!own||item.owners.includes(ui.actor))&&
    (item.status!=='idea'||own&&item.project==='unassigned'&&Boolean(item.dueDate||item.startDate)));
  const taskIds=new Set(tasks.map(item=>item.id));
  const entries=tasks.map(item=>{
    const flow=project(item.project);
    return {kind:'task',action:'task',id:item.id,title:item.title,projectName:flow?.title,context:flow?.title,date:item.dueDate||item.startDate,
      startDate:item.startDate,durationDays:item.durationDays,deadline:isScheduleDate(item.dueDate),done:item.status==='done',needsSchedule:isOpen(item)&&!item.dueDate,
      owners:item.owners,area:flow?.area};
  });
  const state=activeCalendar().state;
  if (current||state.kind==='project'||state.mode==='timeline') for (const flow of flows) {
    const dates=tasks.filter(t=>t.project===flow.id).flatMap(t=>[t.startDate,t.dueDate]).filter(Boolean).sort();
    if (own&&!tasks.some(t=>t.project===flow.id)) continue;
    entries.push({kind:'project',action:'calendar-project',id:flow.id,title:flow.title,projectName:flow.title,
      context:area(flow.area)?.title||'',area:flow.area,owners:flow.owner?[flow.owner]:[],
      startDate:flow.scheduleStart||dates[0],date:flow.scheduleDeadline||dates.at(-1)||flow.scheduleStart});
  }
  for (const flow of flows) for (const milestone of flow.milestones||[]) {
    if (own&&flow.owner!==ui.actor&&!milestone.tasks.some(id=>taskIds.has(id))) continue;
    entries.push({kind:'milestone',action:'calendar-project',id:flow.id,title:milestone.title,context:flow.title,
      date:milestone.deadline,done:milestone.completed,area:flow.area,owners:flow.owner?[flow.owner]:[]});
  }
  for (const meeting of meetingsInWindow(data,start,end)) {
    const refs=meetingProjectRefs([...meeting.refs,...meeting.followups]);
    const related=refs.map(ref=>ref.startsWith('workflow:')?project(ref.slice(9)):ref.startsWith('task:')?project(task(ref.slice(5))?.project):null).filter(Boolean);
    if (keys&&!keys.has('m:'+meeting.id)&&!related.some(flow=>keys.has('a:'+flow.area))) continue;
    if (own&&!meetingParticipant(meeting,ui.actor)) continue;
    if (specific&&!related.some(flow=>included.has(flow.id))) continue;
    const meta={id:meeting.id,title:meeting.title,projectName:related.map(p=>p.title).join(', ')||'Meetings',date:meeting.date,owners:[...new Set([meeting.owner,...(meeting.participants||[])])],area:related[0]?.area,areas:related.map(flow=>flow.area)};
    if (!meeting.google?.cancelled) entries.push({...meta,done:Boolean(meeting.completedAt),kind:'meeting',action:'open-meeting',context:ownerName(meeting.owner),
      time:meeting.time,end:meeting.end,repeat:Boolean(meeting.seriesId)});
    if (meeting.pinnedNote&&meeting.note?.trim()) entries.push({...meta,kind:'note',action:'open-pinned-meeting',
      context:meeting.time+' · '+ownerName(meeting.owner),pinned:true,text:meeting.note});
  }
  if (!specific) for (const note of data.calendarNotes) {
    if (keys&&!keys.has('n:'+note.id)) continue;
    if (own?note.actor!==ui.actor:note.visibility!=='team') continue;
    entries.push({kind:'note',action:'calendar-note',id:note.id,title:note.text.trim().split('\n')[0].slice(0,95),
      context:ownerName(note.actor)+(note.visibility==='personal'?' · Private':''),date:note.date,owners:[note.actor],pinned:note.pinned,text:note.text});
  }
  if (current) current.notes.forEach((note,i)=>entries.push({...note,kind:'note',action:'shared-read',
    id:String(i),text:note.title,context:current.name,owners:[]}));
  return {entries,areas:data.areas,team:data.team};
}
function getCalendarNote(id) {
  const note=data.calendarNotes.find(entry=>entry.id===id&&(entry.visibility==='team'||entry.actor===ui.actor));
  return note?{...note,editable:note.actor===ui.actor}:undefined;
}
function saveCalendarNote(form,{id,...fields}) {
  const entry=id?getCalendarNote(id):null;
  if (id&&!entry?.editable) return;
  runWrite(()=>workspaceApi.calendarNote(entry,entry?'PATCH':'POST',fields),()=>dialog.close(),form);
}
function removeCalendarNote(id) {
  const entry=getCalendarNote(id);
  if (!entry?.editable) return;
  runWrite(()=>workspaceApi.calendarNote(entry,'DELETE'),()=>dialog.close());
}
function createCalendar() {
  return calendarUI({canAdd:()=>calendarProjects().length>0,esc,symbol,option,button,iconButton,userName:ownerName,formDialog,render,dialog,formError,
    saveNote:saveCalendarNote,removeNote:removeCalendarNote,getNote:getCalendarNote,source:calendarSource,getScope:activeCalendar,
    isDateEditor:scope=>scope!=='project',canPin:isAdmin});
}

function profilePage() {
  const member=currentActor();
  return hero('Personal workspace','My profile','',button('logout','Sign out','exit','ghost')+
    (isAdmin()?button('my-work-members','Team boards','people','ghost'):''))+
    `<div class="profile-layout"><aside class="panel profile-cover" style="--person:${esc(member.color)}">
      ${avatar(member,'large')}<h2>${esc(member.name)}</h2>
      ${member.pronouns?`<p>${esc(member.pronouns)}</p>`:''}<p>${esc(roleTitle(member))}</p>
      <span class="status">${symbol(member.role==='Admin'?'admin':'user')}${esc(member.role)}</span>
      </aside><section class="panel">
        <header class="panel-head"><h2>Profile settings</h2></header>
        <form id="profile-form" class="profile-fields">
          ${textField('name','Display name',member.name,80)}
          ${textField('roleTitle','Title',member.roleTitle||'',120)}
          ${textField('handle','Mention handle',member.handle,60)}
          <label class="field">Pronouns <input type="text" name="pronouns" maxlength="40" autocomplete="off" value="${esc(member.pronouns)}" placeholder="Optional"></label>
          <label class="field">Gender <small>Optional · visible in this profile</small><input type="text" name="gender" maxlength="60" autocomplete="off" value="${esc(member.gender)}" placeholder="Prefer not to say"></label>
          <label class="field">Profile color <input type="color" name="color" value="${esc(member.color)}"></label>

          <label class="field">Time zone<select name="timeZone">${[...new Set([member.timeZone||'Asia/Tehran','UTC',...(Intl.supportedValuesOf?.('timeZone')||['Asia/Tehran','Europe/Berlin','America/New_York'])])].map(zone=>option(zone,zone,member.timeZone||'Asia/Tehran')).join('')}</select></label>
          <p>Save changes to your time zone before editing your weekly hours.</p>
          ${button('edit20','My schedule','clock','ghost')}
          <div class="avatar-picker">
            <label class="field">Profile photo <input type="file" name="photo" accept="image/png,image/jpeg,image/webp,image/gif,image/avif"></label>
            ${member.photo?button('profile-remove-photo','Remove photo','trash','ghost'):''}
          </div>
          <p class="form-error" role="alert" hidden></p>
          <div class="form-actions"><button type="submit" class="btn primary">${symbol('check')} Save profile</button></div>
        </form>
      </section></div>`+profileReminders();
}
const reminderTypes={custom:'Personal',task:'Task',project:'Project',meeting:'Meeting'};
const reminderRepeats={once:'Once',daily:'Daily',weekly:'Weekly'};
const systemReminderTypes={
  'daily-report':{label:'Daily report',action:'Open daily report',icon:'journal'},
  'meeting-agenda':{label:'Admin reminder',action:'Open meeting agenda',icon:'people'},
};
const systemReminderLink=entry=>entry.reason==='daily-report'
  ?'#page=daily&date='+encodeURIComponent(entry.reminderTarget)
  :'#page=meetings&meeting='+encodeURIComponent(entry.reminderTarget)+'&agenda=1';
let reminderTimer,deliveringReminders=false;
const reminderTime=value=>new Date(value).toLocaleString(undefined,{dateStyle:'medium',timeStyle:'short'});
const reminderInput=value=>{
  const date=new Date(value);
  return new Date(+date-date.getTimezoneOffset()*60000).toISOString().slice(0,16);
};

function reminderChoices(type) {
  if (type==='task') return activeTasks().map(item=>[item.id,item.title]);
  if (type==='project') return data.projects.filter(flow=>flow.id!=='unassigned'&&!flow.ideaId).map(flow=>[flow.id,flow.title]);
  if (type==='meeting') return data.meetings.filter(item=>/^\d+$/.test(item.id)&&!item.completedAt).map(item=>[item.id,item.title]);
  return [];
}
function profileReminders() {
  return `<section class="panel profile-reminders" aria-label="Reminders">
    <header><div class="profile-reminders-heading"><span class="tile-icon">${symbol('clock')}</span>
      <div><h2>Reminders</h2><small>Delivered to your Inbox</small></div></div>
      ${button('reminder-edit','New reminder','plus','primary')}</header>
    <form id="system-reminder-form" class="system-reminder-settings">
      <label class="field">${symbol('journal')} Daily report reminder <small>Workspace time · Tehran</small>
        <input type="time" name="reportTime" required value="${esc(data.reminderSettings.reportTime||defaultReminderSettings.reportTime)}"></label>
      <label class="field">${symbol('people')} Meeting reminder <small>Hours before the meeting</small>
        <input type="number" name="meetingLeadHours" min=".25" max="168" step=".25" required value="${esc(data.reminderSettings.meetingLeadHours??defaultReminderSettings.meetingLeadHours)}"></label>
      <button class="btn ghost" type="submit">Save reminder times</button><p class="form-error" role="alert" hidden></p>
    </form>
    <div class="profile-reminder-list">${data.reminders.map(row=>{
      const window=reminderWindow(row);
      const label=row.paused?'Paused':window.due!==undefined?'Due now':window.next?reminderTime(window.next):'Delivered';
      const related=reminderChoices(row.type).find(([id])=>id===row.target)?.[1];
      return `<article class="profile-reminder-row">
        <div><strong>${esc(row.title)}</strong><small>${reminderTypes[row.type]} · ${reminderRepeats[row.repeat]}${related?' · '+esc(related):''}</small></div>
        <span class="reminder-date">${esc(label)}</span>
        ${iconButton('reminder-edit','Edit '+row.title,'edit',row.id)}
        ${row.repeat!=='once'||!row.deliveredAt?iconButton('reminder-pause',(row.paused?'Resume ':'Pause ')+row.title,row.paused?'play':'clock',row.id):''}</article>`;
    }).join('')||'<p class="detail-empty">No reminders yet.</p>'}</div>
  </section>`;
}
function editReminder(id) {
  const row=data.reminders.find(entry=>String(entry.id)===id);
  formDialog(row?'Edit reminder':'New reminder','reminder-form',`
    <input type="hidden" name="id" value="${esc(id)}">
    ${textField('title','Remind me to',row?.title,100)}
    <div class="reminder-form-grid">
      ${selectField('type','Remind me about',Object.entries(reminderTypes).map(([key,label])=>option(key,label,row?.type||'custom')).join(''))}
      ${selectField('repeat','Repeat',Object.entries(reminderRepeats).map(([key,label])=>option(key,label,row?.repeat||'once')).join(''))}
    </div>
    <label class="field reminder-target" hidden>Related item<select name="target"></select></label>
    <label class="field">Date and time <small>Your device’s local time</small><input type="datetime-local" name="at" required value="${reminderInput(row?.at||Date.now()+3600000)}"></label>
    <label class="field">Note<textarea name="note" rows="3" maxlength="800">${esc(row?.note)}</textarea></label>
    ${row?button('reminder-remove','Delete reminder','trash','ghost',row.id):''}`, 'Save reminder');
  const form=dialog.querySelector('#reminder-form');
  const populate=()=>{
    const type=form.elements.type.value;
    const target=form.elements.target;
    target.parentElement.hidden=type==='custom';
    target.disabled=type==='custom';
    target.required=type!=='custom';
    const choices=reminderChoices(type);
    if (type===row?.type&&row.target&&!choices.some(([id])=>id===row.target)) choices.push([row.target,'Previously linked item']);
    target.innerHTML=option('','Choose an item',row?.target||'')+choices.map(([id,title])=>option(id,title,row?.target||'')).join('');
  };
  form.elements.type.addEventListener('change',populate);
  populate();
}
function saveReminder(form,fields) {
  const title=fields.get('title').trim();
  const at=Date.parse(fields.get('at'));
  if (!title||!Number.isFinite(at)) return formError(form,'Enter a title and a valid date and time.');
  return runWrite(()=>workspaceApi.reminders({action:'save',id:fields.get('id')||null,title,
    at:new Date(at).toISOString(),type:fields.get('type'),target:fields.get('target')||'',repeat:fields.get('repeat'),
    note:fields.get('note').trim()}),()=>dialog.close(),form);
}

function refreshReminderIndicator() {
  const entry=app.querySelector('[data-action="page"][data-value="inbox"]');
  const count=badgeCount();
  let badge=entry?.querySelector('.unread-count');
  if (!count) return badge?.remove();
  if (!entry) return;
  if (!badge) {
    badge=document.createElement('span');
    badge.className='unread-count';
    entry.append(badge);
  }
  badge.textContent=String(count);
  badge.setAttribute('aria-label',count+' unread');
}
// Delivery belongs to the durable server worker. Refresh only the Inbox projection.
function schedulePersonalReminders(){
  clearTimeout(reminderTimer);
  reminderTimer=setTimeout(deliverPersonalReminders,60000);
}
async function deliverPersonalReminders(){
  if(!stateLoaded||document.hidden||deliveringReminders||writes.busy()) return schedulePersonalReminders();
  deliveringReminders=true;
  try {
    const result=await workspaceApi.inbox();
    data.notifications=result.notifications.map(notificationRecord);
    data.reminders=result.my_reminders;
    if(ui.page==='inbox'&&!dialog.open&&!taskDialog.open) render();
    else refreshReminderIndicator();
  } catch { /* Reconcile after reconnecting. */ }
  finally {deliveringReminders=false;schedulePersonalReminders();}
}
document.addEventListener('visibilitychange',()=>{
  if (document.visibilityState==='visible'&&stateLoaded) deliverPersonalReminders();
});

const monday16=d=>dayAt(dayIndex(d)-(new Date(d+'T00:00Z').getUTCDay()+6)%7);
function move16(d,mode,n){
 if(mode!=='month')return dayAt(dayIndex(d)+n*(mode==='day'?1:7));
 const x=new Date(d.slice(0,7)+'-01T00:00Z');x.setUTCMonth(x.getUTCMonth()+n);return x.toISOString().slice(0,10)
}
const date16=(d,mode)=>mode==='month'?d.slice(0,7)+'-01':mode==='week'?monday16(d):d;
const name16=(d,mode)=>mode==='month'?new Date(d).toLocaleDateString('en',{month:'long',year:'numeric',timeZone:'UTC'}):mode==='week'?asDate(monday16(d))+' – '+asDate(dayAt(dayIndex(monday16(d))+6)):asDate(d,true);
function planLink16(k,id){
 if(ui.myWork.peer)return announce('Return to your own board to edit your checklist.');
 const x=k==='task'?task(id):project(id);if(!x)return;
 ui.plan16=ui.plan16||today();ui.period16=ui.period16||'week';
 formDialog('Add to my checklist','link16',`<input type="hidden" name="ref" value="${k}:${esc(id)}">${textField('text','Checklist item',x.title.slice(0,160),160)}
 ${selectField('scope','Plan for',['month','week','day'].map(k=>option(k,k[0].toUpperCase()+k.slice(1),ui.period16)).join(''))}
 <label class="field">Date within the period<input name="date" type="date" value="${ui.plan16}" required></label><small>Month and week items have no individual due day. Checking this off only updates your private list.</small>`,'Add to checklist')
}
function add16(form,v){
 const scope=v.get('scope')||ui.period16||'week',d=v.get('date')||ui.plan16||today();
 return runWrite(()=>workspaceApi.myWork({action:'check-add',text:v.get('text'),scope16:scope,date16:date16(d,scope),ref16:v.get('ref')||''}),()=>{ui.plan16=d;ui.period16=scope;openPersonalChecklist()},form)
}
function openPersonalChecklist(focus=''){
 if(ui.myWork.peer)return announce('Return to your own board to edit your checklist.');
 const d=ui.plan16||today(),mode=ui.period16||'week',start=monday16(d),month=d.slice(0,7);
 const items=data.personalChecklist,here=items.filter(x=>x.scope16===mode&&x.date16===date16(d,mode));
 const children=mode==='month'?Array.from({length:6},(_,i)=>dayAt(dayIndex(monday16(month+'-01'))+7*i)).filter(x=>x.slice(0,7)<=month):mode==='week'?Array.from({length:7},(_,i)=>dayAt(dayIndex(start)+i)):[];
 const inView=items.filter(x=>x.date16&&(mode==='month'?(x.date16.slice(0,7)===month||x.scope16==='week'&&children.includes(x.date16)):mode==='week'?x.scope16!=='month'&&monday16(x.date16)===start:x.scope16==='day'&&x.date16===d));
 const row=x=>`<div class="row16 ${x.done?'checked16':''}"><input type="checkbox" aria-label="Complete ${esc(x.text)}" data-personal-check="${x.id}" ${x.done?'checked':''}><span>${esc(x.text)}</span>${x.ref16?button('ref16','Open','link','ghost',x.ref16):''}${iconButton('dateItem16','Reschedule','timeline',x.id)}${iconButton('personal-check-remove','Remove','close',x.id)}</div>`;
 const section=(title,rows)=>rows.length?`<h4>${title}</h4>${rows.map(row).join('')}`:'';
 showDialog('My checklist',`<section class="personal-checklist plan16">
 ${tabs12('period16',[['month','Month'],['week','Week'],['day','Day']],mode)}
 <div class="line15">${iconButton('move16','Previous','left','-1')}<strong>${name16(d,mode)}</strong>${iconButton('move16','Next','chevron','1')}${button('move16','Today','','ghost','0')}</div>
 <small>${inView.filter(x=>x.done).length} of ${inView.length} complete · Private to you</small>
 <form id="personal-check-form" class="line15"><input id="personal-check-title" name="text" required maxlength="160" placeholder="Add to this ${mode}"><button type="submit" class="btn primary">Add</button><p class="form-error" hidden></p></form>
 ${section('This '+mode,here)}
 ${children.map(x=>{const wk=mode==='month',rows=inView.filter(r=>wk?r.scope16!=='month'&&monday16(r.date16)===x:r.scope16==='day'&&r.date16===x);
 return `<div class="child16"><button data-action="child16" data-value="${x}"><span>${wk?name16(x,'week'):new Date(x).toLocaleDateString('en',{weekday:'short',day:'numeric',month:'short',timeZone:'UTC'})}</span><small>${rows.length?rows.filter(t=>t.done).length+'/'+rows.length:'Add'} ›</small></button>${rows.map(row).join('')}</div>`}).join('')}
 ${!inView.length&&mode==='day'?'<p>No items for this day. Week items stay in Week.</p>':''}
 ${section('Unscheduled',items.filter(x=>!x.date16))}</section>`);
 dialog.classList.add('personal-check-dialog');
 const target=[...dialog.querySelectorAll('[data-personal-check]')].find(input=>input.dataset.personalCheck===focus);
 (target||dialog.querySelector('#personal-check-title'))?.focus();
}
function dateItem16(id){
 const x=data.personalChecklist.find(x=>String(x.id)===id);if(!x)return;
 formDialog('Reschedule item','reschedule16',`<input type="hidden" name="id" value="${id}">${selectField('scope','Plan for',['month','week','day'].map(k=>option(k,k,x.scope16||'week')).join(''))}<label class="field">Date in period<input type="date" name="date" value="${x.date16||ui.plan16||today()}" required></label>`,'Save')
}
async function saveProfile(form,fields) {
  const submit=form.querySelector('[type="submit"]');
  if (submit.disabled) return;
  const member=currentActor();
  const name=fields.get('name').trim();
  const pronouns=fields.get('pronouns').trim(),gender=fields.get('gender').trim(),color=fields.get('color'),timeZone=fields.get('timeZone');
  if (!name||!/^#[a-f\d]{6}$/i.test(color)) return formError(form,'Enter a display name and profile color.');
  const file=fields.get('photo');
  submit.disabled=true;
  try {
    const photo=file?.size?await profilePhoto(file):member.photo;
    await runWrite(()=>workspaceApi.profile(null,{
      name,pronouns,gender,color,photo,timeZone,
      roleTitle:fields.get('roleTitle').trim(),handle:fields.get('handle').trim(),
    }),null,form);
  } catch (error) {
    if (form.isConnected) formError(form,error.message||'The photo could not be opened.');
  } finally { submit.disabled=false; }
}

function reportControls(source) {
  return `<div class="report-download" role="group" aria-label="Report preview and downloads">
    ${button('preview-report','Preview','journal','ghost',source)}
    ${reportDownloads(source)}</div>`;
}
const reportDownloads=source=>
  button('export-report','PDF','download','ghost',source+'|pdf')+
  button('export-report','Markdown','download','ghost',source+'|md');
const reportText=(text,kind='text')=>({kind,text});
const reportHeading=text=>reportText(text,'heading');
const reportCheck=(text,done)=>({kind:'check',text,done});
const reportMeta=(...rows)=>rows.filter(([,value])=>value).map(([label,value])=>({label,value}));
const localReportTime=stamp=>stamp&&Number.isFinite(Date.parse(stamp))?
  asDate(today(stamp),true)+' · '+dayTime(stamp)+' (Tehran)':'';
function reportReference(ref,extras={}) {
  const [kind,id]=ref.split(':');
  if (kind==='task') {
    const item=task(id);
    if (!item) return null;
    const detail=[project(item.project)?.title,readableStatus(item),extras.detail].filter(Boolean).join(' · ');
    return {kind:extras.kind||kind,ref,text:item.title,detail};
  }
  const item=kind==='idea'?ideaRecord(id):kind==='workflow'?project(id):null;
  return item?{kind,ref,text:item.title,detail:area(item.area)?.title}:null;
}
async function workflowReportSections(flow) {
  if (!flow||flow.id==='unassigned') return [];
  const [detail, feedback]=await Promise.allSettled([
    workspaceApi.projectReportData(flow.id),workspaceApi.projectFeedbackReport(flow.id),
  ]);
  const details=detail.status==='fulfilled'?detail.value:{};
  const contextual=feedback.status==='fulfilled'?feedback.value:{};
  const rows=projectTasks(flow.id);
  const done=rows.filter(item=>item.status==='done').length;
  const sections=[reportHeading('Workflow progress'),reportText(`${done} of ${rows.length} visible tasks completed.`),
    reportText(`Review status · ${(flow.workflowReview?.state||'active').replaceAll('_',' ')}`)];
  const logged=rows.filter(t=>Object.keys(t.effort?.totals||{}).length);
  if(logged.length)sections.push(reportHeading('Effort'),...logged.map(t=>reportReference('task:'+t.id,{detail:effortText(t)})));
  const waiting=rows.filter(t=>isOpen(t)&&hasBlockers(t));
  if(waiting.length)sections.push(reportHeading('Blocked work'),...waiting.map(t=>reportReference('task:'+t.id,{detail:'Waiting on prerequisites'})));
  for (const [label,items] of [
    ['Overdue tasks',rows.filter(item=>isOpen(item)&&isOverdue(item))],
    ['Upcoming deadlines',rows.filter(item=>isOpen(item)&&isScheduleDate(item.dueDate)&&item.dueDate>=today()).sort((a,b)=>a.dueDate.localeCompare(b.dueDate))],
  ]) {
    if (items.length) sections.push(reportHeading(label),...items.map(item=>reportReference(`task:${item.id}`,{detail:asDate(item.dueDate,true)})).filter(Boolean));
  }
  const noteText=(entry,label)=>[`${label} · ${entry.author?.name||ownerName(String(entry.actor||''))}`,
    localReportTime(entry.updated_at||entry.created_at||entry.at),
    entry.mentions?.length?`Mentioned ${entry.mentions.map(member=>typeof member==='object'?member.name:ownerName(String(member))).join(', ')}`:'',
    entry.body].filter(Boolean).join('\n');
  const ordinary=[...(flow.notes||[]).map(entry=>noteText(entry,'Project note')),
    ...(details.notes||[]).map(entry=>noteText(entry,entry.parent_id?'Task reply':'Task note'))];
  if (ordinary.length) sections.push(reportHeading('Project and task notes'),...ordinary.map(item=>reportText(item,'note')));
  const parents=new Map((contextual.notes||[]).filter(entry=>!entry.parent_id).map(entry=>[entry.id,entry]));
  for (const [label,resolved] of [['Open contextual feedback',false],['Resolved discussions',true]]) {
    const entries=(contextual.notes||[]).filter(entry=>Boolean((parents.get(entry.parent_id)||entry).resolved_at)===resolved);
    if (entries.length) sections.push(reportHeading(label),...entries.map(entry=>reportText(noteText(entry,entry.context.title||'Contextual note'),'note')));
  }
  if (details.checklist?.length) sections.push(reportHeading('Checklist activity'),...details.checklist.map(item=>reportCheck([
    item.title,task(String(item.origin_task_id))?.title,item.assigned_to?.name?`Assigned to ${item.assigned_to.name}`:'',
    item.completed_at?[item.completed_by?.name,localReportTime(item.completed_at)].filter(Boolean).join(' · '):'',
  ].filter(Boolean).join(' · '),item.is_completed)));
  if (details.review?.length) sections.push(reportHeading('Workflow review history'),...details.review.map(item=>reportText([
    `Revision ${item.revision}`, (item.decision||item.state).replaceAll('_',' '),
    ownerName(String(item.reviewed_by||item.submitted_by||'')),localReportTime(item.reviewed_at||item.submitted_at),
  ].filter(Boolean).join(' · '))));
  if (details.activity?.length) sections.push(reportHeading('Recent team activity'),...details.activity.map(item=>{
    const ref=reportReference(`task:${item.task_id}`,{kind:'activity',detail:localReportTime(item.at)});
    return ref?{...ref,body:item.action.replace(/^task\./,'').replaceAll('_',' ')+' · '+ownerName(String(item.actor_id||''))}:null;
  }).filter(Boolean));
  if (details.limited||contextual.before) sections.push(reportText('This report includes the most recent collaboration records.'));
  if (detail.status==='rejected'||feedback.status==='rejected') sections.push(reportText('Some collaboration details could not be loaded. Reopen the report to retry.'));
  return sections;
}
async function buildReport(source,includeImages) {
  if (source.startsWith('project-story/')) {
    const flow=project(source.slice('project-story/'.length));
    if (!isAdmin()||!flow||flow.ideaId||flow.id==='unassigned') return null;
    const detail=await workspaceApi.projectReportData(flow.id);
    return projectStory(flow,detail,{formatDate:date=>asDate(date,true),ownerName,
      areaName:area(flow.area)?.title||'Workspace',stages:workflowStages(flow,projectTasks(flow.id))});
  }
  if (source.startsWith('workflow-report/')) {
    const flow=project(source.slice(16));
    if (!flow) return null;
    return {title:`${flow.title} · Workflow report`,meta:reportMeta(['Work area',area(flow.area)?.title],['Owner',ownerName(flow.owner)]),
      sections:await workflowReportSections(flow),file:flow.title+'-workflow-report'};
  }
  if (source==='daily'||source==='project-notebook') {
    const flow=source==='project-notebook'?currentProject():null;
    const entry=flow?flow.workReport:currentLog(ui.actor,ui.dailyDate),date=ui.dailyDate;
    if (!entry&&!flow) return null;
    const events=new Map(visibleActivity().map(event=>[event.id,event]));
    const sections=[];
    for (const block of entry?.blocks||[]) {
      if (block.type==='heading'&&block.text) sections.push(reportHeading(block.text));
      if (['text','note'].includes(block.type)&&block.text) sections.push(reportText(block.text,block.type));
      if (block.type==='checklist') sections.push(...block.items.filter(item=>item.text.trim()).map(item=>reportCheck(item.text,item.done)));
      if (block.type==='image') {
        sections.push({kind:'image',text:block.caption||block.filename||'Attached image',imageId:block.id});
      }
      if (['task','meeting'].includes(block.type)) {
        const reference=reportReference(block.projectRef||'task:'+block.task,{kind:block.type,detail:meetingRecord(block.meeting)?.title});
        if (reference) sections.push(reference);
      }
      if (block.type==='activity'&&events.has(block.event)) {
        const event=events.get(block.event),related=task(event.task);
        sections.push({kind:'activity',text:event.text,body:event.body,ref:related?'task:'+related.id:'',
          detail:[project(event.project)?.title,localReportTime(event.at)].filter(Boolean).join(' · ')});
      }
    }
    const meta=reportMeta(['Writer',flow?ownerName(entry?.author||flow.owner):currentActor().name],['Project',flow?.title],
      ['Report date',flow?'':asDate(date,true)],['Last saved',localReportTime(entry?.updatedAt)]);
    if (flow) sections.push(...await workflowReportSections(flow));
    if (includeImages) await Promise.all(sections.filter(section=>section.imageId).map(async section=>{
      section.blob=await getImage(section.imageId).catch(()=>null);
    }));
    return {title:flow?'Project work report':'Daily work report',meta,sections,file:flow?flow.title+'-work-report':'daily-report-'+date};
  }
  if (source==='meeting') {
    const meeting=meetingRecord(ui.meeting);
    if (!meeting) return null;
    const sections=[];
    if (meeting.agenda.length) sections.push(reportHeading('Agenda'),...meeting.agenda.map(item=>reportCheck(item.text,item.done)));
    const links=meetingProjectRefs(meeting.refs).map(ref=>reportReference(ref)).filter(Boolean);
    const followups=meetingProjectRefs(meeting.followups).map(ref=>reportReference(ref)).filter(Boolean);
    if (links.length) sections.push(reportHeading('Discussion material'),...links);
    if (meeting.note) sections.push(reportText(meeting.note,'note'));
    if (meeting.decisions) sections.push(reportHeading('Decisions'),reportText(meeting.decisions));
    if (followups.length) sections.push(reportHeading('Follow-up projects'),...followups);
    const meta=reportMeta(['Writer',meeting.reportAuthor&&ownerName(meeting.reportAuthor)],
      ['Meeting owner',!meeting.reportAuthor||meeting.reportAuthor!==meeting.owner?ownerName(meeting.owner):''],
      ['Meeting date',asDate(meeting.date,true)],['Time',meeting.time+(meeting.end?' – '+meeting.end:'')+' (Tehran)'],
      ['Last saved',localReportTime(meeting.reportUpdatedAt)]);
    return {title:meeting.title,meta,sections,file:meeting.title+'-meeting-'+meeting.date};
  }
  const flow=currentProject();
  const report=source.startsWith('history-')?flow?.completions.find(item=>item.closedAt===source.slice(8)):
    isActiveProject(flow)?flow.draftReport:flow?.completions.at(-1);
  if (!flow||!report) return null;
  const closed=report.closedAt;
  const stats=report.tasksAtClose?.filter(row=>task(row.id));
  const meta=reportMeta(['Writer',ownerName(report.author)],['Written',localReportTime(report.updatedAt||closed)],
    ['Closed',closed!==report.updatedAt&&report.updatedAt?localReportTime(closed):''],['Work area',area(flow.area)?.title],
    ['Outcome',closed?(report.outcome==='failed'?'Failed':'Done'):'Draft']);
  const sections=[reportHeading(report.outcome==='failed'?'Failure reason':'Outcome summary'),reportText(report.body,'note')];
  if (stats?.length) sections.push(reportText(stats.filter(item=>item.done).length+'/'+stats.length+' visible tasks completed at closure.'));
  const kpis=report.kpis||flow.kpis;
  if (kpis.length) sections.push(reportHeading('Project KPIs'),...kpis.map(item=>reportText(item.label+' · Target '+item.target+' · '+(item.result||'Pending'))));
  if (!closed) sections.push(...await workflowReportSections(flow));
  return {title:flow.title,meta,sections,file:flow.title+'-closing-report'+(closed?'-'+today(closed):'')};
}
function clearReportPreview() {
  openReport=null;
  for (const url of reportImageUrls) URL.revokeObjectURL(url);
  reportImageUrls.clear();
}
async function previewWorkspaceReport(source,trigger) {
  trigger.disabled=true;
  try {
    const report=await buildReport(source,true);
    if (!report||!trigger.isConnected) return;
    trigger.disabled=false;
    showDialog('Report preview',`<div class="report-preview-toolbar" role="group" aria-label="Download this report">
      ${reportDownloads('preview')}</div><div class="report-preview-scroll">${reportPreview(report,{esc,symbol})}</div>`);
    dialog.classList.add('report-preview-dialog');
    openReport=report;
    for (const image of dialog.querySelectorAll('[data-report-image]')) {
      const url=URL.createObjectURL(report.sections[Number(image.dataset.reportImage)].blob);
      reportImageUrls.add(url);
      image.src=url;
    }
    dialog.querySelector('[data-action="close-dialog"]').focus({preventScroll:true});
  } catch { announce('The report preview could not be opened. Try again.','danger'); }
  finally { trigger.disabled=false; }
}
function openReportReference(ref) {
  const reference=reportReference(ref);
  if (!reference) return;
  const [kind,id]=ref.split(':');
  dialog.close();
  if (kind==='task') showTask(id);
  else if (kind==='idea') openIdea(id);
  else openProject(id);
}
async function exportWorkspaceReport(value,trigger) {
  const [source,format]=value.split('|');
  if (!['pdf','md'].includes(format)) return;
  trigger.disabled=true;
  try {
    const report=source==='preview'?openReport:await buildReport(source,format==='pdf');
    if (report) await downloadReport(report,format);
  } catch { announce('The report could not be downloaded. Try again.','danger'); }
  finally { trigger.disabled=false; }
}

function focusMeetingAgenda() {
  const agenda=app.querySelector('.meeting-checklist');
  agenda?.scrollIntoView({block:'nearest'});
  (agenda?.querySelector('input[name="label"]')||agenda)?.focus({preventScroll:true});
}
function meetingChecklist(meeting) {
  const editable=!meeting.completedAt&&!meeting.google?.cancelled&&(isAdmin()||meetingParticipant(meeting,ui.actor));
  const complete=meeting.agenda.filter(entry=>entry.done).length;
  return `<div class="detail-line"><h3>${symbol('checklist')} Agenda</h3><small class="dim mono">${complete}/${meeting.agenda.length}</small></div>
    ${meeting.agenda.length?`<div class="check-progress"><span style="width:${100*complete/meeting.agenda.length}%"></span></div>
      <ul class="checks check-items meeting-agenda-items">${meeting.agenda.map((entry,i)=>{
        const member=entry.author_id?person(String(entry.author_id)):null;
        const author=member?.name||entry.author_name;
        const canManage=editable&&(isAdmin()||meeting.owner===ui.actor||String(entry.author_id)===ui.actor);
        return `<li class="check-collaboration-row"><label for="agenda-${i}">
          <input type="checkbox" id="agenda-${i}" data-meeting-check="${esc(meeting.id)}" data-index="${i}" ${entry.done?'checked':''} ${canManage?'':'disabled'}>
          <span>${markMentions(entry.text)}</span></label>
          ${entry.ref?objectLink(entry.ref):''}
          ${checklistAttribution({done:entry.done,author,createdAt:entry.created_at,assignedName:entry.assigned_name,
            completedBy:entry.completed_by_name,completedAt:entry.completed_at,editedBy:entry.edited_by_name,editedAt:entry.edited_at})}
          ${canManage?`<details class="check-collaboration-edit"><summary aria-label="Edit checklist item" title="Edit checklist item">${symbol('more')}</summary>
            <form data-workspace-form="meeting-edit-check" data-index="${i}">
              <label class="field">Item<input name="title" data-mentions maxlength="160" required value="${esc(entry.text)}"></label>
              <label class="field">Assigned to<select name="assignee">${option('','Unassigned')}${data.team.filter(member=>!isMeetingServiceAccount(member)).map(member=>option(member.id,member.name,String(entry.assigned_to_id))).join('')}</select></label>
              <p class="form-error" role="alert" hidden></p>
              <div class="tools"><button type="submit" class="btn primary">Save item</button>
              ${i?button('meeting-agenda-action','Move up','','ghost',i+':up'):''}
              ${i<meeting.agenda.length-1?button('meeting-agenda-action','Move down','','ghost',i+':down'):''}
              ${button('meeting-agenda-action','Delete','trash','ghost',i+':delete')}</div>
            </form></details>`:''}</li>`;
      }).join('')}</ul>`:'<p class="dim">No discussion items yet.</p>'}
    ${editable?`<form id="meeting-quick-check" class="inline-check-form">
      <input type="hidden" name="id" value="${esc(meeting.id)}">
      <input type="text" name="label" data-mentions aria-label="New discussion item" placeholder="Add a discussion item" maxlength="160" required>
      <button type="submit" class="icon-btn" aria-label="Add discussion item" title="Add discussion item">${symbol('plus')}</button><p class="form-error" role="alert" hidden></p></form>`:''}`;
}
function addMeetingCheck(form,fields) {
  const meeting=meetingRecord(fields.get('id')),text=fields.get('label').trim();
  if (!meeting||meeting.completedAt||!text) return;
  if (meeting.agenda.some(entry=>entry.text.toLowerCase()===text.toLowerCase())) return announce('This item is already on the agenda.');
  return saveMeetingChecklist(meeting,{agenda_action:'add',agenda_text:text},form);
}
function saveMeetingChecklist(meeting,payload,form) {
  return runWrite(()=>workspaceApi.meeting(meeting.id,payload),null,form,{
    scope:`meeting:${meeting.id}`,reconcile:'fallback',apply:result=>{
      if (!Array.isArray(result.agenda)) return false;
      storeMeeting(meeting);
      meeting.agenda=result.agenda;
      return true;
    },
  });
}

const calendar=createCalendar();
function linkDetails(node) {
  const target=project(node.targetProjectId);
  const gate=projectGate(node,target);
  return {target,gate,requirement:gate.milestone?.title||(node.milestoneId?'Selected milestone':'Project complete')};
}
function linkPresentation(flow,node,gate) {
  return gate.state==='ready'&&hasBlockers({id:node.id,project:flow.id})
    ? {state:'waiting',label:'Waiting on earlier steps'} : gate;
}
function linkShape(flow,node) {
  const {target,gate}=linkDetails(node);
  return {...node,project:flow.id,title:target?.title||'Project unavailable',icon:'briefcase',
    owners:target?.owner?[target.owner]:[],status:linkPresentation(flow,node,gate).state==='ready'?'done':'backlog',
    startDate:'',dueDate:projectSchedules.get(flow.id)?.dates.get(node.id)?.dueDate||gate.milestone?.deadline||''};
}
function canvasItems(flow,items=projectTasks(flow.id)) {
  return [...items.filter(item=>item.status!=='idea'),...projectNodes(flow).map(node=>linkShape(flow,node))];
}
function workflowShape(flow,id) {
  const node=linkedNode(flow,id);
  return node?linkShape(flow,node):task(id);
}
function projectNodeView(flow,node) {
  const {target,gate}=linkDetails(node);
  const {label,state:tone}=linkPresentation(flow,node,gate);
  const selected=ui.builderSelection.has(node.id)||ui.linkStart===node.id;
  return `<button type="button" class="node linked-project-node gate-${tone} ${selected?'connect-source':''}"
    data-action="${ui.editor?'builder-shape':'view-project-node'}" data-value="${esc(node.id)}"
    aria-label="${esc(node.title+' · Linked project · '+label)}" title="${esc(target?.title||node.title)}"
    style="left:${node.x-linkedHalfWidth}px;top:${node.y-39}px">
    <span class="linked-node-mark">${symbol('briefcase')}${symbol('link','linked-node-chain')}</span>
    <strong>${esc(node.title)}</strong><small>${esc(label)}</small></button>
    ${ui.editor?shapePort(node.id,node.title,`left:${node.x+linkedHalfWidth-4}px;top:${node.y-8}px`)+workflowPlus(node,linkedHalfWidth):''}`;
}
function linkedReference(flow,node,interactive=true) {
  const {target,gate,requirement}=linkDetails(node);
  const {label,state}=linkPresentation(flow,node,gate);
  const content=simpleReference(target?.title||'Project unavailable',(area(target?.area)?.title||'Linked project')+' · '+requirement,'briefcase',
    `<small class="linked-reference-state gate-${state}">${esc(label)}</small>`);
  return interactive?`<button type="button" class="reference-tile" data-action="view-project-node" data-value="${esc(node.id)}">${content}</button>`:
    `<div class="reference-tile">${content}</div>`;
}
function dependencyReference(item) {
  const flow=project(item.project);
  const node=linkedNode(flow,item.id);
  return node?linkedReference(flow,node):taskLinkCard(item);
}
function showProjectNode(id) {
  const flow=data.projects.find(item=>linkedNode(item,id));
  const node=linkedNode(flow,id);
  if (!node) return;
  const {target,gate,requirement}=linkDetails(node);
  const {label,state}=linkPresentation(flow,node,gate);
  showDialog(target?.title||'Linked project',`<div class="linked-project-detail">
    <div class="linked-detail-top"><span class="status">${symbol('briefcase')}Linked project</span>
      ${target?projectStateChip(target):''}
      <span class="status gate-${state}">${symbol(state==='ready'?'check':state==='failed'?'alert':'lock')}${esc(label)}</span></div>
    ${target?`<p class="dim">${esc([area(target.area)?.title,target.owner?ownerName(target.owner):'Unassigned'].filter(Boolean).join(' · '))}</p>`:''}
    <div class="linked-requirement">${symbol('target')}<div><small>Handoff for ${esc(flow.title)}</small><strong>${esc(requirement)}</strong></div></div>
    <div class="form-actions">
      ${ui.editor&&ui.project===flow.id&&canEdit(flow.id)?button('edit-project-node','Edit link','edit','ghost',id):''}
      ${target?button('open-linked-project','Open project workflow','flow','primary',id):''}
    </div></div>`,'briefcase');
}
function milestoneOptions(target,selected='') {
  return option('','Whole project marked Done',selected)+(target?.milestones||[]).map(entry=>
    option(entry.id,entry.title+(entry.completed?' · Reached':''),selected)).join('');
}
function editProjectNode(id='',point=null,source='') {
  const flow=currentProject();
  if (!ui.editor||!canEdit(flow?.id)) return;
  const prior=linkedNode(flow,id);
  if (id&&!prior) return;
  const candidates=data.projects.filter(item=>allowsProjectLink(data.projects,flow.id,item.id));
  if (!candidates.length) return announce('There are no eligible projects to link.');
  const selected=candidates.find(item=>item.id===prior?.targetProjectId);
  const options=option('','Choose a project',selected?.id||'')+candidates.map(item=>
    option(item.id,(area(item.area)?.title||'Workspace')+' / '+item.title,selected?.id)).join('');
  const location=point||prior||freeTaskPosition(flow.id);
  formDialog(prior?'Edit project link':'Add project node','linked-project-form',`
      <input type="hidden" name="id" value="${esc(id)}"><input type="hidden" name="source" value="${esc(source)}">
      <input type="hidden" name="x" value="${location.x}"><input type="hidden" name="y" value="${location.y}">
      ${selectField('target','Linked project',options)}
      ${selectField('milestone','Unlock following steps when',milestoneOptions(selected,prior?.milestoneId))}`,
    prior?'Save link':'Add project node');
}
function saveProjectNode(form,fields,flow) {
  if (!ui.editor||!canEdit(flow?.id)) return;
  const id=fields.get('id'),prior=linkedNode(flow,id);
  if (id&&!prior) return;
  const target=project(fields.get('target')),milestoneId=fields.get('milestone');
  if (!target) return formError(form,'Choose a project to link.');
  if (!allowsProjectLink(data.projects,flow.id,target.id)) return formError(form,'Choose a project that does not lead back to this workflow.');
  if (milestoneId&&!(target.milestones||[]).some(item=>item.id===milestoneId)) return formError(form,'Choose a milestone from the linked project.');
  const x=Number(fields.get('x')),y=Number(fields.get('y'));
  if (!Number.isFinite(x)||!Number.isFinite(y)) return;
  const node=prior||{id:'project-link-'+newId(),x:Math.min(3900,Math.max(75,Math.round(x))),y:Math.min(3900,Math.max(56,Math.round(y)))};
  canvasSnapshot(flow);
  Object.assign(node,{targetProjectId:target.id,milestoneId});
  if (!prior) {
    flow.projectNodes ||= [];
    flow.projectNodes.push(node);
    const source=fields.get('source');
    if (shapeKind(source)==='frame') flow.layoutArrows.push({id:newId(),from:source,to:node.id});
    else if (source&&shapeTitle(flow,source)) flow.edges.push([source,node.id]);
    arrangeCanvas(flow);
  }
  resetBuilder();ui.builderSelection.add(node.id);
  return persistCanvas(flow,()=>dialog.close(),form);
}
function openLinkedProject(id) {
  const flow=data.projects.find(item=>linkedNode(item,id));
  const node=linkedNode(flow,id);
  if (!project(node?.targetProjectId)) return;
  const canvas=document.querySelector('.canvas');
  const atSource=ui.page==='area'&&ui.project===flow.id&&ui.view==='flow';
  ui.linkReturns.push({source:flow.id,target:node.targetProjectId,id,
    position:atSource&&canvas?[canvas.scrollLeft,canvas.scrollTop]:null,zoom:atSource?ui.zoom:null,timeView:atSource?ui.timeView:'layout'});
  openProject(node.targetProjectId,null,'flow');
}
function returnToLinkedNode() {
  const previous=ui.linkReturns.at(-1);
  if (!previous||previous.target!==ui.project) return;
  ui.linkReturns.pop();
  openProject(previous.source,null,'flow');
  if (previous.zoom!==null||previous.timeView!=='layout') {ui.zoom=previous.zoom;ui.timeView=previous.timeView;render();}
  const canvas=document.querySelector('.canvas');
  if (!canvas) return;
  if (previous.position) canvas.scrollTo(...previous.position);
  const node=[...canvas.querySelectorAll('.linked-project-node')].find(control=>control.dataset.value===previous.id);
  if (node) {
    node.classList.add('located-task');
    if (!previous.position) node.scrollIntoView({block:'nearest',inline:'center'});
    node.focus({preventScroll:true});
  }
}

function commandList(kind){
  const choices=[];
  const add=(action,id,title,icon)=>choices.push(button(action,title,icon,'ghost',id));
  if(kind==='today'){
    for(const m of upcomingMeetings())if(m.date===today()&&!m.completedAt&&!m.google?.cancelled&&meetingStart(m)>=Date.now())add('open-meeting',m.id,m.time+' · '+m.title,'people');
  } else if(kind==='create'||kind==='late'){
    for(const f of data.projects.filter(f=>f.area!==ideaArea.id&&projectInWork(f))){
      if(kind==='create'&&canCreateTask(f.id))add('command-create',f.id,f.title,'plus');
      if(kind==='late'&&f.scheduleDeadline&&f.scheduleDeadline<today()&&isActiveProject(f))add('workflow',f.id,f.title,'clock');
    }
  } else {
    for(const t of workingTasks())if(kind==='blocked'?isOpen(t)&&hasBlockers(t):canChange(t))
      add(kind==='blocked'?'task':'assign-work',t.id,t.title+' · '+project(t.project).title,'checklist');
  }
  showDialog(({today:'Today’s upcoming meetings',create:'Choose a project',late:'Overdue projects',blocked:'Blocked tasks',assign:'Assign task or change deadline'})[kind],
    '<div class="search-results">'+(choices.join('')||'<p>No matching work.</p>')+'</div>');
  dialog.querySelector('.search-results').onclick=e=>{if(e.target.closest('button'))dialog.close()};
}
function relatedMenu(kind,id){
  const item=kind==='task'?task(id):project(id);
  if(!item)return;
  const key=(kind==='task'?'t:':'p:')+id;
  showDialog(item.title,`<div class="builder-settings">
    ${button('related-open','Open','chevron','',kind+':'+id)}
    ${button('peek15','Related work','flow','',key)}
    ${button('favorite-toggle',pinLabel15(key),'pin','',key)}
    ${!ui.myWork.peer?button('plan-link','Add to my checklist','checklist','',kind+':'+id):''}
    ${kind==='task'||meetingProject(id)?button(kind==='task'?'task-to-meeting':'project-to-meeting','Add to meeting','people','',id):''}
    ${kind==='task'?button('selection-notes','Add note','message','',id):''}
    ${kind==='task'&&canChange(item)?button('selection-edit','Edit task','edit','',id):''}
    ${kind==='task'&&canChange(item)&&item.project!=='unassigned'&&['ready','active'].includes(item.canonicalStatus)&&!hasBlockers(item)?button('selection-finish','Mark done','check','',id):''}
    ${kind==='task'&&canChange(item)?button('assign-work','Assign task or change deadline','user','',id):''}
  </div>`);
}
app.addEventListener('contextmenu',event=>{
  if(ui.editor||event.target.closest('input,textarea,[contenteditable],a'))return;
  const target=event.target.closest('.project-nav-button,[data-my-work-task],[data-action="task"],[data-action="open-project-task"]');
  if(!target)return;
  event.preventDefault();
  relatedMenu(target.classList.contains('project-nav-button')?'project':'task',target.dataset.myWorkTask||target.dataset.value);
});
const handlers = {
  'selection-copy':stageTasks,
  'selection-paste':()=>confirmTransfer(),
  'selection-finish':id=>confirmTransfer(true,id),
  'selection-clear':()=>{dialog.close();setBuilderSelection(null);},
  'selection-date':deadlineSelection,
  'selection-section':sectionSelection,
  'selection-parallel':()=>{dialog.close();builderGroup();},
  'selection-edit':editSelectedTask,
  'selection-notes':id=>{dialog.close();showTask(id,'notes');},
  'log-effort':effortDialog,
  'unlink-resource':key=>{
    const item=task(ui.task),link=item?.links?.find(row=>String(row.id)===key);
    if(!link||!canChange(item))return;
    formDialog('Remove link','unlink-form',`<p>${esc(link.title)} · ${esc(link.url)}</p><input type="hidden" name="task" value="${item.id}"><input type="hidden" name="remove" value="${link.id}">`,'Remove link');
  },
  'graph-mode':mode=>{ui.graphMode=mode;Object.assign(ui.allGraph,{type:'',focus:'',selected:''});render();},
  'load-mode':mode=>{ui.loadView=mode;render();},
  'load-project':id=>openProject(id),
  'template-kind':kind=>{ui.templateKind=kind;render();},
  'delete-preset':id=>{
    const p=data.taskPresets.find(row=>row.id===id);
    if(!p||!canManagePresets(p.area))return;
    formDialog('Delete task preset','delete-preset-form',`<p>${esc(p.name)} · ${esc(p.title)}</p><p>Existing tasks will stay unchanged.</p>
      <input type="hidden" name="area" value="${esc(p.area)}"><input type="hidden" name="id" value="${esc(p.id)}"><input type="hidden" name="name" value="${esc(p.name)}">`,'Delete preset');
  },
  edit20,book20,
  date20:date=>{ui.date20=date;render();},
  pick20:id=>{
    if(id===ui.actor)return announce('The meeting organizer is included automatically.');
    const ids=data.team.filter(m=>!isMeetingServiceAccount(m)&&(!ui.picks20||ui.picks20.includes(m.id))).map(m=>m.id);
    if(ids.length===1&&ids.includes(id))return;
    ui.picks20=ids.includes(id)?ids.filter(key=>key!==id):[...ids,id];
    render();
  },
  'message-peer':openChat,
  'message-box':key=>{ui.messageBox=key;render();},
  'refresh-talk':loadMailbox,
  'new-direct-message':newDirectMessage,
  'direct-message-save':saveTalkMessage,
  'inbox-save':id=>toggleInboxSaved(id),
  'inbox-badge-settings':()=>inboxBadgeDialog(),
  'assign-work':id=>{
    const item=task(id);
    if(!item||!canChange(item))return;
    formDialog('Assign task or change deadline','assign-work-form',`
      <input type="hidden" name="id" value="${esc(id)}">
      <input type="hidden" name="expected" value="${esc(item.updatedAt)}">
      <p>${esc(item.title)}</p>
      ${selectField('owner','Task owner',option('','Choose owner')+taskAssignmentPeople(item.owners).map(p=>option(p.id,p.name,item.owners[0])).join(''))}
      <label class="field">Estimated deadline<input type="date" name="due" value="${esc(item.recordedDue||'')}"></label>`,'Save');
  },
  'favorite-toggle':key=>{dialog.close();handlers.pin15(key)},
  'related-open':value=>handlers.ref16(value),
  'plan-link':value=>planLink16(...value.split(':')),
  'period16':v=>{ui.period16=v;openPersonalChecklist()},
'move16':v=>{ui.plan16=+v?move16(ui.plan16||today(),ui.period16||'week',+v):today();openPersonalChecklist()},
'child16':v=>{ui.plan16=v;ui.period16=ui.period16==='month'?'week':'day';openPersonalChecklist()},
'ref16':v=>{dialog.close();const [k,id]=v.split(':');if(k==='task'&&task(id))showTask(id);else if(k==='project'&&project(id))openProject(id);else announce('This item is unavailable.')},
dateItem16,

  'command-list':commandList,
  'command-create':id=>{if(canCreateTask(id)){openProject(id);editTaskDialog(null)}},
  'command-view':id=>{ui.myView=id;ui.myWork.peer=null;handlers.page('mine')},
  peek15:key=>{if(dialog.open)dialog.close();peek15(key)},
  hide15:()=>side15.close(),
  wide15:()=>{side15.classList.toggle('big15');paint15()},
  trail15:step=>{at15=Math.max(0,Math.min(trail15.length-1,at15+Number(step)));paint15()},
  pin15:key=>{
    const pins=navigationIds('pins');
    navigationIds('pins',pins.includes(key)?pins.filter(k=>k!==key):[key,...pins]);
    render();if(side15?.open)paint15();
  },
  go15:key=>{
    const entry=index15().get(key);
    side15.close();
    if(entry?.action==='calendar-note') handlers.page('calendar');
    if(entry)handlers[entry.action]?.(entry.id);
  },
  span13:value=>{ui.span13=Number(value);render()},
  breakdown:value=>{
    const [label,ids]=JSON.parse(value);
    const rows=ids.map(task).filter(Boolean);
    showDialog(label,rows.length?rows.map(t=>button('open-dialog-task',t.title,'checklist','ghost',t.id)).join(''):'<p>No tasks in this period.</p>');
  },
  'open-dialog-task':id=>{dialog.close();showTask(id)},
  focusTask15:selectFocus,
  next15:selectFocus,
  focusNotes15:id=>showTask(id,'notes'),
  focusDetail15:id=>showTask(id,'files'),
  finish15:id=>changeStatus(task(id),'done'),
  isolate15:()=>{ui.isolate15=!ui.isolate15;render()},
  timer15:()=>{
    if(ui.until15){
      ui.seconds15=Math.max(1,Math.ceil((ui.until15-Date.now())/1000));
      ui.until15=null;
    } else ui.until15=Date.now()+(ui.seconds15??duration22())*1000;
    render();
  },
  reset15:()=>{resetSession();render()},
  ...calendar.handlers,
  'shared-add':()=>{
    const rows=document.getElementById('shared-notes');
    rows.insertAdjacentHTML('beforeend',sharedNoteRow());
    rows.lastElementChild.querySelector('input').focus();
  },
  'shared-remove':()=>saveSharedCalendar(document.getElementById('shared-calendar-form'),true),
  'shared-read':id=>{
    const row=selectedCalendar(),note=row?.notes[Number(id)];
    if (note) formDialog('Calendar note','calendar-read-note',`<p>${esc(row.name)} · ${asDate(note.date,true)}</p><p dir="auto">${esc(note.title)}</p>`,'Close');
  },
  'calendar-new-task':date=>editTaskDialog(null,'backlog',date),
  'calendar-project':id=>openProject(id,null,'updates'),
  'profile-remove-photo':()=>runWrite(()=>workspaceApi.profile(null,{photo:null})),
  logout: async (_,trigger)=>{
    if (writes.busy() || trigger.disabled) return;
    trigger.disabled=true;
    try {
      await workspaceApi.logout();
      window.location.replace('/login');
    } catch (error) {
      trigger.disabled=false;
      announce(error.message,'error');
    }
  },
  'workflow-md-import':()=>markdownWorkflowDialog(),
  'workflow-md-text':openWorkflowMarkdown,
  'workflow-md-download':()=>exportWorkflowMarkdown(),
  'workflow-json-download':()=>exportWorkflowMarkdown(true),
  'workflow-copy-prompt':async()=>{
    const prompt=dialog.querySelector('#workflow-ai-prompt');
    try {
      await navigator.clipboard.writeText(prompt.value);
      announce('AI prompt copied.','success');
    } catch {
      prompt.focus();
      prompt.select();
      announce('Press Ctrl+C or ⌘+C to copy the selected prompt.');
    }
  },
  'preview-report':previewWorkspaceReport,
  'report-reference':openReportReference,
  'export-report':exportWorkspaceReport,
  'showroom-page':delta=>{ui.showroom.page+=Number(delta);refreshShowroom();document.querySelector('.showroom-tile')?.focus({preventScroll:true});},
  'showroom-reset':()=>{resetShowroom();render();},
  'showroom-reset-colors':()=>{
    const prefix=ui.showroom.color+':';
    const colors=Object.fromEntries(Object.entries(data.showroomColors).filter(([key])=>!key.startsWith(prefix)));
    runWrite(()=>workspaceApi.preferences(colors));
  },
  'open-idea':openIdea,
  'bank-source-thread':id=>{
    openIdea();
    const thread=app.querySelector(`[data-bank-thread="${CSS.escape(id)}"]`);
    if (thread) {
      thread.tabIndex=-1;
      thread.focus();
      thread.scrollIntoView({block:'nearest',inline:'center'});
    }
  },
  'edit-idea':editIdeaDialog,
  'refer-idea':referIdea,
  'bring-idea':bringIdeaDialog,
  'open-meeting':id=>openMeeting(id),
  'meet-tab':part=>{
    const panel=app.querySelector('.meet13');
    if (!panel||!['agenda','report','links13'].includes(part)) return;
    panel.dataset.part=ui.meetView=part;
    for (const b of panel.querySelectorAll('[data-action="meet-tab"]')) {
      const active=b.dataset.value===part;
      b.classList.toggle('primary',active);
      b.classList.toggle('ghost',!active);
      b.setAttribute('aria-pressed',String(active));
    }
  },
  'meet-day':day=>{ui.meetDay=ui.meetDay===day?'':day;ui.meeting='';ui.meetView='agenda';render();},
  'meet-mine':()=>{ui.onlyMine=!ui.onlyMine;ui.meetDay='';ui.meeting='';ui.meetView='agenda';render();},
  'open-pinned-meeting':id=>{
    openMeeting(id);
    handlers['meet-tab']('report');
    const note=app.querySelector('#meeting-report');
    note?.scrollIntoView({block:'start'});note?.focus({preventScroll:true});
  },
  'pin-meeting-note':toggleMeetingPin,
  'open-okr':id=>openOkr(id),
  'network-open':openNetworkNode,
  'network-node':key=>{
    if (!networkState().inspect) return openNetworkNode(key);
    Object.assign(networkState(),{focus:key,selected:key});refreshNetwork({center:true});
  },
  'network-reveal':key=>{networkState().selected=key;networkState().focus=key;refreshNetwork({center:true});},
  'network-focus':key=>{networkState().focus=key||'';refreshNetwork({center:Boolean(key)});},
  'network-fit':fitNetwork,
  'network-zoom':step=>{networkState().zoom=Math.max(8,Math.min(160,networkState().zoom+Number(step)*15));refreshNetwork();},
  'select-kr':id=>openOkrResult(id),
  'okr-objective-details':openOkrObjectiveDetails,
  'okr-drawer-view':view=>openOkrResult(ui.kr,view),
  'okr-review-view':view=>{
    Object.assign(ui,{okrsView:view,okr:'',kr:''});
    render();app.querySelector('main h1')?.focus({preventScroll:true});
  },
  'okr-review-clear':()=>{for(const key of Object.keys(reviewFilters)) reviewFilters[key]='';render();},
  'okr-review-open':openMonthlyReview,
  'okr-month-card':openOkrMonthCard,
  'okr-back-to-milestones':()=>openOkrResult(ui.kr),
  'okr-check-in':okrCheckInDialog,
  'okr-edit':okrManageDialog,
  'okr-archive':archiveOkr,
  'okr-move':moveOkr,
  'okr-import':okrImportDialog,
  'okr-link':okrLinkDialog,
  'okr-unlink':removeOkrLink,
  'okr-project-milestone':openOkrMilestone,
  'task-to-meeting':id=>meetingPick('task:'+id),
  'project-to-meeting':id=>meetingPick('workflow:'+id),
  'my-work-meeting-agenda':id=>{openMeeting(id);focusMeetingAgenda();},
  'reminder-edit':editReminder,
  'reminder-pause':id=>{
    const row=data.reminders.find(entry=>String(entry.id)===id);
    if(row) runWrite(()=>workspaceApi.reminders({action:'pause',id,paused:!row.paused}));
  },
  'reminder-remove':id=>{
    if (confirm('Delete this reminder?')) runWrite(()=>workspaceApi.reminders({action:'remove',id}),()=>dialog.close());
  },
  'pin-thread-note':value=>{
    const [scope,id]=value.split('|');
    const [type,owner]=scope.split('/');
    const row=type==='project'?project(owner):task(owner);
    const note=row?.notes.find(entry=>entry.id===id);
    if (!note||note.parentId||!(note.actor===ui.actor||isAdmin()||type==='project'&&row.canManageAccess)) return;
    runWrite(()=>workspaceApi.pinNote(type,owner,id,!note.pinnedAt));
  },
  'personal-checklist':()=>openPersonalChecklist(),
  'personal-check-remove':id=>runWrite(()=>workspaceApi.myWork({action:'check-remove',id}),()=>openPersonalChecklist()),
  'meeting-done':toggleMeetingDone,
  'enable-google-calendar':()=>runWrite(()=>workspaceApi.connectGoogleCalendar(),()=>{
    ui.page='meetings'; render(); announce('Google Calendar import queued.','success');
  }),
  'archive-reopen':id=>{
    const row=archiveSource?.rows?.find(p=>String(p.id)===String(id)&&p.can_reopen);
    if(!row)return;
    formDialog('Reopen project','archive-reopen-form',`<p>Return <strong>${esc(row.title)}</strong> to ${esc(row.area)} and change its outcome to active?</p>`,'Reopen project');
    dialog.querySelector('#archive-reopen-form').projectRow=row;
  },
  'archive-view':view=>{if (['projects','insights','meetings','tasks','trash'].includes(view)) {ui.archiveView=view;render();}},
  'studio-trash-record':value=>dataManager.openPreview([JSON.parse(value)]),
  'studio-trash-confirm':(_value,control)=>dataManager.confirmTrash(control),
  'studio-purge-confirm':(_value,control)=>dataManager.purge(control),
  'edit-meeting':editMeetingDialog,
  'meeting-agenda-action':value=>{
    const [position,direction]=value.split(':');
    const meeting=meetingRecord(ui.meeting),index=Number(position),entry=meeting?.agenda[index];
    if (!entry || direction==='delete'&&!window.confirm('Delete this agenda item?')) return;
    return saveMeetingChecklist(meeting,{agenda_action:direction==='delete'?'delete':'move',agenda_index:index,
      agenda_text:entry.text,agenda_direction:direction});
  },
  'move-checklist-item':value=>{
    const [id,direction]=value.split(':');
    const item=task(ui.task),entry=item?.checklist.find(row=>row.id===id);
    if (entry&&canChange(item)) saveChecklistItem(item,entry,{direction});
  },
  'import-meetings':()=>{
    showDialog('Import meetings',meetingImportForm);
    attachMeetingImport(dialog.querySelector('[data-meeting-import]'),{
      esc,formatDate:asDate,onComplete:async created=>{
        writes.invalidate();
        await writes.refresh();
        dialog.close();
        if (created[0]) openMeeting(created[0]);
        else render();
        announce(`${created.length} ${created.length===1?'meeting':'meetings'} imported.`,'success');
      },
    });
  },
  'meeting-series-window':repeatWindowDialog,
  'meeting-to-daily':meetingToDaily,
  'daily-save-retry':()=>{if (canEditNotebook()) notebookWrites.retry(notebookKey(projectNotebook(),ui.dailyDate));},
  'wide-mode':()=>{
    const wide=document.documentElement.classList.toggle('wide-mode');
    try { localStorage.setItem('gq-wide',wide?'yes':'no'); } catch {}
    const control=document.querySelector('.wide-switch');
    control.title=wide?'Expand sidebar':'Collapse sidebar';
    control.setAttribute('aria-expanded',String(!wide));
    control.setAttribute('aria-label',control.title);
    window.dispatchEvent(new Event('resize'));
  },
  'mobile-nav':()=>{ui.mobileOpen=!ui.mobileOpen;render();},
  theme:()=>{
    const theme=document.documentElement.dataset.theme==='light'?'dark':'light';
    document.documentElement.dataset.theme=theme;
    try {localStorage.setItem('gq-flow-theme',theme);} catch {}
    render();
  },
  search:searchDialog,
  'close-dialog':()=>dialog.close(),
  page:id=>{ if (id==='admin'&&!isAdmin()) return; if(id==='messages'){ui.messagePeer=null;mailbox=null;talkError='';} ui.myWork.peer=null; ui.page=id;ui.task=null;ui.editor=false;resetBuilder();ui.mobileOpen=false;render(); },
  area:chooseArea,
  'area-view':value=>{if (areaDashboard()) {ui.areaViews.set(ui.area,value);render();focusControl('area-view',value);}},
  'toggle-area':id=>{
    if (ui.expandedAreas.has(id)) ui.expandedAreas.delete(id);
    else ui.expandedAreas.add(id);
    render();
    app.querySelector(`[data-action="toggle-area"][data-value="${id}"]`)?.focus({preventScroll:true});
  },
  'inbox-filter':id=>{ui.inboxFilter=id;render();},
  'inbox-read-all':()=>{
    markRead(data,ui.actor,inboxEvents().filter(event=>!event.read).map(event=>event.id));
    save();render();
  },
  'inbox-read':id=>{
    if (!inboxEvents().some(event=>event.id===id)) return;
    markRead(data,ui.actor,[id]);save();render();
  },
  'daily-day':step=>{
    ui.dailyDate=dayAt(dayIndex(ui.dailyDate)+Number(step));render();
    app.querySelector(`[data-action="daily-day"][data-value="${step}"]`)?.focus();
  },
  'daily-today':()=>{ui.dailyDate=today();render();document.querySelector('#daily-date')?.focus();},
  'daily-block':type=>{
    if (type==='checklist') appendLogBlock(type,{items:[{text:'',done:false}]});
    if (['text','note','heading'].includes(type)) appendLogBlock(type,{text:''});
  },
  'daily-task':dailyTaskDialog,
  'daily-link-task':id=>{
    if (!canEditNotebook()||!task(id)||(projectNotebook()&&task(id).project!==ui.project)||currentLog()?.blocks.some(block=>['task','meeting'].includes(block.type)&&block.task===id)) return;
    dialog.close();appendLogBlock('task',{task:id});
  },
  'daily-image':()=>document.querySelector('#daily-image-input')?.click(),
  'daily-import':id=>importDaily([id]),
  'daily-move':value=>{
    const [id,step]=value.split(':');
    const report=currentLog();
    const from=report?.blocks.findIndex(block=>block.id===id);
    if (from>=0) {
      moveDailyBlock(id,from+Number(step)+(Number(step)>0?1:0));
      document.querySelector('#block-'+id+' .notebook-menu summary')?.focus();
    }
  },
  'daily-import-all':()=>importDaily(dailyEvents().map(entry=>entry.id)),
  'daily-add-check':id=>{
    const block=logBlock(id);
    if (!canEditNotebook()||block?.type!=='checklist') return;
    block.items.push({text:'',done:false});saveLog();render();
    const row=document.getElementById('block-'+id)?.querySelector('.daily-check:last-of-type');
    row?.querySelector('input[type="text"]')?.focus();
  },
  'daily-remove-check':ref=>{
    const [id,index]=ref.split(':');
    const block=logBlock(id);
    if (!canEditNotebook()||block?.type!=='checklist') return;
    block.items.splice(Number(index),1);saveLog();render();
    document.getElementById('block-'+id)?.querySelector('[data-action="daily-add-check"]')?.focus();
  },
  'daily-remove-block':id=>{
    const report=currentLog();
    const block=logBlock(id);
    if (!canEditNotebook()||!block) return;
    const index=report.blocks.indexOf(block);
    report.blocks.splice(index,1);
    saveLog(report);render();
    app.querySelector('.daily-toolbar button')?.focus({preventScroll:true});
  },
  'inbox-open':id=>{
    const event=inboxEvents().find(entry=>entry.id===id);
    if (!event) return;
    markRead(data,ui.actor,[id]);save();
    if (event.idea) return openIdea(event.idea);
    if (!event.task&&event.noteId&&project(event.project)?.notes?.some(note=>note.id===event.noteId)) {
      openProject(event.project,null,'project-notes');
      ui.focusProjectNote=event.noteId;
      render();focusProjectNote();return;
    }
    const openNote=['mention','owned-note','reply'].includes(event.reason);
    ui.focusNote=openNote ? event.noteId || null : null;
    showTask(event.task,openNote?'notes':'details');
    taskDialog.querySelector('.focused-note')?.scrollIntoView({block:'nearest'});

  },
  workflow:id=>openProject(id),
  'new-workflow':id=>newFlowDialog(id),
  'preview-template':previewTemplate,
  'task-sort':sortTaskTable,
  'locate-task':goToFlowTask,
  ...Object.fromEntries(['template-fit','template-reset','template-pan','template-phase','template-node'].map(action=>[
    action,(value,trigger)=>templateControl(action,value,trigger)
  ])),
  'use-reviewed-template':id=>{if (dialog.dataset.templatePreview===id) newFlowDialog('',null,id);},
  'save-template':saveTemplateDialog,
  'project-workflow-info':projectWorkflowInfo,
  'project-task-reminder':remindProject=>remindTaskDialog(remindProject),
  'remind-assigned-task':id=>{const item=task(id);if(item) remindTaskDialog(item.project,id);},
  'workflow-idea-basket':id=>{
    openProject(id,null,'board');
    app.querySelector('[data-board-lane="idea"]')?.scrollIntoView({block:'nearest',inline:'nearest'});
  },
  'revise-template':reviseTemplateDialog,
  'template-version':previewTemplateVersion,
  'edit-preset':editPreset,
  'apply-preset':(_id,trigger)=>applyPreset(trigger.form),
  milestone:id=>milestoneDialog(id),
  'milestone-open-okr':openMilestoneResult,
  'add-project-milestone':addProjectMilestone,
  'resolve-decision':id=>resolveDecisionDialog(id),
  'apply-schedule':(_value,trigger)=>{
    const form=trigger.form;
    if (!form?.dataset.reviewImpact) return;
    form.dataset.approvedImpact=form.dataset.reviewImpact;
    form.requestSubmit();
  },
  'workload-owner':id=>{
    ui.workloadOwner=id; ui.workloadStatus='';
    render();
    app.querySelector(`[data-action="workload-owner"][data-value="${id}"]`)?.focus({preventScroll:true});
  },
  'workload-segment':value=>{
    const [owner,status]=value.split(':');
    const same=owner===ui.workloadOwner&&status===ui.workloadStatus;
    ui.workloadOwner=owner;ui.workloadStatus=same?'':status;
    render();
    app.querySelector(`[data-action="workload-segment"][data-value="${value}"]`)?.focus({preventScroll:true});
  },
  'new-task':status=>editTaskDialog(null,status==='idea'?'idea':'backlog'),
  'edit-kpi':kpiDialog,
  'remove-kpi':(id,trigger)=>{
    const form=trigger.form;
    const flow=currentProject();
    if (!canManagePlan(flow)) return formError(form,'KPIs can only be changed on a project you can edit that is still active.');
    const entry=flow.kpis.find(item=>item.id===id);
    if (!entry) return formError(form,'This KPI is no longer available. Reopen Project KPIs.');
    const kpis=flow.kpis.filter(item=>item!==entry);
    saveProjectRecord(flow,'kpis',{kpis},'kpis',form);
  },
  'write-report':reportDialog,
  'complete-project':finishProject,
  'fail-project':failProjectDialog,
  'reopen-project':reopenProject,
  'project-settings':id=>{if (isAdmin()) newFlowDialog(project(id)?.area,project(id));},
  'task-editor-tab':(key,trigger)=>showEditorSection(trigger.form,key),
  'project-back':(_value,trigger)=>setKickoffStep(trigger.form,'details'),
  'kickoff-add':(_value,trigger)=>{
    const rows=trigger.form.querySelector('.kickoff-metrics');
    rows.insertAdjacentHTML('beforeend',kickoffRow());
    rows.lastElementChild.querySelector('input').focus();
  },
  'kickoff-remove':(_value,trigger)=>{
    const form=trigger.form;
    trigger.closest('.kickoff-row').remove();
    updateEditorPreview(form);
    form.querySelector('.form-error').hidden=true;
    form.querySelector('[data-action="kickoff-add"]').focus();
  },
  'row-add':key=>{
    const rows=dialog.querySelector(`[data-items="${key}"]`);
    if (!rows) return;
    rows.insertAdjacentHTML('beforeend',checkFieldRow(key));
    rows.lastElementChild.querySelector('input').focus();
  },
  'row-remove':(_value,trigger)=>{
    const form=trigger.form;
    const row=trigger.closest('.check-field-row');
    const editor=row.closest('fieldset');
    row.remove();
    if (form?.matches('.editor-form')) updateEditorPreview(form);
    editor.querySelector('[data-action="row-add"]').focus();
  },
  'edit-task':id=>{ if (canChange(task(id))) editTaskDialog(task(id)); },
  'schedule-task':id=>scheduleTaskDialog(id),
  'quick-due':(value,trigger)=>{
    const {elements}=trigger.closest('form');
    const field=elements.dueDate||elements.deadline;
    field.value=value==='clear'?'':offsetScheduleDate(today(),Number(value));
    field.focus();
  },
  'workflow-schedule':id=>workflowScheduleDialog(id),
  'schedule-preset':applySchedulePreset,
  'open-project-task':id=>{const item=task(id); if(item) openProject(item.project,item);},
  task:(id,trigger,event)=>{
    if (ui.editor&&trigger.classList.contains('in-editor')) selectBuilderShape(id,(event.shiftKey||event.ctrlKey||event.metaKey));
    else if (task(id)) {
      if (trigger.closest('#task-dialog')&&id!==ui.task) {
        ui.taskTrail||=[];
        ui.taskTrail.push({id:ui.task,detail:ui.detail,scroll:taskDialog.querySelector('.task-scroll')?.scrollTop});
      }
      showTask(id);
    }
  },
  'task-back':()=>{
    const previous=ui.taskTrail?.pop();
    if (!previous) return;
    showTask(previous.id,previous.detail);
    const scroller=taskDialog.querySelector('.task-scroll');
    if (scroller&&previous.scroll) scroller.scrollTop=previous.scroll;
    taskDialog.querySelector('[data-action="task-back"],[data-action="close-task"]')?.focus({preventScroll:true});
  },
  'reply-note':id=>{
    if (!task(ui.task)?.notes.some(note=>note.id===id)) return;
    ui.replyNote=id;render();
    taskDialog.querySelector('#note-text')?.focus();
  },
  'cancel-reply':()=>{
    const id=ui.replyNote;
    ui.replyNote=null;render();
    taskDialog.querySelector(`[data-action="reply-note"][data-value="${id}"]`)?.focus();
  },
  'reply-project-note':id=>{
    const flow=currentProject();
    if (ui.view!=='project-notes'||!isActiveProject(flow)||!flow.notes?.some(note=>note.id===id)) return;
    ui.projectReply=id;render();app.querySelector('#project-note-text')?.focus();
  },
  'cancel-project-reply':()=>{
    const id=ui.projectReply;
    ui.projectReply=null;render();focusControl('reply-project-note',id);
  },
  'close-task':closeTask,
  detail:id=>{if(taskDialog.querySelector('.task-scroll'))taskDialog.querySelector('.task-scroll').scrollTop=0;ui.detail=id;render();},
  view:id=>{
    if (ui.editor&&id!=='flow') {ui.editor=false;ui.initialBuilder=null;resetBuilder();}
    ui.view=id;render();
  },
  'ideas-view':id=>{
    if (!['bank','workflows'].includes(id)) return;
    ui.ideasView=id;
    render();
    focusControl('ideas-view',id);
  },
  'my-view':id=>{if (id!=='board') ui.myWork.peer=null;if (['focus','board','tasks','calendar','showroom','plan','insights','areas16'].includes(id)) {ui.myView=id;ui.task=null;render();focusControl('my-view',id);}},
  own:id=>{ui.own=id;ui.task=null;render();},

  admin:id=>{if(isAdmin()){ui.admin=id;render();}},
  'admin-new-project':()=>{if(isAdmin())newFlowDialog('');},
  'admin-plan':id=>{
    if (!isAdmin()||!['okrs','milestones','decisions'].includes(id)) return;
    ui.adminPlanning=id;render();focusControl('admin-plan',id);
  },
  'admin-open-updates':id=>{if (isAdmin()) openProject(id,null,'updates');},
  'admin-open-notebook':()=>{if (isAdmin()) {ui.admin='reports';render();}},
  'admin-open-decision':value=>{
    if (!isAdmin()) return;
    const [id,decision]=value.split('|');
    const flow=project(id);
    const entry=flow?.updates?.find(row=>row.id===decision);
    if (!entry) return;
    showDialog('Project decision',`<p class="dim">${esc(flow.title)}</p>
      <h3>${esc(entry.decision)}</h3>${entry.body?`<p>${esc(entry.body)}</p>`:''}
      ${canResolveDecision(flow,entry)?button('admin-resolve-decision','Record decision','check','ghost',value):''}`,'message');
  },
  'admin-edit-milestone':value=>{
    if (!isAdmin()) return;
    const [id,milestone]=value.split('|');
    milestoneDialog(milestone,project(id)||null);
  },
  'admin-resolve-decision':value=>{
    if (!isAdmin()) return;
    const [id,decision]=value.split('|');
    resolveDecisionDialog(decision,project(id)||null);
  },
  'admin-activity-more':()=>{
    if (!isAdmin()) return;
    const previous=ui.adminActivityLimit;
    ui.adminActivityLimit+=30;
    refreshAdminActivity();
    const row=app.querySelectorAll('.admin-activity-table tbody tr')[previous];
    row?.setAttribute('tabindex','-1');row?.focus();
  },
  'admin-activity-export':()=>{
    if (!isAdmin()) return;
    if (!adminUI.exportActivity()) announce('No activity matches these filters.');
  },
  'open-project-summary':id=>openProject(id,null,'summary'),
  'admin-shortcut':key=>{
    if (!isAdmin()) return;
    const [view,filter]=key.split(':');
    ui.admin=view;
    if (view==='projects') {ui.adminAreaFilter='';ui.adminStateFilter=filter;}
    if (view==='planning') {
      ui.adminPlanning=filter;ui.adminPlanArea='';ui.adminPlanOwner='';
      ui.adminMilestoneState=filter==='milestones'?'late':'';
    }
    if (view==='tasks') {ui.adminTaskFilter=filter;ui.adminOwnerFilter='';ui.adminProjectFilter='';ui.periods.admin='';}
    render();
  },
  'admin-member-tasks':id=>{
    if (!isAdmin()) return;
    ui.admin='tasks';ui.adminOwnerFilter=id;ui.adminTaskFilter='open';ui.adminProjectFilter='';
    render();
  },
  'admin-project-tasks':value=>{
    if (!isAdmin()) return;
    const [id,status='']=value.split('|');
    ui.admin='tasks';ui.adminProjectFilter=id;ui.adminOwnerFilter='';ui.adminTaskFilter=status;ui.periods.admin='';
    render();
  },
  'admin-area-projects':id=>{
    if (!isAdmin()) return;
    ui.admin='projects';ui.adminAreaFilter=id;ui.adminStateFilter='';
    render();
  },
  'first-circle':()=>startCircle(freeTaskPosition(ui.project)),
  'workflow-add':toggleWorkflowAdd,
  'workflow-add-kind':addWorkflowShape,
  'workflow-arrow-options':()=>{
    showDialog('Arrow visibility',`<div class="arrow-options">
      <label><input data-arrow-toggle="checklist" type="checkbox" ${arrowDisplay.checklist?'checked':''}> Show checklist</label>
      <label><input data-arrow-toggle="dod" type="checkbox" ${arrowDisplay.dod?'checked':''}> Show Definition of Done</label>
    </div>`);
    dialog.querySelector('.arrow-options').addEventListener('change',event=>{
      const field=event.target;
      arrowDisplay[field.dataset.arrowToggle]=field.checked;
      try {localStorage.setItem(annotationKey,JSON.stringify(arrowDisplay));} catch {}
      render();
    });
  },
  'workflow-handoff':value=>{
    const [from,to]=JSON.parse(value);
    const source=from.map(task).filter(Boolean);
    const destination=to.map(id=>shapeTitle(currentProject(),id)).filter(Boolean);
    showDialog('Handoff to '+destination.join(' / '),`<div class="handoff-details">${source.map(item=>
      `<section><h3>${esc(item.title)}</h3>${canChange(item)?button('selection-edit','Edit checklist and completion criteria','edit','ghost',item.id):''}${[
        ['Checklist',(item.workflowChecklist||[]).map(entry=>({label:entry.title,done:entry.is_completed})),arrowDisplay.checklist],
        ['Definition of Done',item.dod,arrowDisplay.dod]
      ].filter(([,entries,shown])=>shown&&entries.length).map(([title,entries])=>`<div><h4>${title}</h4><ul>${entries.map(entry=>
        `<li>${symbol(entry.done?'check':'circle')}${esc(entry.label)}</li>`).join('')}</ul></div>`).join('')}</section>`).join('')}</div>`);
  },
  'workflow-area':id=>{dialog.close();chooseArea(id);},
  'workflow-project-options':actions21,
  'flow-guide':setupGuide,
  'setup-step':setupStep,
  report21:()=>{dialog.close();handlers.view('summary')},
  editor:()=>{
    if (!canEdit(ui.project)) return;
    const finishing=ui.editor;
    if(finishing){
      const dirty=projectTasks(ui.project).find(t=>builderEdits.has(builderKey('task/'+t.id)));
      if(dirty){
        setBuilderSelection(dirty.id);
        focusGraphTask(dirty.id);
        app.querySelector('#builder-task-properties [name="title"]')?.focus();
        return announce('Save or discard the edits to '+dirty.title+' before leaving the editor.','danger');
      }
      if(ui.placement&&Object.values(ui.placement.input||{}).some(Boolean)){
        app.querySelector('.builder-inspector input:not([type=hidden])')?.focus();
        return announce('Finish adding this item or cancel it first.','danger');
      }
    }
    if (finishing&&builderDrafts.has(builderKey(ui.project))) return announce('Save or discard the current layout changes before closing the editor.','danger');
    if (!finishing) ui.viewBeforeEdit=ui.view;
    ui.initialBuilder=!finishing&&isAdmin()&&currentProject().owner!==ui.actor?ui.project:null;
    ui.editor=!finishing;ui.view=finishing?(ui.viewBeforeEdit||'flow'):'flow';
    resetBuilder();
    ui.timeView='layout';
    if (!finishing) {
      ui.builderView='graph';
      ui.placement=builderPlacements.get(builderKey(ui.project))||null;
    }
    render();
    if (!finishing) app.querySelector('.workflow-edit-actions [data-action="workflow-add"]')?.focus({preventScroll:true});
  },
  'builder-view':id=>{
    if (!ui.editor||!['graph','list','schedule'].includes(id)) return;
    ui.builderView=id;
    render();
    app.querySelector(`[data-action="builder-view"][data-value="${id}"]`)?.focus({preventScroll:true});
  },
  'builder-select-task':(id,_trigger,event)=>{
    if (ui.editor&&task(id)?.project===ui.project) setBuilderSelection(id,(event.shiftKey||event.ctrlKey||event.metaKey));
  },
  'builder-after':id=>{
    const item=task(id);
    if (!item||item.project!==ui.project||item.status==='idea') return;
    startCircle(freeTaskPosition(ui.project,{x:item.x+126,y:item.y}),{predecessorId:id});
  },
  'builder-duplicate':id=>{
    const item=task(id);
    if (!item||item.project!==ui.project) return;
    startCircle(freeTaskPosition(ui.project,{x:item.x+96,y:item.y+96}),{copy:item});
  },
  'builder-remove-dependency':value=>{
    const [from,to]=value.split('|');
    if (!ui.editor||!canChange(task(to))||task(to)?.project!==ui.project||
        !currentProject().edges.some(edge=>edge[0]===from&&edge[1]===to)) return;
    runWrite(()=>workspaceApi.dependencies([{from,to,action:'remove'}]));
  },
  'builder-discard-task-draft':id=>{
    if (builderSavingTasks.has(id)) return;
    builderEdits.delete(builderKey('task/'+id));
    refreshBuilderSelection();
    refreshBuilderSaveIndicator();
  },
  'builder-snap':(_id,trigger)=>{
    ui.builderSnap=!ui.builderSnap;
    trigger.setAttribute('aria-pressed',String(ui.builderSnap));
  },
  'builder-retry':()=>{
    const draft=builderDrafts.get(builderKey(ui.project));
    if (draft) return submitBuilderCanvas(ui.project,draft);
  },
  'builder-use-saved':()=>{
    const flow=currentProject(),key=builderKey(flow?.id);
    const draft=builderDrafts.get(key);
    if (!draft||draft.state==='saving') return;
    if (!window.confirm('Discard the unsaved workflow layout and use the last saved version?')) return;
    setCanvasGeometry(flow,structuredClone(flow.savedCanvas));
    builderDrafts.delete(key);
    render();
  },
  'clear-project-filters':()=>{ui.ownerFilter=null;ui.taskQuery='';ui.taskStatus='';ui.periods.project='';render();},
  filter:id=>{ui.ownerFilter=ui.ownerFilter===id?null:id;render();},
  'time-view':id=>{
    ui.timeView=id;ui.zoom=null;
    document.querySelector('.canvas')?.scrollTo(0,0);
    render();

  },
  'locate-mission':id=>{
    if (focusGraphTask(id)) return;
    if (!task(id)||(!ui.ownerFilter&&!ui.taskQuery&&!ui.taskStatus&&!ui.periods.project)) return;
    ui.ownerFilter=null;ui.taskQuery='';ui.taskStatus='';ui.periods.project='';render();focusGraphTask(id);
  },
  'jump-today':jumpToday,
  'zoom-in':()=>changeZoom(.14),
  'zoom-out':()=>changeZoom(-.14),
  fit:()=>{const canvas=document.querySelector('.canvas');if (!canvas?.dataset.fit) return; ui.zoom=Number(canvas.dataset.fit);resizeWorkflowGraph?.();canvas.scrollTo(0,0);},
  'builder-tool':id=>{
    if (!ui.editor||!canEdit(ui.project)) return;
    if (dialog.open) dialog.close();
    const previous=ui.builderTool;
    resetBuilder();ui.builderTool=previous===id?'select':id;render();
    if (['place','frame','project'].includes(ui.builderTool)) document.querySelector('.canvas')?.focus({preventScroll:true});
    else document.querySelector(`[data-action="builder-tool"][data-value="${id}"]`)?.focus({preventScroll:true});
  },
  'cancel-placement':()=>{
    if (builderSavingTasks.has(ui.placement?.id)) return;
    builderPlacements.delete(builderKey(ui.project));
    resetBuilder();render();
  },
  'builder-port':id=>{
    if (!ui.editor||!canEdit(ui.project)) return;
    resetBuilder();ui.builderTool='connect';ui.linkStart=id;render();
    document.querySelector(`.graph-port[data-value="${id}"]`)?.focus({preventScroll:true});
  },
  'view-project-node':showProjectNode,
  'edit-project-node':editProjectNode,
  'open-linked-project':openLinkedProject,
  'return-linked-node':returnToLinkedNode,
  'builder-shape':(id,_trigger,event)=>{if(ui.editor&&canEdit(ui.project))selectBuilderShape(id,(event.shiftKey||event.ctrlKey||event.metaKey));},
  'select-arrow':(id,_trigger,event)=>{
    if (!ui.editor||!canEdit(ui.project)) return;
    const changeTool=ui.builderTool!=='select';
    ui.builderTool='select';ui.linkStart=null;setBuilderSelection(id,(event.shiftKey||event.ctrlKey||event.metaKey));
    if (changeTool) render();
  },
  'wf9-options':()=>wf9Menu(false),
  'wf9-owner':(id,trigger)=>{
    const parent=trigger.closest('.wf9');
    const active=trigger.getAttribute('aria-pressed')!=='true';
    for(const chip of parent.querySelectorAll('.wf9-owner'))chip.setAttribute('aria-pressed',String(active&&chip===trigger));
    for(const node of parent.querySelectorAll('[data-wf-owner]')){
      node.classList.toggle('wf9-dim',active&&node.dataset.wfOwner!==id);
      node.classList.toggle('wf9-focused',active&&node.dataset.wfOwner===id);
    }
  },
  'wf9-review':()=>wf9Review(currentProject()),
  'wf9-find':id=>{
    if(dialog.open)dialog.close();
    if(ui.editor){ui.builderTool='select';ui.linkStart=null;setBuilderSelection(id);}
    focusGraphTask(id);
  },
  'wf9-timeline':()=>{dialog.close();handlers['time-view']('schedule');},
  'name-arrow':arrowNameDialog,
  'edit-selection':editBuilderSelection,
  'remove-selection':removeBuilderSelection,
  'undo-canvas':()=>restoreBuilderHistory('undo'),
  'redo-canvas':()=>restoreBuilderHistory('redo'),
  'tidy-canvas':()=>{
    if (!canEdit(ui.project)||builderDrafts.has(builderKey(ui.project))) return;
    if (dialog.open) dialog.close();
    resetBuilder();
    if (!tidyCanvas()) announce('This layout is already arranged.');
  },
  'edit-frame':editFrameDialog,
  'remove-frame':id=>{
    const flow=currentProject();
    if (!ui.editor||!canEdit(flow?.id)) return;
    const frame=flow.frames.find(item=>item.id===id);
    if (!frame) return;
    flow.frames=flow.frames.filter(item=>item!==frame);
    flow.layoutArrows=flow.layoutArrows.filter(arrow=>arrow.from!==frameKey(id)&&arrow.to!==frameKey(id));
    persistCanvas(flow,()=>dialog.close());
  },
  'layout-arrows':showLayoutArrows,
  'remove-layout-arrow':id=>{
    const flow=currentProject();
    if (!canEdit(flow?.id)) return;
    flow.layoutArrows=flow.layoutArrows.filter(arrow=>arrow.id!==id);
    persistCanvas(flow,()=>dialog.close());
  },
  'builder-group':()=>builderGroup(),
  'builder-options':builderOptions,
  'canvas-versions':showCanvasVersions,
  'restore-canvas-version':confirmCanvasRestore,
  dependencies:()=>{if (canEdit(ui.project)) dependencyDialog(currentProject());},
  groups:()=>{if (canEdit(ui.project)) showGroups(currentProject());},
  'edit-group':id=>{if (canEdit(ui.project)) editGroupDialog(currentProject(),id);},
  'remove-group':id=>{
    if (!canEdit(ui.project)) return;
    const flow=currentProject();
    const chosen=flow.groups.find(group=>group.id===id);
    if (!chosen||!visibleGroup(chosen)) return;
    flow.groups=flow.groups.filter(group=>group.id!==id);
    flow.layoutArrows=flow.layoutArrows.filter(arrow=>arrow.from!==groupKey(id)&&arrow.to!==groupKey(id));
    persistCanvas(flow,()=>dialog.close());
  },
  loops:()=>{if (canEdit(ui.project)) showLoops(currentProject());},
  'edit-loop':id=>{if (canEdit(ui.project)) editLoopDialog(currentProject(),id);},
  'remove-loop':id=>{
    if (!canEdit(ui.project)) return;
    const flow=currentProject();
    const loop=flow.loops.find(item=>item.id===id);
    if (!loop||!visibleLoop(loop)) return;
    if (loop.count) {
      showDialog('Review pass history','<p>Review loops with recorded passes stay on the workflow.</p>');
      return;
    }
    flow.loops=flow.loops.filter(loop=>loop.id!==id);
    persistCanvas(flow,()=>showLoops(currentProject()));
  },
  'loop-info':id=>showLoopInfo(task(ui.task)?project(task(ui.task).project):currentProject(),id),
  'move-task':()=>{if (canEdit(ui.project)) moveTaskDialog(currentProject());},
  'new-person':()=>{if (isAdmin()) personDialog(null);},
  'add-existing-staging-account':()=>{if (stagingAccounts()) addExistingAccountDialog();},
  'create-staging-account':newStagingAccountDialog,
  'manage-staging-accounts':manageStagingAccounts,
  'reset-staging-account':resetStagingAccountDialog,
  'edit-person':id=>{if (isAdmin()) personDialog(person(id));},
  'new-area':()=>{if (isAdmin()) areaDialog(null);},
  'edit-area':id=>{if (isAdmin()) areaDialog(area(id));},
  status:id=>changeStatus(task(ui.task),id),
  reopen:()=>reopenTask(task(ui.task)),
  'run-loop':id=>{
    const item=task(ui.task), loop=rounds(item).find(entry=>entry.id===id);
    if (!loop||!visibleLoop(loop)||!canChange(item)) return;
    passDialog(item,loop);
  }
};
function jumpToday() {
  const canvas=document.querySelector('.canvas');
  if (!canvas?.dataset.today) return;
  canvas.scrollLeft=Number(canvas.dataset.today)-canvas.clientWidth/2;
}
function changeZoom(step) {
  const canvas=document.querySelector('.canvas');
  if (!canvas?.dataset.scale) return;
  const next=Number(canvas.dataset.scale)+step;
  ui.zoom=Math.min(1.65,Math.max(.20,next));
  resizeWorkflowGraph?.();
}
dialog.addEventListener('change',event=>{
  const field=event.target;
  if (!field.dataset.personalCheck||ui.myWork.peer) return;
  const id=field.dataset.personalCheck;
  runWrite(()=>workspaceApi.myWork({action:'check-toggle',id,done:field.checked}),()=>openPersonalChecklist(id),
    field.closest('.personal-checklist')?.querySelector('form'),{onFailure:()=>{field.checked=!field.checked;}});
});
document.addEventListener('click',event=>{
  const format=event.target.closest('[data-note-format]');
  if (format) applyMarkup(format.closest('form')?.elements.body,format.dataset.noteFormat);
  const trigger=event.target.closest('[data-action]');
  if(trigger?.closest('.wf9-menu')&&trigger.dataset.action!=='builder-snap')dialog.close();
  if (trigger && !trigger.disabled) {
    if (trigger.dataset.studioPending||unsupportedActions.has(trigger.dataset.action)) return announce('This action is unavailable in the current preview.','danger');
    const handler = handlers[trigger.dataset.action] || personalWork?.actions[trigger.dataset.action] || contentBank?.actions[trigger.dataset.action];
    handler?.(trigger.dataset.value ?? '',trigger,event);
  }

});
document.addEventListener('keydown',event=>{
  if(side15?.open)return;
  if(ui.editor&&ui.view==='flow'&&!dialog.open&&!taskDialog.open&&(event.ctrlKey||event.metaKey)&&
      !event.target.closest('input,textarea,select,[contenteditable]')&&!event.repeat){
    const key=event.key.toLowerCase();
    if(['c','x'].includes(key)&&selectedWork().length&&!window.getSelection()?.toString()){
      event.preventDefault();return stageTasks(key==='c'?'copy':'cut');
    }
    if(['p','v'].includes(key)&&taskClipboard){event.preventDefault();return confirmTransfer();}
  }
  if (ui.editor&&!dialog.open&&!taskDialog.open&&event.target.closest('.canvas-panel')&&
      !event.target.closest('input,textarea,select,[contenteditable]')) {
    const arrow=event.target.closest('.wire-hit');
    if (arrow&&['Enter',' '].includes(event.key)) {event.preventDefault();handlers['select-arrow'](arrow.dataset.value,arrow,event);return;}
    if (['Delete','Backspace'].includes(event.key)&&ui.builderSelection.size) {event.preventDefault();removeStudioSelection();return;}
    const key=event.key.toLowerCase(), controlled=event.ctrlKey||event.metaKey;
    if (controlled&&['z','y'].includes(key)) {
      event.preventDefault();
      restoreBuilderHistory(key==='y'||event.shiftKey?'redo':'undo');
      return;
    }
    if (controlled&&key==='a'&&ui.builderView!=='schedule') {
      event.preventDefault();
      ui.builderSelection=new Set(canvasItems(currentProject()).map(item=>item.id));
      refreshBuilderSelection();
      return;
    }
    if (controlled&&key==='d'&&ui.builderSelection.size===1&&task([...ui.builderSelection][0])) {
      event.preventDefault();
      handlers['builder-duplicate']([...ui.builderSelection][0]);
      return;
    }
    if (!controlled&&!event.altKey&&!event.repeat&&event.target.closest('.canvas')&&['a','v','h','f'].includes(key)) {
      event.preventDefault();
      if (key==='a') handlers['first-circle']();
      if (key==='v'&&ui.builderTool!=='select') handlers['builder-tool']('select');
      if (key==='h') handlers['builder-tool']('pan');
      if (key==='f') handlers.fit();
      return;
    }
  }
  if ((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='k') {event.preventDefault();searchDialog();}
  if (event.key==='Escape'&&!dialog.open && ui.mobileOpen) {ui.mobileOpen=false;render();}
  const active=event.target.closest('[role="tab"]');
  if (!active||!['ArrowLeft','ArrowRight','Home','End'].includes(event.key)) return;
  event.preventDefault();
  const tabs=[...active.closest('[role="tablist"]').querySelectorAll('[role="tab"]')];
  const at=tabs.indexOf(active);
  const next=event.key==='Home'?0:event.key==='End'?tabs.length-1:(at+(event.key==='ArrowRight'?1:tabs.length-1))%tabs.length;
  const chosen=tabs[next];
  const selector=`[data-action="${chosen.dataset.action}"][data-value="${chosen.dataset.value}"]`;
  chosen.click();
  (active.closest('dialog')||app).querySelector(selector)?.focus();
});
document.addEventListener('input',event=>{
  const field=event.target;
  if (!stateLoaded) return;
  if (field.form?.id==='canvas-task-form'&&ui.placement) {
    ui.placement.input[field.name]=field.value;
    ui.placement.error='';
    refreshBuilderSaveIndicator();
    return;
  }
  if (field.form?.id==='builder-task-properties') {
    const key=builderKey('task/'+field.form.dataset.task);
    const draft=builderEdits.get(key)||{revision:field.form.dataset.revision,fields:{}};
    draft.fields[field.name]=field.value;
    if (!builderEdits.has(key)) {
      field.form.querySelector('[type="submit"]').insertAdjacentHTML('afterend',
        button('builder-discard-task-draft','Discard edits','','ghost',field.form.dataset.task));
    }
    builderEdits.set(key,draft);
    refreshBuilderSaveIndicator();
    return;
  }
  if (field.id==='admin-activity-query'&&isAdmin()) {
    ui.adminActivityQuery=field.value;ui.adminActivityLimit=30;refreshAdminActivity();return;
  }
  if (field.id==='network-search') {
    Object.assign(networkState(),{query:field.value,focus:'',selected:''});refreshNetwork();return;
  }
  if (field.id==='showroom-query') {
    ui.showroom.query=field.value;ui.showroom.page=0;refreshShowroom();return;
  }
  if (field.hasAttribute('data-reference-search')) {
    const query=field.value.trim().toLowerCase();
    for (const tile of field.parentElement.querySelectorAll('[data-ref-search]')) {
      tile.hidden=Boolean(query&&!tile.dataset.refSearch.toLowerCase().includes(query));
    }
  }
  if (field.matches('[name="durationDays"],[name="scheduleStart"],[name="scheduleEndTime"],[name="deadline"],[name="startDate"],[name="dueDate"],[name="scheduleDuration"],[name="scheduleMode"],[name="milestone-task"]')&&field.form?.dataset.reviewImpact) resetScheduleReview(field.form);
  if (field.form?.matches('.editor-form')) updateEditorPreview(field.form);
  if (field.id==='project-query') {
    const start=field.selectionStart, end=field.selectionEnd;
    ui.taskQuery=field.value;
    render();
    const next=document.getElementById(field.id);
    next?.focus({preventScroll:true});
    next?.setSelectionRange(start,end);
    return;
  }
  if (field.dataset.noteScope) noteDrafts.set(noteDraftKey(field.dataset.noteScope,field.form.elements.parentId.value),field.value);
  if (field.dataset.dailyField) {
    const block=logBlock(field.dataset.block);
    if (!canEditNotebook()||!block) return;
    if (field.dataset.dailyField==='item') {
      const entry=block.items[Number(field.dataset.index)];
      if (!entry) return;
      entry.text=field.value;
      field.closest('.daily-check').querySelector('[type="checkbox"]').setAttribute('aria-label','Complete '+(entry.text||'checklist item '+(Number(field.dataset.index)+1)));
    } else {
      block[field.dataset.dailyField]=field.value;
      if (field.dataset.dailyField==='caption') {
        const image=field.closest('.daily-image')?.querySelector('img');
        if (image) image.alt=field.value||block.filename;
      }
      if (field.tagName==='TEXTAREA') resizeLogFields();
    }
    saveLog();
    return;
  }
  if(event.target.id==='template-query'){
    const q=event.target.value.trim().toLowerCase();
    let matches=0;
    for(const card of app.querySelectorAll('[data-library-text]')){
      card.hidden=!(card.dataset.libraryText+' '+card.textContent).toLowerCase().includes(q);
      if(!card.hidden)matches++;
    }
    app.querySelector('[data-no-templates]').hidden=matches>0;
  }
  if (event.target.id==='search-field') updateSearch(event.target.value);
  if (event.target.form?.getAttribute('id')==='quick-check-form') event.target.setCustomValidity('');
});
document.addEventListener('change',event=>{
  const field=event.target;
  if (field.id==='focusPick15') return selectFocus(field.value);
  if (field.id==='minutes22') {
    const n=field.valueAsNumber;
    if (!Number.isInteger(n)||n<1||n>480) {
      field.value=duration22()/60;
      return announce('Enter 1 to 480 whole minutes.','danger');
    }
    try { localStorage.setItem('gq-focus-minutes:'+ui.actor,String(n)); } catch {}
    ui.until15=null;ui.seconds15=n*60;render();return;
  }
  if (field.id==='sort16'||field.id==='filter16') {
    ui[field.id]=field.value;
    const search=app.querySelector('#areaQ16')?.value;
    render();
    const input=app.querySelector('#areaQ16');
    if (input&&search) {input.value=search;input.dispatchEvent(new Event('input',{bubbles:true}))}
    document.getElementById(field.id)?.focus();return;
  }
  if (field.dataset.okrFilter&&Object.hasOwn(reviewFilters,field.dataset.okrFilter)) {
    reviewFilters[field.dataset.okrFilter]=field.value;
    render();document.getElementById(field.id)?.focus({preventScroll:true});return;
  }
  if (['network-type','network-area','network-owner','network-archived','network-inspect'].includes(field.id)) {
    networkState()[field.id.slice(8)]=field.type==='checkbox'?field.checked:field.value;
    networkState().focus='';refreshNetwork();return;
  }
  if (field.id==='archive-area'||field.id==='archive-outcome') {
    ui[field.id==='archive-area'?'archiveArea':'archiveOutcome']=field.value;
    render();document.getElementById(field.id)?.focus({preventScroll:true});return;
  }
  if (field.matches('#linked-project-form select[name=target]')) {
    field.form.elements.milestone.innerHTML=milestoneOptions(project(field.value));
  }
  if(field.matches('[data-calendar-picker]')){
    const value=field.value;
    if (value==='@new'||value==='@edit') {
      field.value=selectedCalendar()?.id||activeCalendar().scope;
      return editSharedCalendar(value==='@edit'?selectedCalendar():null);
    }
    selectCalendar(value);render();return;
  }
  if (field.matches('[data-calendar-filter],[data-calendar-date]')) return calendar.change(field);
  if (field.dataset.periodFilter) {
    if(field.dataset.periodFilter==='meetings')Object.assign(ui,{meetDay:'',meeting:'',meetView:'agenda'});
    ui.periods[field.dataset.periodFilter]=field.value;render();
    document.querySelector('[data-period-filter="'+field.dataset.periodFilter+'"]')?.focus({preventScroll:true});return;
  }
  if (field.name==='visibility'&&field.form?.querySelector('[data-private-members]')) {
    field.form.querySelector('[data-private-members]').hidden=field.value!=='private';
  }
  if (field.dataset.showroom) {
    const setting=field.dataset.showroom;
    ui.showroom[setting]=field.value;
    if (['scope','size','color'].includes(setting)) {
      const {scope,size,color}=ui.showroom;
      runWrite(()=>workspaceApi.showroomView({scope,size,color}));
    }
    ui.showroom.page=0;render();
    document.querySelector('[data-showroom="'+field.dataset.showroom+'"]')?.focus({preventScroll:true});return;
  }
  if (field.dataset.showroomSwatch) {
    const colors={...data.showroomColors,[ui.showroom.color+':'+field.dataset.showroomSwatch]:field.value};
    runWrite(()=>workspaceApi.preferences(colors));return;
  }
  if (['from','to','remove'].includes(field.name)&&field.form?.querySelector('[data-endpoint-preview]')) updateEndpoints(field.form,currentProject());
  const item=task(ui.task);
  if(field.id==='load-member'||field.id==='load-days'){
    ui[field.id==='load-member'?'loadMember':'loadDays']=field.value;render();return;
  }
  if (field.id==='workload-area'||field.id==='workload-project') {
    if (field.id==='workload-area') {ui.workloadArea=field.value;ui.workloadProject='';}
    else ui.workloadProject=field.value;
    render();document.getElementById(field.id)?.focus({preventScroll:true});
  }
  if (field.id==='daily-date' && field.value && Number.isFinite(dayIndex(field.value))) {
    ui.dailyDate=field.value;render();document.querySelector('#daily-date')?.focus();
  }
  if (field.id==='daily-image-input') {
    const file=field.files?.[0];
    field.value='';
    attachDailyImage(file);
  }
  if (field.dataset.meetingCheck) {
    const meeting=meetingRecord(field.dataset.meetingCheck),index=Number(field.dataset.index);
    const entry=meeting?.agenda[index];
    if(entry) saveMeetingChecklist(meeting,{agenda_action:'check',agenda_index:index,agenda_text:entry.text,agenda_done:field.checked});
    return;
  }
  if (field.hasAttribute('data-daily-check')) {
    const block=logBlock(field.dataset.block);
    const entry=block?.items[Number(field.dataset.index)];
    if (canEditNotebook()&&entry) {
      entry.done=field.checked;saveLog();
      const checklist=field.closest('.log-block');
      const count=block.items.filter(item=>item.done).length;
      checklist.querySelector('[data-daily-check-count]').textContent=count+'/'+block.items.length;
      checklist.querySelector('.check-progress>span').style.width=(100*count/block.items.length)+'%';
    }
  }
  if (field.matches('[data-check]') && canChange(item) && item.status!=='done') {
    const entry=item[field.dataset.check][Number(field.dataset.index)];
    if (!entry) return;
    if (!entry.id) return;
    return saveChecklistItem(item,entry,{is_completed:field.checked});
  }
  if (field.form?.getAttribute('id')==='meeting-form') {
    if (['date','time','repeat'].includes(field.name)) updateRepeatFields(field.form);
    if (field.name==='owner') updateMeetingOwnerParticipant(field.form);
  }
  if (field.hasAttribute('data-mention-picker')&&field.value) {
    const input=field.form.elements.body;
    const handle='@'+field.value+' ';
    const location=input.selectionEnd;
    const gap=location>0&&!/\s/.test(input.value[location-1])?' ':'';
    input.setRangeText(gap+handle,input.selectionStart,location,'end');
    noteDrafts.set(noteDraftKey(input.dataset.noteScope,field.form.elements.parentId.value),input.value);
    field.value=''; input.focus();
  }
  if (field.hasAttribute('data-work-filter')) {
    const keys={'project-owner-filter':'ownerFilter','project-status-filter':'taskStatus','project-sort':'taskOrder','my-project-filter':'myProject'};
    ui[keys[field.id]]=field.value;render();document.getElementById(field.id)?.focus({preventScroll:true});
  }
  if (field.hasAttribute('data-admin-filter') && isAdmin()) {
    const keys={'admin-area':'adminAreaFilter','admin-state':'adminStateFilter','admin-task-status':'adminTaskFilter',
      'admin-task-owner':'adminOwnerFilter','admin-task-project':'adminProjectFilter','admin-log-project':'adminFilter','admin-log-person':'adminActorFilter',
      'admin-log-type':'adminActivityType','admin-log-window':'adminActivityWindow','admin-plan-area':'adminPlanArea',
      'admin-plan-owner':'adminPlanOwner','admin-milestone-status':'adminMilestoneState','admin-meeting-owner':'adminMeetingOwner',
      'admin-meeting-status':'adminMeetingState','admin-report-area':'adminReportArea','admin-report-status':'adminReportState'};
    if (field.id==='admin-review-days') {
      const value=Number(field.value);
      if (!reviewIntervals.includes(value)) return;
      return runWrite(()=>workspaceApi.reviewInterval(value));
    } else {
      const key=keys[field.id];
      if (!key) return;
      ui[key]=field.value;
      if (field.id.startsWith('admin-log-')) {ui.adminActivityLimit=30;refreshAdminActivity();return;}
    }
    render();document.getElementById(field.id)?.focus();
  }
  if (field.name==='id'&&field.form?.getAttribute('id')==='move-form') {
    const selected=task(field.value);
    field.form.elements.x.value=selected.x;
    field.form.elements.y.value=selected.y;
  }
});
document.addEventListener('submit',event=>{
  if (event.defaultPrevented) return;
  const form=event.target;
  event.preventDefault();
  const fields=new FormData(form);
  const formId=form.dataset.workspaceForm||form.getAttribute('id');
  const flow=currentProject();
  const item=task(ui.task);
  if (studioForms.has(formId)) return studioForms.get(formId)(form,fields,item,flow);
  if (contentBank?.forms[formId]) return contentBank.forms[formId](form,fields);
  if (personalWork?.forms[formId]) return personalWork.forms[formId](form,fields);
  if (formId==='shared-calendar-form') return saveSharedCalendar(form);
  if (formId==='calendar-note-form'||formId==='calendar-read-note') return calendar.submit(form,fields);
  if (form.querySelector('.form-error')) formError(form,'This action is unavailable in the current preview.');
});
const showroomDefaults={
  overdue:'#c9705f',attention:'#c9a86c',done:'#6f9c8f',ready:'#7fb6dc',idea:'#d4c9be',closed:'#9aa8ac',unassigned:'#748c98'
};
const areaColors=['#7fb6dc','#d4c9be','#1c6288','#9aa8ac','#01486d','#b0c9d8','#a49687'];

function showroomColor(key,mode) {
  const custom=data.showroomColors[mode+':'+key];
  if (/^#[0-9a-f]{6}$/i.test(custom||'')) return custom;
  if (mode==='owner') return person(key)?.color||showroomDefaults.unassigned;
  if (mode==='area') return areaColors[Math.max(0,data.areas.findIndex(group=>group.id===key))%areaColors.length];
  return showroomDefaults[key]||showroomDefaults.ready;
}
function showroomKey(item) {
  return ui.showroom.color==='owner'?item.owners[0]||'unassigned':
    ui.showroom.color==='area'?project(item.project)?.area||'unassigned':cardCue(item);
}
function showroomWeight(item) {
  if (ui.showroom.size==='importance') return timing(item).importance;
  if (ui.showroom.size==='checklist') return Math.max(1,item.checklist.length+item.dod.length);
  return Math.max(1,isOpen(item)?timing(item).score:timing(item).importance);
}
function showroomTile(item,bounds) {
  const color=showroomColor(showroomKey(item),ui.showroom.color);
  const size=bounds.w<(showroomMedia.matches?31:13.75)||bounds.h<18.6?'compact':'';
  const cue=cardCue(item),flow=project(item.project);
  return `<button type="button" class="showroom-tile ${size}" data-action="task" data-value="${esc(item.id)}"
    style="--tile-ink:${esc(color)};--tile-x:${bounds.x}%;--tile-y:${bounds.y}%;--tile-w:${bounds.w}%;--tile-h:${bounds.h}%"
    aria-label="${esc(item.title+', '+flow?.title+', '+readableStatus(item)+', '+showroomWeight(item)+' '+ui.showroom.size)}">
    <span class="showroom-tile-top">${symbol(item.icon)}<span>${esc(area(flow?.area)?.title)}</span><b>${showroomWeight(item)}</b></span>
    <strong>${esc(item.title)}</strong>
    <span class="showroom-tile-bottom">${memberAvatars(item.owners)}<span>${symbol(cardCues[cue].icon)}${esc(timing(item).due)}</span></span>
  </button>`;
}
function showroomPeek(item) {
  if (!item) return `<span class="peek-emblem">${symbol('layout')}</span><div><strong>Preview a task</strong><small>Hover or focus a tile for context. Open it to see the full task.</small></div>`;
  const flow=project(item.project),pending=blockers(item);
  const outgoing=(flow?.edges||[]).filter(([from])=>from===item.id).map(([,to])=>task(to)).filter(Boolean);
  return `<span class="peek-emblem" style="--tile-ink:${esc(showroomColor(showroomKey(item),ui.showroom.color))}">${symbol(item.icon)}</span>
    <div><strong>${esc(item.title)}</strong><small>${esc(area(flow?.area)?.title)} / ${esc(flow?.title)} · ${esc(item.owners.map(ownerName).join(', ')||'Unassigned')}</small></div>
    <div class="peek-facts">${statusChip(item)}<span class="card-date ${timing(item).tone}">${symbol('clock')}${esc(timing(item).due)}</span>
      ${pending.length?`<span class="peek-blocked">${symbol('lock')}${esc(pending.map(entry=>entry.title).join(', '))}</span>`:`<span>${symbol('flow')}${outgoing.length} handoffs</span>`}${button('locate-task','Show in flowchart','flow','ghost',item.id)}</div>`;
}
function showroomItems() {
  const f=ui.showroom;
  const query=f.query.trim().toLowerCase();
  return workingTasks().filter(item=>{
    const flow=project(item.project);
    return (f.scope==='workspace'||involved(item))&&(!f.area||flow?.area===f.area)&&(!f.owner||item.owners.includes(f.owner))&&
      inPeriod(item,f.period)&&(!f.status||cardCue(item)===f.status)&&(!query||[item.title,flow?.title,area(flow?.area)?.title].some(value=>value?.toLowerCase().includes(query)));
  }).sort((a,b)=>showroomWeight(b)-showroomWeight(a)||ranked(a,b));
}
function showroomResults() {
  const items=showroomItems(),small=showroomMedia.matches;
  const showroomPageSize=small?8:14;
  const pages=Math.max(1,Math.ceil(items.length/showroomPageSize));
  ui.showroom.page=Math.min(ui.showroom.page,pages-1);
  const visible=items.slice(ui.showroom.page*showroomPageSize,(ui.showroom.page+1)*showroomPageSize);
  if (!visible.length) return '<section class="panel empty"><h2>No matching tasks</h2></section>';
  const presets=visible.map(item=>({item,weight:showroomWeight(item)}));
  const width=small?440:960,height=small?670:510;
  const tiles=weightedMosaic(presets,width,height);
  return `<div class="showroom-peek" id="showroom-peek">${showroomPeek(visible[0])}</div>
    <div class="showroom-map ${visible.length<4?'showroom-map-short':''}" aria-label="Tasks sized by ${esc(ui.showroom.size)}">
      ${tiles.map(({item,x,y,w,h})=>showroomTile(item,{x:x/width*100,y:y/height*100,w:w/width*100,h:h/height*100})).join('')}
    </div><div class="showroom-footer"><span>${items.length} ${items.length===1?'task':'tasks'}</span>
      <div>${pages>1?`<button class="icon-btn" data-action="showroom-page" data-value="-1" type="button" aria-label="Previous tasks" ${ui.showroom.page?'':'disabled'}>${symbol('left')}</button>
      <span>${ui.showroom.page+1} / ${pages}</span><button class="icon-btn" data-action="showroom-page" data-value="1" type="button" aria-label="Next tasks" ${ui.showroom.page+1<pages?'':'disabled'}>${symbol('chevron')}</button>`:''}</div></div>`;
}
function showroomPage() {
  const f=ui.showroom;
  const palette=f.color==='owner'?data.team.map(member=>[member.id,member.name]).concat([['unassigned','Unassigned']]):
    f.color==='area'?data.areas.map(group=>[group.id,group.title]):Object.entries(cardCues).map(([key,entry])=>[key,entry.label]);
  const select=(key,label,values)=>`<label class="field"><span>${label}</span><select data-showroom="${key}">${values.map(([id,name])=>option(id,name,f[key])).join('')}</select></label>`;
  return `<div class="showroom-toolbar panel">
      <label class="project-search">${symbol('search')}<input type="search" id="showroom-query" aria-label="Search showroom tasks" placeholder="Search workspace" value="${esc(f.query)}"></label>
      ${select('scope','Scope',[['mine','My work'],['workspace','Workspace']])}
      ${select('area','Area',[['','All areas'],...data.areas.map(group=>[group.id,group.title])])}
      ${select('owner','Owner',[['','All teammates'],...data.team.map(member=>[member.id,member.name])])}
      ${select('status','Signal',[['','All signals'],...Object.entries(cardCues).map(([key,entry])=>[key,entry.label])])}
      ${select('period','Period',periodChoices)}
      ${select('size','Size by',[['priority','Priority'],['importance','Importance'],['checklist','Checklist size']])}
      ${select('color','Color by',[['signal','Signal'],['owner','Owner'],['area','Area']])}
      <details class="showroom-palette"><summary>${symbol('sun')} Palette</summary>
        <div class="palette-pop">${palette.map(([key,label])=>`<label title="${esc(label)}"><span>${esc(label)}</span>
          <input aria-label="${esc(label+' color')}" type="color" data-showroom-swatch="${esc(key)}" value="${esc(showroomColor(key,f.color))}"></label>`).join('')}
          ${button('showroom-reset-colors','Restore palette','undo','ghost')}</div></details>
      ${iconButton('showroom-reset','Reset showroom filters','undo')}
    </div><section class="showroom-region panel" id="showroom-results">${showroomResults()}</section>`;
}
function resetShowroom() {
  ui.showroom={scope:'mine',query:'',area:'',owner:'',status:'',size:'priority',color:'signal',page:0};
}
const showroomMedia=matchMedia('(max-width: 640px)');
showroomMedia.addEventListener('change',()=>{if(ui.page==='mine'&&ui.myView==='showroom')refreshShowroom();});
function refreshShowroom() {
  const region=document.querySelector('#showroom-results');
  if (region) region.innerHTML=showroomResults();
}
function bindShowroom() {
  const region=document.querySelector('#showroom-results');
  const update=event=>{
    const tile=event.target.closest('.showroom-tile');
    if (!tile) return;
    const peek=region.querySelector('#showroom-peek');
    const item=task(tile.dataset.value);
    if (peek&&item&&peek.dataset.task!==item.id) {
      peek.dataset.task=item.id;
      peek.innerHTML=showroomPeek(item);
    }
  };
  region.addEventListener('pointerover',update);
  region.addEventListener('focusin',update);
}
function richText(value,mentions=false) {
  return httpLinkParts(value).map(part=>part.href?
    `<a class="visual-link" href="${esc(part.href)}" target="_blank" rel="noopener noreferrer">${symbol('globe')}<span>${esc(part.host)}<small>${esc(part.path==='/'?'Open website':part.path)}</small></span>${symbol('chevron')}</a>`:
    mentions?markMentions(part.text):esc(part.text)).join('');
}
function taskRelationships(item,pending) {
  const flow=project(item.project);
  if (!flow) return '';
  const waiting=new Set(pending.map(entry=>entry.id));
  const prerequisites=incoming(item).filter(entry=>!waiting.has(entry.id));
  const handoffs=flow.edges.filter(([from])=>from===item.id).map(([,to])=>workflowShape(flow,to)).filter(Boolean);
  const peers=[...new Set(flow.groups.filter(group=>group.members.includes(item.id)).flatMap(group=>group.members))]
    .filter(id=>id!==item.id).map(task).filter(Boolean);
  const sections=[['Prerequisites','check',prerequisites],['Next handoffs','flow',handoffs],['Parallel tasks','rectangle',peers]];
  return sections.filter(([, ,items])=>items.length).map(([label,icon,items])=>`<details class="detail-section task-relations" ${label==='Next handoffs'?'open':''}>
    <summary>${symbol(icon)} ${label}<small>${items.length}</small></summary><div class="blocklist">${items.map(dependencyReference).join('')}</div>
  </details>`).join('');
}
function durationBadge(item) {
  return isDuration(item.durationDays)?`<span class="task-duration-badge">${symbol('clock')}${taskDurationText(item)}</span>`:'';
}
function taskDurationText(item) {
  return isDuration(item.durationDays)?daysLabel(Number(item.durationDays)):'—';
}
function taskScheduleRange(item) {
  const start=isScheduleDate(item.startDate)?item.startDate:'';
  const due=isScheduleDate(item.dueDate)?item.dueDate:'';
  if (start&&due&&start!==due) return asDate(start)+' – '+asDate(due,true);
  if (due) return asDate(due,true);
  return start?'Starts '+asDate(start,true):'No planned dates';
}
function taskFinish(item,relative=false) {
  if (!isScheduleDate(item.dueDate)) return relative?'':'<span class="task-deadline-label">Pending</span>';
  const {tone,due,days}=timing(item);
  if (relative&&(days===null||item.status==='done')) return '';
  const label=days<0&&item.status!=='done'?daysLabel(-days)+' past plan':relative&&days>0?'Finishes in '+daysLabel(days):relative?'Planned finish today':due;
  return `<span class="task-deadline-label ${tone}" title="Planned finish · ${asDate(item.dueDate,true)}">${symbol(tone==='late'?'alert':'clock')}
    ${esc(label)}</span>`;
}
function compactTaskOwners(item) {
  if (!item.owners.length) return '<span class="task-owner-summary dim">'+symbol('user')+'Unassigned</span>';
  const [first,...others]=item.owners;
  return `<span class="task-owner-summary" title="${esc(item.owners.map(ownerName).join(', '))}">
    <i aria-hidden="true">${avatar(person(first),'small')}</i><span>${esc(ownerName(first))}</span>${others.length?`<small>+${others.length}</small>`:''}</span>`;
}
function taskContext(item) {
  const flow=project(item.project);
  const specs=[...item.checklist,...item.dod];
  const complete=specs.filter(entry=>entry.done).length;
  return `<span class="reference-core task-reference-heading"><span class="reference-icon cue-${cardCue(item)}">${symbol(item.icon)}</span>
    <span class="reference-copy"><strong>${esc(item.title)}</strong><small>${esc(flow?.title||area(flow?.area)?.title)}</small></span></span>
    <span class="reference-meta task-reference-state">${statusChip(item)}${durationBadge(item)}${taskFinish(item)}</span>
    <span class="task-reference-footer">${compactTaskOwners(item)}
    ${specs.length?`<span class="reference-progress" title="Checklist and Definition of Done">${symbol('checklist')}${complete}/${specs.length}</span>`:''}</span>`;
}
function taskLinkCard(item,action='task') {
  return `<div class="reference-task-actions ${action==='task'?'with-meeting-action':''}"><button type="button" class="reference-tile" data-action="${action}" data-value="${esc(item.id)}">
    ${taskContext(item)}${item.description?`<span class="reference-description">${esc(item.description)}</span>`:''}</button>${taskLocateIcon(item)}${action==='task'?taskMeetingIcon(item)+taskScheduleIcon(item):''}</div>`;
}
function referenceChoices(name,items,selected=[]) {
  return `<div class="reference-picker">${items.map(({value,label,content,search})=>`<label class="reference-choice" data-ref-search="${esc(search||label)}">
    <input type="checkbox" name="${name}" value="${esc(value)}" aria-label="${esc(label)}" ${selected.includes(value)?'checked':''}>
    <span class="reference-tile">${content}</span></label>`).join('')}</div>`;
}
function visualTaskChoices(name,label,items,selected=[]) {
  return `<fieldset class="reference-shelf"><legend>${esc(label)}</legend>
    <input type="search" data-reference-search aria-label="Find a task by name, owner, or status" placeholder="Find a task by name, owner, or status">
    ${referenceChoices(name,items.map(item=>({value:item.id,label:item.title,content:taskContext(item)+
      (item.description?`<span class="reference-description">${esc(item.description)}</span>`:''),search:[item.title,item.description,readableStatus(item),...item.owners.map(ownerName)].join(' ')})),selected)}
  </fieldset>`;
}
function updateEndpoints(form,flow) {
  if (!flow) return;
  const fields=new FormData(form),remove=fields.get('remove');
  const selected=remove?flow.edges[Number(remove)]:[fields.get('from'),fields.get('to')];
  const preview=form.querySelector('[data-endpoint-preview]');
  if (!selected?.some(Boolean)) {preview.innerHTML='';return;}
  const labels=form.getAttribute('id')==='loop-form'?['Review task','Return to']:['Prerequisite','Task that waits'];
  preview.innerHTML=`<div class="reference-grid">${selected.map((id,index)=>{
    const items=endpointMembers(flow,id||'').map(key=>workflowShape(flow,key)).filter(Boolean);
    return `<section class="endpoint-preview"><h3>${labels[index]}</h3>
      ${items.map(item=>item.targetProjectId?linkedReference(flow,item,false):`<div class="reference-tile">${taskContext(item)}${item.description?`<span class="reference-description">${esc(item.description)}</span>`:''}</div>`).join('')||'<small class="dim">Choose a task</small>'}</section>`;
  }).join('')}</div>`;
}
const ideaRecord=id=>data.ideas.find(item=>item.id===id);
const meetingRecord=id=>findMeeting(data,id);
const meetingSeriesRecord=id=>data.meetingSeries.find(item=>item.id===id);
function storeMeeting(item) {
  if (!data.meetings.some(entry=>entry.id===item.id)) data.meetings.push(item);
}
function upcomingMeetings() {
  const now=today();
  return meetingsInWindow(data,now,dayAt(dayIndex(now)+55));
}
function listedMeetings(period) {
  const now=today();
  if(period==='next7')return meetingsInWindow(data,now,dayAt(dayIndex(now)+6)).filter(m=>m.date>=now&&m.date<=dayAt(dayIndex(now)+6));
  if (!period) return upcomingMeetings();
  const view={'week':'week','month':'month','quarter':'quarter','year':'year'}[period];
  return view?meetingsInWindow(data,...calendarRange(now,view)):data.meetings;
}
function meetingRepeatLabel(item) {
  const series=meetingSeriesRecord(item.seriesId);
  return series?'Weekly on '+weeklyDay(series.start):'';
}
const ideaStates={draft:['Draft','dim'],sent:['Awaiting review','attention'],brought:['In work area','done']};
function ideaStatus(item) {
  const [label,tone]=ideaStates[item.state];
  return `<span class="status ${tone}">${symbol(item.state==='brought'?'check':item.state==='sent'?'send':'light')}${label}</span>`;
}
function simpleReference(name,subtitle,icon,extra='') {
  return `<span class="reference-core"><span class="reference-icon">${symbol(icon)}</span>
    <span class="reference-copy"><strong>${esc(name)}</strong><small>${esc(subtitle)}</small></span></span>${extra}`;
}
function objectLink(ref) {
  const [kind,id]=ref.split(':');
  const item=kind==='task'?task(id):kind==='workflow'?project(id):kind==='idea'?ideaRecord(id):meetingRecord(id);
  if (!item) return '<span class="dim">Reference unavailable</span>';
  if (kind==='task') return taskLinkCard(item);
  const group=area(item.area);
  const subtitle=kind==='meeting'?meetingWhen(item):`${group?.title||'Workspace'} · ${projectTasks(kind==='idea'?(item.project||item.draftProject):id).length} tasks`;
  const detail=kind==='idea'?ideaStatus(item):kind==='workflow'?projectStateChip(item):'';
  const action=kind==='idea'?'open-idea':kind==='meeting'?'open-meeting':'workflow';
  return `<button type="button" class="reference-tile" data-action="${action}" data-value="${esc(id)}">${simpleReference(item.title,subtitle,kind==='idea'?'light':kind==='meeting'?'people':group?.icon||'flow',detail)}${symbol('chevron','reference-arrow')}</button>`;
}
function openIdea(id) {
  if (dialog.open) dialog.close();
  Object.assign(ui,{page:'ideas',idea:null,project:null,task:null,editor:false,mobileOpen:false});
  render();
  if (id) app.querySelector(`[data-bank-thread="legacy-idea-${CSS.escape(String(id))}"]`)?.scrollIntoView({block:'nearest',inline:'nearest'});
}
function ideasPage() {
  return contentBank.page();
}
function ideaNotes(item) {
  return `<section class="panel document-section idea-notes"><h3>${symbol('message')} Idea notes</h3>
    ${item.notes.map(entry=>`<div class="document-comment">${avatar(person(entry.author),'small')}<div><strong>${esc(ownerName(entry.author))}</strong><p>${richText(entry.body)}</p></div></div>`).join('')||'<p class="dim">No notes yet.</p>'}
    <form id="idea-note-form" class="document-inline"><input type="hidden" name="id" value="${esc(item.id)}">
      <label class="field"><span class="sr-only">Idea note</span><textarea name="body" rows="2" maxlength="1600" required placeholder="Add a note"></textarea></label><button type="submit" class="btn">${symbol('send')}Post note</button><p class="form-error" hidden role="alert"></p></form>
  </section>`;
}
function ideaActions(item) {
  const destination=area(item.area);
  const edit=item.author===ui.actor||isAdmin();
  return (edit?iconButton('edit-idea','Edit idea details','edit',item.id):'')+
    (item.state==='draft'&&edit?button('refer-idea','Send to work area','send','',item.id):'')+
    (item.state==='sent'&&destination&&(destination.lead===ui.actor||isAdmin())?button('bring-idea','Promote to '+destination.title,'send','primary',item.id):'');
}
function editIdeaDialog(id) {
  const item=ideaRecord(id),flow=project(item?.draftProject);
  if (item&&(!isActiveProject(flow)||item.state==='brought'||!canManageProject(flow))) return;
  formDialog(item?'Edit idea':'New idea','idea-form',`<input type="hidden" name="id" value="${esc(id)}">
    ${textField('title','Idea name',item?.title,90)}${areaField('body','Pitch or notes',item?.body)}`,item?'Save idea':'Create idea');
}
function saveIdea(form,fields) {
  const item=ideaRecord(fields.get('id')),flow=project(item?.draftProject);
  if (item&&(!isActiveProject(flow)||item.state==='brought'||!canManageProject(flow))) return;
  const title=fields.get('title').trim(),body=fields.get('body').trim();
  if (!title) return formError(form,'Enter an idea name.');
  return runWrite(()=>workspaceApi.idea(item?.id,item?'edit':'create',{title,body}),result=>{
    dialog.close();openProject(String(result.project_id),null,'',!item);
  },form);
}
function referIdea(id) {
  const item=ideaRecord(id),flow=project(item?.draftProject);
  if (!isActiveProject(flow)||flow.area!==ideaArea.id||item.state!=='draft'||!canManageProject(flow)) return;
  const options=data.areas.filter(group=>person(group.lead)).map(group=>
    option(group.id,group.title+' · '+ownerName(group.lead),item.area));
  formDialog('Send idea to a work area','refer-idea-form',`<input type="hidden" name="id" value="${esc(id)}">
    ${selectField('area','Destination work area',option('','Choose a work area',item.area||'')+options.join(''))}`,'Send for review');
}
function sendIdea(form,fields) {
  const item=ideaRecord(fields.get('id')),flow=project(item?.draftProject),group=area(fields.get('area'));
  if (!isActiveProject(flow)||flow.area!==ideaArea.id||item.state!=='draft'||!canManageProject(flow)) return;
  if (!group||group.id===ideaArea.id||!person(group.lead)) return formError(form,'Choose a destination with a work area owner.');
  return runWrite(()=>workspaceApi.idea(item.id,'refer',{process_id:Number(group.id.slice(5))}),()=>dialog.close(),form);
}
function ideaPromotion(id) {
  const item=ideaRecord(id),flow=project(item?.draftProject),group=area(item?.area);
  if (item?.state!=='sent'||!isActiveProject(flow)||flow.area!==ideaArea.id||!group?.lead||
    (group.lead!==ui.actor&&!isAdmin())) return null;
  return {item,flow,group};
}
function bringIdeaDialog(id) {
  const ready=ideaPromotion(id);
  if (!ready) return;
  const {item,flow,group}=ready;
  formDialog('Promote idea to '+group.title,'bring-idea-form',
    `<input type="hidden" name="id" value="${esc(id)}">${textField('title','Project name',flow.title,90)}
    <div class="idea-promotion-note">${symbol('flow')}<p>The workflow moves into ${esc(group.title)} with its tasks, owners, dates, and progress. ${esc(ownerName(group.lead))} becomes the project owner.</p></div>`,'Promote to project');
}
function bringIdea(form,fields) {
  const ready=ideaPromotion(fields.get('id'));
  if (!ready) return;
  const {item,flow,group}=ready,title=fields.get('title').trim();
  if (!title||data.projects.some(project=>project.area===group.id&&project.title.toLowerCase()===title.toLowerCase())) return formError(form,'Choose a unique project name in '+group.title+'.');
  return runWrite(()=>workspaceApi.idea(item.id,'promote',{title}),result=>{
    dialog.close();openProject(String(result.project_id),null,'flow');
  },form);
}
function meetingWhen(item) {
  return [item.date?asDate(item.date,true):'Unscheduled',item.time||'',item.end?'– '+item.end:''].filter(Boolean).join(' ');
}
function meetingOwnerCanEdit(item) {
  return Boolean(item&&!item.google?.all_day&&!item.completedAt&&(isAdmin()||item.owner===ui.actor));
}
function openMeeting(id) {
  const meeting=meetingRecord(id);
  if (!meeting) return;
  if (dialog.open) dialog.close();
  if (meeting.completedAt) ui.archiveView='meetings';
  if(ui.meetDay!==meeting.date)ui.meetDay='';
  if(!meetingParticipant(meeting,ui.actor))ui.onlyMine=false;
  ui.meetView='agenda';
  Object.assign(ui,{page:meeting.completedAt?'archive':'meetings',meeting:id,task:null,editor:false,mobileOpen:false});
  render();
}
function meetingsPage() {
  const calendar=data.googleCalendar;
  const actions=button('import-meetings','Import meetings','download','ghost')+button('edit-meeting','New meeting','plus','primary');
  if (!calendar?.available) return hero('Workspace','Meetings','',actions)+meetingsPanel();
  const status=calendar.active
    ? `<span class="dim">${calendar.error?'Google Calendar sync is retrying':calendar.last_sync?(calendar.push_active?'Google Calendar · Change notifications':'Google Calendar · Periodic check'):'Google Calendar import queued'}</span>`
    : calendar.authorized
      ? button('enable-google-calendar','Sync GraviQuest calendar','calendar','ghost')
      : '<span class="dim">Google Calendar requires the connected Workspace.</span>';
  return hero('Workspace','Meetings','',status+actions)+meetingsPanel();
}
function isMeetingServiceAccount(member) {
  return [member?.email,member?.name].some(value=>{
    const account=String(value||'').trim().toLowerCase();
    return account==='info@graviquest.com'||/^workspace-staging-qa-[^@]+@example\.test$/.test(account);
  });
}
function meetStrip13(rows){
 const now=today(),week=ui.periods.meetings==='next7',days=week?Array.from({length:7},(_,i)=>dayAt(dayIndex(now)+i)):Array.from(new Set(rows.map(m=>m.date))).sort();
 if(week&&rows.some(m=>m.date>days.at(-1)))days.push(dayAt(dayIndex(now)+7));
 const mins=rows.reduce((n,m)=>n+(meetingDuration(m)>0?meetingDuration(m):0),0);
 return `<section class="panel meet-strip13"><header><b>${rows.length} sessions · ${Math.floor(mins/60)}h ${mins%60}m</b><div>${button('meet-mine',ui.onlyMine?'My meetings':'All meetings','people',ui.onlyMine?'primary':'ghost')}${periodFilter('meetings')}</div></header>
 <div>${days.map(day=>{
 const sessions=rows.filter(m=>m.date===day);
 return `<button type="button" data-action="meet-day" data-value="${day}" ${!sessions.length?'disabled':''} aria-pressed="${ui.meetDay===day}"><small>${day===now?'Today':new Date(day).toLocaleDateString('en',{weekday:'short',timeZone:'UTC'})}</small><b>${asDate(day)}</b><span>${sessions.slice(0,5).map(m=>`<i style="background:${esc(person(m.owner)?.color||'var(--accent)')}"></i>`).join('')}${sessions.length||'–'}</span></button>`
 }).join('')}</div></section>`
}
function session13(m,selected){
 const done=m.agenda.filter(a=>a.done).length;
 return `<button type="button" class="session13 ${m.id===selected?.id?'sel':''}" data-action="open-meeting" data-value="${esc(m.id)}" style="--ink:${esc(person(m.owner)?.color||'var(--accent)')}">
 <span><b>${esc(m.time)}</b><small>${asDate(m.date)}</small></span><span><strong>${esc(m.title)}</strong><small>${esc(ownerName(m.owner))} ${m.seriesId?' · Weekly':''}</small>${m.agenda.length?`<div class="meter13"><i style="width:${average(done,m.agenda.length)}%"></i></div><small>${done}/${m.agenda.length} agenda items</small>`:''}</span>${symbol('chevron')}</button>`
}
function meetingsPanel(archived=false) {
  const current=meetingRecord(ui.meeting);
  const now=today(),period=ui.periods.meetings;
  const available=archived?data.meetings:listedMeetings(period);
  const ordered=available.filter(m=>Boolean(m.completedAt)===archived&&
    (archived||(!ui.onlyMine||meetingParticipant(m,ui.actor))&&(period==='next7'||inPeriod({dueDate:m.date},period))));
  let selected=current&&Boolean(current.completedAt)===archived?current:null;
  if (selected&&!ordered.some(m=>m.id===selected.id)) ordered.push(selected);
  ordered.sort((a,b)=>archived?b.completedAt.localeCompare(a.completedAt):
    Number(a.date<now)-Number(b.date<now)||(a.date<now?b.date.localeCompare(a.date):a.date.localeCompare(b.date))||a.time.localeCompare(b.time));
  const displayed=ordered.filter(m=>archived||!ui.meetDay||m.date===ui.meetDay);
  if (!selected||!displayed.some(m=>m.id===selected.id)) selected=displayed[0];
  if (selected) ui.meeting=selected.id;
  const series=selected&&meetingSeriesRecord(selected.seriesId);
  const linked=[...new Set([...meetingProjectRefs(selected?.refs),...(selected?.agenda||[]).map(e=>e.ref).filter(Boolean)])];
  const followups=meetingProjectRefs(selected?.followups);
  const participants=(selected?.participants||[]).filter(id=>!isMeetingServiceAccount(person(id)));
  const part=ui.meetView||'agenda';
  return (archived?'':meetStrip13(ordered))+`<div class="workspace-split meet13" data-part="${part}">
    <section class="panel meetings-list"><div class="panel-head"><h2>${archived?'Archived meetings':ui.meetDay?asDate(ui.meetDay):'Sessions'}</h2>
      ${!archived&&ui.meetDay?button('meet-day','All dates','calendar','ghost',ui.meetDay):''}</div>
      ${displayed.map(m=>session13(m,selected)).join('')||'<p class="detail-empty">No sessions in this period.</p>'}</section>
    <section class="panel project-document">${selected?`<header class="project-document-head"><span class="document-mark">${symbol('people')}</span><div>
      <div class="eyebrow">${selected.google?.all_day?esc(asDate(selected.date))+' · All day':esc(meetingWhen(selected))}</div><h2>${esc(selected.title)}</h2>
      <div class="document-meta">${avatar(person(selected.owner),'small')}${esc(ownerName(selected.owner))}
        ${series?`<span class="meeting-repeat-tag">${symbol('loop')}${esc(meetingRepeatLabel(selected))}</span>`:''}</div></div>
      <div class="meeting-record-actions">
        ${selected.google?.meet_url&&!archived?`<a class="button ghost" href="${esc(selected.google.meet_url)}" target="_blank" rel="noopener noreferrer">Join Google Meet</a>`:''}
        ${selected.google?.sync_error==='calendar_edit_conflict'?'<span class="dim">Calendar edits conflict</span>':''}
        ${archived?`<span class="status done">${symbol('check')} ${selected.google?.cancelled?'Cancelled':'Done'}</span>`:
          meetingOwnerCanEdit(selected)?iconButton('edit-meeting','Edit meeting','edit',selected.id):''}
        ${series&&!archived&&(isAdmin()||series.owner===ui.actor)?button('meeting-series-window','Manage repeat','loop','ghost',selected.id):''}
        ${series&&(isAdmin()||series.owner===ui.actor)?trashButton('series',series.id,'Delete meeting series'):''}
        ${(selected.realId||series)&&!selected.google&&(isAdmin()||selected.owner===ui.actor)?trashButton('meeting',selected.realId||selected.id,'Delete meeting'):''}
        ${!selected.google?.cancelled&&(isAdmin()||selected.owner===ui.actor)?
          button('meeting-done',archived?'Reopen meeting':'Mark meeting done',archived?'loop':'check','ghost',selected.id):''}
      </div></header>
      ${selected.area&&area(selected.area)?`<div class="document-meta">${esc(area(selected.area).title)}</div>`:''}
      <section class="document-section"><h3>Participants</h3>${participants.length?`<div class="reference-grid">${participants.map(id=>`<div class="document-meta">${esc(ownerName(id))}</div>`).join('')}</div>`:'<p class="dim">No additional participants.</p>'}</section>
      ${tabs12('meet-tab',[['agenda','Agenda · '+selected.agenda.filter(a=>a.done).length+'/'+selected.agenda.length],
        ['report','Notes & decisions'],['links13','Linked work · '+(linked.length+followups.length)]],part)}
      <section class="document-section meeting-checklist" tabindex="-1">${meetingChecklist(selected)}</section>
      <section class="document-section work13">
        <h3>Discussion material</h3><div class="reference-grid">${linked.map(objectLink).join('')||'<p class="dim">No discussion links yet.</p>'}</div>
        <h3>Follow-up projects</h3><div class="reference-grid">${followups.map(objectLink).join('')||'<p class="dim">No follow-ups yet.</p>'}</div>
      </section>
      <section class="document-section" id="meeting-report" tabindex="-1">
        <div class="detail-line meeting-report-head"><h3>${symbol('journal')} Meeting report</h3>${reportControls('meeting')}</div>
        ${selected.note?`<div class="meeting-note-shell ${selected.pinnedNote?'is-pinned':''}">
          ${selected.pinnedNote||isAdmin()?`<div class="meeting-pin-row">
            ${selected.pinnedNote?`<span class="meeting-note-pin">${symbol('pin')} Pinned on ${asDate(selected.date)}</span>`:'<span></span>'}
            ${isAdmin()?button('pin-meeting-note',selected.pinnedNote?'Unpin note':'Pin to calendar','pin','ghost',selected.id):''}
          </div>`:''}
          <p class="document-note">${richText(selected.note)}</p></div>`:'<p class="dim">No meeting notes yet.</p>'}
        ${selected.decisions?`<h4>Decisions</h4><p class="document-note">${richText(selected.decisions)}</p>`:''}
        ${followups.length?`<h4>Follow-up projects</h4><div class="reference-grid">${followups.map(objectLink).join('')}</div>
          <div class="report-import">${button('meeting-to-daily','Add follow-ups to Daily log','journal','',selected.id)}</div>`:''}</section>`:
        `<div class="empty feature-empty">${symbol('people')}<h2>Choose a session</h2><p>Open a meeting to see its agenda, linked work, and report.</p></div>`}</section></div>`;
}
function toggleMeetingPin(id) {
  const meeting=meetingRecord(id);
  if (!isAdmin()||!meeting?.note?.trim()) return;
  return runWrite(()=>workspaceApi.meeting(id,{pinned:!meeting.pinnedNote}));
}
function toggleMeetingDone(id) {
  const meeting=meetingRecord(id);
  if (!meeting||(meeting.owner!==ui.actor&&!isAdmin())) return;
  const reopened=Boolean(meeting.completedAt);
  if (reopened) { delete meeting.completedAt;delete meeting.completedBy; }
  else {meeting.completedAt=new Date().toISOString();meeting.completedBy=ui.actor;}
  storeMeeting(meeting);
  record((reopened?'Reopened meeting ':'Completed meeting ')+meeting.title,null,null,{meeting:id,kind:'meeting'});
  openMeeting(id);
  announce(reopened?'Meeting reopened.':'Meeting moved to Archive.','success');
}
function meetingProject(id) {
  const flow=project(id);
  return flow&&/^\d+$/.test(flow.id)&&!flow.ideaId?flow:null;
}
function meetingProjectRefs(refs=[]) {
  return [...new Set(refs.map(ref=>{
    const [kind,id]=ref.split(':');
    const flow=meetingProject(kind==='task'?task(id)?.project:
      kind==='idea'?ideaRecord(id)?.project:['workflow','project'].includes(kind)?id:'');
    return flow?'workflow:'+flow.id:'';
  }).filter(Boolean))];
}
function meetingPick(ref) {
  const [kind,id]=ref.split(':');
  const item=kind==='task'?task(id):meetingProject(id);
  if (!item) return;
  const rows=upcomingMeetings().filter(m=>meetingOwnerCanEdit(m)&&m.date>=today())
    .sort((a,b)=>(a.date+a.time).localeCompare(b.date+b.time));
  if (!rows.length) return showDialog('Add to meeting','<p>No upcoming meetings you can edit.</p>');
  formDialog('Add to meeting','task-meeting-form',`<p>${esc(item.title)}</p><input type="hidden" name="ref" value="${esc(ref)}">
    ${selectField('meeting','Add to agenda',rows.map(m=>option(m.id,m.title+' · '+meetingWhen(m))).join(''))}`,'Add to meeting');
}
function meetingReferences() {
  return data.projects.filter(flow=>meetingProject(flow.id)).map(flow=>({value:'workflow:'+flow.id,
    label:flow.title,content:simpleReference(flow.title,area(flow.area)?.title||'Project','flow',projectStateChip(flow)),
    search:flow.title+' '+(area(flow.area)?.title||'')}));
}
function editMeetingDialog(id) {
  const item=meetingRecord(id);
  if (item&&!meetingOwnerCanEdit(item)) return;
  const refs=meetingReferences();
  const currentOwner=item?.owner||ui.actor;
  const members=data.team.filter(member=>!isMeetingServiceAccount(member));
  const ownerChoices=members.map(member=>option(member.id,member.name,currentOwner));
  if (isMeetingServiceAccount(person(currentOwner))) ownerChoices.unshift(option(currentOwner,'Current owner',currentOwner));
  formDialog(item?.seriesId?'Edit this session':item?'Edit meeting':'New meeting','meeting-form',`<input type="hidden" name="id" value="${esc(id)}">
    ${textField('title','Meeting name',item?.title,100)}
    <div class="meeting-fields"><label class="field">Date<input type="date" name="date" required value="${esc(item?.date||today())}"></label>
     <label class="field">Start time<input type="time" name="time" required value="${esc(item?.time||'10:00')}"></label>
     <label class="field">End time<input type="time" name="end" value="${esc(item?.end)}"></label></div>
    ${item?.seriesId?`<p class="meeting-repeat-tag">${symbol('loop')}${esc(meetingRepeatLabel(item))} · Changes apply to this session</p>`:`
      <div class="meeting-repeat-editor">${selectField('repeat','Repeat',option('','Does not repeat')+option('weekly','Every week'))}
        <div data-repeat-options hidden>
          <p class="meeting-repeat-hint" data-repeat-hint></p>
          <label class="field">Repeat through <small>Optional</small><input type="date" name="repeatEnd"></label>
        </div>
      </div>`}
    ${selectField('owner','Meeting owner',ownerChoices.join(''))}
    <fieldset class="reference-shelf"><legend>Participants</legend>
      <p class="dim">Selected members see this session in their personal calendar. The meeting owner is included automatically.</p>
      <input type="search" data-reference-search placeholder="Find a team member" aria-label="Find a team member">
      ${referenceChoices('participants',members.map(member=>({value:member.id,label:member.name,content:esc(member.name),search:member.name})),item?.participants||[])}
    </fieldset>
    <input type="hidden" name="agendaOriginal" value="${esc(JSON.stringify((item?.agenda||[]).map(entry=>entry.text)))}">
    ${checkEditor('agenda','Agenda checklist',(item?.agenda||[]).map(entry=>({label:entry.text,previous:entry.text})))}

    ${areaField('note','Meeting report',item?.note)}
    ${areaField('decisions','Decisions and responsible people',item?.decisions||'')}
    <details class="reference-shelf" ${item?.refs.length?'open':''}><summary>${symbol('link')} Discussion material</summary>
      <input type="search" class="reference-search" data-reference-search placeholder="Find a project" aria-label="Search discussion material">
      ${referenceChoices('refs',refs,meetingProjectRefs(item?.refs))}</details>
    <details class="reference-shelf" ${item?.followups.length?'open':''}><summary>${symbol('checklist')} Report follow-ups</summary>
      <input type="search" class="reference-search" data-reference-search placeholder="Find a project" aria-label="Search follow-up projects">
      ${referenceChoices('followups',refs,meetingProjectRefs(item?.followups))}</details>`, 'Save meeting');
  dialog.classList.add('workspace-picker-dialog');
  const form=dialog.querySelector('#meeting-form');
  const initialSelection = new FormData(form);
  form.dataset.originalRefs = JSON.stringify(initialSelection.getAll('refs'));
  form.dataset.originalFollowups = JSON.stringify(initialSelection.getAll('followups'));
  updateRepeatFields(form);
  updateMeetingOwnerParticipant(form);
  if (item) form.dataset.originalMeetingFields = JSON.stringify(meetingEditorFields(new FormData(form), item));
}
function updateMeetingOwnerParticipant(form) {
  const owner=form.elements.owner.value;
  for (const checkbox of form.querySelectorAll('input[name="participants"]')) {
    if (checkbox.value===owner&&!checkbox.disabled) {
      checkbox.dataset.additionalParticipant=String(checkbox.checked);
      checkbox.checked=true;
      checkbox.disabled=true;
    } else if (checkbox.value!==owner&&checkbox.disabled) {
      checkbox.checked=checkbox.dataset.additionalParticipant==='true';
      checkbox.disabled=false;
      delete checkbox.dataset.additionalParticipant;
    }
  }
}
function meetingEditorFields(fields,item) {
  const hiddenParticipants=(item?.participants||[]).filter(id=>isMeetingServiceAccount(person(id)));
  return {
    title:fields.get('title').trim(),notes:fields.get('note').trim(),decisions:fields.get('decisions').trim(),
    date:fields.get('date'),time:fields.get('time'),end:fields.get('end'),
    participant_ids:[...fields.getAll('participants'),...hiddenParticipants]
      .filter(id=>id!==fields.get('owner')).map(Number),
  };
}
function saveMeeting(form,fields) {
  const item=meetingRecord(fields.get('id'));
  if (item&&!meetingOwnerCanEdit(item)) return;
  const title=fields.get('title').trim(),date=fields.get('date'),time=fields.get('time'),end=fields.get('end');
  const owner=person(fields.get('owner'));
  if (!title||!isScheduleDate(date)||!time||!owner) return formError(form,'Set the meeting name, date, start time, and owner.');
  const weekly=!item?.seriesId&&fields.get('repeat')==='weekly';
  const repeatEnd=weekly?fields.get('repeatEnd')||'':'';
  if (repeatEnd&&(!isScheduleDate(repeatEnd)||repeatEnd<date)) return formError(form,'Choose a repeat end date on or after the first meeting.');
  if (end&&end<=time) return formError(form,'End time must be after start time on the same day.');
  const agenda=[...form.querySelectorAll('input[name="agenda"]')].map(input=>({
    text:input.value.trim(),...(input.hasAttribute('data-agenda-previous')?{previous:input.dataset.agendaPrevious}:{}),
  })).filter(entry=>entry.text);
  return runWrite(()=>workspaceApi.meeting(item?.id,{
    ...meetingEditorFields(fields,item),owner_id:Number(owner.id),
    ...(form.dataset.originalMeetingFields ? {fields_original:JSON.parse(form.dataset.originalMeetingFields)} : {}),
    agenda,agenda_original:JSON.parse(fields.get('agendaOriginal')),
    refs:fields.getAll('refs'),followups:fields.getAll('followups'),
    refs_original:JSON.parse(form.dataset.originalRefs),followups_original:JSON.parse(form.dataset.originalFollowups),
    repeat:weekly?'weekly':'',repeat_end:repeatEnd,
  }),result=>{dialog.close();openMeeting(result.studio_id||String(result.meeting.id));},form);
}
function updateRepeatFields(form) {
  const options=form.querySelector('[data-repeat-options]');
  if (!options) return;
  const date=form.elements.date.value;
  options.hidden=form.elements.repeat.value!=='weekly';
  form.elements.repeatEnd.disabled=options.hidden;
  form.elements.repeatEnd.min=date;
  options.querySelector('[data-repeat-hint]').textContent=isScheduleDate(date)?'Every '+weeklyDay(date)+' at '+(form.elements.time.value||'the selected time')+'.':'Choose the first meeting date.';
}
function repeatWindowDialog(id) {
  const item=meetingRecord(id),series=item&&meetingSeriesRecord(item.seriesId);
  if (!series||(!isAdmin()&&series.owner!==ui.actor)) return;
  formDialog('Manage weekly repeat','meeting-series-form',`<input type="hidden" name="id" value="${esc(series.id)}">
    <input type="hidden" name="originalDate" value="${esc(series.endDate)}">
    <p class="schedule-task-name">${symbol('loop')} <strong>${esc(meetingRepeatLabel(item))}</strong></p>
    <label class="field">Repeat through <small>Optional</small><input type="date" name="date" min="${esc(series.start)}" value="${esc(series.endDate)}"></label>
    <p class="dim">Leave the date empty to keep repeating. Previously saved sessions keep their dates and reports.</p>
    `,'Save repeat');
}
function saveRepeatWindow(form,fields) {
  const series=meetingSeriesRecord(fields.get('id'));
  if (!series||(!isAdmin()&&series.owner!==ui.actor)) return;
  const date=fields.get('date');
  if (date&&(!isScheduleDate(date)||date<series.start)) return formError(form,'Choose a date on or after the first meeting.');
  return runWrite(()=>workspaceApi.meetingSeries(series.id,date,fields.get('originalDate')),()=>dialog.close(),form);
}
function meetingToDaily(id) {
  const item=meetingRecord(id);
  if (!item) return;
  const current=currentLog(ui.actor,item.date);
  const used=new Set(current?.blocks.filter(block=>block.projectRef).map(block=>block.projectRef));
  const targets=meetingProjectRefs(item.followups).filter(ref=>!used.has(ref));
  if (!targets.length) return announce('These follow-ups are already in your daily log.');
  Object.assign(ui,{page:'daily',dailyDate:item.date,task:null});
  const report=editLog(ui.actor,item.date);
  report.blocks.push(...targets.map(projectRef=>({id:newId(),type:'meeting',projectRef,meeting:id,addedAt:new Date().toISOString()})));
  saveLog(report);
  render();
  announce('Added '+targets.length+' follow-up '+(targets.length===1?'project':'projects')+' to your daily log.','success');
}
function moveDailyBlock(id,index) {
  if (!canEditNotebook()) return;
  const report=currentLog(),blocks=report?.blocks;
  const from=blocks?.findIndex(block=>block.id===id);
  if (!(from>=0)) return;
  const target=Math.max(0,Math.min(index,blocks.length));
  if (target===from||target===from+1) return;
  const [block]=blocks.splice(from,1);
  blocks.splice(target>from?target-1:target,0,block);
  saveLog(report);render();
}
let dailyDrag;
function clearDailyDrag() {
  dailyDrag=null;
  document.querySelector('.daily-doc')?.classList.remove('notebook-dragging');
  document.querySelector('.notebook-target')?.classList.remove('notebook-target');
}
function dropIndex(x,y) {
  const doc=document.elementFromPoint(x,y)?.closest('.daily-blocks');
  if (!doc) return null;
  const blocks=[...doc.querySelectorAll('.log-block')];
  const index=blocks.findIndex(block=>{
    const box=block.getBoundingClientRect();
    return y<box.top+box.height/2;
  });
  const drops=doc.querySelectorAll('[data-daily-drop]');
  return Number(drops[index===-1?drops.length-1:index]?.dataset.dailyDrop);
}
document.addEventListener('pointerdown',event=>{
  const source=event.target.closest('[data-log-drag],[data-activity-drag]');
  if (!canEditNotebook()||!source||event.button!==0||!event.isPrimary) return;
  dailyDrag={block:source.dataset.logDrag,activity:source.dataset.activityDrag,
    x:event.clientX,y:event.clientY,pointer:event.pointerId};
  source.setPointerCapture(event.pointerId);
  event.preventDefault();
});
document.addEventListener('pointermove',event=>{
  const drag=dailyDrag;
  if (drag?.pointer!==event.pointerId) return;
  if (!drag.started&&Math.hypot(event.clientX-drag.x,event.clientY-drag.y)<5) return;
  drag.started=true;
  document.querySelector('.daily-doc')?.classList.add('notebook-dragging');
  const index=dropIndex(event.clientX,event.clientY);
  document.querySelector('.notebook-target')?.classList.remove('notebook-target');
  if (Number.isInteger(index)) document.querySelector('[data-daily-drop="'+index+'"]')?.classList.add('notebook-target');
});
document.addEventListener('pointerup',event=>{
  const drag=dailyDrag;
  if (drag?.pointer!==event.pointerId) return;
  const index=dropIndex(event.clientX,event.clientY);
  clearDailyDrag();
  if (!drag.started||!Number.isInteger(index)) return;
  if (drag.activity) importDaily([drag.activity],index);
  if (drag.block) moveDailyBlock(drag.block,index);
});
document.addEventListener('pointercancel',clearDailyDrag);

function visibleWorkReport(flow) {
  return flow.workReport?.blocks.some(block=>
    (block.task?Boolean(task(block.task)):block.event?data.log.some(event=>event.id===block.event&&canSeeEvent(event)):
      block.type==='checklist'?block.items.some(item=>item.text.trim()):block.type==='image'||Boolean(block.text?.trim())));
}
function refreshAdminActivity() {
  const results=app.querySelector('#admin-activity-results');
  if (results) results.innerHTML=adminUI.activityTable();
}
let adminUI;
function trashButton(kind,id,label) {
  const virtualMeeting=kind==='meeting' && /^weekly:\d+:\d{4}-\d{2}-\d{2}$/.test(id);
  const identity=virtualMeeting?id:Number(id);
  return virtualMeeting||Number.isSafeInteger(identity)&&identity>0?
    iconButton('studio-trash-record',label,'trash',JSON.stringify({kind,id:identity})):'';
}
const dataManager=dataManagement({
  esc,showDialog,closeDialog:()=>dialog.close(),isAdmin,announce,
  areas:()=>data.areas.filter(group=>/^area-\d+$/.test(group.id)).map(group=>({id:Number(group.id.slice(5)),name:group.title})),
  refreshWorkspace:async()=>{await writes.refresh();render();},
});


const unsupportedActions = new Set();
function markUnsupported(root) {
  for (const control of root.querySelectorAll('[data-action]')) {
    if (unsupportedActions.has(control.dataset.action)||
        control.dataset.action==='builder-tool'&&['project','frame'].includes(control.dataset.value)&&ui.project==='unassigned') {
      control.dataset.studioPending='true';
      control.setAttribute('aria-disabled','true');
    }
  }
}

function studioRoute() {
  const route = new URLSearchParams();
  route.set('page',ui.page);
  if(ui.page==='messages'&&ui.messagePeer)route.set('peer',ui.messagePeer);
  if (ui.page === 'mine' && ui.myView !== 'board') route.set('view',ui.myView);
  if (ui.page === 'archive' && ui.archiveView !== 'projects') route.set('view',ui.archiveView);
  if (ui.page === 'admin' && ui.admin !== 'overview' && ui.admin !== 'pulsar') route.set('view',ui.admin);
  if (ui.page === 'admin' && ui.admin === 'pulsar' && data.pulsarControl) {
    route.set('view','pulsar');
    const previous = new URLSearchParams(location.hash.slice(1));
    if (previous.get('view')==='pulsar' && previous.has('section')) route.set('section',previous.get('section'));
  }
  if (ui.page === 'area') {
    if (ui.area) route.set('area',ui.area);
    if (ui.project) route.set('project',ui.project);
    if (ui.view !== 'flow') route.set('view',ui.view);
  }
  if (ui.task) route.set('task',ui.task);
  if (ui.page==='daily') route.set('date',ui.dailyDate);
  if (ui.meeting&&(ui.page==='meetings'||ui.page==='archive'&&ui.archiveView==='meetings')) route.set('meeting',ui.meeting);
  if (ui.page==='okrs'&&ui.okr) {
    route.set('objective',ui.okr);
    if (ui.kr) route.set('result',ui.kr);
  }
  return route;
}
function updateStudioRoute() {
  if (restoringRoute) return;
  const hash='#'+studioRoute();
  if (location.hash !== hash) history.pushState(null,'',location.pathname+location.search+hash);
}

function restoreStudioRoute() {
  const route = new URLSearchParams(location.hash.slice(1));
  const page = route.get('page');
  const views = ['flow','stages','board','updates','project-notes','calendar','timeline','list','summary','workflow-review'];
  const flow = project(route.get('project'));
  const legacyIdea=route.get('area')==='ideas'||route.has('project')&&data.ideas.some(idea=>idea.draftProject===route.get('project'));
  const group = area(flow?.area||(legacyIdea?ideaArea.id:route.get('area')));
  restoringRoute = true;
  ui.page = page==='area'&&group ? 'area' : page==='admin'&&isAdmin() ? page : Object.hasOwn(pageSymbols,page) ? page : 'mine';
  ui.messagePeer = page==='messages' ? route.get('peer') : null;
  const adminViews=['team-reports','projects','tasks','planning','meetings','reports','people','areas','data-management','workflow-reviews','activity'];
  if (data.pulsarControl) adminViews.push('pulsar');
  ui.admin = page==='admin'&&adminViews.includes(route.get('view'))?route.get('view'):'overview';
  ui.myView = ['focus','board','tasks','calendar','showroom','plan','insights','areas16'].includes(route.get('view')) ? route.get('view') : 'board';
  if (page==='daily'&&isScheduleDate(route.get('date'))) ui.dailyDate=route.get('date');
  if (page==='archive') ui.archiveView=['projects','insights','meetings','tasks','trash'].includes(route.get('view'))?route.get('view'):'projects';
  ui.project = flow?.id || null;
  if (group?.id===ideaArea.id) ui.project=null;
  ui.area = group?.id || null;
  ui.view = views.includes(route.get('view')) ? route.get('view') : 'flow';
  ui.task = group?.id===ideaArea.id?null:task(route.get('task'))?.id || null;
  ui.detail = ['details','notes','history','workflow'].includes(route.get('detail'))?route.get('detail'):'details';
  ui.editor = false;
  const meeting=meetingRecord(route.get('meeting'));
  if (meeting) {
    ui.page=meeting.completedAt?'archive':'meetings';
    ui.meeting=meeting.id;
    ui.meetDay='';
    ui.meetView='agenda';
    if (meeting.completedAt) ui.archiveView='meetings';
  }
  if (page==='okrs') {
    const objective=objectiveById(route.get('objective'));
    ui.okr=objective?.id||'';
    ui.kr=objective?.results.find(result=>result.id===route.get('result'))?.id||'';
  }
  if (page==='allgraph'&&route.has('selected')) ui.allGraph.selected=route.get('selected');
  ui.idea=null;
  if (flow&&route.get('noteType')==='canvas') {
    const target=route.get('noteObject');
    ui.builderSelection=new Set([target?.startsWith('node:')?target.slice(5):target].filter(Boolean));
  }
  if (group) ui.expandedAreas.add(group.id);
  render();
  if (ui.page==='okrs'&&ui.okr) revealObjective(ui.okr);
  if (ui.page==='okrs'&&ui.kr) openOkrResult(ui.kr);
  else if (dialog.open&&dialog.querySelector('.okr-result-drawer,.okr-month-card')) dialog.close();
  restoringRoute = false;
  if (route.has('agenda')&&meeting) focusMeetingAgenda();
  if (route.has('contextNote')) studioContextNotes.openNote(route.get('contextNote'));
}

function setStudioState(payload) {
  contentBank ||= contentBankUI({app,dialog,data,esc,symbol,avatar,person,button,iconButton,textField,option,
    showDialog,formDialog,formError,workspaceApi,runWrite,announce,
    refreshBank:writes.refresh,writingBank:writes.busy,renderBank:render,keepUrl:url=>imageUrls.add(url),
    projectChoices:()=>data.projects.filter(flow=>flow.id!=='unassigned'&&flow.area!==ideaArea.id&&canManageProject(flow)&&(isAdmin()||flow.owner===ui.actor)),
    openIdeaTask:result=>openProject(String(result.project),task(String(result.id)),result.workflow?'flow':'board')});
  personalWork ||= myWorkUI({
    app,dialog,data,ui,workspaceApi,render,avatar,blocked:item=>isOpen(item)&&(item.canonicalStatus==='blocked'||item.blockedByDependency||hasBlockers(item)),esc,symbol,button,iconButton,option,textField,selectField,
    formDialog,formError,today,task,project,openProject,workingTasks,involved,canChange,canManageArea,canManageProject,isAdmin,
    announce,runWrite,updateConfirmedTask,insertConfirmedTask,taskMoveError,
    duration:durationBadge,owners:compactTaskOwners,
    status:item=>item.blockedByDependency||['blocked','needs_review','retest'].includes(item.canonicalStatus)?statusChip(item):'',
    deadline:item=>{
      if (!isScheduleDate(item.dueDate)) return '';
      const {tone,due}=timing(item);
      return `<span class="task-deadline-label ${tone}" title="Deadline · ${esc(asDate(item.dueDate,true))}">${symbol(tone==='late'?'alert':'clock')} ${esc(due)}</span>`;
    },
  });
  if (!stateLoaded) Object.assign(ui.showroom,payload.showroomView);
  for (const [key,pending] of notebookWrites.drafts) {
    if (key.startsWith('project:')) {
      const flow=payload.projects.find(project=>project.id===key.slice(8));
      if (flow) flow.workReport=pending.report;
    } else if (key.startsWith(payload.actor+'/')) {
      (payload.dailyLogs[payload.actor] ||= {})[key.split('/')[1]]=pending.report;
    }
  }
  for (const item of payload.tasks) {
    if (availableDetails.has(item.id)) Object.assign(item,availableDetails.get(item.id));
  }
  Object.assign(data,payload);
  setObjectives(data.objectives);
  ui.actor = data.actor;
  adminUI = administrationUI({data,ui,upcomingMeetings,esc,symbol,button,iconButton,tab,select:adminSelect,
    area,person,ownerName,avatar,project,visibleActivity,projectTasks,visibleWorkReport,isOpen,isBlocked,isOverdue,
    reportReady,objectives,northStar,krData,shortTime,meetingWhen,taskRefVisible,projectStateChip,kpiDisplay,activity});
  stateLoaded = true;
  schedulePersonalReminders();
}

async function loadTaskDetails(item) {
  if (!item) return;
  if (pendingDetails.has(item.id)) return pendingDetails.get(item.id);
  const promise = workspaceApi.detail(item.id).then(response=>{
    const current=task(item.id);
    if (!current||current.updatedAt!==item.updatedAt) return;
    const details = taskDetailsData(response);
    availableDetails.set(item.id,details);
    Object.assign(current,details);
    detailsErrors.delete(item.id);
  }).catch(error=>{
    if (task(item.id)?.updatedAt===item.updatedAt) detailsErrors.set(item.id,error.message);
  }).finally(()=>{
    pendingDetails.delete(item.id);
    if (ui.task === item.id) renderTaskDialog();
  });
  pendingDetails.set(item.id,promise);
  return promise;
}

async function runWrite(request, complete, form, {scope=null, apply, reconcile=true, renderConfirmation=render, onFailure, silent=false}={}) {
  const formAlert=form?.querySelector('.form-error');
  if (form?.hasAttribute('aria-busy')) return;
  const finish=writes.begin(scope);
  if (!finish) {
    const message='A related change is saving. Wait a moment and try again.';
    if (formAlert) formError(form,message);
    else announce(message,'danger');
    return;
  }
  const kpiForm=form?.getAttribute('id')==='kpi-form';
  const taskForm=['task-form','canvas-task-form'].includes(form?.getAttribute('id'));
  const submit=form?.querySelector('button[type="submit"]');
  const remove=kpiForm ? form.querySelector('[data-action="remove-kpi"]') : null;
  const submitLabel=submit?.textContent;
  if (submit) {
    submit.disabled=true;
    submit.textContent=taskForm && submitLabel==='Create task' ? 'Creating task…' : 'Saving…';
  }
  if (remove) remove.disabled=true;
  if (formAlert) formAlert.hidden=true;
  form?.setAttribute('aria-busy','true');
  if (!silent&&!form&&scope!==null) announce('Saving…');
  let committed = false;
  let shown = false;
  const success = result => result?.canonical_sync === 'pending'
    ? 'Saved. Nextcloud synchronization is pending.'
    : 'Saved.';
  try {
    const result=await request();
    committed = true;
    finish();
    if (apply?.(result)) {
      shown = true;
      complete?.(result);
      renderConfirmation();
      if (!silent) announce(success(result),'success');
    }
    if (!reconcile || (reconcile==='fallback'&&shown)) return;
    await writes.refresh();
    if (!shown) complete?.(result);
    render();
    if (!silent) announce(success(result),'success');
  } catch (error) {
    const message = committed ? 'Saved. Reload the workspace to see the updated records.' : error.message;
    if (!committed) onFailure?.(message);
    // A confirmed write is complete even if the follow-up read fails.
    if (committed && complete && form && dialog.contains(form)) dialog.close();
    if (formAlert && !committed) formError(form,message || 'The change could not be saved. Try again.');
    else announce(message,'danger');
    if (!form && !committed) render();
  } finally {
    finish();
    if (submit) {
      submit.disabled=false;
      submit.textContent=submitLabel;
    }
    if (remove) remove.disabled=false;
    form?.removeAttribute('aria-busy');
  }
}

function saveChecklistItem(item,entry,fields,form) {
  return runWrite(()=>workspaceApi.editCheck(item.id,entry,fields),null,form,{
    scope:'task:'+item.id,apply:result=>applyConfirmedChecklistItem(task(item.id),entry.id,result),
    reconcile:'fallback',renderConfirmation:renderTaskDialog,
  });
}

function studioTaskBody(item,pending,ownRounds,editable) {
  if (!availableDetails.has(item.id)) {
    const error = detailsErrors.get(item.id);
    return '<section class="detail-section" role="status">'+(error
      ? `<p>${esc(error)}</p>${button('retry-task-details','Retry','loop')}`
      : '<p>Loading task details…</p>')+'</section>';
  }
  if (ui.detail==='files') return studioAttachments(item,editable);
  if (ui.detail==='details') return taskDetails(item,pending,ownRounds,editable);
  if (ui.detail==='notes') return notes(item);
  if (ui.detail==='workflow') return studioWorkflow(item);
  return activity(item.history,true);
}

function studioAttachments(item,editable) {
  return `<section class="detail-section"><h3>${symbol('file')} Attachments</h3>
    ${item.attachments.map(file=>`<p><a class="text-link" href="${esc(file.download_url)}">${esc(file.name)}</a></p>`).join('')||'<p>No attachments yet.</p>'}
    ${item.project!=='unassigned'&&project(item.project)?.area!==ideaArea.id&&isActiveProject(project(item.project))
      ?button('project-files','Browse Nextcloud project files','file','ghost',item.project):''}
    ${editable?`<form id="task-attachment-form" class="inline-check-form"><input type="file" name="file"
      aria-label="Choose a task attachment" required><button class="btn" type="submit">Upload</button></form>`:''}${taskBookmarks(item,editable)}</section>`;
}

let fileBrowserRequest=0;
function nextcloudFileLink(nativeFolder,fileId) {
  const file=new URL(nativeFolder);
  if (!['http:','https:'].includes(file.protocol)) return '';
  if (fileId) {
    if (!/^\d+$/.test(fileId)) return '';
    const index=file.pathname.indexOf('/index.php/');
    if (index<0) return '';
    file.pathname=file.pathname.slice(0,index)+'/index.php/f/'+fileId;
    file.search='';
  }
  return '/api/platform/nextcloud/sso/?next='+encodeURIComponent(file.href);
}

let projectAccessRequest = 0;
async function projectAccessDialog(id) {
  const flow = project(id);
  if (!flow?.canManageAccess) return;
  const sequence = ++projectAccessRequest;
  showDialog('Project access','<p class="dim" data-project-access-status>Checking project permissions…</p>','admin');
  try {
    const result = await workspaceApi.projectAccess(id);
    if (sequence !== projectAccessRequest || !dialog.open || !dialog.querySelector('[data-project-access-status]')) return;
    if (String(result.id) !== String(id)) throw new Error('Project access response does not match this project.');
    const labels = {manage:'Manager',edit:'Editor',comment:'Commenter',view:'Viewer'};
    const visibility = {workspace:'Project members (individual access)',project:'Project members',specific:'Specific people',private:'Private',link:'Link policy',public:'Public'}[result.visibility] || 'Default project policy';
    const rows = result.people.map(entry => {
      const account = person(String(entry.id));
      const role = entry.is_owner?'Project owner':entry.inherited_admin?'Administrator':labels[entry.effective_role]||'No access';
      return `<li class="project-access-row">
        ${avatar(account)||'<span class="project-access-avatar" aria-hidden="true">'+esc(entry.name.slice(0,2).toUpperCase())+'</span>'}
        <div class="project-access-person"><strong>${esc(entry.name)}</strong><small>Core ${esc(entry.core_role)}</small></div>
        <span class="project-access-role ${entry.effective_role?'has-access':''}">${esc(role)}</span>
        ${entry.editable?button('project-access-edit','Edit','edit','ghost',JSON.stringify({id,person:entry})): '<span class="project-access-locked" aria-label="Inherited or protected access">'+symbol('admin')+'</span>'}
      </li>`;
    }).join('');
    const admins = result.people.filter(person => person.editable && ['owner','admin'].includes(person.core_role) && person.effective_role!=='manage');
    const teammates = result.people.filter(person => person.editable && !['owner','admin'].includes(person.core_role) && !person.effective_role);
    const candidates = [...admins,...teammates];
    const bulkButton = (mode,people,label) => people.length && people.length<=100
      ? button('project-access-bulk',label+' ('+people.length+')','admin','ghost',JSON.stringify({id,mode,people})) : '';
    showDialog('Project access',`<section class="project-access-panel">
      <div class="project-access-summary"><div><small>Project visibility</small><h3>${esc(flow.title)}</h3><span class="project-access-role has-access">${esc(visibility)}</span></div>
      ${result.can_change_visibility?button('project-visibility','Change','admin','ghost',JSON.stringify({id,visibility:result.visibility})):''}</div>
      <p class="project-access-info">${symbol('admin')} <span>Core administrators inherit management access on internal Workspace projects. Individual access settings apply to other team members.</span></p>
      <div class="project-access-heading"><h3>People</h3><small>${result.people.length} members</small></div>
      <ul class="project-access-list">${rows||'<li>No active Core members.</li>'}</ul>
      <div class="project-access-footer"><div>${bulkButton('team',teammates,'Share with current team')}${bulkButton('admins',admins,'Grant eligible admins access')}</div>
      </div></section>`,'admin');
    dialog.classList.add('project-access-dialog');
  } catch (error) {
    if (sequence !== projectAccessRequest || !dialog.open || !dialog.querySelector('[data-project-access-status]')) return;
    showDialog('Project access',`<p role="alert">${esc(error.message)}</p>`,'admin');
  }
}

// Permission changes retain the exclusive write slot until the server confirms
// the canonical transaction. The access inventory refresh is independent of
// the full Workspace refresh, and requests have a bounded timeout.
async function saveProjectAccess(form, id, request) {
  if (form.hasAttribute('aria-busy')) return;
  const finish = writes.begin(null);
  if (!finish) return formError(form,'Another workspace change is still saving. Retry after it completes.');
  const submit = form.querySelector('button[type="submit"]');
  const label = submit?.textContent;
  const alert = form.querySelector('.form-error');
  form.setAttribute('aria-busy','true');
  if (alert) alert.hidden = true;
  if (submit) {submit.disabled=true;submit.textContent='Saving access…';}
  const status=document.createElement('p');
  status.className='project-access-save-status';
  status.setAttribute('role','status');
  status.textContent='Applying permissions and verifying Nextcloud access…';
  form.querySelector('.form-actions')?.before(status);
  try {
    await request();
    finish();
    if (dialog.contains(form)) await projectAccessDialog(id);
    announce('Project access saved.','success');
    writes.refresh().then(()=>render()).catch(()=>announce('Access saved. Reload to update the workspace.','danger'));
  } catch (error) {
    if (dialog.contains(form)) {
      formError(form,error.code==='request_unconfirmed'
        ? 'The server did not confirm the change. Reopen Manage access to check the actual permissions before retrying.'
        : error.message);
    }
  } finally {
    finish();
    status.remove();
    form.removeAttribute('aria-busy');
    if (submit) {submit.disabled=false;submit.textContent=label;}
  }
}

function editProjectVisibility({id,visibility}) {
  if (!project(id)?.canManageAccess) return;
  const roles = [['specific','Specific people'],['private','Private']];
  const selected = visibility==='private'?'private':'specific';
  formDialog('Change project visibility','project-visibility-form',
    `<p><strong>${esc(project(id).title)}</strong></p>
    <p>Specific people preserves eligible existing project members. Private requires removing other members, grants and shared links first. Existing administrative recovery access remains protected.</p>
    <input type="hidden" name="context" value="${esc(JSON.stringify({id,expected_visibility:visibility}))}">
    ${selectField('visibility','Visibility',roles.map(([value,label])=>option(value,label,selected)).join(''))}`, 'Save visibility');
}

function bulkProjectAccess({id,mode,people}) {
  if (!project(id)?.canManageAccess || !['team','admins'].includes(mode) || !people.length || people.length>100) return;
  const entries = people.map(person => ({user_id:person.id,expected:person.expected,
    role:['owner','admin'].includes(person.core_role)?'manager':'viewer'}));
  const rows = people.map(person => `<li>${esc(person.name)} · ${['owner','admin'].includes(person.core_role)?'Project manager':'Viewer'}</li>`).join('');
  formDialog(mode==='admins'?'Grant Core admins access':'Share with current team','project-access-bulk-form',
    `<p><strong>${esc(project(id).title)}</strong></p>
    <p>Review exactly who will gain or receive increased access to this project and its inherited content.</p>
    <ul class="checks">${rows}</ul><p class="dim">No other projects or existing higher permissions will be changed. Future team members are not included.</p>
    <input type="hidden" name="context" value="${esc(JSON.stringify({id,mode,entries}))}">`,
    'Confirm '+people.length+' access changes');
}

function editProjectAccess({id, person}) {
  if (!project(id)?.canManageAccess || !person.editable) return;
  const roles = [['none','No project access'],['viewer','Viewer'],['editor','Editor'],['manager','Project manager']];
  const selected = {view:'viewer',edit:'editor',manage:'manager'}[person.effective_role] || 'none';
  formDialog('Change project access','project-access-form',
    `<p><strong>${esc(person.name)}</strong> · ${esc(project(id).title)}</p>
    <p class="dim">This changes access to this project and its inherited content. It does not change the person's Core role or grant access to other projects. Project manager can manage access but does not transfer ownership.</p>
    <input type="hidden" name="context" value="${esc(JSON.stringify({id,user_id:person.id,expected:person.expected}))}">
    ${selectField('role','Project access',roles.map(([value,label])=>option(value,label,selected)).join(''))}`, 'Save access');
}

async function projectFilesDialog(id,path='',attempt=0) {
  const flow=project(id);
  if (!flow) return;
  const sequence=++fileBrowserRequest;
  const context=JSON.stringify({id,path});
  showDialog('Nextcloud project files','<p class="dim" data-file-status>Loading files…</p>','file');
  try {
    const {items,native_url,can_edit}=await workspaceApi.projectFiles(id,path);
    if (sequence!==fileBrowserRequest||!dialog.open||!dialog.querySelector('[data-file-status]')) return;
    const folder=nextcloudFileLink(native_url);
    const fileRow=item=>{
      if (item.folder) return button('project-files-folder',item.name,'file','ghost',JSON.stringify({id,path:item.path}));
      const link=item.file_id?nextcloudFileLink(native_url,item.file_id):'';
      const title=link?`<a class="text-link" href="${esc(link)}" target="_blank" rel="noopener noreferrer">${esc(item.name)}</a>`:
        `<span>${esc(item.name)}</span>`;
      return title+(item.canonical?button('project-file-history','Version history','clock','ghost',
        JSON.stringify({id,folder:path,path:item.path})):'');
    };
    showDialog('Nextcloud project files',`<p class="dim">${esc(path||flow.title)}</p>
      <div class="form-actions">
      ${path?button('project-files-folder','Parent folder','left','ghost',JSON.stringify({id,path:path.split('/').slice(0,-1).join('/')})):''}
      ${folder?`<a class="btn" href="${esc(folder)}" target="_blank" rel="noopener noreferrer">Open folder in Nextcloud</a>`:''}</div>
      <ul class="checks">${items.map(item=>`<li>${fileRow(item)}</li>`).join('')||'<li>This folder is empty.</li>'}</ul>
      ${can_edit?`<form id="native-file-form" class="inline-check-form"><p class="form-error" role="alert" hidden></p>
        <input type="hidden" name="context" value="${esc(context)}"><input type="file" name="file"
        aria-label="Choose a Nextcloud file" required><button type="submit" class="btn">Upload to Nextcloud</button></form>`:''}`,'file');
  } catch (error) {
    if (sequence!==fileBrowserRequest||!dialog.open||!dialog.querySelector('[data-file-status]')) return;
    if (error.code==='studio_project_storage_pending'&&attempt<40) {
      dialog.querySelector('[data-file-status]').textContent='Preparing this project’s Nextcloud Team Folder…';
      setTimeout(()=>{
        if (sequence===fileBrowserRequest&&dialog.open&&dialog.querySelector('[data-file-status]'))
          projectFilesDialog(id,path,attempt+1);
      },3000);
      return;
    }
    showDialog('Nextcloud project files',`<p role="alert">${esc(error.status===503?'Nextcloud storage is unavailable.':error.message)}</p>
      ${button('project-files-folder','Retry','loop','ghost',context)}`,'file');
  }
}

async function projectFileHistory({id,folder,path,version}) {
  const sequence=++fileBrowserRequest;
  const back=version?button('project-file-history','Back to versions','left','ghost',JSON.stringify({id,folder,path})):
    button('project-files-folder','Back to files','left','ghost',JSON.stringify({id,path:folder}));
  showDialog('Project file versions','<p class="dim" data-file-status>Loading versions…</p>','file');
  try {
    const result=await workspaceApi.fileRevisions(id,path,version);
    if (sequence!==fileBrowserRequest||!dialog.open||!dialog.querySelector('[data-file-status]')) return;
    const content=version?`<p class="dim">Read-only snapshot · ${esc(shortTime(result.revision.created_at))}</p>
      <textarea class="note-body" readonly rows="12" aria-label="Historical file content">${esc(result.revision.content)}</textarea>`:
      `<ul class="checks">${result.revisions.map(entry=>`<li>${button('project-file-history',
        shortTime(entry.created_at)+' · '+entry.source,'clock','ghost',JSON.stringify({id,folder,path,version:entry.id}))}</li>`).join('')||
        '<li>No previous snapshots recorded.</li>'}</ul>`;
    showDialog('Project file versions',`<p class="dim">${esc(path)}</p>${content}<div class="form-actions">${back}</div>`,'file');
  } catch (error) {
    if (sequence===fileBrowserRequest&&dialog.open&&dialog.querySelector('[data-file-status]'))
      showDialog('Project file versions',`<p role="alert">${esc(error.message)}</p><div class="form-actions">${back}</div>`,'file');
  }
}

function studioWorkflow(item) {
  const workflow = item.workflow;
  if (!workflow) return `<section class="detail-section"><p>No workflow attached.</p>
    ${item.canEdit&&!item.archived&&!item.parentId&&item.status!=='done'?button('install-workflow','Attach workflow','flow','primary',item.id):''}</section>`;
  const steps = workflow.steps.map(step=>`<li class="detail-line"><span>${esc(step.title)} · ${esc(step.status)}</span>
    ${step.can_edit&&step.status!=='done'&&!workflow.final_approval?button('workflow-step','Mark step done','check','ghost',step.id):''}</li>`).join('');
  const finalReviewer=workflow.assigned_reviewers?.final;
  const mayFinalize=workflow.can_edit&&(!finalReviewer||finalReviewer===workflow.viewer_id);
  return `<section class="detail-section"><h3>${esc(workflow.template)}</h3><ul class="checks">${steps}</ul>
    ${workflow.can_assign_reviewers&&!workflow.final_approval&&!item.archived
      ?button('workflow-reviewers','Assign reviewers','people','ghost'):''}
    ${finalReviewer?`<p>Final approver · ${esc(ownerName(String(finalReviewer)))}</p>`:''}
    ${workflow.steps_done?workflow.parts.map(part=>studioQaPart(workflow,part)).join(''):'<p>Complete the workflow steps to open QA.</p>'}
    ${workflow.final_approval?`<p>Final approval by ${esc(workflow.final_approval.by.name)} · ${shortTime(workflow.final_approval.at)}</p>`:
      mayFinalize&&workflow.steps_done&&workflow.parts.every(part=>part.iterations.at(-1)?.status==='approved')
        ?button('workflow-finalize','Final approval','check','primary'):''}</section>`;
}

const qaNumber = number => 'QA '+String(number).padStart(3,'0');
function studioQaPart(workflow,part) {
  const iteration = part.iterations.at(-1);
  const assigned = workflow.assigned_reviewers?.[part.id];
  const reviewer = workflow.can_edit && (!assigned||assigned===workflow.viewer_id) && iteration.submitted?.by.id !== workflow.viewer_id;
  const stamp = record => record ? `${esc(record.by.name)} · ${shortTime(record.at)}` : '';
  const evidence = url => {
    try {
      if (['http:','https:'].includes(new URL(url).protocol)) {
        return `<a class="text-link" href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(url)}</a>`;
      }
    } catch {}
    return '—';
  };
  return `<section class="detail-section"><h3>${esc(part.label||part.name||'Review')}</h3>
    ${assigned?`<p>Reviewer · ${esc(ownerName(String(assigned)))}</p>`:''}
    ${part.iterations.map(entry=>`<details ${entry===iteration?'open':''}><summary>${qaNumber(entry.number)} · ${esc(entry.status.replaceAll('_',' '))}</summary>
      <ul class="checks">${entry.items.map(check=>`<li>${check.done?'✓':'○'} ${esc(check.text)}</li>`).join('')}</ul>
      ${entry.preview?`<p>Preview ${evidence(entry.preview)}</p>`:''}
      ${entry.reference?`<p>Reference ${evidence(entry.reference)}</p>`:''}
      ${entry.submitted?`<p>Submitted by ${stamp(entry.submitted)}</p>`:''}
      ${entry.reviewed?`<p>Reviewed by ${stamp(entry.reviewed)}</p>`:''}
      ${entry.comments.map(comment=>`<p>${esc(comment.text)} <small>${stamp(comment)}</small></p>`).join('')}</details>`).join('')}
    ${workflow.can_edit&&iteration.status==='draft'?button('workflow-qa','Edit '+qaNumber(iteration.number),'edit','ghost',part.id):''}
    ${iteration.status==='in_review'?(workflow.can_comment?button('workflow-feedback','Comment','message','ghost',part.id):'')+
      (reviewer?button('workflow-request-changes','Request changes','loop','ghost',part.id)+
        button('workflow-approve','Approve QA','check','primary',part.id):''):''}
  </section>`;
}

function workflowReviewersDialog() {
  const workflow=task(ui.task)?.workflow;
  if (!workflow?.can_assign_reviewers) return;
  const field=(key,label)=>{
    const current=String(workflow.assigned_reviewers?.[key]||'');
    const choices=option('','Any eligible reviewer',current)+data.team.map(member=>option(member.id,member.name,current)).join('');
    return selectField('reviewer-'+key,label,choices);
  };
  formDialog('Assign reviewers','workflow-reviewers-form',
    workflow.parts.map(part=>field(part.id,part.name)).join('')+field('final','Final approver'),'Save assignments');
}

function qaDialog(partId,action) {
  const item=task(ui.task);
  const part=item?.workflow?.parts.find(entry=>String(entry.id)===partId);
  if (!part) return;
  const iteration=part.iterations.at(-1);
  const context=`<input type="hidden" name="part" value="${part.id}"><input type="hidden" name="iteration" value="${iteration.number}">
    <input type="hidden" name="revision" value="${item.workflow.revision}">`;
  if (action==='edit') {
    formDialog(qaNumber(iteration.number),'workflow-qa-form',context+
      `<label class="field">Preview URL<input name="preview" type="url" value="${esc(iteration.preview)}"></label>
      <label class="field">Reference URL<input name="reference" type="url" value="${esc(iteration.reference)}"></label>
      <ul class="checks">${iteration.items.map(check=>`<li><label><input type="checkbox" name="done"
        value="${esc(check.id)}" ${check.done?'checked':''}>${esc(check.text)}</label></li>`).join('')}</ul>
      ${selectField('action','Action',option('save','Save draft')+option('submit','Submit for review'))}`, 'Save');
  } else {
    const label={comment:'Comment',request_changes:'Request changes',approve:'Approve QA'}[action];
    formDialog(label,'workflow-feedback-form',context+
      `<input type="hidden" name="action" value="${action}">${areaField('feedback',action==='request_changes'?'Required corrections (one per line)':'Findings','')}`,label);
  }
}

async function installWorkflowDialog(id) {
  try {
    const {templates} = await workspaceApi.workflowTemplates();
    if (ui.task !== id) return;
    formDialog('Attach workflow','workflow-install-form',
      selectField('template','Template',templates.filter(template=>template.steps.length).map(template=>option(template.id,template.label)).join('')),
      'Attach workflow');
  } catch (error) {
    announce(error.message,'danger');
  }
}

function readInbox(ids) {
  if (!ids.length) return;
  const read=new Set(ids.map(String));
  return runWrite(()=>workspaceApi.markRead(ids),null,null,{
    reconcile:false,apply:()=>{
      for (const entry of data.notifications) if (read.has(entry.id)) entry.read=true;
      return true;
    },renderConfirmation:()=>{if(ui.page==='inbox') render();else refreshReminderIndicator();},
  });
}

const studioForms = new Map(Object.entries({
  'task-reminder-form':sendTaskReminder,
  'reminder-form':saveReminder,
  'system-reminder-form':(form,fields)=>runWrite(()=>workspaceApi.reminders({action:'settings',
    reportTime:fields.get('reportTime'),meetingLeadHours:Number(fields.get('meetingLeadHours'))}),null,form),
  'arrow-name-form':(form,fields,_item,flow)=>saveArrowName(form,fields,flow),
  'assign-work-form':(form,v)=>{
    const item=task(v.get('id'));
    if(!item||!canChange(item))return formError(form,'Task unavailable.');
    const patch={};
    if(v.get('owner')&&v.get('owner')!==item.owners[0])patch.owner_id=Number(v.get('owner'));
    if(v.get('due')!==(item.recordedDue||''))patch.due_date=v.get('due')||null;
    if(!Object.keys(patch).length)return dialog.close();
    return runWrite(()=>workspaceApi.patch({...item,updatedAt:v.get('expected')},patch),()=>dialog.close(),form);
  },
  'personal-check-form':add16,
  link16:add16,
 'reschedule16':(form,v)=>{const s=v.get('scope'),d=v.get('date');return runWrite(()=>workspaceApi.myWork({action:'check-date16',id:v.get('id'),date16:date16(d,s),scope16:s}),()=>{ui.plan16=d;ui.period16=s;openPersonalChecklist()},form)},
  'task-form': saveTask,
  'add-member-form': (form,fields)=>runWrite(()=>workspaceApi.addMember({
    email:fields.get('email').trim(),role:fields.get('role'),
  }),()=>dialog.close(),form),
  'create-staging-account-form': (form,fields)=>runWrite(()=>workspaceApi.addMember({
    create_account:true,name:fields.get('name').trim(),email:fields.get('email').trim(),
    role:fields.get('role'),password:fields.get('password'),
  }),()=>dialog.close(),form),
  'choose-staging-account-form': (form,fields)=>form.onchooseaccount?.(fields.get('id')),
  'staging-account-access-form': (form,fields)=>runWrite(()=>workspaceApi.updateTeamAccount(fields.get('id'),{
    ...(fields.has('role')?{role:fields.get('role')}:{}),is_active:fields.has('active'),
  }),()=>dialog.close(),form),
  'reset-staging-account-form': (form,fields)=>runWrite(()=>workspaceApi.resetTeamPassword(fields.get('id'),fields.get('password')),()=>dialog.close(),form),
  'area-form':saveArea,
  'task-preset-form':savePreset,
  'okr-review-form':saveMonthlyReview,
  'okr-progress-form':saveOkrMilestoneProgress,
  'okr-manage-form':saveOkrManaged,
  'okr-import-form':saveOkrImport,
  'move-form':(form,fields,_item,flow)=>{
    const item=task(fields.get('id'));
    const x=Number(fields.get('x')),y=Number(fields.get('y'));
    if (!canEdit(flow?.id)||item?.project!==flow.id||!item.canEdit||!Number.isInteger(x)||!Number.isInteger(y))
      return formError(form,'Choose a task and enter valid coordinates.');
    Object.assign(item,{x,y});
    return persistCanvas(flow,()=>dialog.close(),form);
  },
  'native-file-form': async (form,fields)=>{
    const {id,path}=JSON.parse(fields.get('context'));
    const file=fields.get('file');
    if (!file?.size || form.dataset.saving) return;
    form.dataset.saving='true';
    try {
      await workspaceApi.projectUpload(id,path,file);
      if (form.isConnected) {
        announce('Uploaded to Nextcloud.','success');
        projectFilesDialog(id,path);
      }
    } catch (error) {
      if (form.isConnected) formError(form,error.message);
    } finally {
      delete form.dataset.saving;
    }
  },
  'project-visibility-form': (form,fields)=>{
    const {id,expected_visibility}=JSON.parse(fields.get('context'));
    saveProjectAccess(form,id,()=>workspaceApi.projectVisibility(id,{expected_visibility,visibility:fields.get('visibility')}));
  },
  'project-access-bulk-form': (form,fields)=>{
    const {id,mode,entries}=JSON.parse(fields.get('context'));
    saveProjectAccess(form,id,()=>workspaceApi.shareProjectAccess(id,{mode,entries}));
  },
  'project-access-form': (form,fields)=>{
    const {id,user_id,expected}=JSON.parse(fields.get('context'));
    saveProjectAccess(form,id,()=>workspaceApi.changeProjectAccess(id,{user_id,expected,role:fields.get('role')}));
  },
  'workflow-form': saveWorkflow,
  'project-note-form': (form,fields,_item,flow)=>saveProjectNote(form,fields,flow),
  'milestone-form': (form,fields,_item,flow)=>saveMilestone(form,fields,flow),
  'decision-form': (form,fields,_item,flow)=>resolveDecision(form,fields,flow),
  'okr-check-in-form': saveOkrCheckIn,
  'okr-link-form': saveOkrLink,
  'idea-form': saveIdea,
  'refer-idea-form': sendIdea,
  'bring-idea-form': bringIdea,
  'idea-note-form': (form,fields)=>runWrite(()=>workspaceApi.idea(fields.get('id'),'note',{body:fields.get('body').trim()}),null,form),
  'kpi-form': (form,fields,_item,flow)=>saveKpi(form,fields,flow),
  'report-form': (form,fields,_item,flow)=>saveReport(form,fields,flow),
  'failure-form': (form,fields,_item,flow)=>failProject(form,fields,flow),
  'workflow-reviewers-form': (form,fields,item)=>{
    const reviewers=Object.fromEntries([...fields.entries()].filter(([,value])=>value)
      .map(([name,value])=>[name.slice('reviewer-'.length),Number(value)]));
    runWrite(()=>workspaceApi.workflow(item.id,{action:'assign_reviewers',revision:item.workflow.revision,reviewers}),
      ()=>dialog.close(),form);
  },
  'linked-project-form': (form,fields,_item,flow)=>saveProjectNode(form,fields,flow),
  'canvas-version-form': (form,fields,_item,flow)=>saveCanvasVersion(form,fields,flow),
  'canvas-restore-form': (form,fields,_item,flow)=>applyCanvasRestore(form,fields,flow),
  'loop-form': (form,fields,_item,flow)=>saveLoop(form,fields,flow),
  'pass-form': recordPass,
  'task-schedule-form': saveTaskSchedule,
  'dependency-form': (form,fields,_item,flow)=>saveDependency(form,fields,flow),
  'frame-form': (form,fields,_item,flow)=>saveFrame(form,fields,flow),
  'group-form': (form,fields,_item,flow)=>saveGroup(form,fields,flow),
  'workflow-schedule-form': saveWorkflowSchedule,
  'template-attach-form': (form,fields)=>{
    const item=task(fields.get('task'));
    if (!item?.canEdit) return formError(form,'Choose a task you can edit.');
    runWrite(()=>workspaceApi.workflow(item.id,{
      action:'install',workflow:{template:fields.get('template')},
    }),()=>{dialog.close();ui.task=item.id;ui.detail='workflow';},form);
  },
  'quick-check-form': (form,fields,item)=>runWrite(()=>workspaceApi.addCheck(item.id,fields.get('label').trim()),
    null,form,{scope:'task:'+item.id}),
  'existing-note-edit':(form,fields,item,flow)=>{
    const scope=form.dataset.editScope;
    const record=scope.startsWith('project/')?flow:item;
    const note=record?.notes.find(note=>note.id===form.dataset.noteId);
    if (!note) return formError(form,'This note is unavailable.');
    return runWrite(()=>workspaceApi.editNote(scope,note,fields.get('body').trim()),null,form,{scope});
  },
  'checklist-edit-form':(form,fields,item)=>{
    const entry=item?.checklist.find(row=>row.id===form.dataset.checklistId);
    if (!entry||!canChange(item)) return formError(form,'This checklist item is unavailable.');
    return saveChecklistItem(item,entry,{title:fields.get('title').trim(),assigned_to_id:Number(fields.get('assignee'))||null},form);
  },
  'note-form': (form,fields,item)=>{
    const body=fields.get('body').trim();
    if (!body) return announce('Write a note before posting.','danger');
    const parent=fields.get('parentId');
    const key=noteDraftKey('task/'+item.id,parent);
    runWrite(()=>workspaceApi.note(item.id,body,mentionIds(body),parent),()=>{
      const cleared=clearConfirmedNoteDraft(noteDrafts,key,body);
      if (cleared&&ui.task===item.id&&(ui.replyNote||'')===parent) ui.replyNote=null;
    },form,{scope:'task:'+item.id});
  },
  'task-block-form': (form,fields,item)=>{
    const reason=fields.get('reason').trim();
    if (!reason) return formError(form,'Explain what is blocking this task.');
    runWrite(()=>workspaceApi.patch(item,{status:'blocked',blocked_reason:reason}),()=>dialog.close(),form,{scope:'task:'+item.id});
  },
  'meeting-form': saveMeeting,
  'meeting-series-form': saveRepeatWindow,
  'meeting-quick-check': addMeetingCheck,
  'meeting-edit-check': (form,fields)=>{
    const meeting=meetingRecord(ui.meeting),index=Number(form.dataset.index),entry=meeting?.agenda[index];
    if (!entry) return formError(form,'This agenda item is unavailable.');
    return saveMeetingChecklist(meeting,{agenda_action:'edit',agenda_index:index,agenda_text:entry.text,
      agenda_updated_text:fields.get('title').trim(),agenda_assigned_to:Number(fields.get('assignee'))||null},form);
  },
  schedule20:form=>runWrite(()=>workspaceApi.profile(null,{availability:{slots:draft20}}),()=>dialog.close(),form),
  'profile-form': saveProfile,
  'direct-message-form': submitTalk,
  'start-talk-form': submitTalk,
  'inbox-badge-form': (form,fields)=>saveInboxPreferences({badge_categories:fields.getAll('category')},form),
  'person-form': savePerson,
  'workflow-md-form': importWorkflowMarkdown,
  'template-form': (form,fields,_item,flow)=>saveTemplate(form,fields,flow),
  'archive-reopen-form':form=>runWrite(()=>workspaceApi.project(form.projectRow,'reopen'),()=>{
    archiveSource=undefined;
    dialog.close();
  },form),
  'selection-form':saveSelection,
  'selection-dates':saveSelectionDates,
  'effort-form':saveEffort,
  'task-link-form':writeBookmark,
  'unlink-form':writeBookmark,
  'delete-preset-form':(form,fields)=>runWrite(()=>workspaceApi.area(fields.get('area'),{action:'delete_preset',preset_id:fields.get('id'),name:fields.get('name')}),()=>dialog.close(),form),
  'task-attachment-form': (form,fields,item)=>runWrite(()=>workspaceApi.upload(item.id,fields.get('file')),null,form),
  'workflow-install-form': (form,fields,item)=>runWrite(()=>workspaceApi.workflow(item.id,{
    action:'install',workflow:{template:fields.get('template')},
  }),()=>dialog.close(),form),
  'workflow-qa-form': (form,fields,item)=>{
    const part=item.workflow.parts.find(entry=>entry.id===Number(fields.get('part')));
    const iteration=part.iterations.at(-1);
    const done=new Set(fields.getAll('done'));
    runWrite(()=>workspaceApi.workflow(item.id,{
      action:fields.get('action'), revision:Number(fields.get('revision')),
      part:part.id, iteration:Number(fields.get('iteration')),
      preview:fields.get('preview'), reference:fields.get('reference'),
      items:iteration.items.map(check=>({id:check.id,text:check.text,done:done.has(check.id)})),
    }),()=>dialog.close(),form);
  },
  'workflow-feedback-form': (form,fields,item)=>runWrite(()=>workspaceApi.workflow(item.id,{
    action:fields.get('action'), revision:Number(fields.get('revision')), part:Number(fields.get('part')),
    iteration:Number(fields.get('iteration')), feedback:fields.get('feedback'),
  }),()=>dialog.close(),form),
  'task-meeting-form': (form,fields)=>{
    const meeting=meetingRecord(fields.get('meeting'));
    if (!meetingOwnerCanEdit(meeting)) return formError(form,'Choose a meeting you can edit.');
    return runWrite(()=>workspaceApi.meeting(meeting.id,{agenda_action:'add',workref:fields.get('ref')}),()=>dialog.close(),form);
  },
  'builder-task-properties': (form,fields,_item,flow)=>saveBuilderTaskProperties(form,fields,flow),
  'builder-prerequisite-form': (form,fields,_item,flow)=>{
    const target=task(form.dataset.task),source=task(fields.get('predecessor'));
    if (!ui.editor||!flow||!canChange(target)||source?.project!==flow.id||target.project!==flow.id) return;
    const check=connectEdges(flow,[source.id],[target.id]);
    if (check.error) return formError(form,check.error);
    return runWrite(()=>workspaceApi.dependencies([{from:source.id,to:target.id,action:'add'}]),null,form);
  },
  'canvas-task-form': (form,fields,_item,flow)=>{
    const placement=ui.placement;
    if (!flow||!placement) return formError(form,'Choose a position.');
    const key=builderKey(flow.id);
    const title=fields.get('title').trim();
    if (builderDrafts.has(key)) return formError(form,'Save or discard the current layout changes first.');
    if (placement.kind==='frame') {
      if (!title) return formError(form,'Name the section.');
      const {id,x,y,width,height,predecessorId}=placement;
      const frame={id,title,x,y,width,height};
      flow.frames.push(frame);
      if (predecessorId) flow.layoutArrows.push({id:newId(),from:predecessorId,to:frameKey(frame.id)});
      arrangeCanvas(flow);
      return persistCanvas(flow,()=>{
        builderPlacements.delete(key);
        resetBuilder();ui.builderSelection.add(frameKey(frame.id));
      },form);
    }
    if (!canCreateTask(flow.id)||builderSavingTasks.has(placement.id)) return;
    if (!title) return formError(form,'Enter a task name.');
    const lines=name=>(fields.get(name)||'').split(/\r?\n/).map(line=>line.trim()).filter(Boolean);
    const checklist=lines('checklist'),definition=lines('definition');
    if ([checklist,definition].some(entries=>entries.length>40||entries.some(line=>line.length>160))) {
      return formError(form,'Use up to 40 items with 160 characters per line.');
    }
    const {copy,predecessorId,id:createId,x,y}=placement;
    builderSavingTasks.add(createId);
    form.inert=true;
    refreshBuilderSaveIndicator();
    runWrite(()=>workspaceApi.create({
      title, owner_id:Number(copy?.owners[0]||flow.owner||ui.actor), status:'ready', duration_days:null,
      project_id:flow.id==='unassigned'?null:Number(flow.id), priority:copy?priorityByImportance(copy.importance):'p2',
      definition_of_done:definition.join('\n'), checklist,
      ...(copy?{description:copy.description,...(copy.visibility==='private'?{visibility:'private'}:{})}:{}),
      ...(flow.id==='unassigned'?{}:{canvas_position:{x,y}}),
      ...(predecessorId&&flow.id!=='unassigned'?{canvas_predecessor_id:predecessorId}:{}),
      client_create_id:createId,
    }),result=>{
      builderSavingTasks.delete(createId);
      builderPlacements.delete(key);
      if (ui.project!==flow.id||!ui.editor) return;
      resetBuilder();ui.builderSelection.add(String(result.id));
    },form,{
      scope:'create:'+createId,
      onFailure:message=>{placement.error=message;},
    }).finally(()=>{
      form.inert=false;
      builderSavingTasks.delete(createId);
      refreshBuilderSaveIndicator();
      if (!form.isConnected && ui.placement===placement) refreshBuilderSelection();
    });
  },
}));

Object.assign(handlers,{
  'retry-task-details':()=>loadTaskDetails(task(ui.task)),
  'project-access':id=>projectAccessDialog(id),
  'project-access-edit':value=>editProjectAccess(JSON.parse(value)),
  'project-access-bulk':value=>bulkProjectAccess(JSON.parse(value)),
  'project-visibility':value=>editProjectVisibility(JSON.parse(value)),
  'project-files':id=>projectFilesDialog(id),
  'project-file-history':value=>projectFileHistory(JSON.parse(value)),
  'project-files-folder':value=>{
    const {id,path}=JSON.parse(value);
    projectFilesDialog(id,path);
  },
  'remove-selection':removeStudioSelection,
  'use-reviewed-template':id=>{
    if (dialog.dataset.templatePreview!==id) return;
    if ((id.startsWith('saved-')||templates().some(entry=>entry.id===id&&entry.projectTemplate))&&isAdmin())
      return newFlowDialog('',null,id);
    const candidates=activeTasks().filter(item=>item.canEdit&&!item.workflowState&&!item.parentId&&item.status!=='done');
    if (!candidates.length) return showDialog('Use template','<p>No editable tasks are available.</p>');
    formDialog('Use template','template-attach-form',`<input type="hidden" name="template" value="${esc(id)}">`+
      selectField('task','Task',candidates.map(item=>option(item.id,item.title)).join('')), 'Attach workflow');
  },
  'install-workflow':installWorkflowDialog,
  'workflow-reviewers':workflowReviewersDialog,
  'workflow-qa':part=>qaDialog(part,'edit'),
  'workflow-feedback':part=>qaDialog(part,'comment'),
  'workflow-request-changes':part=>qaDialog(part,'request_changes'),
  'workflow-approve':part=>qaDialog(part,'approve'),
  'workflow-step':id=>{
    const item=task(ui.task);
    runWrite(()=>workspaceApi.workflow(item.id,{action:'complete_step',step:Number(id),revision:item.workflow.revision}));
  },
  'workflow-finalize':()=>{
    const item=task(ui.task);
    runWrite(()=>workspaceApi.workflow(item.id,{action:'finalize',revision:item.workflow.revision}));
  },
  'block-task':()=>formDialog('Block task','task-block-form',areaField('reason','Blocker',''),'Block task'),
  'unblock-task':()=>runWrite(()=>workspaceApi.patch(task(ui.task),{status:'ready',blocked_reason:''})),
  'meeting-done':id=>{
    const meeting=meetingRecord(id);
    if (meeting) runWrite(()=>workspaceApi.meeting(id,{status:meeting.completedAt?'active':'done'}),()=>openMeeting(id));
  },
  'archive-task':()=>{
    const item=task(ui.task);
    runWrite(()=>workspaceApi.patch(item,{status:'archived'}));
  },
  'restore-task':()=>{
    const item=task(ui.task);
    runWrite(()=>workspaceApi.patch(item,{status:item.workflowState==='approved'||item.completedAt?'done':'ready'}));
  },
  'inbox-read-all':()=>readInbox(inboxEvents().filter(event=>!event.read).map(event=>event.id)),
  'inbox-read':id=>readInbox([id]),
  'inbox-open':(id,_trigger,event)=>{
    const entry=inboxEvents().find(item=>item.id===id);
    if (!entry) return;
    if (systemReminderTypes[entry.reason]) {
      event?.preventDefault();
      history.pushState(null,'',location.pathname+location.search+systemReminderLink(entry));
      restoreStudioRoute();
    } else if (entry.reason==='personal-reminder') {
      if (entry.reminderType==='task'&&task(entry.reminderTarget)) showTask(entry.reminderTarget);
      else if (entry.reminderType==='project'&&project(entry.reminderTarget)) openProject(entry.reminderTarget);
      else if (entry.reminderType==='meeting'&&meetingRecord(entry.reminderTarget)) openMeeting(entry.reminderTarget);
      else {ui.page='profile';ui.task=null;render();app.querySelector('.profile-reminders')?.scrollIntoView({block:'nearest'});}
    } else if (entry.url?.startsWith('/workspace-v2#') || entry.url?.startsWith('/workspace/studio#') || entry.url?.startsWith('/workspace/core/studio#')) {
      history.pushState(null,'',location.pathname+location.search+entry.url.slice(entry.url.indexOf('#')));
      restoreStudioRoute();
    } else if (entry.task && task(entry.task)) {
      showTask(entry.task,inboxCopy(entry,null,[]).detail);
    } else if (entry.project && project(entry.project)) {
      openProject(entry.project);
    }
    if (!entry.read) readInbox([id]);
  },
});

function studioNotesContexts() {
  const options=[];
  const {page,view}=ui;
  const add=(type,id,title,fields={})=>{
    if (title) options.push({type,id,title,page,view,...fields});
  };
  const item=task(ui.task);
  if (item) add('task',item.id,item.title,{view:ui.detail});
  const graph=page==='allgraph'||areaGraph();
  if (graph) {
    const state=networkState();
    const selected=graphContent().nodes.find(node=>node.key===(state.focus||state.selected));
    if (selected) add(selected.kind==='okr'?'objective':selected.kind,
      selected.kind==='area'?selected.id.replace('area-',''):selected.id,selected.title);
  }
  const flow=page==='area'?currentProject():null;
  if (flow&&/^\d+$/.test(flow.id)) {
    if (!item&&ui.builderSelection.size===1) {
      const [key]=ui.builderSelection;
      const selected=task(key);
      if (selected) add('task',key,selected.title);
      else if (shapeTitle(flow,key)) add('canvas',linkedNode(flow,key)?'node:'+key:key,shapeTitle(flow,key),{anchor:flow.id});
    }
    add('project',flow.id,flow.title);
  }
  const group=page==='area'?area(ui.area):null;
  if (group?.id.startsWith('area-')) add('area',group.id.slice(5),group.title);
  if (page==='meetings'||page==='archive'&&ui.archiveView==='meetings') {
    const meeting=meetingRecord(ui.meeting);
    if (meeting) add('meeting',meeting.id,meeting.title);
  }
  if (page==='okrs') {
    const objective=objectiveById(ui.okr),result=resultById(ui.kr);
    if (result&&/^\d+$/.test(result.id)) add('result',result.id,result.title);
    if (objective&&/^\d+$/.test(objective.id)) add('objective',objective.id,objective.title);
  }
  if (page==='ideas') {
    const idea=ideaRecord(ui.idea);
    if (idea) add('idea',idea.id,idea.title);
  }
  if (['mine','inbox','daily','profile'].includes(page)) add('personal',ui.actor,'Only me');
  else if (pageSymbols[page]||page==='admin') add('page',page,page==='admin'?'Admin notes':page==='allgraph'?'All work graph':page[0].toUpperCase()+page.slice(1));
  return options;
}

function notesModal() {
  return dialog.open?dialog:taskDialog.open?taskDialog:null;
}
function studioNotesSurface() {
  const modal=notesModal();
  const root=modal||app.querySelector('#main');
  const label=modal?.querySelector('h2')?.textContent||root?.querySelector('h1')?.textContent||'Workspace';
  const key=modal?.querySelector('.dialog-body > form[id], .editor-form[id]')?.getAttribute('id')||
    (modal===taskDialog?'task-'+ui.detail:modal?.id+'-'+label);
  return {route:studioRoute().toString(),key:modal?key.slice(0,180):'page',root,label:label.slice(0,120)};
}
const studioContextNotes=mountContextNotes({
  contexts:studioNotesContexts,modal:notesModal,surface:studioNotesSurface,
  navigate:route=>{
    if (dialog.open) dialog.close();
    history.pushState(null,'',location.pathname+location.search+'#'+new URLSearchParams(route));
    restoreStudioRoute();
  },
  icon:symbol('message'),symbol,announce,
});
document.addEventListener('studio-workflow-review-updated',({detail})=>{
  const flow=project(detail.projectId);
  if (flow) flow.workflowReview=detail.summary;
  writes.invalidate();
});
installMentions({members:()=>data.team||[],candidates:mentionDirectory()});

async function startStudio() {
  app.innerHTML='<main class="main" id="main"><p class="panel empty" role="status">Loading workspace…</p></main>';
  try {
    setStudioState(workspaceData(await workspaceApi.load()));
    restoreStudioRoute();
  } catch (error) {
    app.innerHTML=`<main class="main" id="main"><section class="panel empty"><h1>Workspace</h1><p role="alert">${esc(error.message)}</p>
      ${error.status===401?'<a class="btn primary" href="/login" target="_blank" rel="noopener">Sign in</a>':''}
      <button type="button" class="btn" id="studio-retry">Reload workspace</button></section></main>`;
    app.querySelector('#studio-retry').addEventListener('click',startStudio,{once:true});
  }
}

window.addEventListener('popstate',()=>{if (stateLoaded) restoreStudioRoute();});
window.addEventListener('offline',refreshBuilderSaveIndicator);
window.addEventListener('online',refreshBuilderSaveIndicator);
startStudio();

function persistCanvas(flow, complete, form) {
  if (flow.id==='unassigned') {
    return announce('Select a project to save canvas changes.','danger');
  }
  const positions=Object.fromEntries(rawProjectTasks(flow.id).map(item=>[item.id,{x:Math.round(item.x),y:Math.round(item.y)}]));
  const nodes=projectNodes(flow).map(({id,targetProjectId,milestoneId,x,y})=>({id,targetProjectId,milestoneId:milestoneId||'',x,y}));
  const handoffs=flow.edges.filter(([from,to])=>linkedNode(flow,from)||linkedNode(flow,to));
  const canvas={positions, frames:flow.frames, groups:flow.groups, arrows:flow.layoutArrows, start_date:flow.scheduleStart||'',
    end_time:projectCutoff(flow), nodes, handoffs, loops:flow.loops, arrow_labels:Object.fromEntries(Object.entries(flow.arrowLabels||{}).filter(([key])=>key.startsWith('dependency:')?flow.edges.some(e=>key==='dependency:'+e.join('/')):key.startsWith('layout:')?flow.layoutArrows.some(a=>key==='layout:'+a.id):flow.loops.some(l=>key==='loop:'+l.id)))};
  return saveBuilderCanvas(flow,canvas,'',complete,form);
}

function builderSaveIndicator(flow) {
  const pending=builderDrafts.get(builderKey(flow.id));
  const unsaved=projectTasks(flow.id).filter(t=>builderEdits.has(builderKey('task/'+t.id)));
  const taskDraft=unsaved.map(t=>builderEdits.get(builderKey('task/'+t.id))).find(Boolean);
  const taskSaving=builderSavingTasks.has(ui.placement?.id)||[...ui.builderSelection].some(id=>builderSavingTasks.has(id));
  const status=navigator.onLine===false?'Offline':taskSaving||pending?.state==='saving'?'Saving':
    pending?.state==='error'||pending?.state==='conflict'||taskDraft?.error||ui.placement?.error?'Retry required':
    pending||taskDraft||ui.placement&&Object.values(ui.placement.input||{}).some(Boolean)?'Unsaved changes':'Saved';
  return `<span class="builder-save-label" role="status">${status}${pending?.error?' · '+esc(pending.error):''}</span>
    ${unsaved.length&&!ui.builderSelection.has(unsaved[0].id)?button('wf9-find','Review edits','edit','ghost',unsaved[0].id):''}
    ${pending&& !['saving','conflict'].includes(pending.state)?button('builder-retry','Retry layout save','loop','ghost'):''}
    ${pending&&pending.state!=='saving'?button('builder-use-saved','Discard layout changes','undo','ghost'):''}`;
}

function refreshBuilderSaveIndicator() {
  guardBuilderDrafts();
  const element=app.querySelector('[data-builder-save]');
  const flow=currentProject();
  if (element&&flow) element.innerHTML=builderSaveIndicator(flow);
}
function guardBuilderDrafts() {
  const dirty=Boolean(builderDrafts.size||builderEdits.size||
    [...builderPlacements.values()].some(entry=>Object.values(entry.input||{}).some(Boolean)));
  if (dirty===builderUnloadGuard) return;
  builderUnloadGuard=dirty;
  if (dirty) window.addEventListener('beforeunload',retainBuilderWork);
  else window.removeEventListener('beforeunload',retainBuilderWork);
}

function setCanvasGeometry(flow,canvas) {
  const taskEdges=flow.edges.filter(edge=>edge.every(id=>!id.startsWith('project-link-')));
  Object.assign(flow,{
    edges:[...taskEdges,...(canvas.handoffs||[])], groups:canvas.groups||[], frames:canvas.frames||[],
    positions:canvas.positions||{}, layoutArrows:canvas.arrows||[], loops:canvas.loops||[], projectNodes:canvas.nodes||[], arrowLabels:canvas.arrow_labels||{},
  });
  const items=rawProjectTasks(flow.id);
  const automatic=items.some(item=>!flow.positions[item.id])?tidyWorkflow(flow,items).tasks:null;
  for (const item of items) Object.assign(item,flow.positions[item.id]||automatic?.get(item.id));
}

function saveBuilderCanvas(flow,canvas,direction,complete,form) {
  const key=builderKey(flow.id);
  if (builderDrafts.has(key)) return announce('Save or discard the current layout changes first.','danger');
  const draft={
    canvas:structuredClone(canvas), previous:structuredClone(flow.savedCanvas), base:flow.canvasRevision,
    direction, complete, form,
  };
  builderDrafts.set(key,draft);
  return submitBuilderCanvas(flow.id,draft);
}

async function submitBuilderCanvas(id,draft) {
  const key=builderKey(id);
  const flow=project(id);
  if (builderDrafts.get(key)!==draft||draft.state==='saving'||draft.state==='conflict'||
      !canEdit(id)) return;
  const finish=navigator.onLine===false?null:writes.begin(null);
  if (!finish) {
    draft.state='unsaved';
    draft.error=navigator.onLine===false?'The layout is held until you reconnect.':'Another workspace change is saving.';
    refreshBuilderSaveIndicator();
    return;
  }
  const saved=result=>{
    const current=project(id);
    if (!current) return;
    const history=builderHistory.get(key)||canvasHistory();
    builderHistory.set(key,history);
    if (draft.direction) history.restored(draft.direction,draft.base,result.revision,draft.previous);
    else if (draft.previous) history.saved(draft.base,result.revision,draft.previous);
    setCanvasGeometry(current,structuredClone(draft.canvas));
    current.savedCanvas={...current.savedCanvas,...structuredClone(draft.canvas)};
    current.canvasRevision=result.revision;
    builderDrafts.delete(key);
    if (ui.project===id) draft.complete?.(result);
    render();
    announce('Workflow layout saved.','success');
  };
  draft.state='saving';
  draft.error='';
  draft.form?.setAttribute('aria-busy','true');
  const submit=draft.form?.querySelector('[type="submit"]');
  if (submit) submit.disabled=true;
  refreshBuilderSaveIndicator();
  try {
    const result=await workspaceApi.canvas({id,canvasRevision:draft.base},draft.canvas);
    if (result.ok!==true||result.revision!==draft.base+1) throw new Error('The layout save could not be confirmed.');
    saved(result);
  } catch (error) {
    draft.state='error';
    draft.error=error.message;
    if (error.code==='canvas_changed_elsewhere') {
      finish();
      try {
        await writes.refresh();
        const current=project(id);
        const received=Object.fromEntries(Object.keys(draft.canvas).map(name=>[name,current?.savedCanvas?.[name]]));
        if (current?.canvasRevision===draft.base+1&&sameCanvas(received,draft.canvas)) return saved({revision:current.canvasRevision});
        draft.state='conflict';
        draft.error='The latest layout was loaded. Review it before discarding your draft.';
        render();
      } catch {
        draft.error='The layout changed elsewhere. Retry to load the latest version.';
      }
    }
    if (draft.form?.isConnected) formError(draft.form,draft.error);
    refreshBuilderSaveIndicator();
    announce(draft.error,'danger');
  } finally {
    finish();
    draft.form?.removeAttribute('aria-busy');
    if (submit) submit.disabled=false;
  }
}

function removeStudioSelection() {
  const flow=currentProject();
  if (!ui.editor||!canEdit(flow?.id)||!ui.builderSelection.size) return;
  const selected=[...ui.builderSelection];
  const kind = id => id.split(':')[0];
  if (selected.every(id=>kind(id)==='dependency')) {
    const model=graphParts(flow,canvasItems(flow));
    const edges=selected.flatMap(id=>model.visEdges.get(id.slice(11))?.edges || []);
    if (edges.every(edge=>edge.some(id=>linkedNode(flow,id)))) {
      flow.edges=flow.edges.filter(edge=>!edges.some(([from,to])=>edge[0]===from&&edge[1]===to));
      return persistCanvas(flow,resetBuilder);
    }
    if (edges.some(edge=>edge.some(id=>linkedNode(flow,id)))) return announce('Select task or project arrows separately.');
    return runWrite(()=>workspaceApi.dependencies(edges.map(([from,to])=>({from,to,action:'remove'}))),resetBuilder);
  }
  if(selected.every(id=>kind(id)==='loop')){
    if(flow.loops.some(loop=>selected.includes('loop:'+loop.id)&&loop.count))return announce('Review loops with recorded passes cannot be removed.','danger');
    flow.loops=flow.loops.filter(loop=>!selected.includes('loop:'+loop.id));
    return persistCanvas(flow,resetBuilder);
  }
  if (selected.every(id=>['frame','group','layout'].includes(kind(id))||linkedNode(flow,id))) {
    flow.projectNodes=projectNodes(flow).filter(node=>!selected.includes(node.id));
    flow.edges=flow.edges.filter(([from,to])=>!selected.includes(from)&&!selected.includes(to));
    flow.frames=flow.frames.filter(frame=>!selected.includes(frameKey(frame.id)));
    flow.groups=flow.groups.filter(group=>!selected.includes(groupKey(group.id)));
    flow.layoutArrows=flow.layoutArrows.filter(arrow=>!selected.includes('layout:'+arrow.id)&&
      !selected.includes(arrow.from)&&!selected.includes(arrow.to));
    return persistCanvas(flow,resetBuilder);
  }
  if (selected.length===1 && canChange(task(selected[0]))) {
    return runWrite(()=>workspaceApi.patch(task(selected[0]),{status:'archived'}),resetBuilder);
  }
  announce('Select dependencies, layout shapes, or one task at a time.','danger');
}
