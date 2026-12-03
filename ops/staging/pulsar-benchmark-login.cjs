// Use the protected, named staging owner through ordinary login; never log auth state.
const { request } = require('playwright');
const fs = require('node:fs');
const assert = require('node:assert/strict');
const origin = 'https://staging.graviquest.com';
(async () => {
  const api = await request.newContext({baseURL:origin,extraHTTPHeaders:{Origin:origin,Referer:origin+'/login'},ignoreHTTPSErrors:false});
  try {
    assert.ok((await api.get('/api/auth/csrf/',{maxRedirects:0})).ok(),'CSRF initialization failed');
    const before = await api.storageState();
    const csrf = before.cookies.find(x=>x.name==='gravitas_staging_csrftoken');
    assert.ok(csrf,'Staging CSRF cookie missing');
    const response = await api.post('/api/auth/login/',{maxRedirects:0,headers:{'X-CSRFToken':csrf.value},data:{email:process.env.STAGE_OWNER_EMAIL,password:process.env.STAGE_OWNER_PASSWORD,keep:false}});
    assert.ok(response.ok() && (await response.json()).ok,'Named staging owner login failed');
    const revision = await api.get('/api/staging/release/',{maxRedirects:0});
    assert.ok(revision.ok(),'Staging release endpoint denied');
    assert.equal((await revision.json()).revision,'12f89a0b3c2a74bfa628edb4ad83650f20d6799f','Unexpected active staging revision');
    const state = await api.storageState();
    assert.ok(state.cookies.some(x=>x.name==='gravitas_staging_sessionid'&&x.secure&&x.domain==='staging.graviquest.com'),'Staging-scoped session missing');
    fs.writeFileSync(process.env.BRAIN_MAP_STORAGE_STATE,JSON.stringify(state),{mode:0o600,flag:'wx'});
    console.log('BENCH_OWNER_SESSION=verified');
  } finally {await api.dispose();}
})().catch(error=>{console.error('Owner login or revision check failed:',error.message);process.exitCode=1;});
