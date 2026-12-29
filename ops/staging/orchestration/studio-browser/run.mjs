// Default read-only. Only the explicit QA901 review mode permits a report on milestone 81.
const reviewMode=process.env.QA901_SCOPE==='review-81';
import {chromium} from 'playwright';
import {release, origin, root, check, live, hostCookie, receiptId, reviewCredentials} from './check.mjs';
import {setTimeout as delay} from 'node:timers/promises';

import {publicPages} from './public.mjs';

let phase='startup';
// Protected job 162687925350 identified exactly one 423 Push on QA card 3.
// Only the submitting actor can see that receipt. Never submit in these sessions.
const original=receiptId('f2b65e02-9387-4ca8-8610-83a3ea780883');
const failures=[];
const title='GQ QA 901 listener';
const bank=root+'content-bank/';
const credentials=reviewCredentials(process.env,reviewMode);
for (const key of ['STAGE_OWNER_EMAIL','STAGE_OWNER_PASSWORD','STAGE_QA_OWNER_EMAIL','STAGE_QA_OWNER_PASSWORD'])
  delete process.env[key];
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
      // Default deny. Only a scoped page handler can submit a QA report.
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
    if(reviewMode) {
      const localLms=await get('/api/lms/me/');
      check(localLms.ok && typeof localLms.access==='boolean');
      console.log(width+' same-session local LMS access='+localLms.access+' (not Open edX federation)');
      // Only the assigned synthetic owner may report. The human-operated
      // administrator session must decide each report independently.
      let identified=false;
      const milestone=async()=>{
        await receipt();
        const s=await get(root+'state/');
        const o=s.objectives.find(o=>o.id===11), k=o?.results.find(k=>k.id===38);
        const m=k?.monthly_milestones.find(m=>m.id===81);
        const gates={
          state:s.ok===true, ownerRole:s.actor?.role==='owner',
          designated:s.actor?.qa_assignment_identity===true,
          objective:o?.code==='QA901' && o.title==='GQ QA 901 monthly review' && o.quarter==='QA901',
          result:k?.code==='QA901.KR1' && k.title==='GQ QA 901 reporting',
          milestone:m?.title==='GQ QA 901 isolated milestone' && m.month===1,
          assignedObjective:Number.isSafeInteger(s.actor?.id) && o?.owner_id===s.actor.id,
          assignedResult:Number.isSafeInteger(s.actor?.id) && k?.owner_id===s.actor.id,
          designatedAssignee:s.members.some(u=>u.qa_assignment_identity===true && u.role==='owner' &&
            u.id===o?.owner_id && u.id===k?.owner_id)
        };
        const accepted=Object.values(gates).every(v=>v===true);
        // Never log a member, account value, private note or other fixture.
        if(!identified || !accepted) console.log(width+' QA901 gates '+JSON.stringify(gates));
        check(accepted);
        identified=true;
        const events=m.reviews.slice().reverse();
        check(events.length<=4 && events.every((e,i)=>
          e.objective===11 && e.result===38 && e.month===1 && e.quarter==='QA901' &&
          e.kind===['report','changes_requested','report','review'][i] &&
          e.progress===[25,25,60,60][i] && Number.isFinite(Date.parse(e.at)) &&
          (i%2===0 ? e.actor===s.actor.id : e.actor && e.actor!==s.actor.id &&
            e.report_id===events[i-1].id && s.members.some(u=>u.id===e.actor && u.role==='admin'))));
        check(m.progress_percent===(events.length===4?60:null));
        return events;
      };
      const waitDecision=async n=>{
        for(const wait of [0,15000,20000,25000,30000,40000,50000]) {
          if(wait) await delay(wait);
          const history=await milestone();
          if(history.length>=n) return history;
          check(history.length===n-1);
        }
        throw new Error('Pending administrator decision');
      };
      const report=async()=>{
        const count=mobile?2:0;
        const progress=mobile?60:25;
        const note=mobile?'QA901 corrected report with evidence':'QA901 initial report';
        const history=await milestone();
        if(history.length>count) {
          console.log(width+' verified existing report, no re-submission');
          return;
        }
        check(history.length===count);
        await nav('okrs');
        await activate(button(page,'Monthly review'));
        const row=page.locator('.okr-review-list article').filter({hasText:'GQ QA 901 isolated milestone'});
        const open=row.locator('[data-action="okr-review-open"][data-value="81"]');
        await activate(open);
        const form=page.locator('#okr-review-form');
        await form.waitFor();
        const version=history.at(-1)?.id||0;
        if(mobile) {
          check(await form.locator('[name=progress]').inputValue()==='25');
          check((await form.innerText()).includes('Changes requested'));
        }
        await form.locator('[name=progress]').fill(String(progress));
        await form.locator('[name=note]').fill(note);
        await fit();
        await receipt();
        const expected={action:'milestone_review',id:81,parent_id:38,objective_id:11,
          month:1,quarter:'QA901',expected_review:version,decision:'submit',note,
          progress_percent:progress,priority:'',blocked:false};
        const url=origin+root+'okrs/';
        let allowed=false;
        const submit=route=>{
          const req=route.request(), d=req.postDataJSON();
          if(allowed || req.method()!=='POST' || req.frame()!==page.mainFrame() ||
            Object.keys(d).length!==Object.keys(expected).length ||
            !Object.keys(expected).every(k=>d[k]===expected[k])) return route.abort();
          allowed=true;
          return route.continue();
        };
        await page.route(url,submit);
        const [response]=await Promise.all([page.waitForResponse(r=>r.url()===url &&
          r.request().method()==='POST'),activate(button(page,'Submit report'))]);
        await page.unroute(url,submit);
        check(allowed && response.ok());
        const result=await response.json();
        check(result.ok && result.id===81 && result.applied===false && result.decision==='submit');
        const after=await milestone();
        check(after.length===count+1 && after.at(-1).id===result.review_id);
        console.log(width+' synthetic report '+result.review_id+' pending at '+after.at(-1).at);
        if(!mobile) {
          const denied=async(data,status,reason)=>{
            await receipt();
            const csrf=hostCookie(await ctx.cookies(origin),'csrftoken');
            const r=await ctx.request.post(url,{data,maxRedirects:0,timeout:15000,
              headers:{'X-CSRFToken':csrf,Origin:origin,Referer:origin+root+'studio/'}});
            check(r.status()===status && (await r.json()).error===reason);
            console.log('QA901 '+status+' '+reason);
          };
          await denied(expected,409,'okr_review_changed');
          const pending={...expected,expected_review:result.review_id};
          await denied(pending,409,'okr_report_pending');
          await denied({...pending,decision:'approve'},403,'okr_own_report');
          check((await milestone()).length===1);
        }
      };
      step(width+' isolated milestone 81');
      await report();
      const history=await waitDecision(mobile?4:2);
      const expectedProgress=history.length===4?60:0;
      console.log(width+' verified '+history.at(-1).kind+' at '+history.at(-1).at+
        ' official='+(history.length===4?'60':'unreported'));
      const board=async progress=>{
        await page.goto(root+'studio/',{waitUntil:'domcontentloaded'});
        await page.locator('nav[aria-label="Workspace navigation"]').waitFor({state:'attached'});
        await nav('okrs');
        const card=button(page,'GQ QA 901 reporting, milestones');
        check(await card.locator('.okr-code').innerText()==='QA901.KR1');
        check(await card.locator('.okr-milestone-average progress').getAttribute('value')===String(progress));
        await fit();
        console.log(width+' central KR 38 board average='+progress+'%');
      };
      await board(expectedProgress);
      if(onVerified) {
        await onVerified();
        check((await milestone()).length===4);
        await board(60);
      }
      check(errors===0);
      return;
    }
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
        for(const path of ['/api/staging/release/',root+'state/','/api/lms/me/']) {
          const denied=await ctx.request.get(path,{maxRedirects:0});
          check(denied.status()===401 && (await denied.json()).error==='authentication_required');
        }
        check((await get('/api/auth/me/')).authenticated===false);
        console.log(width+' isolated Core logout and Core, Studio and local LMS denial verified');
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
      console.error('Failed at '+phase, error.name, error.stack?.match(/run\.mjs:\d+:\d+/)?.[0], failures);
      process.exitCode=1;
    }
  } finally {await browser.close()}
} catch {console.error('Browser setup/cleanup failed');process.exitCode=1}
