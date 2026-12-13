import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';

const source = fs.readFileSync(new URL('../assets/workspace-v2/studio-api.js', import.meta.url), 'utf8');
const moduleUrl = 'data:text/javascript;base64,' + Buffer.from(source).toString('base64');
const json = (body, status=200) => new Response(JSON.stringify(body), {status});
const payload = {title:'QA task', client_create_id:'fixed-create-key', checklist:['One','Two']};

test('create acknowledges only a valid saved task ID and preserves the same retry key', async () => {
  const {workspaceApi} = await import(moduleUrl+'#replay');
  const writes = [];
  globalThis.fetch = async (path, options) => {
    if (path.endsWith('/csrf/')) return json({csrf_token:'test'});
    writes.push(JSON.parse(options.body));
    if (writes.length===1) throw new TypeError('Failed to fetch');
    return json({ok:true,id:42,replayed:true});
  };
  await assert.rejects(workspaceApi.create(payload), error => error.code==='request_unconfirmed' && /without duplicates/.test(error.message));
  assert.equal((await workspaceApi.create(payload)).id,42);
  assert.deepEqual(writes,[payload,payload]);
});

test('proxy HTML and incomplete JSON never acknowledge task creation', async () => {
  const {workspaceApi} = await import(moduleUrl+'#proxy');
  const replies = [new Response('<html>Gateway error</html>', {status:504}),
    new Response('<html>Unexpected login</html>'), json({ok:true}), json({ok:true,id:19},201)];
  globalThis.fetch = async path => path.endsWith('/csrf/') ? json({csrf_token:'test'}) : replies.shift();
  for (let attempt=0;attempt<3;attempt++) {
    await assert.rejects(workspaceApi.create(payload), error => error.code==='request_unconfirmed');
  }
  assert.equal((await workspaceApi.create(payload)).id,19);
});

test('validation and changed retry content give actionable errors without silent replay', async () => {
  const {workspaceApi} = await import(moduleUrl+'#validation');
  let count=0;
  globalThis.fetch = async path => path.endsWith('/csrf/') ? json({csrf_token:'test'}) :
    (++count===1 ? json({ok:false,error:'invalid_checklist'},400) : json({ok:false,error:'creation_request_payload_mismatch'},409));
  await assert.rejects(workspaceApi.create(payload), error => error.status===400 && /checklist/.test(error.message));
  await assert.rejects(workspaceApi.create(payload), error => error.status===409 && /original task was already saved/.test(error.message));
  assert.equal(count,2);
});


import { insertConfirmedTask, updateConfirmedTask, applyConfirmedWorkArea, applyConfirmedChecklistItem } from '../assets/workspace-v2/studio-data.js';
import { clearConfirmedNoteDraft, studioWrites } from '../assets/workspace-v2/studio-writes.js';

test('confirmed task appears locally without waiting for a full state reload', () => {
  const state={actor:'7',tasks:[],projects:[{id:'12',frames:[],groups:[],edges:[],layoutArrows:[]}]};
  const row={id:42,project_id:12,title:'Saved task',owner_id:7,status:'ready',priority:'p2',
    definition_of_done:'Checked',private:false,can_edit:true,can_comment:true,predecessor_ids:[]};
  assert.equal(insertConfirmedTask(state,{id:42}),false);
  assert.equal(insertConfirmedTask(state,{id:41,task:row}),false);
  assert.equal(insertConfirmedTask(state,{id:42,task:{...row,project_id:99}}),false);
  assert.equal(insertConfirmedTask(state,{id:42,task:{...row,predecessor_ids:[10]}}),false);
  assert.equal(state.tasks.length,0);
  assert.equal(insertConfirmedTask(state,{ok:true,id:42,task:row}),true);
  assert.equal(state.tasks[0].id,'42');
  assert.equal(state.tasks[0].title,'Saved task');
  assert.equal(state.tasks[0].status,'backlog');
  assert.equal(state.tasks[0].viewerId,'7');
  assert.equal(insertConfirmedTask(state,{ok:true,id:42,task:row}),false);
  assert.equal(state.tasks.length,1);
});

test('confirmed edits retain local placement and reject records outside the current task', () => {
  const task = {id:'42',project:'12',title:'Original',x:200,y:300,predecessorIds:[],checklist:['Retained']};
  const state = {actor:'7',tasks:[task]};
  const row = {id:42,project_id:12,title:'Revised',owner_id:7,status:'ready',priority:'p2',
    updated_at:'new-revision',predecessor_ids:[]};
  assert.equal(updateConfirmedTask(state,{id:42,task:{...row,project_id:99}}),false);
  assert.equal(updateConfirmedTask(state,{id:42,task:row}),true);
  assert.deepEqual([task.title,task.updatedAt,task.x,task.y,task.checklist],
    ['Revised','new-revision',200,300,['Retained']]);
});

test('metadata receipts confirm linked task owners without replacing graph or schedule state', () => {
  const task = {id:'42',project:'12',title:'Original',owners:['7'],x:200,y:300,
    parentId:'19',predecessorIds:['18'],blockedByDependency:true,
    startDate:'2026-12-01',dueDate:'2026-12-20',workflowState:'review',checklist:['Retained']};
  const state = {actor:'7',tasks:[task]};
  const row = {id:42,project_id:12,title:'Revised',owner_id:8,contributor_ids:[9],status:'ready',
    priority:'p2',duration_days:5,updated_at:'committed',can_edit:true};
  assert.equal(updateConfirmedTask(state,{id:42,task_projection:'metadata',task:row}),true);
  assert.deepEqual([task.owners,task.collaboratorIds,task.title,task.updatedAt,task.durationDays],
    [['8'],['9'],'Revised','committed',5]);
  assert.deepEqual([task.parentId,task.predecessorIds,task.blockedByDependency,task.x,task.y,
    task.startDate,task.dueDate,task.workflowState,task.checklist],
    ['19',['18'],true,200,300,'2026-12-01','2026-12-20','review',['Retained']]);
});

test('unrelated task writes overlap and stale full-state responses cannot overwrite a newer write', async () => {
  const reads = [];
  const applied = [];
  const writes = studioWrites(() => new Promise(resolve => reads.push(resolve)), state => applied.push(state));
  const finishA = writes.begin('task:42');
  assert.equal(writes.begin('task:42'),null);
  const finishB = writes.begin('task:43');
  assert.ok(finishB);
  assert.equal(writes.begin(null),null);
  finishA();
  finishB();

  const refresh = writes.refresh();
  assert.equal(reads.length,1);
  const finishLater = writes.begin('task:42');
  finishA();
  assert.equal(writes.begin('task:42'),null);
  assert.equal(writes.refresh(),refresh);
  reads[0]('stale');
  finishLater();
  await Promise.resolve();
  reads[1]('current');
  await refresh;
  assert.deepEqual(applied,['current']);
});

test('Work Area saves accept only the matching committed record and preserve errors', async () => {
  const {workspaceApi} = await import(moduleUrl+'#areas');
  const area={id:42,key:'studio-testing',name:'Updated',owner_id:null,updated_at:'2026-12-08T10:00:00+00:00'};
  const replies=[json({ok:true,id:99,area:{...area,id:99}}),
    json({ok:false,error:'work_area_changed_elsewhere'},409), json({ok:true,id:42,area})];
  globalThis.fetch=async (path,options)=>{
    if (path.endsWith('/csrf/')) return json({csrf_token:'test'});
    assert.equal(path,'/api/workspace-v2/areas/42/');
    assert.equal(options.method,'PATCH');
    assert.ok(options.signal);
    return replies.shift();
  };
  const fields={action:'area',title:'Updated',owner_id:null,expected_updated_at:'original-revision'};
  await assert.rejects(workspaceApi.area('area-42',fields), {code:'request_unconfirmed'});
  await assert.rejects(workspaceApi.area('area-42',fields), /Someone edited this work area/);
  const state=[{id:'core'}];
  applyConfirmedWorkArea(state,(await workspaceApi.area('area-42',fields)).area);
  applyConfirmedWorkArea(state,area);
  assert.deepEqual(state,[{id:'area-42',title:'Updated',lead:'',icon:'layout',updatedAt:area.updated_at},{id:'core'}]);
});

test('project note retries send the same client ID and require a committed note', async () => {
  const {workspaceApi} = await import(moduleUrl+'#project-notes');
  const writes = [];
  globalThis.fetch = async (path,options) => {
    if (path.endsWith('/csrf/')) return json({csrf_token:'test'});
    assert.equal(path,'/api/workspace-v2/projects/42/notes/');
    writes.push(JSON.parse(options.body));
    if (writes.length===1) return json({ok:true,id:31});
    return json({ok:true,id:31,note:{id:'31',body:'QA reply'},canonical_sync:'pending'});
  };
  const flow = {id:'42'};
  await assert.rejects(workspaceApi.projectNote(flow,'QA reply','4','test-retry-id'), {code:'request_unconfirmed'});
  const committed = await workspaceApi.projectNote(flow,'QA reply','4','test-retry-id');
  assert.equal(committed.canonical_sync,'pending');
  assert.deepEqual(writes, Array(2).fill({body:'QA reply',parent_id:4,client_id:'test-retry-id'}));
});

import { notebookSaves } from '../assets/workspace-v2/notebook-saves.js';

test('notebook drafts survive a failed save and retry with the committed revision', async () => {
  const calls = [];
  let failed, saved;
  const failedOnce = new Promise(resolve=>{failed=resolve;});
  const savedAfterRetry = new Promise(resolve=>{saved=resolve;});
  const writes = notebookSaves(async payload=>{
    calls.push(structuredClone(payload));
    if (calls.length===1) throw Error('Network failed');
    return {revision:8};
  },(_key,draft)=>{
    if (draft?.error) failed();
    if (!draft) saved();
  },0);
  const draft={revision:7,blocks:[{id:'one',type:'text',text:'Keep my draft'}]};
  writes.queue('actor/day',draft,{date:'2026-12-08'});
  await failedOnce;
  assert.equal(writes.drafts.get('actor/day').report.blocks[0].text,'Keep my draft');
  assert.equal(draft.revision,7);
  writes.retry('actor/day');
  await savedAfterRetry;
  assert.deepEqual(calls[0],calls[1]);
  assert.equal(draft.revision,8);
  assert.equal(writes.drafts.size,0);
});

test('edits made during a notebook save use the returned revision and latest text', async () => {
  const calls=[];
  let started, completeFirst, saved;
  const firstStarted=new Promise(resolve=>{started=resolve;});
  const firstReply=new Promise(resolve=>{completeFirst=resolve;});
  const complete=new Promise(resolve=>{saved=resolve;});
  const writes=notebookSaves(async payload=>{
    calls.push(structuredClone(payload));
    if (calls.length===1) {
      started();
      return firstReply;
    }
    return {revision:2};
  },(_key,draft)=>{if (!draft) saved();},0);
  const report={revision:0,blocks:[{id:'one',type:'note',text:'First'}]};
  const descriptor={project_id:49};
  writes.queue('project:49',report,descriptor);
  await firstStarted;
  report.blocks[0].text='Second';
  writes.queue('project:49',report,descriptor);
  completeFirst({revision:1});
  await complete;
  assert.deepEqual(calls.map(call=>[call.revision,call.blocks[0].text]),[[0,'First'],[1,'Second']]);
});

test('notebook confirmation invalidates an older Workspace read already in flight', async () => {
  const reads=[], applied=[];
  const gate=studioWrites(()=>new Promise(resolve=>reads.push(resolve)),value=>applied.push(value));
  const refresh=gate.refresh();
  gate.invalidate();
  reads[0]('notebook before confirmed save');
  await Promise.resolve();
  reads[1]('notebook after confirmed save');
  await refresh;
  assert.deepEqual(applied,['notebook after confirmed save']);
});

test('native upload confirms the exact path and folder 404 explains caller access', async () => {
  const {workspaceApi} = await import(moduleUrl+'#native-receipt');
  const {File} = await import('node:buffer');
  const paths = [];
  const file = new File(['fixture'], 'sample.txt', {type:'text/plain'});
  globalThis.fetch = async (path, options) => {
    if (path.endsWith('/csrf/')) return json({csrf_token:'test'});
    paths.push(path);
    if (options.method==='GET') return json({ok:false,error:'native_folder_unavailable'},404);
    assert.equal(options.body.get('action'),'upload');
    assert.equal(options.body.get('path'),'02_Working/sample.txt');
    return json({ok:true,path:paths.length===1?'unexpected.txt':'02_Working/sample.txt'});
  };
  await assert.rejects(workspaceApi.projectUpload(27,'02_Working',file), error => error.code==='request_unconfirmed');
  assert.deepEqual(await workspaceApi.projectUpload(27,'02_Working',file),{ok:true,path:'02_Working/sample.txt'});
  await assert.rejects(workspaceApi.projectFiles(27,'02_Working'), error => error.status===404 && /for your account/.test(error.message));
  assert.deepEqual(paths,['/api/platform/projects/27/structure/?receipt=1',
    '/api/platform/projects/27/structure/?receipt=1','/api/platform/projects/27/structure/?path=02_Working']);
});


test('checklist confirmation updates only the item acknowledged by the server', () => {
  const task = {checklist:[{id:'4',label:'Original',done:false},{id:'5',label:'Other item',done:false}]};
  const receipt = {ok:true,item:{id:4,title:'Checked',is_completed:true}};
  assert.equal(applyConfirmedChecklistItem(task,'5',receipt),false);
  assert.equal(applyConfirmedChecklistItem(task,'4',{ok:true,item:{id:4,title:'Checked'}}),false);
  assert.equal(task.checklist[0].done,false);
  assert.equal(applyConfirmedChecklistItem(task,'4',receipt),true);
  assert.deepEqual(task.checklist,[{id:'4',label:'Checked',done:true},{id:'5',label:'Other item',done:false}]);
});


test('note confirmation preserves text typed after the submitted draft', () => {
  const drafts = new Map([['task', 'New draft'], ['project', ' Submitted reply ']]);
  assert.equal(clearConfirmedNoteDraft(drafts,'task','Original submission'),false);
  assert.equal(drafts.get('task'),'New draft');
  assert.equal(clearConfirmedNoteDraft(drafts,'project','Submitted reply'),true);
  assert.equal(drafts.has('project'),false);
});
