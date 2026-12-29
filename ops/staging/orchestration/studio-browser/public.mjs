// Exercise the deployed site in the same authenticated context. Never submit
// interest, follow on the owner's behalf, or navigate to another origin.
import {setTimeout as delay} from 'node:timers/promises';
import {origin, check} from './check.mjs';

async function touchHero(page) {
  const hit=page.locator('#top .lp-orbit__hit');
  await hit.waitFor();
  await hit.evaluate(el=>el.scrollIntoView({block:'center',behavior:'instant'}));
  const box=await hit.boundingBox();
  check(box && box.width>40 && box.height>80);
  const x=box.x+box.width/2, y=box.y+box.height/2;
  check(await hit.evaluate((el,p)=>el.contains(document.elementFromPoint(p.x,p.y)),{x,y}));
  const cdp=await page.context().newCDPSession(page);
  // Chromium sends actual touch input through the compositor so native
  // scrolling competes with the hero gesture. No page handlers are injected.
  const touch=(type,dy=0)=>cdp.send('Input.dispatchTouchEvent',{
    type,touchPoints:type==='touchEnd'?[]:[{x,y:y+dy,id:1}]
  });
  const position=()=>page.evaluate(()=>scrollY);
  try {
    const start=await position();
    await touch('touchStart');
    await delay(310);
    for(const dy of [-18,-42,-70]) await touch('touchMove',dy);
    await touch('touchEnd');
    await delay(130);
    check(Math.abs(await position()-start)<3);
    await touch('touchStart');
    for(const dy of [-28,-56,-85,-115]) {await touch('touchMove',dy);await delay(22);}
    await touch('touchEnd');
    await page.waitForFunction(before=>scrollY>before+18,start,{timeout:3500});
  } finally {await cdp.detach();}
}

export async function publicPages(page,mobile,activate,fit,step) {
  step('Topics shelf, six decoded images, search, labels and Follow availability');
  await page.goto('/topics',{waitUntil:'domcontentloaded'});
  const shelf=page.locator('[data-topic-shelf]');
  const live=shelf.locator('[data-topic-live]');
  const planned=shelf.locator('[data-topic-planned]');
  const follow=live.locator('button[data-rl-relation="following"]').first();
  await follow.waitFor();
  check((await follow.isEnabled()) && ['true','false'].includes(await follow.getAttribute('aria-pressed')));
  check(await planned.count()===5 && await live.count()>=1);
  check(await planned.locator('.soon-chip').allTextContents().then(labels=>labels.length===5&&labels.every(s=>s.trim()==='Planned')));
  check(await planned.locator('.tp-card__tags .g-tag').count()>=5 && await live.locator('.g-badge').count()>=1);
  if(mobile) {
    step('Hero hold keeps the page still, swipe scrolls');
    await touchHero(page);
  }
  for(const name of ['ai-in-research','protein-folding','ai-tutoring','unreadable-proof','quantum-measurement','memory-in-the-brain']){
    const img=shelf.locator('img[src="/assets/img/topics/'+name+'.webp"]');
    await img.scrollIntoViewIfNeeded();
    check(await img.evaluate(async el=>{await el.decode();return el.naturalWidth>0 && el.naturalHeight>0;}));
  }
  const search=page.locator('[data-topic-search] input');
  await search.fill('alphafold structure');
  check(await shelf.locator('article:visible').count()===1);
  check(await planned.locator('img[src$="/protein-folding.webp"]').isVisible());
  await search.fill('gq901nomatch');
  await activate(page.locator('[data-topic-empty] button'));
  check(await search.inputValue()==='' && await shelf.locator('article:visible').count()===5+await live.count());
  await fit();
  step('Learn course, session groups, direct navigation and instructor target');
  await page.goto('/learn',{waitUntil:'domcontentloaded'});
  const toggle=page.locator('[data-course-toggle]');
  await toggle.waitFor();
  check(await toggle.getAttribute('aria-expanded')==='false');
  await activate(toggle);
  await page.locator('#course-details h4').first().waitFor();
  const sections=page.locator('.crs__stop details');
  check(await sections.count()===5 && await toggle.getAttribute('aria-expanded')==='true');
  if(mobile) {
    check(await sections.evaluateAll(nodes=>nodes.every(el=>!el.open)));
    await activate(sections.first().locator('summary'));
    check(await sections.first().evaluate(el=>el.open));
  } else check(await sections.evaluateAll(nodes=>nodes.every(el=>el.open)));
  await fit();
  await activate(toggle);
  check(await toggle.getAttribute('aria-expanded')==='false');
  await page.goto('/learn#ai-in-research');
  await page.locator('[data-course-toggle][aria-expanded="true"]').waitFor();
  await activate(page.locator('[data-course-card] a[href="/about#sajad"]'));
  await page.waitForURL(origin+'/about#sajad');
  await page.locator('#sajad').waitFor();
  await fit();
}
