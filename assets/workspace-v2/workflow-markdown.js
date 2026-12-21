import { isScheduleDate } from './task-schedule.js';

export const schema = 'graviquest.workflow/v2';
export const maxBytes = 512256;
export const emptyWorkflowMessage = 'Add a task before exporting this workflow.';

const example = {
  schema, name: 'Video review', deadlineMode: 'optional',
  workflow: {
    tasks: [
      {id:'outline',title:'Review the storyboard',checklist:['Check the opening'],definitionOfDone:['Storyboard approved']},
      {id:'animation',title:'Review the animation',after:['outline']},
      {id:'sources',title:'Verify citations',after:['outline'],checklist:['Open the original papers']},
      {id:'publish',title:'Approve the export',after:['animation','sources']},
    ],
    arrowNames:[{from:'outline',to:'animation',name:'Storyboard approved'}],
    parallel: [{title:'Final checks',tasks:['animation','sources']}],
    sections: [{title:'Handoff',tasks:['publish']}],
  },
};
export const workflowPrompt = `Convert my notes into a GraviQuest workflow. Return only one JSON object with schema "${schema}". Use this shape:

${JSON.stringify(example,null,2)}

Rules:
- Give every task a unique ID using lowercase letters, digits, or hyphens. Use a short action title (80 characters max).
- Use "after" for prerequisite task IDs. Dependencies must be acyclic. A task waits for all its prerequisites.
- Optionally use "arrowNames" to label existing dependency arrows: each entry has "from", "to", and "name" (1–60 characters). Leave it out for unnamed arrows.
- Use "parallel" for independent tasks that can run together. Tasks in the same parallel group must have no dependency path between them. Put the whole group in the same section, or leave it outside sections.
- Use "sections" to organize tasks. Each task can belong to at most one section and one parallel group.
- Use "checklist" for actions and "definitionOfDone" for acceptance criteria. Both are optional arrays of strings. An optional "description" can explain the workflow or a task.
- Use "deadlineMode": "none" for dependency-only planning or "optional" for a workflow that uses dates. Add "deadline" at the workflow document level or "due" and "start" on individual tasks only when the notes give dates. Use YYYY-MM-DD. Leave unknown dates blank or omit them. Skip duration estimates.
- For a review loop, add an object to workflow.reviewLoops with "from" (review task ID), "to" (same or earlier task ID), "passes" (positive integer) and "optional" (boolean).
- Use tasks from my notes. Omit example tasks and unused fields.

My workflow notes:
[Paste your workflow notes here]`;

export function workflowMarkdown(document) {
  const formatted = '# GraviQuest workflow\n\n```json\n'+JSON.stringify(document,null,2)+'\n```\n';
  return new TextEncoder().encode(formatted).length<=maxBytes ? formatted : JSON.stringify(document);
}

export function parseWorkflowMarkdown(source) {
  if (typeof source!=='string'||new TextEncoder().encode(source).length>maxBytes) throw new Error('Workflow file is too large.');
  const raw=source.trim();
  const fences=raw.match(/^ {0,3}\x60{3}/gm)||[];
  if (!raw.startsWith('{')&&fences.length!==2) throw new Error('Expected one fenced JSON workflow block.');
  const block=raw.match(/^```json\s*\n([\s\S]*?)\n```$/im);
  let doc;
  try {doc=JSON.parse(block ? block[1] : raw);}
  catch {throw new Error('Paste a JSON workflow or open a GraviQuest Markdown file.');}
  if(doc?.schema==='graviquest.workflow/v1'&&typeof doc.name==='string'&&Array.isArray(doc.workflow?.tasks)){
    if(!doc.workflow.tasks.length) throw new Error('Include at least one task.');
    return doc;
  }
  if(doc?.schema!==schema||['edges','groups','frames','loops','layoutArrows'].some(k=>Object.hasOwn(doc.workflow||{},k)))
    throw new Error('Unsupported workflow format. Use V2 task prerequisites or import the original V1 file.');
  return validateWorkflow(doc);
}

export function validateWorkflow(doc) {
  const fail=message=>{throw new Error(message);};
  const text=(value,max)=>typeof value==='string'&&value.trim()&&value.length<=max;
  const list=(value,label,max=200)=>{
    if (!Array.isArray(value)||value.length>max) fail('Check '+label+'. Expected a list of up to '+max+' entries.');
    return value;
  };
  if (doc?.schema!==schema||!text(doc.name,120)||!doc.workflow) fail('Use the '+schema+' format and give the workflow a name.');
  if (doc.deadlineMode!==undefined&&!['none','optional'].includes(doc.deadlineMode)) fail('Choose a deadline mode of "none" or "optional".');
  if (doc.deadline&&!isScheduleDate(doc.deadline)) fail('Workflow deadline must use YYYY-MM-DD.');
  const {tasks,parallel=[],sections=[],reviewLoops=[],arrowNames=[]}=doc.workflow;
  if (!list(tasks,'workflow.tasks',120).length) fail(emptyWorkflowMessage);
  const ids=new Map();
  for (const task of tasks) {
    if (typeof task?.id!=='string'||!/^[a-z0-9][a-z0-9-]{0,63}$/.test(task?.id||'')||!text(task.title,80)||ids.has(task.id)) fail('Every task needs a unique ID and a title of up to 80 characters.');
    ids.set(task.id,task);
  }
  const parents=new Map();
  for (const task of tasks) {
    const after=list(task.after??[],'prerequisites for '+task.title);
    if (new Set(after).size!==after.length||after.some(id=>!ids.has(id))) fail('Check prerequisite IDs for '+task.title+'.');
    parents.set(task.id,after);
    if (['start','due'].some(field=>task[field]&&!isScheduleDate(task[field]))||
        task.start&&task.due&&task.start>task.due) fail('Check the dates for '+task.title+'.');
    for (const key of ['checklist','definitionOfDone']) {
      if (list(task[key]??[],key+' for '+task.title,40).some(entry=>!text(entry,160))) fail('Check '+key+' for '+task.title+'. Each line needs 1–160 characters.');
    }
  }
  const named=new Set();
  for(const arrow of list(arrowNames,'arrow names',800)){
    const key=arrow?.from+'/'+arrow?.to;
    if(!ids.has(arrow?.from)||!ids.has(arrow?.to)||!parents.get(arrow.to).includes(arrow.from)||!text(arrow.name,60)||named.has(key))fail('Arrow names must refer to existing dependencies and contain 1–60 characters.');
    named.add(key);
  }
  const ancestors=new Map();
  const visit=(id,path)=>{
    if (ancestors.has(id)) return ancestors.get(id);
    if (path.has(id)) fail('Dependencies contain a loop at '+ids.get(id).title+'. Use reviewLoops for repeats.');
    path.add(id);
    const all=new Set(parents.get(id));
    for (const parent of parents.get(id)) for (const prior of visit(parent,path)) all.add(prior);
    path.delete(id);
    ancestors.set(id,all);
    return all;
  };
  for (const id of ids.keys()) visit(id,new Set());
  const sectionOf=new Map();
  const groupOf=new Map();
  for (const [entries,label,assigned,minimum] of [[sections,'section',sectionOf,0],[parallel,'parallel group',groupOf,2]]) {
    for (const entry of list(entries,label+' list',120)) {
      if (!text(entry?.title,80)) fail('Name every '+label+'.');
      const members=list(entry.tasks,'tasks in '+entry.title);
      if (members.length<minimum) fail('Add at least two tasks to '+entry.title+'.');
      for (const id of members) {
        if (!ids.has(id)||assigned.has(id)) fail('Check task IDs in '+entry.title+'. Each task can belong to one '+label+'.');
        assigned.set(id,entry);
      }
      if (label==='parallel group'&&(new Set(members.map(id=>sectionOf.get(id))).size>1||
          members.some(id=>members.some(other=>ancestors.get(id).has(other))))) fail('Tasks in '+entry.title+' must be independent and share a section.');
    }
  }
  const loops=new Set();
  for (const loop of list(reviewLoops,'review loops',120)) {
    if (!ids.has(loop?.from)||!ids.has(loop?.to)||!Number.isInteger(loop.passes)||loop.passes<1||loop.passes>100||
        loop.from!==loop.to&&!ancestors.get(loop.from).has(loop.to)) fail('Review loops must lead back to an earlier task or the same task, with 1–100 passes.');
    if(loop.name!==undefined&&!text(loop.name,60))fail('Review loop names must contain 1–60 characters.');
    const key=loop.from+'/'+loop.to;
    if (loops.has(key)) fail('A review loop is repeated.');
    loops.add(key);
  }
  return doc;
}

export function downloadWorkflow(source,json=false) {
  const href=URL.createObjectURL(new Blob([source],{type:json?'application/json':'text/markdown;charset=utf-8'}));
  const link=document.createElement('a');
  link.href=href;
  link.download=json?'graviquest-workflow.json':'graviquest-workflow.md';
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(()=>URL.revokeObjectURL(href),1000);
}
