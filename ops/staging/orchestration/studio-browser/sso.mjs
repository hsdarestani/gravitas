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

export function destination(kind,url) {
  const u=new URL(url);
  if(u.origin===origin && u.pathname==='/login')
    return u.searchParams.has('forum_email_verification')?'verification required':'returned to login';
  if(kind==='forum' && u.origin===forum) return 'expected';
  if(kind==='cloud' && u.origin===origin && u.pathname.startsWith('/nextcloud/apps/')) return 'expected';
  if(kind==='studio' && u.origin===origin && u.pathname===root+'studio/') return 'expected';
  return 'unexpected destination';
}

export async function checkServices(ctx,page,id,step,failures) {
  await ctx.route('**/*',route=>{
    const req=route.request();
    return allowed(req.url(),req.method())?route.continue():route.abort();
  });
  const urls={studio:origin+root+'studio/',forum:origin+'/api/forum/resume/',
    cloud:origin+'/api/platform/nextcloud/sso/?next=%2Fapps%2Fdashboard%2F'};
  const signedIn=[];
  for(const [kind,url] of Object.entries(urls)) {
    const p=kind==='studio'?page:await ctx.newPage();
    let phase='open';
    try {
      for(const reload of [false,true]) {
        phase=reload?'refresh':'sign-in';
        step(kind+' '+phase);
        const options={waitUntil:'domcontentloaded',timeout:45000};
        const response=await (reload?p.reload(options):p.goto(url,options));
        const dest=destination(kind,p.url());
        step(kind+' '+phase+' HTTP '+response?.status()+' '+dest);
        check(response?.ok() && dest==='expected');
        if(kind==='studio') {
          await p.locator('nav[aria-label="Workspace navigation"]').waitFor({state:'attached'});
          const result=await ctx.request.get(root+'state/',{maxRedirects:0});
          check(result.ok() && (await result.json()).actor?.id===id);
        } else {
          let token;
          if(kind==='cloud') {
            await p.waitForFunction(()=>!!window.OC?.requestToken,null,{timeout:30000});
            token=await p.evaluate(()=>window.OC.requestToken);
          }
          check(await current(ctx,kind,identified,id,token));
          if(!reload) signedIn.push(kind);
        }
        step(kind+' '+phase+' subject matched');
      }
    } catch {
      failures.push(kind+' '+phase+' failed');
      step(kind+' '+phase+' failed, continuing independent checks');
    }
  }
  const result=await ctx.request.get('/api/auth/me/',{maxRedirects:0});
  const state=await result.json();
  check(result.ok() && state.authenticated===true && state.user.id===id);
  return signedIn;
}

export async function checkSignedOut(ctx,signedIn,step) {
  // No resume or OIDC login after Core logout. Check the original browser cookie jar.
  const pending=new Set(signedIn);
  for(const wait of [0,2000,5000,10000,15000,30000]) {
    if(wait) await delay(wait);
    for(const kind of pending) {
      if(await current(ctx,kind,anonymous).catch(()=>false)) {
        pending.delete(kind);
        step(kind+' session denied after central logout');
      }
    }
    if(!pending.size) break;
  }
  if(pending.size) step('Missing signed-out evidence for '+[...pending].join(', '));
  check(!pending.size);

}
