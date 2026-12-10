import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {createHash} from 'node:crypto';

const origin = 'https://staging.graviquest.com';
const project = Number(process.env.STAGE_QA_PROJECT_ID);
const area = Number(process.env.STAGE_QA_AREA_ID);
assert.ok(Number.isSafeInteger(project) && project > 0 && project !== 21 && Number.isSafeInteger(area) && area > 0);
const path = `/workspace-v2#page=area&area=area-${area}&project=${project}&view=board`;
const revision = process.env.STAGE_EXPECTED_REVISION;
const prefix = `QA-Workspace-browser-${process.env.GITHUB_RUN_ID}-${process.env.GITHUB_RUN_ATTEMPT}-${revision.slice(0,7)}-`;
const {chromium} = await import(process.env.PLAYWRIGHT_MODULE);

function fixtureClientId(title) {
  const namespace = Buffer.from('6ba7b8119dad11d180b400c04fd430c8', 'hex');
  const bytes = createHash('sha1').update(namespace).update(`${origin}/workspace-qa/${title}`).digest().subarray(0, 16);
  bytes[6] = (bytes[6] & 15) | 80;
  bytes[8] = (bytes[8] & 63) | 128;
  const hex = bytes.toString('hex');
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join('-');
}

function distribution(values) {
  const sorted = values.slice().sort((a, b) => a - b);
  const quantile = p => Number(sorted[Math.ceil(sorted.length * p) - 1].toFixed(1));
  return {n: sorted.length, p50_ms: quantile(.50), p95_ms: quantile(.95), p99_ms: quantile(.99)};
}

function observePage() {
  const metrics = window.__qa452 = {startup: null, sample: null};
  document.addEventListener('click', event => {
    const sample = metrics.sample;
    if (sample?.started === null && event.target.closest('#task-form button[type=submit]')) {
      sample.started = performance.now();
    }
  }, true);

  new MutationObserver(() => {
    if (metrics.startup === null && document.querySelector('main h1')?.textContent.startsWith('QA #452') &&
        document.querySelector('main [aria-label="Add to Backlog"]')) {
      requestAnimationFrame(() => { metrics.startup ??= performance.now(); });
    }
    const sample = metrics.sample;
    if (sample?.started == null) return;
    const pending = document.querySelector('#task-form button[type=submit]');
    if (sample.feedback === null && pending?.disabled && pending.textContent === 'Creating task…') {
      requestAnimationFrame(() => { sample.feedback ??= performance.now() - sample.started; });
    }
    const confirmed = document.querySelector('#task-dialog[open] #task-dialog-title');
    if (sample.visible === null && confirmed?.textContent === sample.title && confirmed.getClientRects().length) {
      requestAnimationFrame(() => { sample.visible ??= performance.now() - sample.started; });
    }
  }).observe(document, {subtree: true, childList: true, characterData: true, attributes: true});
}

async function login(context) {
  const get = await context.request.get(origin + '/api/auth/csrf/');
  assert.equal(get.status(), 200);
  const csrf = (await context.cookies(origin)).find(cookie => cookie.name === 'gravitas_staging_csrftoken');
  assert.ok(csrf?.value, 'Missing staging CSRF cookie');
  const response = await context.request.post(origin + '/api/auth/login/', {
    headers: {'X-CSRFToken': csrf.value, Origin: origin, Referer: origin + '/login'},
    data: {email: process.env.STAGE_OWNER_EMAIL, password: process.env.STAGE_OWNER_PASSWORD, keep: false},
    maxRedirects: 0,
  });
  assert.equal(response.status(), 200);
  assert.equal((await response.json()).ok, true);
  const release = await context.request.get(origin + '/api/staging/release/');
  assert.equal(release.status(), 200);
  const live = await release.json();
  assert.equal(live.environment, 'staging');
  assert.equal(live.revision, revision);
  const state = await context.request.get(origin + '/api/workspace-v2/state/');
  assert.equal(state.status(), 200);
  const data = await state.json();
  const scoped = data.projects.find(entry => entry.id === project);
  assert.equal(scoped?.title, `QA #452 · Managed performance (${data.actor.id})`);
  assert.ok(scoped.owner_id === data.actor.id && scoped.process_id === area && scoped.can_edit && !scoped.archived);
}

const chrome = execFileSync('which', ['google-chrome'], {encoding: 'utf8'}).trim();
const browser = await chromium.launch({executablePath: chrome, headless: true});
const context = await browser.newContext({viewport: {width: 1440, height: 900}, reducedMotion: 'reduce'});
const rows = [];
const startups = [];
try {
  await login(context);
  await context.addInitScript(observePage);
  const page = await context.newPage();
  const board = page.getByRole('region', {name: 'Backlog', exact: true});
  for (let index = 0; index < 10; index++) {
    if (index === 0) await page.goto(origin + path, {waitUntil: 'domcontentloaded'});
    else await page.reload({waitUntil: 'domcontentloaded'});
    await board.getByRole('button', {name: 'Add to Backlog', exact: true}).waitFor();
    await page.waitForFunction(() => window.__qa452.startup !== null);
    startups.push(await page.evaluate(() => window.__qa452.startup));
  }
  const taskUrl = origin + '/api/workspace-v2/tasks/';
  const handleTask = async route => {
    const request = route.request();
    if (request.method() !== 'POST') return route.continue();
    const data = request.postDataJSON();
    assert.ok(data.title.startsWith(prefix) && data.project_id === project, 'Unexpected fixture creation');
    return route.continue({postData: JSON.stringify({...data, client_create_id: fixtureClientId(data.title)})});
  };
  await page.route(taskUrl, handleTask);
  const browserTitles = [];
  for (let index = 0; index < 12; index++) {
    const title = prefix + (index + 1);
    await board.getByRole('button', {name: 'Add to Backlog', exact: true}).click();
    const dialog = page.getByRole('dialog', {name: 'New task', exact: true});
    await dialog.getByRole('textbox', {name: 'Task name', exact: true}).fill(title);
    await dialog.getByRole('tab', {name: 'Schedule', exact: true}).click();
    await dialog.getByRole('spinbutton', {name: 'Duration (days)'}).fill(String(index % 4 + 1));
    await dialog.getByRole('tab', {name: 'Checklist', exact: true}).click();
    if (index % 2) {
      await dialog.getByRole('button', {name: 'Add checklist item'}).click();
      await dialog.getByRole('textbox', {name: 'Checklist item'}).fill('Verify persistence');
    }
    await dialog.getByRole('button', {name: 'Add criterion'}).click();
    await dialog.getByRole('textbox', {name: 'Acceptance criterion'}).fill('Synthetic staging evidence is persisted.');
    await page.evaluate(value => {
      window.__qa452.sample = {title: value, started: null, feedback: null, visible: null};
    }, title);
    const post = page.waitForResponse(response => response.url() === origin + '/api/workspace-v2/tasks/' &&
      response.request().method() === 'POST');
    await dialog.getByRole('button', {name: 'Create task', exact: true}).click();
    const response = await post;
    assert.equal(response.status(), 201);
    const saved = await response.json();
    assert.ok(Number.isInteger(saved.id) && saved.task?.title === title, 'The POST must return a persisted task');
    console.log(JSON.stringify({qa_browser_task: saved.id, project, title}));
    await page.waitForFunction(() => window.__qa452.sample.visible !== null);
    const timing = await page.evaluate(() => window.__qa452.sample);
    assert.ok(timing.feedback !== null && timing.visible >= timing.feedback, 'Missing pending feedback');
    rows.push({id: saved.id, feedback_ms: timing.feedback, visible_ms: timing.visible});
    browserTitles.push(title);
    await page.getByRole('dialog', {name: title, exact: true})
      .getByRole('button', {name: 'Close task details'}).press('Escape');
  }
  await page.unroute(taskUrl, handleTask);
  await page.reload({waitUntil: 'domcontentloaded'});
  await board.getByRole('button', {name: 'Add to Backlog', exact: true}).waitFor();
  for (const title of browserTitles) {
    assert.equal(await board.getByText(title, {exact: true}).count(), 1);
  }
  const feedback = distribution(rows.map(row => row.feedback_ms));
  const visible = distribution(rows.map(row => row.visible_ms));
  const startup = distribution(startups);
  console.log(JSON.stringify({revision, browser: browser.version(), desktop: {width: 1440, height: 900},
    feedback, visible, startup, samples: rows, reload_persisted: browserTitles.length}, null, 2));
  if (!process.argv.includes('--baseline') &&
      (feedback.p95_ms > 100 || visible.p95_ms > 750 || startup.p95_ms > 1500)) process.exitCode = 1;
} finally {
  await context.close();
  await browser.close();
}
