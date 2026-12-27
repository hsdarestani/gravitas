import {returnToTopic} from './forum-return.mjs';
import assert from 'node:assert/strict';
import {qaTopic} from './forum-qa-topic.mjs';
const {chromium,devices}=await import(process.env.PLAYWRIGHT_MODULE);
const browser=await chromium.launch();
const context=await browser.newContext({...devices['Pixel 7'],reducedMotion:'reduce'});
context.setDefaultTimeout(20000);
const page=await context.newPage();
const site='https://staging.graviquest.com', forum='https://forum-staging.graviquest.com';
const source=site+'/topic-answer-that-looked-right?annotation=11&level=researcher#essay-1';
const link=forum+'/t/71/1';
await context.route('**/*',route=>{
 const req=route.request(), u=new URL(req.url());
 if(![site,forum].includes(u.origin) || !['HEAD','GET'].includes(req.method()) || (u.pathname.startsWith('/t/') && !/^\/t\/(?:[^/]+\/)?71(?:\/|\.|$)/.test(u.pathname))) return route.abort();
 return route.continue();
});
page.on('framenavigated', f=>{if(f===page.mainFrame())console.log('nav',new URL(f.url()).pathname)});
const root=page.locator('#tk-c-11'),open=root.getByRole('link',{name:'Open in Forum',exact:true}).and(page.locator('a[href="'+link+'"]'));
const first=page.locator('#post_1'), original=first.getByRole('link',{name:/^Original annotation on GraviQuest(?:\s|$)/});
let step;
try {
 step='reader';await page.goto(source,{waitUntil:'domcontentloaded'});
 await page.locator('#tk-c-11.is-on').waitFor();
 console.log(await page.evaluate(()=>[innerWidth,innerHeight,matchMedia('(pointer:coarse)').matches]));
 assert.equal(await open.getAttribute('href'),link);
 step='first tap';await open.tap();
 step='first post';await first.waitFor();
 assert.equal(qaTopic(page.url(),forum,1),71);
 assert.equal(await original.getAttribute('href'),source);
 await first.locator('.cooked').screenshot();
 const evidence={};
 await returnToTopic({page,source,root:page.locator('#tk-c-11.is-on'),open,firstPost:first,original,
   activate:target=>target.tap(),forum,link,topicId:71,content:original,step:s=>{step=s},evidence});
 console.log('PASS',evidence);
 step='reload';await page.reload();await first.waitFor();
 assert.equal(qaTopic(page.url(),forum,1),71);
 assert.equal(await original.getAttribute('href'),source);
 assert.equal(await first.count(),1);
 console.log('PASS',step);
} catch(e) {console.error(step,e.name,e.message.split('\n')[0].replace(/\?\S+/g,'[query]'),e.stack.match(/probe.mjs:\d+:\d+/g));process.exitCode=1}
finally { await browser.close(); }
