import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const source=readFileSync(new URL('../assets/workspace-v2/bank-receipts.js',import.meta.url));
const {syncResult}=await import('data:text/javascript;base64,'+source.toString('base64'));
const pause=async()=>{};
test('waits for the correct outbox job and stops on confirmation',async()=>{
  let reads=0;
  assert.equal(await syncResult({outbox_id:'one'},async ids=>{
    assert.deepEqual(ids,['one']);
    return {pending:++reads<3?1:0,failed:0};
  },pause),'complete');
  assert.equal(reads,3);
});
test('failed or delayed delivery never claims completion or resubmits',async()=>{
  const result={outbox_ids:['first','second']};
  assert.equal(await syncResult(result,async()=>({pending:0,failed:1}),pause),'failed');
  assert.equal(await syncResult(result,async()=>{throw new Error('timeout');},pause),'unknown');
  let reads=0;
  assert.equal(await syncResult(result,async()=>{reads++;return {pending:1,failed:0};},pause),'pending');
  assert.equal(reads,5);
});
test('sync now only revisits unfinished batches and keeps earlier failures',async()=>{
  const counts=[];
  const result=await syncResult({outbox_ids:Array.from({length:33},(_,i)=>i)},async ids=>{
    counts.push(ids.length);
    return {pending:counts.length===2?1:0,failed:counts.length===1?1:0};
  },pause);
  assert.deepEqual(counts,[32,1,1]);
  assert.equal(result,'failed');
});
