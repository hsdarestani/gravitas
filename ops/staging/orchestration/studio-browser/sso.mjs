// Only a fresh protected runner context. Never touch the operator's browser session.
import {setTimeout as delay} from 'node:timers/promises';
import {origin,root,check} from './check.mjs';

const forum='https://forum-staging.graviquest.com';
const cloudUser=origin+'/nextcloud/ocs/v2.php/cloud/user?format=json';
const forumUser=forum+'/session/current.json';

export function allowed(url,method) {
  const u=new URL(url);
  return [origin,forum].includes(u.origin) && !u.username && !u.password &&
    ['GET','HEAD'].includes(method);
}

export function identified(kind,status,body,id) {
  if(status!==200 || !Number.isSafeInteger(id) || id<1) return false;
  if(kind==='forum') return body?.current_user?.username==='gq_'+id;
  return kind==='cloud' && body?.ocs?.meta?.status==='ok' &&
    body.ocs.data?.id==='gravitas-u-'+id;
}

export function anonymous(kind,status,body) {
  // Reject proxy errors, redirects, incomplete JSON and generic 403s.
  if(kind==='forum') return status===200 && body?.current_user===null;
  return kind==='cloud' && [200,401].includes(status) &&
    body?.ocs?.meta?.status==='failure' && [401,997].includes(Number(body.ocs.meta.statuscode)) &&
    !body.ocs.data?.id;
}

async function current(ctx,kind,predicate,id,token) {
  const r=await ctx.request.get(kind==='forum'?forumUser:cloudUser,{
    timeout:10000,maxRedirects:0,headers:{Accept:'application/json','OCS-APIRequest':'true',...(token?{requesttoken:token}:{})}
  });
  try {
    if(!r.headers()['content-type']?.includes('application/json')) return false;
    return predicate(kind,r.status(),await r.json(),id);
  } finally {await r.dispose()}
}

export async function checkServices(ctx,page,id,step) {
  await ctx.route('**/*',route=>{
    const req=route.request();
    return allowed(req.url(),req.method())?route.continue():route.abort();
  });
  const urls=[origin+root+'studio/',origin+'/api/forum/resume/',
    origin+'/api/platform/nextcloud/sso/?next=%2Fapps%2Fdashboard%2F'];
  const pages=[page,await ctx.newPage(),await ctx.newPage()];
  for(const reload of [false,true]) {
    step(reload?'Authenticated refresh across Staging services':'Start fresh Staging SSO sessions');
    for(const [i,p] of pages.entries()) {
      const options={waitUntil:'domcontentloaded',timeout:45000};
      const response=await (reload?p.reload(options):p.goto(urls[i],options));
      check(response?.ok());
      const u=new URL(p.url());
      check(u.origin===(i===1?forum:origin));
      if(i===0) {
        check(u.pathname===root+'studio/');
        await p.locator('nav[aria-label="Workspace navigation"]').waitFor({state:'attached'});
      } else {
        const kind=i===1?'forum':'cloud';
        step(kind+(reload?' refreshed subject':' authenticated subject'));
        let token;
        if(i===2) {
          check(u.pathname.startsWith('/nextcloud/apps/'));
          await p.waitForFunction(()=>!!window.OC?.requestToken,null,{timeout:30000});
          token=await p.evaluate(()=>window.OC.requestToken);
        }
        check(await current(ctx,kind,identified,id,token));
      }
    }
    const result=await ctx.request.get('/api/auth/me/',{maxRedirects:0});
    const state=await result.json();
    check(result.ok() && state.authenticated===true && state.user.id===id);
  }
  return pages;
}

export async function checkSignedOut(ctx,pages,step) {
  // No resume or OIDC login after Core logout. Check the original browser cookie jar.
  const pending=new Set(['forum','cloud']);
  for(const wait of [0,2000,5000,10000,15000,30000]) {
    if(wait) await delay(wait);
    for(const kind of pending) {
      if(await current(ctx,kind,anonymous)) {
        pending.delete(kind);
        step(kind+' session denied after central logout');
      }
    }
    if(!pending.size) break;
  }
  if(pending.size) step('Missing signed-out evidence for '+[...pending].join(', '));
  check(!pending.size);
  for(const p of pages) await p.close();
}
