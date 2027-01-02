/* Real Chromium, real Django and SQLite persistence. Only disposable local
 * fixtures may be edited. Production navigation is inspected separately. */
import fs from 'node:fs';
import { execFileSync } from 'node:child_process';
import { verifyImport } from './studio-import.mjs';
import assert from 'node:assert/strict';
const { chromium } = await import(process.env.PLAYWRIGHT_MODULE);
const fixture = JSON.parse(fs.readFileSync(process.env.E2E_FIXTURE, 'utf8'));
const base = process.env.E2E_BASE || 'http://127.0.0.1:4173';
assert.equal(new URL(base).hostname, '127.0.0.1', 'This write suite is local-only');
// Surface entry-module parse failures with a file location before opening Chromium.
execFileSync(process.execPath, ['--input-type=module', '--check'], {
  input: fs.readFileSync(new URL('../../assets/workspace-v2/workspace.js', import.meta.url)),
  stdio: ['pipe', 'inherit', 'inherit'],
});
const browser = await chromium.launch({ headless: true });
const results = [];
try {
  for (const viewport of [{ width: 1440, height: 1000 }, { width: 390, height: 844 }]) {
    const context = await browser.newContext({ viewport, reducedMotion: 'reduce' });
    await context.addCookies(fixture.cookies);
    const page = await context.newPage();
    await page.addInitScript(() => {
      window.__taskObservers = 0;
      const Native = window.IntersectionObserver;
      window.IntersectionObserver = class extends Native {
        observe(target) {
          if (!this.taskObserved && target.closest('.task-card-dialog')) {
            this.taskObserved = true; window.__taskObservers++;
          }
          return super.observe(target);
        }
        disconnect() {
          if (this.taskObserved) { this.taskObserved = false; window.__taskObservers--; }
          return super.disconnect();
        }
      };
    });
    const errors = []; const mutations = []; const timings = [];
    page.on('pageerror', e => errors.push(e.message));
    page.on('response', async response => {
      const req = response.request();
      if (!response.url().startsWith(base + '/api/')) return;
      const pathname = new URL(response.url()).pathname;
      if (response.status() >= 500) errors.push(`${req.method()} ${pathname}: ${response.status()}`);
      if (req.method() === 'PATCH') mutations.push({ path: pathname, body: req.postDataJSON(), status: response.status() });
      timings.push({ path: pathname, status: response.status(), duration: req.timing().responseEnd });
    });
    try {
    const taskPath = `/workspace/core/tasks?task=${fixture.task_id}`;
    async function editor() {
      await page.goto(base + taskPath);
      const modal = page.getByRole('dialog');
      if (viewport.width < 800) await modal.getByRole('button', { name: 'Edit task', exact: true }).click();
      await modal.getByRole('textbox', { name: 'Task title', exact: true }).waitFor();
      return modal;
    }
    let modal = await editor();
    const card = modal.locator('.task-card-dialog__frame');
    // Geometry must be stable as optional comments and files arrive.
    const frame = await card.boundingBox();
    const comment = modal.getByPlaceholder('Comment… @ to mention');
    await comment.waitFor(); await comment.fill('Draft only: focus must remain stable');
    assert.equal(await comment.inputValue(), 'Draft only: focus must remain stable');
    const after = await card.boundingBox();
    assert(Math.abs(frame.y - after.y) <= 1 && Math.abs(frame.height - after.height) <= 1, 'modal frame moved');
    await comment.fill('');
    const title = modal.getByRole('textbox', { name: 'Task title', exact: true });
    const savedTitle = `Verified ${viewport.width} server persistence`;
    await title.fill(savedTitle);
    const before = performance.now();
    const patched = page.waitForResponse(r => r.url().endsWith(`/api/operating/task-board/${fixture.task_id}/`) && r.request().method() === 'PATCH');
    await modal.getByRole('button', { name: 'Save changes', exact: true }).click();
    const response = await patched;
    assert.equal(response.status(), 200, await response.text());
    await modal.getByText(/Saved\./).waitFor();
    const elapsed = performance.now() - before;
    const mutation = mutations.at(-1);
    assert.deepEqual(Object.keys(mutation.body).sort(), ['expected_updated_at', 'title']);
    // Open a new document and read the server again. No optimistic state survives.
    modal = await editor();
    assert.equal(await modal.getByRole('textbox', { name: 'Task title', exact: true }).inputValue(), savedTitle);
    await modal.getByRole('button', { name: 'Close task', exact: true }).click();
    assert.equal(await page.evaluate(() => window.__taskObservers), 0, 'task observers leaked after close');
    // A second editor commits on the server while the first form stays open.
    modal = await editor();
    const taskURL = base + `/api/operating/task-board/${fixture.task_id}/`;
    const currentTask = (await (await context.request.get(taskURL)).json()).task;
    const csrf = (await context.cookies()).find(cookie => cookie.name === 'csrftoken').value;
    const concurrentTitle = `Verified concurrent ${viewport.width}`;
    const changed = await context.request.patch(taskURL, {
      headers: { 'X-CSRFToken': csrf, Referer: base + taskPath },
      data: { title: concurrentTitle, expected_updated_at: currentTask.updated_at },
    });
    assert.equal(changed.status(), 200, await changed.text());
    await modal.getByRole('textbox', { name: 'Task title', exact: true }).fill('Retained conflict draft');
    const conflict = page.waitForResponse(r => r.url() === taskURL && r.request().method() === 'PATCH');
    await modal.getByRole('button', { name: 'Save changes', exact: true }).click();
    assert.equal((await conflict).status(), 409);
    await modal.getByText(/This task changed elsewhere/).waitFor();
    assert.equal(await modal.getByRole('textbox', { name: 'Task title', exact: true }).inputValue(), 'Retained conflict draft');
    assert.equal((await (await context.request.get(taskURL)).json()).task.title, concurrentTitle);
    await modal.getByRole('button', { name: 'Close task', exact: true }).click();
    modal = await editor();
    // Delay only the actual server response; never fabricate a save payload.
    await page.route(taskURL, async route => {
      if (route.request().method() !== 'PATCH') return route.continue();
      const response = await route.fetch();
      await new Promise(resolve => setTimeout(resolve, 1000));
      await route.fulfill({ response });
    });
    const delayedTitle = `Verified delayed ${viewport.width}`;
    await modal.getByRole('textbox', { name: 'Task title', exact: true }).fill(delayedTitle);
    await modal.getByRole('button', { name: 'Save changes', exact: true }).click();
    await modal.getByRole('textbox', { name: 'Task title', exact: true }).fill('New unsaved typing during confirmation');
    await modal.getByText(/Saved\./).waitFor();
    assert.equal(await modal.getByRole('textbox', { name: 'Task title', exact: true }).inputValue(), 'New unsaved typing during confirmation');
    assert.equal((await (await context.request.get(taskURL)).json()).task.title, delayedTitle);
    await page.unroute(taskURL);
    await modal.getByRole('button', { name: 'Close task', exact: true }).click();
    assert.equal(await page.evaluate(() => window.__taskObservers), 0);
    // Project screens and all command-center modes must retain focused filters.
    await page.goto(base + `/workspace/research/projects/${fixture.project_id}/management`);
    const search = page.getByPlaceholder('Search tasks', { exact: true });
    await search.waitFor(); await search.pressSequentially('Verified');
    assert(await search.evaluate(e => document.activeElement === e), 'search focus was lost');
    for (const name of ['List','Timeline','Week','Team','Work logs','Matrix','Review','Board']) {
      await page.getByRole('button', { name, exact: true }).click();
      assert.equal(await search.inputValue(), 'Verified');
    }
    const dimensions = await page.evaluate(() => ({ width: innerWidth, doc: document.documentElement.scrollWidth }));
    assert(dimensions.doc <= dimensions.width + 24, JSON.stringify(dimensions));
    for (const route of ['dashboard','core','core/meetings','core/work-reports','core/content','core/assets','core/planning','core/team','research','research/projects','learning','learning/catalog','learning/my']) {
      await page.goto(base + '/workspace/' + route);
      if (route === 'core') {
        await page.waitForURL(base + '/workspace/studio');
        for (const refresh of [false, true]) {
          if (refresh) await page.reload();
          await page.locator('#app #main h1').first().waitFor();
          assert.equal(await page.locator('#app > aside.sidebar').count(), 1);
          assert.equal(page.url(), base + '/workspace/studio');
          for (const selector of ['#ws', '#ws-rail', '#ws-view', '#ws-view > #app', '#ws > header.ws-topbar', '#ws-studio-tools > .topbar']) {
            assert.equal(await page.locator(selector).count(), 1, selector);
          }
          assert.equal(await page.locator('#app > header, #app .studio-admin-link, #ws-view iframe, #ws-index-body:visible').count(), 0);
          const rail = page.locator('#ws-rail');
          assert.equal(await rail.locator('[aria-current="page"]').getAttribute('aria-label'), 'Work Studio');
          assert.equal(await rail.getByRole('button', { name: 'Platform Admin', exact: true }).count(), 1);
        }
        await page.getByRole('button', { name: 'Platform Admin', exact: true }).click();
        await page.waitForURL(base + '/workspace/admin');
        await page.locator('#ws-index-body nav[aria-label="Platform Admin sections"]').waitFor({ state: 'attached' });
        assert.equal(await page.locator('#ws-rail [aria-current="page"]').getAttribute('aria-label'), 'Platform Admin');
        assert.equal(await page.locator('#app').count(), 0);
        const suffix = '?via=a%20b&via=2';
        for (const [legacy, canonical, hash] of [
          ['core/admin/users', 'admin/users', '#accounts'],
          ['core/studio', 'studio', '#page=templates'],
        ]) {
          await page.goto(base + '/workspace/' + legacy + suffix + hash);
          await page.waitForURL(base + '/workspace/' + canonical + suffix + hash);
          await page.locator(legacy === 'core/studio' ? '#app [data-action=workflow-md-import]' : '#ws-view h1').first().waitFor();
          if (canonical === 'admin/users') {
            const active = page.locator('#ws-index-body .fl-index-link[aria-current="page"]');
            await active.waitFor({ state: 'attached' });
            assert.match(await active.textContent(), /^Users/);
          }
          assert.equal(page.url(), base + '/workspace/' + canonical + suffix + hash);
        }
        // Exercise the real Studio entry points in both viewport sizes.
        await page.goto(base + '/workspace/studio#page=calendar');
        const picker=page.locator('#main [data-calendar-picker]');
        assert.equal(await picker.inputValue(),'mine');
        await picker.selectOption('team');
        assert.equal(await picker.inputValue(),'team');
        const calendarName='Release '+viewport.width;
        await picker.selectOption('@new');
        const shared=page.locator('#shared-calendar-form');
        await shared.locator('[name=name]').fill(calendarName);
        await shared.locator('[name=note]').fill('Team handoff');
        await shared.locator('summary').first().click();
        await shared.locator('input[name=refs]').first().check();
        assert.ok(await shared.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
        await shared.locator('[type=submit]').click();
        await shared.waitFor({state:'hidden'});
        await page.locator('#main [data-action=shared-read]').first().waitFor();
        await page.reload();
        await picker.selectOption({label:calendarName});
        await picker.selectOption('@edit');
        assert.equal(await shared.locator('[name=note]').first().inputValue(),'Team handoff');
        assert.equal(await shared.locator('input[name=refs]:checked').count(),1);
        await shared.locator('[data-action=close-dialog]').click();
        await picker.selectOption('team');
        await page.locator('#main [data-action="calendar-mode"][data-value="timeline"]').click();
        const zoom=page.locator('#main [data-calendar-filter="zoom"]');
        await zoom.selectOption('7');
        assert.equal(await page.locator('#main .cal-spans [data-action="calendar-date"]').count(),7);
        await page.goto(base + '/workspace/studio#page=availability');
        await page.locator('#main .top19 [data-action="edit20"]').click();
        const schedule=page.locator('#schedule20');
        assert.equal(await schedule.locator('[data-cell20]').count(),336);
        await schedule.locator('[data-brush20="M"]').click();
        const slot=schedule.locator('[data-cell20]:visible').first();
        await slot.click();
        assert.equal(await slot.getAttribute('data-s20'),'M');
        await page.keyboard.press('Escape');
        await verifyImport(page, base, 'CI '+viewport.width, async () => {});
      } else {
        await page.locator('#ws-view h1').first().waitFor();
      }
    }
    assert.deepEqual(errors, [], errors.join('\n'));
    results.push({ viewport, modalShiftPx: Math.abs(frame.y-after.y), saveConfirmationMs: Math.round(elapsed), patchCount: mutations.length, conflictDraftRetained: true, inFlightDraftRetained: true, leakedTaskObservers: await page.evaluate(() => window.__taskObservers), apiRequests: timings.length });
    await page.screenshot({ path: `${process.env.E2E_ARTIFACTS}/${viewport.width}.png`, fullPage: true });
    } catch (error) {
      await page.screenshot({ path: `${process.env.E2E_ARTIFACTS}/${viewport.width}-failure.png`, fullPage: true });
      fs.writeFileSync(`${process.env.E2E_ARTIFACTS}/${viewport.width}-failure.json`, JSON.stringify({ error: error.message, errors, mutations, timings }, null, 2));
      throw error;
    } finally { await context.close(); }
  }
} finally { await browser.close(); }
console.log(JSON.stringify(results, null, 2));
fs.writeFileSync(`${process.env.E2E_ARTIFACTS}/results.json`, JSON.stringify(results, null, 2));
