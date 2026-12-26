import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { mkdir } from 'node:fs/promises';
import { join } from 'node:path';

const { chromium, devices } = await import(process.env.PLAYWRIGHT_MODULE);
const output = process.env.GQ_FORUM_EVIDENCE;
const production = 'https://forum.graviquest.com';
const staging = 'https://forum-staging.graviquest.com';
const website = 'https://staging.graviquest.com';
await mkdir(output, { recursive: true });

function categoryPaths(rows, parents = []) {
  return rows.flatMap(row => {
    const path = [...parents, row.slug];
    return [path.join('/'), ...categoryPaths(row.subcategory_list ?? [], path)];
  });
}

async function publicCategories(context, origin) {
  const response = await context.request.get(`${origin}/categories.json?include_subcategories=true`, { maxRedirects: 0 });
  assert.equal(response.status(), 200);
  return new Set(categoryPaths((await response.json()).category_list.categories));
}

async function openHome(context, origin) {
  const page = await context.newPage();
  const response = await page.goto(`${origin}/`, { waitUntil: 'domcontentloaded' });
  assert.equal(response?.status(), 200);
  assert.equal(new URL(page.url()).origin, origin);
  await page.getByRole('heading', { name: 'Forum', exact: true }).waitFor();
  await page.locator('.topic-list a.title').first().waitFor();
  await page.evaluate(() => document.fonts.ready);
  return page;
}

// Compare actual browser-decoded header pixels, independent of upload naming,
// storage origins and SVG reserialization. Keep differences in the evidence.
async function headerBrand(page) {
  const logo = page.getByRole('img', { name: /GraviQuest.*Forum/i }).first();
  if (!await logo.isVisible()) return null;
  const details = await logo.evaluate(async image => {
    await image.decode();
    return { origin: new URL(image.currentSrc).origin, width: image.naturalWidth, height: image.naturalHeight };
  });
  const image = await logo.screenshot({ animations: 'disabled' });
  return { ...details, pixels: createHash('sha256').update(image).digest('hex') };
}

const browser = await chromium.launch();
try {
  for (const [layout, options] of [['desktop', { viewport: { width: 1440, height: 1000 } }], ['mobile', devices['Pixel 7']]]) {
    const context = await browser.newContext(options);
    try {
      // The reference browser only reads anonymous pages.
      await context.route(`${production}/**`, route => {
        return route.request().method() === 'GET' ? route.continue() : route.abort();
      });
      const login = await context.newPage();
      await login.goto(website + '/login?forum_email_verification=required#in', { waitUntil: 'domcontentloaded' });
      await login.getByRole('button', { name: 'Send confirmation email', exact: true }).waitFor();
      await login.screenshot({path: join(output, 'verification-prompt-' + layout + '.png')});
      await login.close();
      console.log(layout + ': confirmation control visible, no email sent by probe');
      // Exercise the real historical annotation, its guest permissions and
      // both native links at each viewport. No account data or writes.
      const resume = await context.request.get(website + '/api/forum/resume/', {maxRedirects: 0});
      assert.equal(resume.status(), 302);
      assert.equal(resume.headers().location, staging + '/session/sso');
      const reader = await context.newPage();
      const source = website + '/topic-answer-that-looked-right?annotation=11&level=researcher#essay-1';
      await reader.goto(source, {waitUntil: 'domcontentloaded'});
      const note = reader.locator('#tk-c-11.is-on');
      await note.waitFor({state: 'visible'});
      assert.equal(await note.locator('[data-tk-edit], [data-tk-del]').count(), 0);
      const native = note.getByRole('link', {name: 'Open in Forum', exact: true});
      assert.equal(await native.getAttribute('href'), staging + '/t/71/1');
      await native.scrollIntoViewIfNeeded();
      await native.click({trial: true});
      await reader.screenshot({path: join(output, 'annotation-' + layout + '.png')});
      try {
        await native.click();
        const body = reader.locator('.topic-post #post_1 .cooked');
        await body.waitFor({state: 'visible'});
        const topicURL = new URL(reader.url());
        assert.equal(topicURL.origin, staging);
        assert.match(topicURL.pathname, /^\/t\/(?:[^/]+\/)?71(?:\/1)?\/?$/);
        // Discourse adds a localized click count to the accessible name after
        // the first visit. Keep the visible label and exact destination strict.
        const label = 'Original annotation on GraviQuest';
        const original = body.getByRole('link', {name: /^Original annotation on GraviQuest(?:\s|$)/})
          .and(body.locator('a[href="' + source + '"]'));
        await original.waitFor({state: 'visible'});
        assert.equal((await original.innerText()).trim(), label);
        assert.equal(await original.getAttribute('href'), source);
        assert.equal(await body.getByRole('link').filter({hasText: label}).count(), 1);
        await original.click({trial: true});
        await reader.screenshot({path: join(output, 'forum-annotation-' + layout + '.png')});
        await original.click();
        await reader.waitForURL(source, {waitUntil: 'domcontentloaded'});
        await note.waitFor({state: 'visible'});
        assert.equal(await native.getAttribute('href'), staging + '/t/71/1');
        assert.equal(await note.locator('[data-tk-edit], [data-tk-del]').count(), 0);
      } catch (error) {
        await reader.screenshot({path: join(output, 'annotation-failure-' + layout + '.png')})
          .catch(() => console.warn('Unable to capture the failing page'));
        throw error;
      }
      await reader.close();
      console.log(layout + ': SSO entry, anonymous annotation permissions, topic 71 and essay return URL verified');
      const [reference, preview] = await Promise.all([openHome(context, production), openHome(context, staging)]);
      const [referenceCategories, previewCategories] = await Promise.all([
        publicCategories(context, production), publicCategories(context, staging),
      ]);
      for (const path of referenceCategories) assert(previewCategories.has(path), `Missing public category ${path}`);

      const visibleRooms = page => page.locator('.gq-chips a:visible').evaluateAll(anchors =>
        anchors.map(a => [a.getAttribute('data-room'), a.textContent.trim()]));
      await Promise.all([reference, preview].map(page => page.locator('.gq-chips a[data-room="ai-in-research"]').first().waitFor({ state: 'attached' })));
      const [expectedRooms, actualRooms] = await Promise.all([reference, preview].map(visibleRooms));
      assert.deepEqual(actualRooms, expectedRooms, layout + ' visible room names and order match production');
      console.log(layout + ': matched ' + actualRooms.length + ' visible room links');
      const topicTitles = page => page.locator('.topic-list a.title').allTextContents();
      const [referenceTopics, previewTopics] = await Promise.all([topicTitles(reference), topicTitles(preview)]);
      const discussion = 'Discussion: Is AI reliable in research?';
      assert(referenceTopics.some(title => title.trim() === discussion));
      const topic = preview.getByRole('link', { name: discussion, exact: true }).first();
      await topic.waitFor();
      assert(previewTopics.length > 1, 'The branded forum lists imported opening topics');

      const badLinks = await preview.locator('a[href]').evaluateAll((anchors, allowed) => anchors.filter(anchor => {
        const url = new URL(anchor.href);
        return ['forum.graviquest.com', 'graviquest.com'].includes(url.hostname) ||
          (url.pathname.startsWith('/api/forum/') && !allowed.includes(url.origin));
      }).length, [staging, website]);
      assert.equal(badLinks, 0, 'GraviQuest forum and website actions stay on Staging');
      assert(await preview.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'No horizontal overflow');
      await Promise.all([
        preview.screenshot({ path: join(output, `staging-forum-${layout}.png`), fullPage: true }),
        reference.screenshot({ path: join(output, `production-forum-${layout}.png`), fullPage: true }),
      ]);
      const [before, after] = await Promise.all([reference, preview].map(page => headerBrand(page).catch(() => null)));
      if (after) assert.equal(after.origin, staging, 'Staging header must use a local asset');
      if (!before || !after || before.pixels !== after.pixels) {
        console.warn("::warning::" + layout + " header image differs or could not be decoded. Visual acceptance remains open.");
      } else {
        console.log(layout + " header pixels match production at " + after.width + "x" + after.height);
      }
      const topicUrl = new URL(await topic.getAttribute('href'), staging);
      assert.equal(topicUrl.origin, staging);
      assert(topicUrl.pathname.startsWith('/t/'));
      await topic.click();
      await preview.locator('.topic-post').first().waitFor();
      assert.equal(new URL(preview.url()).origin, staging);
      await preview.screenshot({ path: join(output, `staging-topic-${layout}.png`) });
      console.log(`${layout}: ${referenceCategories.size} public category paths checked, sample topic ${topicUrl.href}`);
    } finally {
      await context.close();
    }
  }
} finally {
  await browser.close();
}
