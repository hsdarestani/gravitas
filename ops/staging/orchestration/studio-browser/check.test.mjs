import test from 'node:test';
import assert from 'node:assert/strict';
import {release, live, hostCookie, job, done, reviewCredentials} from './check.mjs';

test('require every receipt field including deployment, PR and live revision', () => {
  live(release);
  for (const key of Object.keys(release)) {
    assert.throws(() => live({...release,[key]:'unrelated'}));
    assert.throws(() => live({...release,[key]:undefined}));
  }
});
test('Staging session must be unique, secure and host-only', () => {
  const c={name:'gravitas_staging_sessionid',value:'dummy',domain:'staging.graviquest.com',secure:true};
  assert.equal(hostCookie([c],'sessionid'),'dummy');
  for (const bad of [[],[c,c],[{...c,secure:false}],[{...c,domain:'.graviquest.com'}],
    [{...c,domain:'.staging.graviquest.com'}],[{...c,name:'sessionid'}]])
    assert.throws(() => hostCookie(bad,'sessionid'));
});
test('a queued, failed, malformed or bulk operation cannot pass as a completed job', () => {
  const id='aa000000-abcd-abcd-abcd-000000000001';
  const ok={ok:true,queued:1,outbox_ids:[id]};
  assert.equal(job(ok),id);
  for (const bad of [{...ok,queued:0},{...ok,outbox_ids:[id,id]},{...ok,outbox_ids:['bad']},{}])
    assert.throws(() => job(bad));
  const settled={ok:true,pending:0,failed:0};
  assert.equal(done({...settled,pending:1}),false);
  assert.equal(done(settled),true);
  for (const bad of [{},{...settled,failed:1},{...settled,ok:false},{...settled,pending:'0'}])
    assert.throws(() => done(bad));
});

import {allowCard, needsRetry} from './check.mjs';

test('only the unchanged QA revision and its actor-scoped 423 receipt qualify',()=>{
  const thread={id:'5',title:'GQ QA 901'};
  const card={id:'3',thread:'5',title:'GQ QA 901 listener',kind:'note',author:7,
    sync:{revision:'original',sharedId:'qa',nativeFileId:44,status:'failed',lastError:'notes_http_423'}};
  const failed={ok:true,failed:1,pending:0};
  assert.equal(allowCard(card,thread,7,card),card);
  assert.equal(needsRetry(card,failed),true);
  for(const delta of [{id:'4'},{title:'other'},{author:8},{body:'changed'},
    {sync:{...card.sync,revision:'changed'}},{sync:{...card.sync,conflictId:'open'}}])
    assert.throws(()=>allowCard({...card,...delta},thread,7,card));
  for(const delta of [{pending:1},{failed:0},{ok:false}])
    assert.throws(()=>needsRetry(card,{...failed,...delta}));
  assert.throws(()=>needsRetry({sync:{...card.sync,lastError:'other'}},failed));
  const settled={sync:{status:'synced',lastError:''}};
  assert.equal(needsRetry(settled,{...failed,failed:0}),false);
  assert.throws(()=>needsRetry(settled,failed));
});

test('review-81 uses only the explicitly designated QA owner credentials',()=>{
  const env={
    STAGE_OWNER_EMAIL:'workspace-staging-owner@example.test',
    STAGE_OWNER_PASSWORD:'read-only-test-password',
    STAGE_QA_OWNER_EMAIL:'workspace-staging-qa-report@example.test',
    STAGE_QA_OWNER_PASSWORD:'review-test-password'
  };
  assert.equal(reviewCredentials(env,false).email,env.STAGE_OWNER_EMAIL);
  assert.equal(reviewCredentials(env,true).email,env.STAGE_QA_OWNER_EMAIL);
  assert.throws(()=>reviewCredentials({...env,STAGE_QA_OWNER_EMAIL:env.STAGE_OWNER_EMAIL},true));
  assert.throws(()=>reviewCredentials({...env,STAGE_QA_OWNER_EMAIL:''},true));
  assert.throws(()=>reviewCredentials({...env,STAGE_QA_OWNER_PASSWORD:''},true));
});
