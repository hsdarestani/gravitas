import test from 'node:test';
import assert from 'node:assert/strict';
import {release, live, hostCookie, job, done} from './check.mjs';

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
