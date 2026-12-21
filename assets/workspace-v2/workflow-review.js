import {request} from './studio-api.js';
import {asDate,timeZone} from './timing.js';

const endpoint='/api/workspace-v2/';
const labels={
  draft:'Draft',pending_review:'Pending Review',changes_requested:'Changes Requested',
  approved:'Approved',active:'Active',archived:'Archived',rejected:'Rejected',
  withdrawn:'Withdrawn',superseded:'Superseded',
};
const tones={draft:'quiet',pending_review:'attention',changes_requested:'attention',approved:'done',active:'doing',archived:'quiet'};
const esc=value=>String(value??'').replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const timeFormat=new Intl.DateTimeFormat(undefined,{timeZone,dateStyle:'medium',timeStyle:'short'});
const stamp=value=>value?timeFormat.format(new Date(value)):'';
const day=value=>value?asDate(value,true):'—';
const localProject=(id,view='flow')=>'/workspace-v2#'+new URLSearchParams({page:'area',project:id,view});
const localTask=id=>'/workspace-v2#'+new URLSearchParams({task:id});
const pending=new Map();

export const reviewStatusLabel=state=>labels[state]||'Active';

function once(path) {
  if (!pending.has(path)) pending.set(path,request(path).finally(()=>pending.delete(path)));
  return pending.get(path);
}

function snapshotView(snapshot,name) {
  const titleById=new Map(snapshot.tasks.map(item=>[item.id,item.title]));
  const taskName=id=>titleById.get(id)||'Task '+id;
  const {schedule}=snapshot;
  return `<section class="panel workflow-review-panel">
    <div class="workflow-review-heading"><div><h2>${esc(snapshot.title)}</h2>
      ${snapshot.description?`<p dir="auto">${esc(snapshot.description)}</p>`:''}</div></div>
    <dl class="workspace-review-facts">
      <div><dt>Workflow owner</dt><dd>${esc(name(snapshot.owner_id))}</dd></div>
      <div><dt>Start</dt><dd>${esc(day(schedule.start_date))}</dd></div>
      <div><dt>Deadline${schedule.end_time?' · '+esc(schedule.end_time)+' Tehran':''}</dt><dd>${esc(day(schedule.deadline))}</dd></div>
      <div><dt>Planned duration</dt><dd>${schedule.duration_days?`${esc(schedule.duration_days)} days`:'—'}</dd></div>
    </dl>
    <h3>Tasks and dependencies</h3>
    <div class="workflow-review-tasklist">${snapshot.tasks.map(item=>`<article>
      <details>
        <summary><strong>${esc(item.title)}</strong><span>${esc(name(item.owner_id))}${item.duration_days?' · '+esc(item.duration_days)+' days':''}</span></summary>
        ${item.description?`<p dir="auto">${esc(item.description)}</p>`:''}
        ${item.definition_of_done?`<p><b>Definition of done</b><br><span dir="auto">${esc(item.definition_of_done)}</span></p>`:''}
        <dl class="workspace-review-facts">
          <div><dt>Start</dt><dd>${esc(day(item.start_date))}</dd></div><div><dt>Deadline</dt><dd>${esc(day(item.due_date))}</dd></div>
          ${item.parent_id?`<div><dt>Parent task</dt><dd>${esc(taskName(item.parent_id))}</dd></div>`:''}
          <div><dt>Prerequisites</dt><dd>${item.predecessor_ids.length?item.predecessor_ids.map(id=>`<a href="${esc(localTask(id))}">${esc(taskName(id))}</a>`).join(', '):'None'}</dd></div>
        </dl>
        <div class="workflow-review-actions">
          <a class="btn ghost" href="${esc(localTask(item.id))}">Open task</a>
          <button class="btn ghost" type="button" data-context-notes data-note-type="task" data-note-id="${esc(item.id)}"
            data-note-title="${esc(item.title)}" data-note-page="area" data-note-view="workflow-review">Add contextual note</button>
        </div>
      </details></article>`).join('')}</div>
    ${snapshot.groups.length?`<h3>Parallel branches</h3><ul>${snapshot.groups.map(group=>`<li><strong>${esc(group.title)}</strong> · ${group.members.map(id=>esc(taskName(Number(id)))).join(', ')}</li>`).join('')}</ul>`:''}
    ${snapshot.loops.length?`<h3>Review loops</h3><ul>${snapshot.loops.map(loop=>`<li>${esc(taskName(Number(loop.from)))} → ${esc(taskName(Number(loop.to)))} · ${esc(loop.target)} passes${loop.optional?' · Optional':''}</li>`).join('')}</ul>`:''}
    ${snapshot.linked_projects.length?`<h3>Linked workflows</h3><ul>${snapshot.linked_projects.map(node=>`<li><a href="${esc(localProject(node.targetProjectId))}">Open linked workflow ${esc(node.targetProjectId)}</a>${node.milestoneId?' · Milestone '+esc(node.milestoneId):''}</li>`).join('')}</ul>`:''}
    ${snapshot.handoffs.length?`<h3>Workflow handoffs</h3><ul>${snapshot.handoffs.map(([from,to])=>`<li>${esc(titleById.get(Number(from))||'Linked workflow')} → ${esc(titleById.get(Number(to))||'Linked workflow')}</li>`).join('')}</ul>`:''}
  </section>`;
}

class WorkflowReview extends HTMLElement {
  connectedCallback() {
    this.projectId=this.getAttribute('project-id');
    if (!/^\d+$/.test(this.projectId||'')) return;
    this.path=endpoint+`projects/${this.projectId}/workflow-review/`;
    this.addEventListener('click',this.onClick);
    this.addEventListener('submit',this.onSubmit);
    this.addEventListener('change',this.onChange);
    this.load();
  }

  disconnectedCallback() {
    this.removeEventListener('click',this.onClick);
    this.removeEventListener('submit',this.onSubmit);
    this.removeEventListener('change',this.onChange);
  }

  onClick=event=>{
    if (event.target.closest('[data-review-retry]')) this.load(this.revision);
  };

  onChange=event=>{
    if (event.target.matches('[data-review-version]')) this.load(event.target.value);
  };

  onSubmit=async event=>{
    if (!event.target.matches('[data-workflow-review-form]')) return;
    event.preventDefault();
    event.stopPropagation();
    if (this.saving || !event.submitter) return;
    const action=event.submitter.value;
    const form=event.target;
    this.draft=new FormData(form).get('comment')||'';
    const feedback=form.querySelector('[role="status"]');
    this.saving=true;
    const controls=[...form.querySelectorAll('button')];
    for (const control of controls) control.disabled=true;
    feedback.textContent='Saving…';
    try {
      const result=await request(this.path,'POST',{action,comment:this.draft,revision:this.data.summary.revision});
      this.draft='';
      this.dispatchEvent(new CustomEvent('studio-workflow-review-updated',{
        bubbles:true,detail:{projectId:this.projectId,summary:result.summary},
      }));
      this.load('',result.replayed?'This revision is already recorded.':'Workflow review updated.');
    } catch (error) {
      feedback.textContent=error.message;
    } finally {
      this.saving=false;
      for (const control of controls) control.disabled=false;
    }
  };

  async load(revision='',notice='') {
    const attempt=this.attempt=(this.attempt||0)+1;
    this.revision=revision;
    this.innerHTML='<section class="panel workflow-review-panel"><p role="status">Loading workflow review…</p></section>';
    try {
      const data=await once(this.path+(revision?'?revision='+encodeURIComponent(revision):''));
      if (!this.isConnected || this.attempt!==attempt) return;
      this.data=data;
      this.draw(notice);
    } catch (error) {
      if (!this.isConnected || this.attempt!==attempt) return;
      this.innerHTML=`<section class="panel workflow-review-panel"><p role="alert">${esc(error.message)}</p>
        <button class="btn" type="button" data-review-retry>Retry</button></section>`;
    }
  }

  draw(notice) {
    const {summary,revision,history,material_changes:changed,can_submit:canSubmit,can_review:canReview,can_activate:canActivate}=this.data;
    const status=summary.state;
    const viewingLatest=!this.revision||Number(this.revision)===summary.revision;
    const pendingReview=status==='pending_review';
    const hasSnapshot=Boolean(revision?.snapshot);
    const names=this.names||new Map();
    const name=id=>id?names.get(String(id))||'Workspace member':'—';
    const actionButton=(action,label,tone='')=>`<button class="btn ${tone}" type="submit" name="action" value="${action}">${label}</button>`;
    const submit=canSubmit && (['draft','changes_requested'].includes(status)||!summary.revision||changed);
    const review=canReview && pendingReview && hasSnapshot;
    const activate=canActivate && status==='approved' && !changed;
    const activateText=summary.active?'Activate this revision':'Activate workflow';
    const submitText=pendingReview||status==='changes_requested'?'Resubmit for review':summary.active?'Submit revision for review':'Submit workflow for review';
    const form=viewingLatest&&(submit||review||activate)?`<form data-workflow-review-form>
      ${review?`<label class="field">Review comment<textarea name="comment" rows="3" maxlength="4000" dir="auto" data-mentions data-mention-scope="project/${this.projectId}" placeholder="Explain any changes or rejection.">${esc(this.draft)}</textarea></label>`:''}
      <div class="workflow-review-actions">
        ${submit?actionButton('submit',submitText,review?'':'primary'):''}
        ${review?(changed?'':actionButton('approve','Approve revision','primary'))+actionButton('request_changes','Request changes')+actionButton('reject','Reject submission'):''}
        ${activate?actionButton('activate',activateText,'primary'):''}
      </div>
      <p class="dim" role="status">${esc(notice)}</p>
    </form>`:notice?`<p role="status">${esc(notice)}</p>`:'';
    this.innerHTML=`<section class="panel workflow-review-panel">
      <div class="workflow-review-heading"><div><h2>Workflow review</h2>
        ${summary.active&&status!=='active'?'<p>The currently active workflow can continue while this revision is reviewed.</p>':''}
        ${changed?`<p class="impact-warning">Task definitions, assignments, dates, or dependencies changed.${pendingReview?' Submit the updated revision before approval.':''}</p>`:''}
        ${status==='draft'&&!summary.active?'<p>Submit the workflow for approval before starting its tasks.</p>':''}
        </div><span class="status ${tones[status]||'quiet'}">${esc(reviewStatusLabel(status))}</span></div>
      <div class="workflow-review-actions">
        <a class="btn ghost" href="${esc(localProject(this.projectId))}">Open workflow graph</a>
        ${history.length?`<label class="field">Revision<select data-review-version><option value="">Latest revision</option>
          ${history.map(row=>`<option value="${esc(row.revision)}" ${Number(this.revision)===row.revision?'selected':''}>
            Revision ${esc(row.revision)} · ${esc(reviewStatusLabel(row.decision||row.state))}</option>`).join('')}</select></label>`:''}
      </div>
      ${form}
      ${revision?.comment?`<blockquote dir="auto">${esc(revision.comment)}</blockquote>`:''}
      ${revision?.submitted_at?`<p class="dim">Revision ${esc(revision.revision)} submitted ${esc(stamp(revision.submitted_at))} by ${esc(name(revision.submitted_by))}.
        ${revision.reviewed_at?` Reviewed ${esc(stamp(revision.reviewed_at))} by ${esc(name(revision.reviewed_by))}.`:''}
        ${revision.activated_at?` Activated ${esc(stamp(revision.activated_at))}.`:''}</p>`:''}
      ${revision?.submitted_at&&!hasSnapshot?'<p class="dim">The submitted snapshot requires access to all its tasks and linked records.</p>':''}
    </section>
    ${hasSnapshot?snapshotView(revision.snapshot,name):''}`;
  }
}

class WorkflowReviewQueue extends HTMLElement {
  connectedCallback() {
    this.addEventListener('click',this.onClick);
    this.load();
  }

  disconnectedCallback() {
    this.removeEventListener('click',this.onClick);
  }

  onClick=event=>{
    const button=event.target.closest('button[data-review-next]');
    if (button) this.load(button.value,button);
  };

  async load(after='',button=null) {
    if (button) button.disabled=true;
    else this.innerHTML='<section class="panel workflow-review-panel"><p role="status">Loading workflow submissions…</p></section>';
    try {
      const data=await once(endpoint+'admin/workflow-reviews/'+(after?'?after='+encodeURIComponent(after):''));
      if (!this.isConnected) return;
      this.draw(data,after);
    } catch (error) {
      if (!this.isConnected) return;
      this.innerHTML=`<section class="panel workflow-review-panel"><p role="alert">${esc(error.message)}</p>
        <button type="button" class="btn" data-review-next>Retry</button></section>`;
    }
  }

  draw({items,next},after) {
    const rows=items.map(row=>`<article class="admin-index-row workflow-review-queue-row">
      <div><strong>${esc(row.title)}</strong><small>Revision ${esc(row.revision)} · ${esc(row.task_count)} tasks</small></div>
      <div><span class="status attention">Pending Review</span><small>${esc(stamp(row.submitted_at))}</small></div>
      <a class="btn" href="${esc(localProject(row.project_id,'workflow-review'))}">Review workflow</a>
    </article>`).join('');
    const more=next?`<button class="btn ghost" type="button" data-review-next value="${esc(next)}">Show more</button>`:'';
    if (after) {
      this.querySelector('[data-review-rows]').insertAdjacentHTML('beforeend',rows);
      this.querySelector('[data-review-pagination]').innerHTML=more;
      return;
    }
    this.innerHTML=`<section class="panel admin-index workflow-review-panel">
      <div class="workflow-review-heading"><h2>Workflow Review</h2></div>
      <div data-review-rows>${rows||'<p class="dim">No workflows are awaiting your review.</p>'}</div>
      <div class="workflow-review-actions" data-review-pagination>${more}</div></section>`;
  }
}

customElements.define('studio-workflow-review',WorkflowReview);
customElements.define('studio-workflow-review-queue',WorkflowReviewQueue);
