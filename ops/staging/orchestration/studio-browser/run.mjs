// Only controlled QA material is eligible for a write. No browser data is exported.
import {chromium} from 'playwright';
import {release, origin, root, check, live, hostCookie, job, done} from './check.mjs';
import {setTimeout as delay} from 'node:timers/promises';

let phase='startup';
const title='GQ QA 901 listener';
const bank=root+'content-bank/';
const credentials={email:process.env.STAGE_OWNER_EMAIL,password:process.env.STAGE_OWNER_PASSWORD,keep:false};
delete process.env.STAGE_OWNER_EMAIL;
delete process.env.STAGE_OWNER_PASSWORD;
const step=s=>{phase=s; console.log(s)};
const button=(p,name)=>p.getByRole('button',{name,exact:true});
async function verify(browser,width,height,mobile) {
  const ctx=await browser.newContext({baseURL:origin,viewport:{width,height}, isMobile:mobile,
    hasTouch:mobile, serviceWorkers:'block',acceptDownloads:false});
  const get=async path=>{
    const r=await ctx.request.get(path,{maxRedirects:0,timeout:25000});
    check(r.status()===200 && new URL(r.url()).origin===origin);
    return r.json();
  };
  const post=async(path,data)=>{
    const csrf=hostCookie(await ctx.cookies(origin),'csrftoken');
    const r=await ctx.request.post(path,{data,maxRedirects:0,timeout:25000,
      headers:{'X-CSRFToken':csrf,Origin:origin,Referer:origin+'/login'}});
    check(r.status()===200 && new URL(r.url()).origin===origin);
    return r.json();
  };
  const receipt=async()=>live(await get('/api/staging/release/'));
  const checkCard=async()=>{
    const s=await get(root+'state/');
    check(s.ok && ['owner','admin'].includes(s.actor.role));
    const b=s.content_bank.workspace;
    const c=b.cards.find(c=>c.id==='3');
    check(c?.title===title && c.kind==='note' && c.sync?.status==='synced' &&
      b.threads.some(t=>t.id===c.thread && t.title==='GQ QA 901'));
    return c;
  };
  let logged=false;
  try {
    step(width+'x'+height+' Staging-only sign-in');
    check(credentials.email && credentials.password);
    const csrf=await ctx.request.get('/api/auth/csrf/',{maxRedirects:0});
    check(csrf.status()===200);
    check((await post('/api/auth/login/',credentials)).ok);
    logged=true;
    hostCookie(await ctx.cookies(origin),'sessionid');
    step('Check release '+release.revision);
    await receipt();
    const card=await checkCard();
    const page=await ctx.newPage();
    page.setDefaultTimeout(22000);
    let errors=0;
    page.on('pageerror',()=>errors++);
    let permit='';
    await ctx.route('**/*',route=>{
      const r=route.request(), u=new URL(r.url());
      if (u.origin!==origin) return route.abort();
      if (['GET','HEAD'].includes(r.method())) return route.continue();
      // Never permit global Sync, updates to real material or a second write.
      if (permit && u.pathname===bank+'sync/' && r.method()==='POST') {
        const d=r.postDataJSON();
        if (d.action===permit && String(d.id)===card.id && !('ids' in d)) {
          permit='';
          return route.continue();
        }
      }
      return route.abort();
    });
    const activate=async l=>mobile?l.tap():l.click();
    const nav=async value=>{
      if (mobile && !await page.locator('.sidebar.open').count()) await activate(button(page,'Toggle navigation'));
      await activate(page.locator('nav[aria-label="Workspace navigation"] [data-value="'+value+'"]'));
    };
    const fit=async()=>{
      check(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+1));
      check(new URL(page.url()).origin===origin);
    };
    const close=()=>activate(button(page,'Close dialog'));
    step('Open Studio and check viewport');
    check((await page.goto(root+'studio/',{waitUntil:'domcontentloaded'})).ok());
    await page.locator('nav[aria-label="Workspace navigation"]').waitFor({state:'attached'});
    check(await page.evaluate(()=>window.innerWidth)===width);
    await nav('_ideas');
    await button(page,'Deleted items').waitFor();
    await fit();
    const target=page.getByRole('region',{name:'GQ QA 901',exact:true}).getByRole('button',{name:title,exact:true});
    check(await target.getAttribute('data-value')===card.id);
    await activate(target);
    const detail=page.locator('dialog .bank-card-detail');
    for (const action of ['pull','push']) {
      step(width+' '+action+' one QA record and verify its own receipt');
      await detail.locator('.bank-sync-state').filter({hasText:/^Synced$/}).waitFor();
      const command=detail.locator('[data-action="bank-'+action+'-card"]');
      check(await command.getAttribute('data-value')===card.id);
      await receipt();
      const current=await checkCard();
      check(current.body===card.body && current.sync.sharedId===card.sync.sharedId);
      const start=Date.now();
      permit=action;
      const [response]=await Promise.all([
        page.waitForResponse(r=>r.url()===origin+bank+'sync/' && r.request().method()==='POST'),
        activate(command)
      ]);
      check(!permit && response.ok());
      const id=job(await response.json());
      const status=async()=>done(await get(bank+'sync-status/?jobs='+id));
      while(!await status()) {check(Date.now()-start<60000);await delay(1000)}
      console.log(width+' '+action+' confirmed in '+(Date.now()-start)+' ms');
      await page.locator('#toast').filter({hasText:/Synchronization complete|still pending/}).waitFor({state:'attached'});
      await detail.locator('.bank-sync-state').filter({hasText:/^Synced$/}).waitFor();
      check((await checkCard()).body===card.body);
    }
    step('Version history and comparison');
    await activate(button(page,'Version history'));
    await page.locator('dialog .bank-history li').nth(1).waitFor();
    await activate(button(page,'Compare with previous').first());
    await page.getByRole('heading',{name:'Version differences'}).waitFor();
    await close();
    await activate(button(page,'Deleted items'));
    await page.getByRole('heading',{name:'Deleted items'}).waitFor();
    await close();
    step('Inbox filters and navigation');
    await nav('inbox');
    await page.locator('.inbox-feed').waitFor();
    await activate(page.getByRole('tab',{name:/^Unread/}));
    await activate(page.getByRole('tab',{name:/^All \(/}));
    await fit();
    step('Monthly reviews, owner controls, history, return to board');
    await nav('okrs');
    await activate(button(page,'Monthly review'));
    await page.locator('.okr-review-list article').first().waitFor();
    await fit();
    const months=page.locator('#okr-filter-month');
    check(await months.locator('option').count()>1);
    await months.selectOption({index:1});
    await activate(button(page,'Clear filters'));
    await activate(page.locator('.okr-review-list [data-action="okr-review-open"]').first());
    await page.locator('dialog #okr-review-form').waitFor();
    await page.getByRole('heading',{name:'Review history'}).waitFor();
    await close();
    await activate(button(page,'Objectives board'));
    await page.getByRole('region',{name:'Objectives board'}).waitFor();
    await receipt();
    check(errors===0);
    step(width+' checks passed');
  } finally {
    try {
      if (logged) {
        await post('/api/auth/logout/',{});
        check((await get('/api/auth/me/')).authenticated===false);
        console.log('Isolated browser session ended');
      }
    } finally { await ctx.close(); }
  }
}

try {
  const browser=await chromium.launch();
  try {
    for (const viewport of [[1440,900,false],[390,844,true]]) {
      try { await verify(browser,...viewport); }
      catch {console.error('Failed at '+phase+' for '+viewport[0]);process.exitCode=1;}
    }
  } finally {await browser.close()}
} catch {console.error('Browser setup/cleanup failed');process.exitCode=1}
