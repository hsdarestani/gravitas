import test from 'node:test';
import assert from 'node:assert/strict';
import {allowed,identified,anonymous,destination} from './sso.mjs';

test('route policy restricts requests to read-only Staging origins',()=>{
  for(const host of ['staging','forum-staging']) {
    const url='https://'+host+'.graviquest.com/';
    assert.ok(allowed(url,'GET'));
    assert.ok(!allowed(url,'POST'));
  }
  for(const url of ['https://graviquest.com/','https://forum.graviquest.com/',
    'https://staging.graviquest.com.example.org/','http://staging.graviquest.com/',
    'https://other@staging.graviquest.com/']) assert.ok(!allowed(url,'GET'));
});

test('both service subjects must match the authenticated Core actor',()=>{
  for(const [kind,body] of [['forum',{current_user:{username:'gq_4'}}],
      ['cloud',{ocs:{meta:{status:'ok'},data:{id:'gravitas-u-4'}}}]]) {
    assert.ok(identified(kind,200,body,4));
    assert.ok(!identified(kind,200,body,5));
    assert.ok(!identified(kind,401,body,4));
    assert.ok(!anonymous(kind,200,body));
  }
});

test('an error page or absent data is never proof of logout',()=>{
  for(const k of ['forum','cloud']) for(const status of [200,302,401,403,502]) {
    assert.ok(!anonymous(k,status,{}));
    assert.ok(!anonymous(k,status,null));
  }
  assert.ok(anonymous('forum',200,{current_user:null}));
  assert.ok(!anonymous('forum',503,{current_user:null}));
  const fail={ocs:{meta:{status:'failure',statuscode:997},data:[]}};
  assert.ok(anonymous('cloud',401,fail));
  assert.ok(!anonymous('cloud',503,fail));
  assert.ok(!anonymous('cloud',401,{ocs:{...fail.ocs,data:{id:'gravitas-u-4'}}}));
});

test('logout probes use the existing jar and never follow a redirect',async()=>{
  const {checkSignedOut}=await import('./sso.mjs');
  const probes=[];
  const ctx={request:{get:async(url,options)=>{
    assert.equal(options.maxRedirects,0);
    assert.ok(!options.headers.requesttoken);
    probes.push(new URL(url).hostname);
    const forum=url.includes('forum-staging');
    return {headers:()=>({'content-type':'application/json'}),status:()=>forum?200:401,
      json:async()=>forum?{current_user:null}:{ocs:{meta:{status:'failure',statuscode:401}}},
      dispose:async()=>{}};
  }}};
  await checkSignedOut(ctx,['forum','cloud'],()=>{});
  assert.deepEqual(probes,['forum-staging.graviquest.com','staging.graviquest.com']);
});

test('redirect evidence classifies login without leaking the query',()=>{
  const base='https://staging.graviquest.com';
  assert.equal(destination('forum',base+'/login?forum_email_verification=required&extra=private'),'verification required');
  assert.equal(destination('forum',base+'/login?continue=forum'),'returned to login');
  assert.equal(destination('cloud',base+'/nextcloud/apps/dashboard/'),'expected');
  assert.equal(destination('cloud','https://cloud.graviquest.com/nextcloud/apps/files/'),'unexpected destination');
});

test('never claim that an unauthenticated service logged out',async()=>{
  const {checkSignedOut}=await import('./sso.mjs');
  const called=[];
  await checkSignedOut({request:{get:async()=>called.push(true)}},[],()=>{});
  assert.equal(called.length,0);
});
