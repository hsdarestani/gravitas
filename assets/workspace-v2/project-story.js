import { today } from './timing.js';

const title=text=>({kind:'heading',text});
const paragraph=text=>({kind:'text',text});
const check=(text,done)=>({kind:'check',text,done});
const note=text=>({kind:'note',text});
const heldMeeting=row=>row.status==='done'||row.status==='completed';

export function projectStory(flow, detail, {formatDate,ownerName,areaName,stages}) {
  const tasks=detail.tasks||[];
  const steps=tasks.filter(task=>!['draft','archived'].includes(task.status));
  const done=steps.filter(task=>task.status==='done');
  const open=steps.filter(task=>task.status!=='done');
  const started=open.filter(task=>task.status==='active'||task.started_at);
  const milestones=detail.milestones||[];
  const reached=milestones.filter(row=>row.status==='done');
  const checks=detail.checklist||[];
  const doneChecks=checks.filter(row=>row.is_completed);
  const byDay=new Map();
  const byId=new Map(steps.map(row=>[String(row.id),row]));
  const add=(stamp,text,kind='text')=>{
    if (!Number.isFinite(Date.parse(stamp))||!text?.trim()) return;
    const date=today(stamp);
    const day=byDay.get(date)||new Map();
    day.set(text,{kind,text});
    byDay.set(date,day);
  };
  const staffing=row=>ownerName(String(row.owner_id||''));
  for (const row of steps) {
    if (row.started_at&&(!row.completed_at||today(row.started_at)!==today(row.completed_at))) {
      add(row.started_at,`Work began on ${row.title}.`);
    }
    if (row.completed_at) add(row.completed_at,`Completed ${row.title}.`);
  }
  for (const row of reached) add(row.completed_at||row.updated_at,`Milestone reached · ${row.title}.`);
  for (const row of doneChecks) {
    const step=byId.get(String(row.origin_task_id));
    if (step) add(row.completed_at||row.updated_at,`Checklist for ${step.title} · ${row.title} completed.`);
  }
  for (const entry of flow.notes||[]) {
    if (!entry.parentId) add(entry.at||entry.updatedAt,`${ownerName(String(entry.actor))} recorded a project note.\n${entry.body}`,'note');
  }
  for (const entry of detail.notes||[]) {
    const step=byId.get(String(entry.origin_task_id));
    if (step&&!entry.parent_id&&entry.body?.trim()) add(entry.created_at,`${step.title} · ${entry.author?.name||'Task note'}\n${entry.body}`,'note');
  }
  for (const entry of detail.feedback||[]) {
    if (entry.body?.trim()) add(entry.resolved_at,`Resolved feedback on ${entry.annotation?.label||entry.context.title||flow.title}.\n${entry.body}`,'note');
  }
  for (const meeting of (detail.meetings||[]).filter(heldMeeting)) {
    const recap=meeting.decisions||meeting.notes;
    if (recap?.trim()) add(meeting.scheduled_for,`${meeting.title} · ${recap}`,'note');
  }
  for (const metric of flow.kpis||[]) {
    if (metric.result) add(metric.measuredAt,`${metric.label} reached ${metric.result} against a target of ${metric.target}.`);
  }
  for (const closure of flow.completions||[]) {
    if (closure.body) add(closure.closedAt,`${closure.outcome==='failed'?'Project closed as failed':'Project marked done'}.\n${closure.body}`,'note');
  }
  // Preserve written evidence from project notebooks in existing files.
  for (const block of flow.workReport?.blocks||[]) {
    const stamp=block.addedAt||flow.workReport.updatedAt;
    if (['text','note'].includes(block.type)&&block.text) add(stamp,block.text,'note');
    if (block.type==='checklist') for (const item of block.items) if (item.done&&item.text) add(stamp,`Project checklist · ${item.text} completed.`);
  }
  const list=rows=>rows.map(row=>row.title).join(', ');
  const sections=[title('Project summary'),paragraph(`${done.length} of ${steps.length} workflow steps complete, ${reached.length} of ${milestones.length} milestones reached, and ${doneChecks.length} of ${checks.length} task checklist items checked.`)];
  if (flow.description) sections.push(paragraph(flow.description));
  if (done.length) sections.push(paragraph(`Delivered · ${list(done)}.`));
  if (started.length) sections.push(paragraph(`Underway · ${list(started)}.`));
  const pending=open.filter(row=>!started.includes(row));
  if (pending.length) sections.push(paragraph(`Still pending · ${list(pending)}.`));
  sections.push(title('Work by date'));
  if (!byDay.size) sections.push(paragraph('No dated work has been recorded yet.'));
  for (const [date,events] of [...byDay].sort(([left],[right])=>left.localeCompare(right))) {
    sections.push(title(formatDate(date)),...events.values());
  }
  if (milestones.length) {
    sections.push(title('Milestones'));
    for (const row of milestones) {
      const linked=(row.task_ids||[]).map(id=>byId.get(String(id))?.title).filter(Boolean);
      sections.push(check([row.title,linked.join(', ')].filter(Boolean).join(' · '),row.status==='done'));
    }
  }
  if (steps.length) {
    sections.push(title('Workflow and checklists'));
    const stageById=new Map(stages.flatMap((stage,index)=>stage.ids.map(id=>[String(id),stage.label||`Stage ${index+1}`])));
    for (const row of steps) {
      const after=(row.predecessor_ids||[]).map(id=>byId.get(String(id))?.title).filter(Boolean);
      const summary=[stageById.get(String(row.id)),staffing(row),row.status==='active'?'In progress':row.status==='done'?'Done':row.status==='blocked'?'Blocked':'Pending',
        row.due_date&&flow.deadlineMode!=='none'?`Due ${formatDate(row.due_date)}`:'',after.length?`After ${after.join(', ')}`:''].filter(Boolean).join(' · ');
      sections.push({kind:'task',ref:'task:'+row.id,text:row.title,detail:summary});
      for (const item of checks.filter(item=>item.origin_task_id===row.id)) sections.push(check(item.title,item.is_completed));
      if (row.definition_of_done) sections.push(paragraph('Definition of done\n'+row.definition_of_done));
    }
  }
  if (flow.kpis.length) sections.push(title('Project KPIs'),...flow.kpis.map(row=>paragraph(`${row.label} · Target ${row.target} · ${row.result||'Pending'}`)));
  return {title:flow.title+' · Project report',meta:[{label:'Work area',value:areaName},{label:'Owner',value:ownerName(flow.owner)},
    {label:'Status',value:flow.state==='done'?'Done':flow.state==='failed'?'Failed':'Active'}],sections,file:flow.title+'-project-report'};
}
