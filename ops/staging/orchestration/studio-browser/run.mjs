// Default read-only. Studio import uses only fresh QA project IDs on the pinned release.
import {verifyImport} from './studio-import.mjs';
const studioMode=process.env.QA901_SCOPE==='studio-939';
if(studioMode) check(release.ref==='pr/939');
if(release.ref==='pr/939') check(studioMode);
const member=studioMode && process.env.STAGE_QA_CONTRIBUTOR_EMAIL && process.env.STAGE_QA_CONTRIBUTOR_PASSWORD
  ? contributorCredentials(process.env) : null;
import {checkServices, checkSignedOut} from './sso.mjs';
const ssoMode=process.env.QA901_SCOPE==='sso-920';
const guardedRelease=(release.ref==='pr/920' && release.revision==='1e8ff95dc78db88abacaa3532ee5958561f1a931') ||
  (release.ref==='pr/932' && release.revision==='dd8acc9f277cf56b1cca9a356fa7151bff877dd8');
if(ssoMode) check(guardedRelease);
const reviewMode=process.env.QA901_SCOPE==='review-81';
const ideaMode=process.env.QA901_SCOPE==='idea-920';
import {chromium} from 'playwright';
import {release, origin, root, check, live, hostCookie, receiptId, reviewCredentials, contributorCredentials, checkMemberBinding} from './check.mjs';
import {setTimeout as delay} from 'node:timers/promises';

import {publicPages} from './public.mjs';

let phase='startup';
// Protected job 162687925350 identified exactly one 423 Push on QA card 3.
// Only the submitting actor can see that receipt. Never submit in these sessions.
const original=receiptId('f2b65e02-9387-4ca8-8610-83a3ea780883');
const failures=[];
const title='GQ QA 901 listener';
const bank=root+'content-bank/';
const credentials=ideaMode ? contributorCredentials(process.env) : reviewCredentials(process.env,reviewMode);
for (const key of ['STAGE_OWNER_EMAIL','STAGE_OWNER_PASSWORD','STAGE_QA_OWNER_EMAIL','STAGE_QA_OWNER_PASSWORD','STAGE_QA_CONTRIBUTOR_EMAIL','STAGE_QA_CONTRIBUTOR_PASSWORD'])
  delete process.env[key];
let ideaFixture=null;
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
    check(r.ok() && new URL(r.url()).origin===origin);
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
  let services;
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

    if(studioMode) {
      const studio='/workspace/core/studio';
      const admin='/workspace/core/admin';
      const overview='/api/platform/admin/overview/';
      const shell=async (tab,allowed)=>{
        await tab.locator('#app > aside.sidebar nav[aria-label="Workspace navigation"]').waitFor({state:'attached'});
        await tab.locator('#app #main h1').first().waitFor();
        check(await tab.locator('#app > aside.sidebar').count()===1);
        check(await tab.locator('#ws, #ws-view, #ws-index-body').count()===0);
        check(await tab.locator('a.studio-admin-link, [data-action=page][data-value=admin]').count()===(allowed?2:0));
        check(await tab.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2));
      };
      step(width+' canonical redirect, direct load, refresh and both aliases');
      await page.goto('/workspace/core?qa=939#page=templates');
      await page.waitForURL(u=>u.origin===origin && u.pathname===studio && u.search==='?qa=939' && u.hash.includes('page=templates'));
      await shell(page,true);
      for(const path of ['/workspace-v2',root+'studio/',studio]){
        check((await page.goto(path)).ok());
        await shell(page,true);
      }
      await page.reload();
      await shell(page,true);
      step(width+' owner Admin entry and authenticated overview');
      if(mobile) await button(page,'Toggle navigation').tap();
      await page.locator('a.studio-admin-link').click();
      await page.waitForURL(origin+admin);
      await page.locator('#ws-view h1').first().waitFor();
      check((await ctx.request.get(overview,{maxRedirects:0})).status()===200);
      const denied=await browser.newContext({baseURL:origin,viewport:{width,height},isMobile:mobile,hasTouch:mobile,serviceWorkers:'block'});
      try {
        step(width+' anonymous Admin denied');
        check([401,403].includes((await denied.request.get(overview,{maxRedirects:0})).status()));
        if(member) {
          step(width+' mapped member Admin denied');
          check((await denied.request.get('/api/auth/csrf/',{maxRedirects:0})).ok());
          const headers={'X-CSRFToken':hostCookie(await denied.cookies(origin),'csrftoken'),Origin:origin,Referer:origin+'/login'};
          check((await denied.request.post('/api/auth/login/',{headers,data:member,maxRedirects:0})).ok());
          try {
            const state=await (await denied.request.get(root+'state/')).json();
            check(state.actor.role==='member' && state.actor.qa_assignment_identity);
            const tab=await denied.newPage();
            await tab.goto(admin);
            await tab.waitForURL(u=>u.pathname===studio);
            await shell(tab,false);
            check((await denied.request.get(overview,{maxRedirects:0})).status()===403);
          } finally {
            headers['X-CSRFToken']=hostCookie(await denied.cookies(origin),'csrftoken');
            await denied.request.post('/api/auth/logout/',{headers,data:{},maxRedirects:0});
          }
        } else console.log('Member credentials unavailable. Only owner and anonymous roles checked live.');
      } finally {await denied.close()}
      step(width+' Create and Replace with comment, checklist and ID retention');
      await verifyImport(page,origin,release.run_id+' '+width,receipt);
      check(errors===0);
      step(width+' focused Studio acceptance passed');
      return;
    }
    if(ssoMode) {
      // Discourse revokes by external ID, so exercise the two viewports serially.
      const state=await get(root+'state/');
      check(state.ok && state.actor.role==='owner' && state.actor.id===auth.user.id);
      step('Staging owner verified email='+String(auth.user.email_verified===true));
      services=await checkServices(ctx,page,auth.user.id,step,failures);
      await receipt();
      return;
    }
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

    if(ideaMode && mobile){
      step('Mobile contributor view of restored Idea Bank fixture');
      check(!!ideaFixture && guardedRelease);
      const state=await get(root+'state/');
      check(state.actor?.role==='member' && state.actor?.qa_assignment_identity===true);
      const matches=(state.content_bank?.workspace?.cards||[]).filter(card=>String(card.id)===ideaFixture.cardId);
      check(matches.length===1 && matches[0].sync?.status==='synced' &&
        matches[0].sync?.sharedId===ideaFixture.sharedId);
      const history=await get(bank+ideaFixture.cardId+'/history/');
      check(history.items.some(item=>item.source==='restore') && history.items.some(item=>item.tombstone));
      await fit();
      const cleanup=await post(bank,{
        scope:'workspace',action:'remove-card',id:ideaFixture.cardId,expected_revision:matches[0].sync.revision
      });
      check(!!cleanup.outbox_id);
      const cleanupDeadline=Date.now()+60000;
      let cleanupReceipt=null;
      while(Date.now()<cleanupDeadline){
        cleanupReceipt=await get(bank+'sync-status/?jobs='+cleanup.outbox_id);
        if(cleanupReceipt.pending===0 && cleanupReceipt.failed===0) break;
        await delay(1200);
      }
      check(cleanupReceipt?.pending===0 && cleanupReceipt?.failed===0);
      const cleaned=await get(bank+'sync-status/?deleted=1');
      check(cleaned.items.some(item=>String(item.id)===ideaFixture.cardId));
      console.log(width+' mobile contributor sees one restored, synced card; QA fixture safely retired');
      return;
    }
    if(ideaMode){
      step('Staging contributor identity and Nextcloud Notes session');
      check(guardedRelease);
      const identity=await get(root+'state/');
      check(identity.ok && identity.actor?.role==='member' && identity.actor?.qa_assignment_identity===true);
      const ncPage=await ctx.newPage();
      await ncPage.goto(origin+'/nextcloud/apps/notes/',{waitUntil:'domcontentloaded',timeout:60000});
      check(ncPage.url().includes('/nextcloud/apps/notes'));
      await ncPage.waitForFunction(()=>!!window.OC?.requestToken,null,{timeout:30000});
      const requestToken=await ncPage.evaluate(()=>window.OC?.requestToken||'');
      check(!!requestToken);
      const ncBase=origin+'/nextcloud/index.php/apps/notes/api/v1';
      const ncHeaders={'Accept':'application/json','Content-Type':'application/json','OCS-APIRequest':'true','requesttoken':requestToken,Origin:origin,Referer:origin+'/nextcloud/apps/notes/'};
      const who=await ctx.request.get(origin+'/nextcloud/ocs/v2.php/cloud/user?format=json',{
        headers:ncHeaders,maxRedirects:0,timeout:15000});
      check(who.status()===200);
      const account=(await who.json()).ocs;
      check(account?.meta?.status==='ok');
      checkMemberBinding(identity.actor,auth.user.id,account.data?.id);
      const listNotes=async()=>{
        const response=await ctx.request.get(ncBase+'/notes',{headers:ncHeaders,maxRedirects:0,timeout:25000});
        check(response.status()===200);
        const payload=await response.json();
        return Array.isArray(payload)?payload:(Array.isArray(payload?.notes)?payload.notes:(Array.isArray(payload?.data)?payload.data:[]));
      };
      const getRemote=async id=>{
        const response=await ctx.request.get(ncBase+'/notes/'+encodeURIComponent(id),{headers:ncHeaders,maxRedirects:0,timeout:25000});
        check(response.status()===200);
        return await response.json();
      };
      const writeRemote=async(note,content)=>{
        const headers={...ncHeaders};
        const etag=String(note.etag||'');
        if(etag) headers['If-Match']=(etag.startsWith('"')||etag.startsWith('W/"'))?etag:'"'+etag+'"';
        const response=await ctx.request.put(ncBase+'/notes/'+encodeURIComponent(note.id),{
          headers,data:{title:note.title,content,category:note.category},maxRedirects:0,timeout:25000
        });
        check(response.ok());
        return await getRemote(note.id);
      };
      const waitFor=async(probe,label,timeout=60000)=>{
        const deadline=Date.now()+timeout;
        while(Date.now()<deadline){
          const value=await probe();
          if(value) return value;
          await page.waitForTimeout(1200);
        }
        throw new Error(label);
      };
      const findByNativeId=async noteId=>{
        const state=await get(root+'state/');
        const cards=state.content_bank?.workspace?.cards||[];
        const matches=cards.filter(card=>String(card.sync?.nativeFileId||'')===String(noteId));
        return matches.length===1?{state,card:matches[0]}:null;
      };
      const waitForCard=async(id,predicate,label,timeout=60000)=>{
        return await waitFor(async()=>{
          const state=await get(root+'state/');
          const matches=(state.content_bank?.workspace?.cards||[]).filter(card=>String(card.id)===String(id));
          if(matches.length!==1) return null;
          return predicate(matches[0],state)?{state,card:matches[0]}:null;
        },label,timeout);
      };
      const waitReceipts=async(ids,label)=>{
        const values=(ids||[]).filter(Boolean);
        if(!values.length) return null;
        return await waitFor(async()=>{
          const receipt=await get(bank+'sync-status/?jobs='+values.join(','));
          return receipt.pending===0 && receipt.failed===0?receipt:null;
        },label,60000);
      };
      const category='GraviQuest Team Ideas/QA901';
      const ideaTitle='GQ QA901 Idea Bank Acceptance '+String(process.env.GITHUB_RUN_ID||'manual')+'-'+String(process.env.GITHUB_RUN_ATTEMPT||'1');
      const isQaNote=item=>item.title===ideaTitle && String(item.category||'').replace(/\/+$/,'')===category;
      let notes=await listNotes();
      let noteMatches=notes.filter(isQaNote);
      check(noteMatches.length<=1);
      let note=noteMatches[0];
      if(!note){
        const created=await ctx.request.post(ncBase+'/notes',{
          headers:ncHeaders,
          data:{title:ideaTitle,content:'Isolated Staging QA contributor fixture. No business data.',category},
          maxRedirects:0,timeout:25000
        });
        check(created.ok());
        note=await waitFor(async()=>{
          const rows=(await listNotes()).filter(isQaNote);
          check(rows.length<=1);
          return rows[0]||null;
        },'Nextcloud Notes API did not expose the newly created QA fixture',30000);
      }
      check(!!note?.id);
      const adopted=await waitFor(()=>findByNativeId(note.id),'Nextcloud QA note was not adopted into Studio for the mapped contributor');
      check(adopted.state.actor.role==='member' && adopted.state.actor.qa_assignment_identity===true);
      check(String(adopted.card.author)===String(adopted.state.actor.id) && adopted.card.sync.status==='synced');
      const cardId=String(adopted.card.id);
      const sharedId=adopted.card.sync.sharedId;
      step('Contributor Push from Studio to Nextcloud');
      const studioBody='Studio push acceptance '+String(process.env.GITHUB_RUN_ID||'manual');
      const pushed=await post(bank,{
        scope:'workspace',action:'save-card',id:cardId,thread:adopted.card.thread,
        title:adopted.card.title,body:studioBody,kind:'note',expected_revision:adopted.card.sync.revision
      });
      await waitReceipts([pushed.outbox_id],'Studio Push receipt did not complete');
      note=await getRemote(note.id);
      check(note.content===studioBody);
      step('Nextcloud event pull and explicit Pull');
      const nextcloudBody='Nextcloud event acceptance '+String(process.env.GITHUB_RUN_ID||'manual');
      note=await writeRemote(note,nextcloudBody);
      await waitForCard(cardId,card=>card.body===nextcloudBody && card.sync.status==='synced',
        'Nextcloud event did not update the contributor card');
      const pull=await post(bank+'sync/',{action:'pull',id:cardId});
      await waitReceipts(pull.outbox_ids,'Explicit Pull receipt did not complete');
      let conflictResult=null;
      for(let attempt=1;attempt<=3&&!conflictResult;attempt++){
        const current=await waitForCard(cardId,card=>card.sync.status==='synced'&&!card.sync.conflictId,
          'Card was not stable before concurrent-edit acceptance',30000);
        const remote=await getRemote(note.id);
        const localBody='Concurrent Studio edit '+attempt+' '+String(process.env.GITHUB_RUN_ID||'manual');
        const remoteBody='Concurrent Nextcloud edit '+attempt+' '+String(process.env.GITHUB_RUN_ID||'manual');
        const writes=await Promise.allSettled([
          post(bank,{
            scope:'workspace',action:'save-card',id:cardId,thread:current.card.thread,
            title:current.card.title,body:localBody,kind:'note',expected_revision:current.card.sync.revision
          }),
          writeRemote(remote,remoteBody)
        ]);
        if(writes.some(result=>result.status==='rejected')) { await delay(1200); continue; }
        const [localWrite,remoteWrite]=writes.map(result=>result.value);
        const found=await waitForCard(cardId,card=>!!card.sync.conflictId,
          'Concurrent edit did not produce an explicit conflict',30000).catch(()=>null);
        if(found) conflictResult={found,remoteBody,localWrite,remoteWrite};
      }
      check(!!conflictResult);
      step('Resolve concurrent edit explicitly');
      const conflictId=conflictResult.found.card.sync.conflictId;
      const conflict=await get(bank+'conflicts/'+encodeURIComponent(conflictId)+'/');
      check(conflict.status==='open');
      const resolution=await post(bank+'conflicts/'+encodeURIComponent(conflictId)+'/',{strategy:'keep_nextcloud'});
      await waitReceipts([resolution.outbox_id],'Conflict resolution receipt did not complete');
      const resolved=await waitForCard(cardId,card=>card.sync.status==='synced'&&!card.sync.conflictId,
        'Conflict did not return to synced state');
      note=await getRemote(note.id);
      check(resolved.card.body===note.content && note.content===conflictResult.remoteBody);
      step('Verify immutable revision history and diff');
      const history=await get(bank+cardId+'/history/');
      check(history.items.length>=4 && history.items.some(item=>item.source==='studio') &&
        history.items.some(item=>item.source==='nextcloud'));
      const nonTombstone=history.items.filter(item=>!item.tombstone);
      const baseRevision=nonTombstone[nonTombstone.length-1]?.id;
      const latestRevision=nonTombstone[0]?.id;
      check(!!baseRevision && !!latestRevision && baseRevision!==latestRevision);
      const diff=await get(bank+cardId+'/diff/?from='+encodeURIComponent(baseRevision)+'&to='+encodeURIComponent(latestRevision));
      check(Object.keys(diff.fields||{}).length>0);
      step('Verify deletion and restore-as-new-revision without duplicates');
      const beforeDelete=await waitForCard(cardId,card=>card.sync.status==='synced'&&!card.sync.conflictId,
        'Card was not synced before deletion');
      const removed=await post(bank,{
        scope:'workspace',action:'remove-card',id:cardId,expected_revision:beforeDelete.card.sync.revision
      });
      await waitReceipts([removed.outbox_id],'Delete receipt did not complete');
      const deleted=await get(bank+'sync-status/?deleted=1');
      check(deleted.items.some(item=>String(item.id)===cardId && String(item.revision)===String(removed.revision)));
      notes=await waitFor(async()=>{
        const rows=await listNotes();
        return rows.some(isQaNote)?null:rows;
      },'Deleted QA note remained visible in Nextcloud Notes',30000);
      const restoreSource=nonTombstone[0];
      check(!!restoreSource);
      const restored=await post(bank+cardId+'/restore/',{revision_id:restoreSource.id,expected_revision:removed.revision});
      await waitReceipts([restored.outbox_id],'Restore receipt did not complete');
      const afterRestore=await waitForCard(cardId,card=>card.sync.status==='synced'&&!card.sync.conflictId&&!!card.sync.nativeFileId,
        'Restored card did not return to synced state');
      const restoredNotes=await waitFor(async()=>{
        const rows=(await listNotes()).filter(item=>item.title===ideaTitle && item.category===category);
        return rows.length===1?rows:null;
      },'Restore did not produce exactly one Nextcloud note',60000);
      note=restoredNotes[0];
      check(String(afterRestore.card.sync.nativeFileId)===String(note.id));
      check(afterRestore.card.sync.sharedId===sharedId);
      const restoredHistory=await get(bank+cardId+'/history/');
      check(restoredHistory.items.some(item=>item.source==='restore') && restoredHistory.items.some(item=>item.tombstone));
      const sameIdentity=afterRestore.state.content_bank.workspace.cards.filter(card=>card.sync?.sharedId===sharedId);
      check(sameIdentity.length===1);
      ideaFixture={cardId,sharedId,title:ideaTitle,category,noteId:String(note.id)};
      step('Desktop Idea Bank contributor acceptance passed');
      if(onVerified) await onVerified();
      await ncPage.close();
      return;
    }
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
        if(services) await checkSignedOut(ctx,services,step);
      }
    } finally { await ctx.close(); }
  }
}

try {
  const browser=await chromium.launch();
  try {
    // Hold the first independent session across the second session's logout.
    // Report independent failures after both read-only sessions log out.
    try {
      if(ssoMode || studioMode) {
        for(const [w,h,m] of [[1440,900,false],[390,844,true]]) {
          try { await verify(browser,w,h,m); }
          catch (error) { failures.push(w+' failed during '+phase+' '+error.name+' '+(error.stack?.match(/(?:run|studio-import)\.mjs:\d+:\d+/)?.[0]||'')); }
        }
      } else await verify(browser,1440,900,false,()=>verify(browser,390,844,true));
      if(failures.length) throw new Error(failures.join(', '));}
    catch (error) {
      console.error('Failed at '+phase, error.name, error.stack?.match(/run\.mjs:\d+:\d+/)?.[0], failures);
      process.exitCode=1;
    }
  } finally {await browser.close()}
} catch {console.error('Browser setup/cleanup failed');process.exitCode=1}
