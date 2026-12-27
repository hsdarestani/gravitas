import assert from 'node:assert/strict';
import test from 'node:test';
import { inspectPrior } from './forum-prior-qa.mjs';
const forum = 'https://forum-staging.graviquest.com';
const row = { id:22, mine:true, parent_id:null, discourse_url:forum+'/t/42/1',
  body:'QA mobile run 52083204156 | Which evidence distinguishes source-checking from citation formatting?' };
const post = { id:75, topic_id:42, post_number:1, username:'gq_6', reply_count:0,
  cooked:row.body+' <a href="https://staging.graviquest.com/topic-answer-that-looked-right?annotation=22#essay-1">source</a>' };
const topic = p => ({ id:42, posts_count:1, post_stream:{stream:[75],posts:[p]} });
test('prior QA withdrawal requires reciprocal owner and source proof',async()=>{
  const result = await inspectPrior([row],async url=>{
    assert.equal(url,forum+'/t/42.json');
    return topic(post);
  },{});
  assert.equal(result.id,42);
  for(const delta of [{username:'other'},{reply_count:1},{topic_id:1},{cooked:row.body},{post_number:2}])
    await assert.rejects(inspectPrior([row],async()=>topic({...post,...delta}),{}));
});
test('unsafe or ambiguous rows cannot initiate native reads',async()=>{
  let reads=0;
  for(const rows of [[row,row],[row,{parent_id:22}],...[{mine:false},{body:'other'},
    {discourse_url:forum+'/t/1/1'},{discourse_url:'https://other.invalid/t/42/1'}].map(d=>[{...row,...d}])])
    await assert.rejects(inspectPrior(rows,async()=>{reads++;},{}));
  assert.equal(reads,0);
});
test('absent website row never authorizes withdrawal',async()=>{
  const audit={};
  assert.equal(await inspectPrior([],async url=>{
    assert(url.startsWith(forum+'/search.json?'));
    return {posts:[{username:'gq_6',topic_id:42}]};
  },audit),undefined);
  assert.equal(audit.searchMatches,1);
});
