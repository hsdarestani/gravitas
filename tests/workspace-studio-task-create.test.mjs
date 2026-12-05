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
