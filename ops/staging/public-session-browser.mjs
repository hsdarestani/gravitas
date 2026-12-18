import assert from 'node:assert/strict';
import { pathToFileURL } from 'node:url';

const origin = 'https://staging.graviquest.com';
const baseline = process.argv.includes('--baseline');
const { chromium } = await import(pathToFileURL(process.env.PLAYWRIGHT_MODULE));
const browser = await chromium.launch({ executablePath: '/usr/bin/google-chrome', headless: true });
const routes = ['/', '/topics', '/lab', '/topics'];

try {
  for (const [mode, width] of [['desktop', 1440], ['mobile', 390]]) {
    const context = await browser.newContext({ viewport: { width, height: 900 } });
    const csrf = await context.request.get(origin + '/api/auth/csrf/');
    assert.equal(csrf.status(), 200);
    const cookies = await context.cookies(origin);
    const token = cookies.find(cookie => cookie.name === 'gravitas_staging_csrftoken')?.value;
    assert.ok(token, 'The staging CSRF token is present');
    const login = await context.request.post(origin + '/api/auth/login/', {
      headers: { Origin: origin, Referer: origin + '/login', 'X-CSRFToken': token },
      data: { email: process.env.STAGE_OWNER_EMAIL, password: process.env.STAGE_OWNER_PASSWORD, keep: false },
    });
    assert.equal(login.status(), 200, 'The named staging account signed in');

    await context.addInitScript(() => {
      window.gqQaHeaderFrames = 0;
      const inspect = () => {
        if ([...document.querySelectorAll('header [data-account-link]')].some(element => {
          const box = element.getBoundingClientRect();
          return element.textContent.trim() === 'Join Us' && box.width && box.height
            && box.right > 0 && box.left < innerWidth && getComputedStyle(element).visibility === 'visible';
        })) window.gqQaHeaderFrames++;
        requestAnimationFrame(inspect);
      };
      requestAnimationFrame(inspect);
    });

    const page = await context.newPage();
    let sessionGets = 0;
    page.on('request', request => {
      if (request.method() === 'GET' && request.url() === origin + '/api/auth/me/') sessionGets++;
    });
    const samples = [];
    let guestFrames = 0;
    for (const route of routes) {
      await page.goto(origin + route, { waitUntil: 'domcontentloaded' });
      if (mode === 'mobile') {
        await page.locator('.lp-menu-btn').first().click();
        await page.locator('.g-nav__me').first().waitFor();
      } else {
        await page.locator('.gh-avatar').first().waitFor();
      }
      const result = await page.evaluate(() => ({
        guestFrames: window.gqQaHeaderFrames,
        domInteractiveMs: Math.round(performance.getEntriesByType('navigation')[0].domInteractive),
      }));
      samples.push(result.domInteractiveMs);
      guestFrames += result.guestFrames;
    }
    await page.reload({ waitUntil: 'domcontentloaded' });
    if (!baseline) {
      await page.waitForFunction(() => document.documentElement.dataset.publicSession === 'member');
      assert.equal(guestFrames, 0, mode + ' rendered a guest header before the member controls');
    }
    console.log(JSON.stringify({ mode, phase: baseline ? 'baseline' : 'candidate', guestFrames, sessionGets, domInteractiveMs: samples }));
    if (!baseline && mode === 'desktop') {
      const topic = await context.newPage();
      await topic.goto(origin + '/topic-answer-that-looked-right#essay-1', { waitUntil: 'domcontentloaded' });
      await topic.waitForFunction(() => document.documentElement.dataset.publicSession === 'member');
      for (const [number, slot] of [[0, 'overview'], [1, 'deep']]) {
        await topic.locator('[data-essay-pick="' + number + '"]').first().evaluate(el => el.click());
        const mount = topic.locator('[data-essay-editor="' + slot + '"]');
        await mount.waitFor({state: 'attached'});
        const endpoint = '/api/topics/answer-that-looked-right/essays/' + slot + '/editor/';
        const access = await context.request.get(origin + endpoint);
        const edit = mount.getByRole('link', {name:'Edit', exact:true});
        if (access.status() === 403) {
          assert.equal(await edit.count(), 0);
          console.log(slot, 'Edit hidden for non-editor');
          continue;
        }
        assert.equal(access.status(), 200);
        await edit.waitFor({state:'visible'});
        const href = await edit.getAttribute('href');
        assert.equal(new URL(href, origin).href, origin + endpoint + '?open=source');
        const result = await context.request.get(origin + endpoint + '?open=source', {maxRedirects:0});
        assert.equal(result.status(), 302);
        assert.equal(result.headers().location, 'https://graviquest.com' + endpoint + '?open=source');
        console.log(slot, 'editor control and canonical handoff verified');
      }
      await topic.close();
      const other = await context.newPage();
      await other.goto(origin + '/about', { waitUntil: 'domcontentloaded' });
      await other.waitForFunction(() => document.documentElement.dataset.publicSession === 'member');
      await page.locator('.gh-avatar').first().click();
      await page.locator('.gh-account__out [data-sign-out]').first().click();
      await other.waitForFunction(() => document.documentElement.dataset.publicSession === 'guest');
      const signedOut = await other.request.get(origin + '/api/auth/me/');
      assert.equal((await signedOut.json()).authenticated, false);
      console.log('Verified cross-tab logout and the signed-out server session.');
    }
    await context.close();
  }
} finally {
  await browser.close();
}
