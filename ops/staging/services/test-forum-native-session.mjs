// Offline Chromium regression. No credentials, real requests or writes.
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
import { verifyNative } from './forum-native-session.mjs';
const { chromium, devices } = createRequire(import.meta.url)('playwright');
const browser = await chromium.launch(process.env.CHROMIUM ? {executablePath:process.env.CHROMIUM} : {});
const forum = 'https://forum-staging.graviquest.com';
const web = 'https://staging.graviquest.com';
// Header visibility rules from ec2b81b discourse/theme/common/common.scss.
const html = `<meta name="viewport" content="width=device-width"><style>
html body .d-header .gq-menu{display:none}
@media (max-width:904px){
  html body .d-header :is(.gq-theme-toggle,.gq-saved,.gq-bell,.gq-account,.hamburger-dropdown){display:none!important}
  html body .d-header .gq-join{display:none!important}
  html body .d-header .gq-menu{display:flex}
}
html body.mobile-view .d-header :is(.gq-theme-toggle,.gq-saved,.gq-bell,.gq-account,.hamburger-dropdown){display:none!important}
html body.mobile-view .d-header .gq-join{display:none!important}
html body.mobile-view .d-header .gq-menu{display:flex}

</style><header class="d-header">
<div class="gq-account"><button aria-label="Your account" title="gq_6">A</button></div>
<div class="gq-menu"><button aria-label="Menu" onclick="document.querySelector('#gq-sheet').hidden=false">Menu</button></div></header>
<div id="gq-sheet" hidden><button class="gq-sheet__me" onclick="document.querySelector('section').hidden=false">Account</button>
<section aria-label="Your account" hidden><a href="/u/gq_6/summary">Summary</a></section></div>`;
try {
  for (const mode of ['mobile','desktop','wrong','anonymous','wrong-ui','transport']) {
    const desktop = mode === 'desktop';
    const ctx = await browser.newContext(desktop ? {viewport:{width:1440,height:1000}} : devices['Pixel 7']);
    const page = await ctx.newPage();
    ctx.setDefaultTimeout(3500);
    const steps = [web+'/api/forum/resume/',forum+'/session/sso',web+'/api/forum/sso/',forum+'/session/sso_login',forum+'/latest'];
    await ctx.route('**/*', route => route.abort());
    await page.setContent(mode==='wrong-ui'?html.replace('gq_6/summary','other/summary'):html);
    // All navigation is simulated. The actual Chromium page stays on about:blank.
    const frame = page.mainFrame();
    const simulated = {
      context: () => ctx, mainFrame: () => frame, locator: selector => page.locator(selector),
      on: (...args) => page.on(...args), off: (...args) => page.off(...args),
      url: () => forum + '/latest',
      waitForURL: async predicate => assert(predicate(new URL(forum+'/latest'))),
      goto: async destination => {
        assert([steps[0],forum+'/'].includes(destination));
        for (const [pos, url] of steps.entries()) {
          page.emit('response', {
            request: () => ({isNavigationRequest:()=>true,frame:()=>frame}),
            url: () => url + (pos===2||pos===3?'?sso=private&sig=private':''),
            status: () => pos<4 ? 302 : 200,
          });
        }
      },
    };
    await ctx.addCookies([{name:'fixture',value:'private',url:forum,secure:true,httpOnly:true}]);
    ctx.request.get = async (url, opts) => {
      assert.equal(url,forum+'/session/current.json');
      assert.equal(opts.maxRedirects,0);
      if (mode==='transport') throw new Error('test timeout');
      return { status:()=>200, json:async()=>({current_user:mode==='anonymous'?null:{username:mode==='wrong'?'other':'gq_6'}}) };
    };
    const evidence = {};
    let stage, error;
    try {
      await verifyNative(simulated,'gq_6',desktop,evidence,s=>{stage=s},async (_,read)=>assert(await read()));
    } catch (e) { error=e; }
    if (['mobile','desktop'].includes(mode)) {
      if (error) throw error;
      assert(evidence.nativeSession && evidence.forum.uiMatches && evidence.forum.forumHostSecureHttpOnly);
      assert.equal(await page.getByRole('button',{name:'Your account',exact:true}).isVisible(),desktop);
      assert.deepEqual(evidence.forum.hops.slice(0,4).map(h=>h.phase),['resume','challenge','provider','callback']);
    } else {
      assert(error && !evidence.forum.uiMatches);
      assert.equal(stage,mode==='wrong-ui'?'Forum mobile profile':'Forum session response');
      assert.equal(Boolean(evidence.nativeSession),mode==='wrong-ui');
    }
    assert(!/private|gq_6|https:|fixture/.test(JSON.stringify(evidence)));
    console.log('PASS',mode,stage);
    await ctx.close();
  }
} finally { await browser.close(); }
