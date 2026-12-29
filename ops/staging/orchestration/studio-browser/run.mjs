// Only controlled QA material is eligible for a write. No browser data is exported.
import {chromium} from 'playwright';
import {release, origin, root, check, live, hostCookie, job, done, receiptId, allowCard, needsRetry} from './check.mjs';
import {setTimeout as delay} from 'node:timers/promises';

import {publicPages} from './public.mjs';

let phase='startup';
// Protected job 162687925350 identified exactly one 423 Push on QA card 3.
// Require a fresh, actor-scoped lookup before and after the retry.
const original=receiptId('f2b65e02-9387-4ca8-8610-83a3ea780883');
let retrySubmitted=false;
const title='GQ QA 901 listener';
const bank=root+'content-bank/';
const credentials={email:process.env.STAGE_OWNER_EMAIL,password:process.env.STAGE_OWNER_PASSWORD,keep:false};
delete process.env.STAGE_OWNER_EMAIL;
delete process.env.STAGE_OWNER_PASSWORD;
const step=s=>{phase=s; console.log(s)};
const button=(p,name)=>p.getByRole('button',{name,exact:true});
async function verify(browser,width,height,mobile,onVerified) {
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
  const checkCard=async previous=>{
    const s=await get(root+'state/');
    check(s.ok && ['owner','admin'].includes(s.actor.role));
    const b=s.content_bank.workspace;
    const c=b.cards.find(c=>c.id==='3');
    const t=b.threads.find(t=>t.id===c?.thread);
    // Redacted shape diagnostics only. Never print actor or content identifiers.
    console.log('QA card lookup '+JSON.stringify({
      actorRole:s.actor?.role||null,
      cardId:c?.id||null,
      cardKind:c?.kind||null,
      cardTitle:c?.title||null,
      threadTitle:t?.title||null,
      authorMatches:!!c && String(s.actor?.id)===String(c.author),
      hasAuthor:!!s.actor?.id,
      hasRevision:!!c?.sync?.revision,
      hasSharedId:!!c?.sync?.sharedId,
      hasNativeFileId:!!c?.sync?.nativeFileId,
      hasConflict:!!c?.sync?.conflictId
    }));
    return allowCard(c,t,s.actor.id,previous);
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
    const auth=await get('/api/auth/me/');
    check(auth.authenticated===true);
    const originalStatus=()=>get(bank+'sync-status/?jobs='+original);
    const card=await checkCard();
    const preflight=await originalStatus();
    // Safe diagnostics only. Never print identities, bodies, shared IDs or native IDs.
    console.log('QA preflight '+JSON.stringify({
      cardId:card.id,
      kind:card.kind,
      syncStatus:card.sync.status,
      lastError:card.sync.lastError||null,
      hasRevision:!!card.sync.revision,
      hasSharedId:!!card.sync.sharedId,
      hasNativeFileId:!!card.sync.nativeFileId,
      receipt:{ok:preflight?.ok===true,pending:preflight?.pending,failed:preflight?.failed}
    }));
    const retry=needsRetry(card,preflight);
    check(!retry || !retrySubmitted);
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
      if (permit && u.href===origin+bank+'sync/' && r.method()==='POST' && r.frame()===page.mainFrame()) {
        const d=r.postDataJSON();
        if (d.action===permit && String(d.id)===card.id && Object.keys(d).sort().join(',')==='action,id') {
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
    check(await page.evaluate(([w,h])=>window.innerWidth===w && window.innerHeight===h,[width,height]));
    await nav('_ideas');
    await button(page,'Deleted items').waitFor();
    await fit();
    const target=page.getByRole('region',{name:'GQ QA 901',exact:true}).getByRole('button',{name:title,exact:true});
    check(await target.getAttribute('data-value')===card.id);
    await activate(target);
    const detail=page.locator('dialog .bank-card-detail');
    // Never pull over the local revision waiting for its original locked Push.
    // The second viewport must not issue a second recovery after a failure.
    const actions=retry?['push','pull']:['pull','push'];
    let recovering=retry;
    for (const action of actions) {
      step(width+' '+action+' single QA card'+(recovering?' original 423 receipt':''));
      await detail.locator('.bank-sync-state').filter({hasText:recovering?
        /Nextcloud note locked.*retry/i:/^Synced$/}).waitFor();
      const command=detail.locator('[data-action="bank-'+action+'-card"]');
      check(await command.getAttribute('data-value')===card.id);
      await receipt();
      const current=await checkCard(card);
      check(needsRetry(current,await originalStatus())===recovering);
      if (recovering) {check(!retrySubmitted && action==='push');retrySubmitted=true;}
      // A separate read-only dialog must update itself on a real stamp change.
      let observer, priorDetail, reads=0;
      if(action==='push') {
        observer=await ctx.newPage();
        observer.setDefaultTimeout(28000);
        observer.on('request',r=>{if(r.url()===origin+bank+'sync-status/?card=3')reads++;});
        await observer.goto(page.url(),{waitUntil:'domcontentloaded'});
        const other=observer.getByRole('region',{name:'GQ QA 901',exact:true}).getByRole('button',{name:title,exact:true});
        check(await other.getAttribute('data-value')===card.id);
        await activate(other);
        priorDetail=await observer.locator('dialog .bank-card-detail').elementHandle();
        check(!!priorDetail);
        await page.bringToFront();
        await receipt();
      }
      const beforeAction=await detail.elementHandle();
      const start=Date.now();
      permit=action;
      const [response]=await Promise.all([
        page.waitForResponse(r=>r.url()===origin+bank+'sync/' && r.request().method()==='POST'),
        activate(command)
      ]);
      check(!permit && response.ok());
      const id=job(await response.json());
      if(observer) await observer.bringToFront();
      check(recovering ? id===original : id!==original);
      const status=async()=>done(await get(bank+'sync-status/?jobs='+id));
      let complete=false;
      for(const wait of [0,500,1100,2300,5000,10000,15000,20000]) {
        if(wait) await delay(wait);
        if(await status()) {complete=true;break;}
      }
      check(complete);
      const elapsed=Date.now()-start;
      // Do not reload or reopen the dialog. The client must settle the
      // receipt and the local and native bindings must still be identical.
      await page.waitForFunction(old=>!old.isConnected,beforeAction,{timeout:30000});
      await detail.locator('.bank-sync-state').filter({hasText:/^Synced$/}).waitFor();
      const after=await checkCard(card);
      check(!needsRetry(after,await originalStatus()));
      if(observer) {
        check(after.sync.lastSyncedAt!==current.sync.lastSyncedAt);
        await observer.waitForFunction(old=>!old.isConnected,priorDetail,{timeout:30000});
        await observer.locator('dialog .bank-card-detail .bank-sync-state').filter({hasText:/^Synced$/}).waitFor();
        check(reads>=1 && reads<=5);
        console.log(width+' independent open detail refreshed, local stamp reads='+reads);
        await observer.close();
        await page.bringToFront();
      }
      console.log(width+' '+action+' receipt='+id+' confirmed_ms='+elapsed+' original='+recovering);
      recovering=false;
    }
    step('Unsaved QA text is retained without saving it or polling the closed detail');
    const edit=button(page,'Edit material');
    await edit.waitFor();
    await activate(edit);
    const field=page.locator('#content-bank-card-form textarea[name="body"]');
    const draft='GQ QA 901 unsaved '+width;
    await field.fill(draft);
    let stamps=0;
    const observe=r=>{if(r.url()===origin+bank+'sync-status/?card=3')stamps++;};
    page.on('request',observe);
    await delay(4600);
    page.off('request',observe);
    check(stamps===0 && await field.inputValue()===draft);
    await close();
    await checkCard(card);
    await activate(target);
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
    const feed=page.locator('.inbox-feed');
    const rows=feed.locator('.inbox-event');
    const all=await rows.count(), unread=await feed.locator('.inbox-event.unread').count();
    check(all>0);
    await activate(page.getByRole('tab',{name:/^Unread/}));
    check(await rows.count()===unread && await feed.locator('.inbox-event.read').count()===0);
    await activate(page.getByRole('tab',{name:/^All \(/}));
    check(await rows.count()===all);
    const urls=await feed.locator('a.inbox-open').evaluateAll(nodes=>nodes.map(el=>el.href));
    check(urls.length>0 && urls.every(raw=>{
      const u=new URL(raw);
      return u.origin===origin && u.pathname===root+'studio/' && u.hash.startsWith('#page=');
    }));
    console.log(width+' inbox all='+all+' unread='+unread+' restored='+await rows.count()+' links='+urls.length);
    // Resolve one existing daily log destination without marking a message read.
    const daily=urls.map(raw=>new URL(raw)).find(u=>/^#page=daily&date=\d{4}-\d{2}-\d{2}$/.test(u.hash));
    if (daily) {
      const dest=await ctx.newPage();
      await dest.goto(daily.href,{waitUntil:'domcontentloaded'});
      const expected=new URLSearchParams(daily.hash.slice(1)).get('date');
      check(await dest.locator('#daily-date').inputValue()===expected);
      await dest.close();
      console.log(width+' daily log deep link resolved to the expected date');
    }
    await fit();
    step('Monthly reviews, owner controls, history, return to board');
    await nav('okrs');
    await activate(button(page,'Monthly review'));
    await page.locator('.okr-review-list article').first().waitFor();
    await fit();
    const months=page.locator('#okr-filter-month');
    check(await months.locator('option').count()>1);
    const reviews=page.locator('.okr-review-list article');
    const count=await reviews.count();
    await months.selectOption('4');
    const subset=await reviews.count();
    check(subset>0 && subset<count && await reviews.filter({hasText:/Month 4 ·/}).count()===subset);
    await activate(button(page,'Clear filters'));
    check(await reviews.count()===count);
    console.log(width+' review all='+count+' month4='+subset+' restored='+await reviews.count());
    await activate(page.locator('.okr-review-list [data-action="okr-review-open"]').first());
    await page.locator('dialog .okr-review-context').waitFor();
    await page.getByRole('heading',{name:'Review history'}).waitFor();
    await close();
    await activate(button(page,'Objectives board'));
    await page.getByRole('region',{name:'Objectives board'}).waitFor();
    await publicPages(page,mobile,activate,fit,step);
    await receipt();
    check(errors===0);
    if(onVerified) {
      await onVerified();
      step('Verify surviving sibling login after logging out the other viewport');
      await receipt();
      check((await get('/api/auth/me/')).authenticated===true);
    }
    step(width+' checks passed');
  } finally {
    try {
      if (logged) {
        await post('/api/auth/logout/',{});
        check((await get('/api/auth/me/')).authenticated===false);
        const denied=await ctx.request.get('/api/staging/release/',{maxRedirects:0});
        check(denied.status()===401 && (await denied.json()).error==='authentication_required');
        check((await get('/api/auth/me/')).authenticated===false);
        console.log(width+' isolated Core logout and subsequent access denial verified');
      }
    } finally { await ctx.close(); }
  }
}

try {
  const browser=await chromium.launch();
  try {
    // Hold the first independent session across the second session's logout.
    // Stop on any failure rather than retrying a possibly delivered write.
    try {await verify(browser,1440,900,false,()=>verify(browser,390,844,true));}
    catch (error) {
      console.error('Failed at '+phase, error instanceof Error ? error.message : String(error));
      process.exitCode=1;
    }
  } finally {await browser.close()}
} catch {console.error('Browser setup/cleanup failed');process.exitCode=1}
