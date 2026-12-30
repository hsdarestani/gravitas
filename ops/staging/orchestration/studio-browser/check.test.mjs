import test from 'node:test';
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {release, releaseEvidence, live, hostCookie, job, done, reviewCredentials, contributorCredentials, checkMemberBinding} from './check.mjs';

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

test('browser acceptance accepts only pinned release tuples',()=>{
  assert.deepEqual(releaseEvidence({}),{
    pr:'912',revision:'d32892b3dffba0b22765ed07630efdbd4f0ba7cd',
    previous:'ad6ff2c8a4f6a09cfc0ab65d683d1b6bdb3d2784',
    ci:'52576413317',deployment:'52577534558',worker:'52578149998'
  });
  const next=releaseEvidence({
    STAGING_PR:'920',
    STAGING_REVISION:'1e8ff95dc78db88abacaa3532ee5958561f1a931',
    STAGING_PREVIOUS_SHA:'d32892b3dffba0b22765ed07630efdbd4f0ba7cd',
    STAGING_CI_RUN:'52634327914',
    STAGING_DEPLOYMENT_RUN:'52640000001',
    STAGING_WORKER_REBIND_RUN:'52640000002'
  });
  assert.equal(next.pr,'920');
  assert.equal(next.revision,'1e8ff95dc78db88abacaa3532ee5958561f1a931');
  assert.equal(next.deployment,'52640000001');
  assert.equal(next.worker,'52640000002');
  assert.throws(()=>releaseEvidence({STAGING_PR:'920'}));
  assert.throws(()=>releaseEvidence({STAGING_PR:'920',STAGING_REVISION:'d32892b3dffba0b22765ed07630efdbd4f0ba7cd'}));
  assert.throws(()=>releaseEvidence({STAGING_PR:'912',STAGING_CI_RUN:'52634327914'}));
  assert.throws(()=>releaseEvidence({STAGING_PR:'999'}));
});

test('idea-920 requires an isolated designated QA contributor identity',()=>{
  const credentials=contributorCredentials({
    STAGE_QA_CONTRIBUTOR_EMAIL:'workspace-staging-qa-contributor-idea@example.test',
    STAGE_QA_CONTRIBUTOR_PASSWORD:'contributor-test-password'
  });
  assert.equal(credentials.email,'workspace-staging-qa-contributor-idea@example.test');
  assert.throws(()=>contributorCredentials({
    STAGE_QA_CONTRIBUTOR_EMAIL:'sajjad@example.com',
    STAGE_QA_CONTRIBUTOR_PASSWORD:'contributor-test-password'
  }));
  assert.throws(()=>contributorCredentials({
    STAGE_QA_CONTRIBUTOR_EMAIL:'workspace-staging-qa-contributor-idea@example.test',
    STAGE_QA_CONTRIBUTOR_PASSWORD:''
  }));
});

test('authenticated browser runner has valid JavaScript syntax',()=>{
  const path=new URL('./run.mjs',import.meta.url).pathname;
  const result=spawnSync(process.execPath,['--check',path],{encoding:'utf8'});
  assert.equal(result.status,0,result.stderr||result.stdout||'run.mjs syntax check failed');
});

test('QA901 accepts the exact member alias and rejects lookalikes or mixed subjects',()=>{
  const credentials=part=>contributorCredentials({
    STAGE_QA_CONTRIBUTOR_EMAIL:'workspace-staging-qa-'+part+'@example.test',
    STAGE_QA_CONTRIBUTOR_PASSWORD:'isolated-test-value'
  });
  assert.ok(credentials('member'));
  for(const other of ['member-other','owner','admin','member+test','contributor'])
    assert.throws(()=>credentials(other));
  const actor={role:'member',id:7,qa_assignment_identity:true};
  checkMemberBinding(actor,7,'gravitas-u-7');
  assert.throws(()=>checkMemberBinding(actor,7,'gravitas-u-8'));
  assert.throws(()=>checkMemberBinding(actor,8,'gravitas-u-8'));
  assert.throws(()=>checkMemberBinding({...actor,role:'owner'},7,'gravitas-u-7'));
  assert.throws(()=>checkMemberBinding({...actor,qa_assignment_identity:false},7,'gravitas-u-7'));
});

test('932 requires its own CI and #920 predecessor with both fresh receipts',()=>{
  const env={STAGING_PR:'932',STAGING_DEPLOYMENT_RUN:'100',STAGING_WORKER_REBIND_RUN:'101'};
  const evidence=releaseEvidence(env);
  assert.equal(evidence.revision,'dd8acc9f277cf56b1cca9a356fa7151bff877dd8');
  assert.equal(evidence.previous,'1e8ff95dc78db88abacaa3532ee5958561f1a931');
  assert.equal(evidence.ci,'52701315859');
  assert.throws(()=>releaseEvidence({...env,STAGING_CI_RUN:'52634327914'}));
  assert.throws(()=>releaseEvidence({...env,STAGING_PREVIOUS_SHA:evidence.revision}));
  assert.throws(()=>releaseEvidence({...env,STAGING_DEPLOYMENT_RUN:''}));
});

test('939 requires its own CI and #932 predecessor with both fresh receipts',()=>{
  const env={STAGING_PR:'939',STAGING_DEPLOYMENT_RUN:'100',STAGING_WORKER_REBIND_RUN:'101'};
  const evidence=releaseEvidence(env);
  assert.equal(evidence.revision,'91cfd8904d4ab579751d7962e6379e6b3d1a6d91');
  assert.equal(evidence.previous,'dd8acc9f277cf56b1cca9a356fa7151bff877dd8');
  assert.equal(evidence.ci,'52792379510');
  assert.throws(()=>releaseEvidence({...env,STAGING_CI_RUN:'52701315859'}));
  assert.throws(()=>releaseEvidence({...env,STAGING_PREVIOUS_SHA:evidence.revision}));
  assert.throws(()=>releaseEvidence({...env,STAGING_DEPLOYMENT_RUN:''}));
});
