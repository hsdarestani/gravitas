// Read-only acceptance after the single original-actor retry. Never export page content.
import {chromium} from 'playwright';
import {release, origin, root, check, live, hostCookie, receiptId} from './check.mjs';
import {setTimeout as delay} from 'node:timers/promises';

import {publicPages} from './public.mjs';

let phase='startup';
// Protected job 162687925350 identified exactly one 423 Push on QA card 3.
// Only the submitting actor can see that receipt. Never submit in these sessions.
const original=receiptId('f2b65e02-9387-4ca8-8610-83a3ea780883');
const failures=[];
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
    // Do not export card content, titles or actor identifiers.
    console.log('QA card lookup '+JSON.stringify({
      actorRole:s.actor?.role||null,
      cardId:c?.id||null,
      cardKind:c?.kind||null,
      synthetic:c?.title===title && t?.title==='GQ QA 901',
      authorMatches:!!c && String(s.actor?.id)===String(c.author),
      hasAuthor:!!s.actor?.id,
      hasRevision:!!c?.sync?.revision,
      hasSharedId:!!c?.sync?.sharedId,
      hasNativeFileId:!!c?.sync?.nativeFileId,
      hasConflict:!!c?.sync?.conflictId
    }));
    // The original author already resumed the Push in an interactive session.
    // The operator may inspect the exact card but cannot act for that author.
    check(c?.author && c.id==='3' && c.title===title && c.kind==='note' &&
      t?.id===c.thread && t.title==='GQ QA 901' && c.sync?.revision &&
      c.sync.sharedId && c.sync.nativeFileId && !c.sync.conflictId);
    if(previous) check(c.author===previous.author && c.body===previous.body &&
      c.sync.revision===previous.sync.revision && c.sync.sharedId===previous.sync.sharedId &&
      c.sync.nativeFileId===previous.sync.nativeFileId);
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
    const auth=await get('/api/auth/me/');
    check(auth.authenticated===true);
    const page=await ctx.newPage();
    page.setDefaultTimeout(22000);
    let errors=0;
    page.on('pageerror',()=>errors++);

    await ctx.route('**/*',route=>{
      const r=route.request(), u=new URL(r.url());
      if (u.origin!==origin) return route.abort();
      if (['GET','HEAD'].includes(r.method())) return route.continue();
      // No page writes, including retries, Pull, preferences or read receipts.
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
    const section=async(name,fn)=>{
      await receipt();
      step(width+' '+name);
      try {
        await fn();
        console.log(width+' verified '+name);
      } catch(e) {
        failures.push(width+' '+phase);
        console.log(width+' failed '+phase+' '+e.name+' at '+(e.stack?.match(/run\.mjs:\d+:\d+/)?.[0]||'unknown'));
        if(page.url().startsWith(origin+root+'studio/')) {
          await page.goto(root+'studio/',{waitUntil:'domcontentloaded'});
          await page.locator('nav[aria-label="Workspace navigation"]').waitFor({state:'attached'});
        }
      }
    };
    await section('Read-only card 3',async()=>{
      const card=await checkCard();
      const res=await ctx.request.get(bank+'sync-status/?jobs='+original,{maxRedirects:0});
      check([200,404].includes(res.status()));
      const record=await res.json();
      if(res.status()===404) check(record.error==='sync_receipt_unavailable');
      else check(record.ok && [0,1].includes(record.pending) && [0,1].includes(record.failed));
      console.log(width+' original receipt '+(res.status()===404?'outside operator scope':
        'pending='+record.pending+' failed='+record.failed)+' card='+card.sync.status+
        ' locked='+(card.sync.lastError==='notes_http_423'));
      await nav('_ideas');
      await button(page,'Deleted items').waitFor();
      await fit();
      const target=page.getByRole('region',{name:'GQ QA 901',exact:true}).getByRole('button',{name:title,exact:true});
      check(await target.getAttribute('data-value')===card.id);
      await activate(target);
      const detail=page.locator('dialog .bank-card-detail');
      if(card.sync.lastError==='notes_http_423')
        await detail.locator('.bank-sync-state').filter({hasText:/Nextcloud note locked.*retry/i}).waitFor();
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
    });
    await section('Inbox filters and navigation',async()=>{
      await nav('inbox');
      await page.locator('.inbox-feed').waitFor();
      const feed=page.locator('.inbox-feed');
      const rows=feed.locator('.inbox-event');
      const all=await rows.count(), unread=await feed.locator('.inbox-event.unread').count();
      check(all>0);
      const ids=await feed.locator('.inbox-open').evaluateAll(nodes=>nodes.map(el=>el.dataset.value));
      check(ids.length===all && ids.every(Boolean) && new Set(ids).size===all);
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
    });
    await section('Monthly reviews, owner controls, history, return to board',async()=>{
      await nav('okrs');
      await activate(button(page,'Monthly review'));
      await page.locator('.okr-review-list article').first().waitFor();
      await fit();
      const months=page.locator('#okr-filter-month');
      check(await months.locator('option').count()>1);
      const reviews=page.locator('.okr-review-list article');
      const count=await reviews.count();
      console.log(width+' explicitly labelled QA 901 review candidates='+
        await reviews.filter({hasText:/\b(?:GQ )?QA[ -]?901\b/i}).count());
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
    });
    await section('Topics and Learn',()=>publicPages(page,mobile,activate,fit,step));
    await receipt();
    if(errors) failures.push(width+' page errors='+errors);
    if(onVerified) {
      await onVerified();
      step('Verify surviving sibling login after logging out the other viewport');
      await receipt();
      check((await get('/api/auth/me/')).authenticated===true);
    }
    step(width+' read-only checks finished');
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
    // Report independent failures after both read-only sessions log out.
    try {await verify(browser,1440,900,false,()=>verify(browser,390,844,true));
      if(failures.length) throw new Error(failures.join(', '));}
    catch (error) {
      console.error('Failed at '+phase, error.name, failures);
      process.exitCode=1;
    }
  } finally {await browser.close()}
} catch {console.error('Browser setup/cleanup failed');process.exitCode=1}
