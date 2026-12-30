import assert from 'node:assert/strict';

// Only a workflow just created in this browser may be replaced.
export async function verifyImport(page, base, suffix, receipt) {
  assert(['http://127.0.0.1:4173','https://staging.graviquest.com'].includes(base));
  const name='GQ QA Studio '+suffix;
  const api=base+'/api/workspace-v2/';
  const get=async path=>{
    const response=await page.request.get(api+path,{maxRedirects:0});
    assert.equal(response.status(),200);
    return response.json();
  };
  const doc={schema:'graviquest.workflow/v2',name,description:'Isolated import acceptance',workflow:{
    tasks:[{id:'plan',title:'QA Plan',checklist:['Keep history']},{id:'old',title:'QA Archive',after:['plan']}],
    sections:[],parallel:[],arrowNames:[]
  }};
  const form=page.locator('#workflow-md-form');
  const submit=form.locator('button[type=submit]');
  const open=async(target)=>{
    await page.goto(base+'/workspace/core/studio#page=templates');
    await page.locator('[data-action=workflow-md-import]').click();
    if (target) {
      await form.locator('[name=mode]').selectOption('replace');
      await form.locator('[name=target]').selectOption(String(target));
    }
    await form.locator('textarea[name=source]').fill(JSON.stringify(doc));
  };
  const save=async action=>{
    await receipt();
    const response=page.waitForResponse(r=>r.url()===api+'templates/' &&
      r.request().method()==='POST' && r.request().postDataJSON().action===action);
    await submit.click();
    const r=await response;
    assert.equal(r.status(),action==='import_workflow'?201:200);
    await form.waitFor({state:'hidden'});
    return r.json();
  };
  await receipt();
  const before=await get('state/');
  assert(['admin','owner'].includes(before.actor.role));
  assert(!before.projects.some(p=>p.title===name));
  await open();
  assert.equal(await form.locator('[name=mode]').inputValue(),'create');
  const area=before.areas.find(a=>/\bqa\b/i.test(a.name)) || before.areas[0];
  assert(area);
  await form.locator('[name=area]').selectOption('area-'+area.id);
  const {id}=await save('import_workflow');
  assert(Number.isSafeInteger(id) && !before.projects.some(p=>p.id===id));
  const state=await get('state/');
  assert(state.projects.some(p=>p.id===id && p.title===name && p.owner_id===state.actor.id));
  const tasks=state.tasks.filter(t=>t.project_id===id);
  assert.equal(tasks.length,2);
  const plan=tasks.find(t=>t.title==='QA Plan');
  const old=tasks.find(t=>t.title==='QA Archive');
  assert(plan && old);
  const details='tasks/'+plan.id+'/details/';
  const csrf=(await page.context().cookies(base)).find(c=>c.name==='csrftoken'||c.name==='gravitas_staging_csrftoken');
  assert(csrf);
  const note=await page.request.post(api+'tasks/'+plan.id+'/comments/',{
    headers:{'X-CSRFToken':csrf.value,Origin:base,Referer:base+'/workspace/core/studio'},
    data:{body:'QA history before replacement'},maxRedirects:0
  });
  assert.equal(note.status(),201);
  const comment=(await note.json()).comment.id;
  const history=await get(details);
  assert(history.comments.some(c=>c.id===comment));
  assert.equal(history.checklist.length,1);
  doc.workflow.tasks=[{id:'plan',title:'QA Plan revised',checklist:['Keep history','Second review']},
    {id:'new',title:'QA Launch',after:['plan']}];
  await open(id);
  assert.equal(await form.locator('[name=target]').inputValue(),String(id));
  await form.locator('[data-workflow-replacement-preview]').getByText('QA Archive',{exact:true}).waitFor();
  assert(await submit.isDisabled());
  await form.locator('input[name=confirm]').check();
  assert(await submit.isEnabled());
  page.once('dialog',d=>d.type()==='confirm' && d.message().startsWith('Replace this workflow in place?')?d.accept():d.dismiss());
  const result=await save('replace_workflow');
  assert.equal(result.project_id,id);
  assert.deepEqual(result.archived,[old.id]);
  assert.equal(result.added.length,1);
  await page.reload();
  await page.locator('#app > aside.sidebar').waitFor({state:'attached'});
  const after=await get('state/');
  assert.deepEqual(after.projects.filter(p=>p.title===name).map(p=>p.id),[id]);
  const keep=after.tasks.find(t=>t.id===plan.id && t.project_id===id);
  assert.equal(keep.title,'QA Plan revised');
  assert.equal(keep.status,plan.status);
  assert.equal(keep.owner_id,plan.owner_id);
  assert(after.tasks.some(t=>t.id===result.added[0] && t.project_id===id && t.title==='QA Launch'));
  const saved=await get(details);
  assert(saved.comments.some(c=>c.id===comment));
  assert(saved.checklist.some(c=>c.id===history.checklist[0].id && c.title==='Keep history'));
  await receipt();
  console.log(JSON.stringify({width:page.viewportSize().width,project:id,comment,retained:plan.id,archived:old.id,added:result.added[0],checklist:history.checklist[0].id}));
}
