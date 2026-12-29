import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const source=readFileSync(new URL('../assets/workspace-v2/bank-detail-watch.js',import.meta.url));
const {watchDetail,changed,syncLabel}=await import('data:text/javascript;base64,'+source.toString('base64'));
const sync={revision:'1',sharedId:'card1',status:'synced',lastSyncedAt:'t1',lastError:''};
const stamp={ok:true,...sync,locked:false};
function fixture(options={}) {
  const timers=new Map();
  let n=0;
  const doc=new EventTarget();
  const clock={setTimeout(fn,ms){timers.set(++n,{fn,ms});return n;},clearTimeout(k){timers.delete(k);}};
  const calls=[];
  const stop=watchDetail({active:()=>true,busy:()=>false,read:async()=>stamp,
    refresh:async()=>calls.push('refresh'),apply:()=>calls.push('apply'),sync,doc,clock,...options});
  return {calls,stop,doc,timers,visible(flag){doc.hidden=!flag;doc.dispatchEvent(new Event('visibilitychange'));},
    tick(){assert.equal(timers.size,1);const [id,{fn}]=[...timers][0];timers.delete(id);return fn();}};
}
test('only a new stamp on the same display or a removal requires reconciliation',()=>{
  assert.equal(changed(sync,stamp),false);
  assert.equal(changed(sync,{...stamp,sharedId:'other',revision:'2'}),false);
  for (const diff of [{revision:'2'},{status:'conflict'},{lastSyncedAt:'t2'},{locked:true},{removed:true}])
    assert.equal(changed(sync,{...stamp,...diff}),true);
});
test('idle reads back off and pause while hidden, then reconcile once',async()=>{
  let reads=0;
  const f=fixture({read:async()=>++reads>4?{...stamp,revision:'2'}:stamp});
  for (const ms of [4000,8000,16000,20000]) {
    assert.equal([...f.timers.values()][0].ms,ms);
    await f.tick();
  }
  f.visible(false);assert.equal(f.timers.size,0);
  f.visible(true);await f.tick();
  assert.deepEqual(f.calls,['refresh','apply']);assert.equal(f.timers.size,0);
});
test('a late read or refresh cannot overwrite the next dialog, a write or an edit',async()=>{
  for (const phase of ['read','refresh','busy']) {
    let active=true,busy=false;
    const f=fixture({active:()=>active,busy:()=>busy,read:async()=>{
      if (phase==='read') active=false;
      if (phase==='busy') busy=true;
      return {...stamp,status:'pending'};
    },refresh:async()=>{active=false;}});
    await f.tick();assert.deepEqual(f.calls,[]);f.stop();assert.equal(f.timers.size,0);
  }
});
test('no overlapping polls or automatic resubmission during transient failures',async()=>{
  let finish;
  const f=fixture({read:()=>new Promise((_,reject)=>{finish=reject;})});
  const pending=f.tick();
  f.visible(false);f.visible(true);assert.equal(f.timers.size,0);
  finish(Error('timeout'));await pending;
  assert.equal([...f.timers.values()][0].ms,8000);assert.deepEqual(f.calls,[]);
  f.stop();f.visible(true);assert.equal(f.timers.size,0);
});
test('locked notes distinguish automatic retry from terminal failure',()=>{
  for(const status of ['offline','pending']) assert.match(syncLabel({status,lastError:'notes_http_423'}),/Retrying automatically/);
  assert.match(syncLabel({status:'failed',lastError:'notes_http_423'}),/then retry/);
  assert.equal(syncLabel(sync,'Synced'),'Synced');
});
