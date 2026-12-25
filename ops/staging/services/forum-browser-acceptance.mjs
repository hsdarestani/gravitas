import assert from 'node:assert/strict';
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

const browser = await chromium.launch();
try {
  for (const [layout, options] of [['desktop', { viewport: { width: 1440, height: 1000 } }], ['mobile', devices['Pixel 7']]]) {
    const context = await browser.newContext(options);
    try {
      // The reference browser only reads anonymous pages.
      await context.route(`${production}/**`, route => {
        return route.request().method() === 'GET' ? route.continue() : route.abort();
      });
      const [reference, preview] = await Promise.all([openHome(context, production), openHome(context, staging)]);
      const [referenceCategories, previewCategories] = await Promise.all([
        publicCategories(context, production), publicCategories(context, staging),
      ]);
      for (const path of referenceCategories) assert(previewCategories.has(path), `Missing public category ${path}`);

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
