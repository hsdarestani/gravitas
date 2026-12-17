import assert from 'node:assert/strict';
const api = await fetch('https://staging.graviquest.com/api/topics/answer-that-looked-right/essays/');
assert.equal(api.status, 200);
const {essays} = await api.json();
const expectedFigures = ['overview','deep'].map(slot => (essays[slot].html.match(/ta-essay-figure--asset/g) || []).length);
assert.deepEqual(expectedFigures, [6,4]);
assert(!essays.deep.html.trimStart().startsWith('<pre>'));
assert(essays.overview.html.includes('at least 40% in some groups of journals, fields or countries'));
const {chromium} = await import(process.env.PLAYWRIGHT_MODULE);
const browser = await chromium.launch({executablePath:'/usr/bin/google-chrome',headless:true,args:['--no-sandbox']});
try {
  for (const width of [1440,390]) {
    for (const colorScheme of ['light','dark']) {
      const page = await browser.newPage({viewport:{width,height:900},colorScheme,deviceScaleFactor:1});
      await page.addInitScript(theme => localStorage.setItem('gravitas:theme', theme), colorScheme);
      await page.goto('https://staging.graviquest.com/topic-answer-that-looked-right#essay',{waitUntil:'domcontentloaded'});
      await page.locator('[data-essay-pick]').first().waitFor();
      assert.equal(await page.locator('html').getAttribute('data-theme'), colorScheme);
      for (let index=0;index<2;index++) {
        await page.locator(`[data-essay-pick="${index}"]`).click();
        const depth = page.locator('[data-mode="depth"]');
        if (await depth.count() && await depth.getAttribute('aria-selected') !== 'true') await depth.click();
        const researcher = page.locator('[data-level="researcher"]');
        if(await researcher.count()) await researcher.click();
        const article = page.locator('[data-reader]');
        await article.waitFor();
        await page.waitForFunction(() => [...document.querySelectorAll('.tq-estage__pic img')].some(img => img.getBoundingClientRect().width > 0 && img.naturalWidth > 0));
        const figures = article.locator('.ta-essay-figure--asset');
        assert.equal(await figures.count(),expectedFigures[index]);
        assert.equal(await article.locator('.ta-figure-unavailable').count(),0);
        const rendered = await article.innerText();
        assert(!/Drafting notes|Asset-Wide:|Asset-Narrow:|Asset-Image:/i.test(rendered));
        assert(await article.locator('.ta-essay-ref').count()>0);
        for(const figure of await figures.all()) {
          await figure.scrollIntoViewIfNeeded();
          const result = await figure.evaluate(el=>{
            const visible = sel=>[...el.querySelectorAll(sel)].filter(n=>n.getBoundingClientRect().width>0);
            const svg = visible('svg');
            const photos = visible('img');
            const bounds = el.getBoundingClientRect();
            const parent = el.closest('[data-reader]').getBoundingClientRect();
            return {svg:svg.length,photo:photos.length,wide:visible('.ta-figure-wide').length,narrow:visible('.ta-figure-narrow').length,fit:bounds.width<=parent.width+2,alt:[...svg,...photos].every(n=>!!(n.getAttribute('aria-label')||n.getAttribute('alt'))),fill:svg[0]?.querySelector('.gq-bg') ? getComputedStyle(svg[0].querySelector('.gq-bg')).fill : null};
          });
          assert(result.fit && result.alt, 'figure overflow or missing accessible name');
          assert.equal(result.svg+result.photo,1);
          if(result.svg) {
            assert.equal(result.narrow,width===390?1:0);
            assert.equal(result.wide,width===390?0:1);
            if(result.fill) assert.equal(result.fill,colorScheme==='dark'?'rgb(0, 48, 73)':'rgb(241, 239, 236)');
          } else {
            const img = figure.locator('img');
            await img.evaluate(el=>el.decode());
            assert(await img.evaluate(el=>el.naturalWidth>0));
          }
        }
        console.log(`staging_topic01_browser essay=${index+1} width=${width} theme=${colorScheme} figures=${await figures.count()}`);
      }
      await page.close();
    }
  }
} finally { await browser.close(); }
