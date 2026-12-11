import {activityCsv} from './admin-insights.js';
import {request} from './studio-api.js';
import {asDate,today,timeZone} from './timing.js';

const endpoint='/api/workspace-v2/admin/activity/';
const periods=[['today','Today'],['yesterday','Yesterday'],['day','Daily'],['week','Weekly'],['month','Monthly'],['custom','Custom range']];
const entities=[
  ['','All entities'],['area','Work areas'],['project','Projects'],['workflow','Workflows'],['task','Tasks'],
  ['meeting','Meetings'],['milestone','Milestones'],['note','Notes'],['context_note','Contextual notes'],
  ['checklist','Checklist items'],['member','Memberships'],['trash','Trash'],
];
const commonActions=[
  'task.created','task.updated','task.schedule_changed','task.checklist_item_completed','task.comment_added',
  'studio_project_created','studio_project_edit','studio_workflow_submit','studio_workflow_approve',
  'studio_workflow_request_changes','studio_workflow_reject','studio_workflow_activate',
  'studio.data.trashed','studio.data.restored','studio.data.purged','studio_context_note.created',
  'studio_context_note.mentioned','studio.member_added','team.member_updated','team.member_removed',
];
const actionLabels={
  'task.created':'Task created','task.updated':'Task edited','task.schedule_changed':'Task dates changed',
  'studio_project_created':'Project created','studio_project_edit':'Project edited',
  'studio_workflow_submit':'Workflow submitted','studio_workflow_approve':'Workflow approved',
  'studio_workflow_request_changes':'Workflow changes requested','studio_workflow_reject':'Workflow rejected',
  'studio_workflow_activate':'Workflow activated','studio_workflow_withdraw':'Workflow submission withdrawn',
  'studio.workflow_schedule_changed':'Workflow dates changed','studio.canvas_updated':'Workflow canvas updated',
  'studio.data.trashed':'Moved to Trash','studio.data.restored':'Restored from Trash','studio.data.purged':'Permanently deleted',
  'studio.member_added':'Member added','team.member_updated':'Membership edited','team.member_removed':'Member removed',
};
const esc=value=>String(value??'').replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const timeFormat=new Intl.DateTimeFormat(undefined,{timeZone,dateStyle:'medium',timeStyle:'short'});
const actionLabel=action=>actionLabels[action]||action.replace(/^studio[_\.]/,'').replace(/[_.]+/g,' ').replace(/^./,char=>char.toUpperCase());
const eventLabel=event=>actionLabel(event.action);
const entityLabel=entity=>entities.find(([id])=>id===entity)?.[1]||'Workspace';
const defaultFilters=()=>({period:'today',day:today(),start:'',end:'',actor:'',entity:'',action:'',area:'',project:'',workflow:'',q:''});
const emptyResults='<p class="dim">No activity matches these filters.</p>';
let savedFilters;
const pending=new Map();

function get(path) {
  if (!pending.has(path)) pending.set(path,request(path).finally(()=>pending.delete(path)));
  return pending.get(path);
}

function choice(values,selected) {
  return values.map(([key,label])=>`<option value="${esc(key)}" ${String(key)===selected?'selected':''}>${esc(label)}</option>`).join('');
}

function eventDetails(event) {
  const values=Object.entries(event.details).map(([field,value])=>{
    const label=field.replaceAll('_',' ').replace(/^./,char=>char.toUpperCase());
    const detail=value&&typeof value==='object'
      ? [value.from,value.to].map(day=>day?asDate(day,true):'Unset').join(' → ')
      : String(value).replaceAll('_',' ');
    return `<div><dt>${esc(label)}</dt><dd>${esc(detail)}</dd></div>`;
  }).join('');
  return `${values?`<dl class="workspace-review-facts">${values}</dl>`:''}
    ${event.link?`<a class="btn ghost" href="${esc(event.link)}">Open ${event.entity==='checklist'?'task':event.entity==='workflow'?'workflow':'related record'}</a>`:''}`;
}

function summaryCards(summary) {
  if (!summary?.total) return '';
  const count=number=>new Intl.NumberFormat().format(number);
  const items=(kind,values)=>`<details class="studio-audit-summary"><summary>${kind} <span>${count(values.length)}</span></summary>
    <ul>${values.map(row=>`<li><span>${esc(row.actor?.name||asDate(row.date,true))}</span><strong>${count(row.count)}</strong></li>`).join('')}</ul></details>`;
  return `<div class="studio-audit-metrics">${items('Daily activity',summary.days)}${items('Weekly activity',summary.weeks)}
    ${items('Activity by person',summary.people)}</div>`;
}

class AdminActivity extends HTMLElement {
  connectedCallback() {
    this.filters=savedFilters||=defaultFilters();
    this.actions=new Set(commonActions);
    this.addEventListener('change',this.onChange);
    this.addEventListener('submit',this.onSubmit);
    this.addEventListener('click',this.onClick);
    // The Studio shell attaches its already-authorized directory immediately
    // after rendering this element.
    queueMicrotask(()=>{
      if (!this.isConnected) return;
      this.draw();
      this.load();
    });
  }

  disconnectedCallback() {
    this.removeEventListener('change',this.onChange);
    this.removeEventListener('submit',this.onSubmit);
    this.removeEventListener('click',this.onClick);
  }

  onChange=event=>{
    const key=event.target.dataset.auditFilter;
    if (!key || !Object.hasOwn(this.filters,key)) return;
    this.filters[key]=event.target.value;
    if (key==='period') this.configureDates();
    if (key==='project' && this.filters.workflow && this.filters.workflow!==event.target.value) {
      this.filters.workflow='';
      this.querySelector('[data-audit-filter="workflow"]').value='';
    }
    if (key==='workflow' && this.filters.project && this.filters.project!==event.target.value) {
      this.filters.project='';
      this.querySelector('[data-audit-filter="project"]').value='';
    }
    this.load();
  };

  onSubmit=event=>{
    if (!event.target.matches('[data-audit-filters]')) return;
    event.preventDefault();
    event.stopPropagation();
    this.filters.q=event.target.elements.namedItem('q').value.trim();
    this.load();
  };

  onClick=event=>{
    if (event.target.closest('[data-audit-next]')) this.load(this.next);
    if (event.target.closest('[data-audit-retry]')) this.load();
    const exportButton=event.target.closest('[data-audit-export]');
    if (exportButton) this.export(exportButton);
  };

  query(after='') {
    const params=new URLSearchParams(Object.entries(this.filters).filter(([key,value])=>value &&
      (key==='start'||key==='end'?this.filters.period==='custom':key==='day'?['day','week','month'].includes(this.filters.period):true)));
    if (after) params.set('after',after);
    return endpoint+'?'+params;
  }

  async load(after='') {
    const sequence=this.sequence=(this.sequence||0)+1;
    const results=this.querySelector('[data-audit-results]');
    const controls=this.querySelector('[data-audit-next]');
    if (controls) controls.disabled=true;
    if (!after) {
      results.innerHTML='<p role="status">Loading activity…</p>';
      this.events=[];
      this.summary=null;
      this.next=null;
    }
    if (this.filters.period==='custom' && (!this.filters.start||!this.filters.end)) {
      results.innerHTML='<p class="dim">Select a start and end date and time.</p>';
      return;
    }
    try {
      const data=await get(this.query(after));
      if (!this.isConnected||sequence!==this.sequence) return;
      this.events.push(...data.events);
      this.next=data.next;
      if (data.summary) {
        this.summary=data.summary;
        for (const action of data.summary.actions) this.actions.add(action);
        this.drawActions();
      }
      this.drawResults(results);
      if (after) results.querySelector('[data-audit-next]')?.focus({preventScroll:true});
    } catch (error) {
      if (!this.isConnected||sequence!==this.sequence) return;
      results.innerHTML=`<p role="alert">${esc(error.message)}</p><button class="btn" type="button" data-audit-retry>Retry</button>`;
    }
  }

  configureDates() {
    const mode=this.filters.period;
    this.querySelector('[data-audit-day]').hidden=!['day','week','month'].includes(mode);
    this.querySelector('[data-audit-range]').hidden=mode!=='custom';
  }

  drawActions() {
    this.querySelector('[data-audit-filter="action"]').innerHTML=choice(
      [['','All actions'],...[...this.actions].sort((a,b)=>actionLabel(a).localeCompare(actionLabel(b))).map(key=>[key,actionLabel(key)])],
      this.filters.action,
    );
  }

  draw() {
    const select=(key,label,values)=>`<label class="field">${label}<select data-audit-filter="${key}">${choice(values,this.filters[key])}</select></label>`;
    const {areas=[],projects=[],team=[]}=this.directory||{};
    const workAreas=areas.filter(row=>/^area-\d+$/.test(row.id)).map(row=>[row.id.slice(5),row.title]);
    const projectChoices=projects.filter(row=>/^\d+$/.test(row.id)).map(row=>[row.id,row.title]);
    this.innerHTML=`<section class="panel admin-index studio-audit-panel">
      <div class="workflow-review-heading"><div><h2>Activity Log</h2><p>All times in Tehran.</p></div>
        <div><button class="btn ghost" type="button" data-audit-export>Export CSV</button><span class="dim" data-audit-export-status role="status"></span></div></div>
      <form class="admin-activity-filters studio-audit-filters" data-audit-filters>
        ${select('period','Time range',periods)}
        <label class="field" data-audit-day>Date<input type="date" data-audit-filter="day" value="${esc(this.filters.day)}"></label>
        <div class="studio-audit-range" data-audit-range>
          <label class="field">From<input type="datetime-local" data-audit-filter="start" value="${esc(this.filters.start)}"></label>
          <label class="field">To<input type="datetime-local" data-audit-filter="end" value="${esc(this.filters.end)}"></label></div>
        ${select('actor','User',[['','All teammates'],...team.map(row=>[row.id,row.name])])}
        ${select('entity','Entity type',entities)}
        ${select('action','Action type',[])}
        ${select('area','Work area',[['','All work areas'],...workAreas])}
        ${select('project','Project',[['','All projects'],...projectChoices])}
        ${select('workflow','Workflow',[['','All workflows'],...projectChoices])}
        <label class="field studio-audit-search">Search actions or people
          <span><input type="search" name="q" maxlength="100" value="${esc(this.filters.q)}">
          <button type="submit" class="btn ghost">Search</button></span></label>
      </form>
      <div data-audit-results></div></section>`;
    this.configureDates();
    this.drawActions();
  }

  drawResults(results) {
    const total=this.summary?.total||0;
    results.innerHTML=`<p class="admin-result-count" role="status">${total} ${total===1?'event':'events'}
      ${this.events.length<total?' · '+this.events.length+' loaded':''}</p>
      ${summaryCards(this.summary)}
      <div class="studio-audit-list">
        ${this.events.map(event=>{
          const title=event.title||event.project;
          const timestamp=timeFormat.format(new Date(event.at));
          const facts=eventDetails(event);
          return `<article class="studio-audit-row">
            <details><summary>
              <span><strong>${esc(eventLabel(event))}</strong>${title?`<small>${esc(title)}</small>`:''}</span>
              <span>${esc(event.actor?.name||'System')}<small>${esc(entityLabel(event.entity))}</small></span>
              <time datetime="${esc(event.at)}">${esc(timestamp)}</time>
            </summary><div class="studio-audit-details">${facts||'<span class="dim">No additional event details.</span>'}</div></details>
          </article>`;
        }).join('')||emptyResults}
      </div>
      ${this.next?'<button class="btn ghost" type="button" data-audit-next>Show more</button>':''}`;
  }

  async export(button) {
    const feedback=this.querySelector('[data-audit-export-status]');
    button.disabled=true;
    feedback.textContent='Preparing export…';
    try {
      const url=this.query();
      const rows=[];
      let next='';
      do {
        const result=await get(url+(next?'&after='+encodeURIComponent(next):''));
        rows.push(...result.events);
        next=result.next;
      } while (next && this.isConnected);
      if (!this.isConnected) return;
      if (!rows.length) {
        feedback.textContent='No activity matches these filters.';
        return;
      }
      const csv=activityCsv(rows.map(row=>[row.at,row.actor?.name||'System',entityLabel(row.entity),row.title||row.project,eventLabel(row)]));
      const link=document.createElement('a');
      const object=URL.createObjectURL(new Blob(['\uFEFF',csv],{type:'text/csv;charset=utf-8'}));
      link.href=object;
      link.download='graviquest-activity-'+today()+'.csv';
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(()=>URL.revokeObjectURL(object),10000);
      feedback.textContent=`Exported ${rows.length} events.`;
    } catch (error) {
      feedback.textContent=error.message;
    } finally {
      button.disabled=false;
    }
  }
}

customElements.define('studio-admin-activity',AdminActivity);
