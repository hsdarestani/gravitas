import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {writeFileSync} from 'node:fs';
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
  return data;
}


const chrome = execFileSync('which', ['google-chrome'], {encoding: 'utf8'}).trim();
const browser = await chromium.launch({executablePath: chrome, headless: true});
const context = await browser.newContext({viewport: {width: 1440, height: 960}, reducedMotion: 'reduce'});
const rows = [];
const created = [];
let evidence = {};
let cleanupDone = false;
async function api(method, url, data, status = 200) {
  const csrf = (await context.cookies(origin)).find(cookie => cookie.name === 'gravitas_staging_csrftoken');
  const response = await context.request.fetch(origin + url, {
    method, data, maxRedirects: 0,
    headers: {'X-CSRFToken': csrf.value, Origin: origin, Referer: origin + '/workspace-v2'}
  });
  const result = await response.json();
  assert.equal(response.status(), status, method + ' ' + url + ' ' + (result.error ?? ''));
  return result;
}
async function createFixture(state, index) {
  const title = prefix + index;
  const key = fixtureClientId(title);
  const saved = await api('POST', '/api/workspace-v2/tasks/', {
    title, project_id: project, owner_id: state.actor.id, duration_days: 2, priority: 'p2',
    status: 'ready', definition_of_done: 'Synthetic staging evidence is persisted.', client_create_id: key,
  }, 201);
  assert.ok(Number.isInteger(saved.id) && saved.task?.title === title);
  const item = {id: saved.id, title, key};
  created.push(item);
  return item;
}
const boardTask = id => '/api/operating/task-board/' + id + '/';
try {
  assert.match(revision, /^[a-f0-9]{40}$/);
  const state = await login(context);
  const scopedArea = state.areas.find(x => x.id === area);
  assert.equal(scopedArea?.name, 'QA #452 · Managed staging (' + state.actor.id + ')');
  assert.equal(scopedArea.owner_id, state.actor.id);
  // Alternate only within the synthetic task, with no assignments to other people.
  const alternate = null;
  const page = await context.newPage();
  await page.addInitScript(() => {
    let timing = {started: null, confirmed: null};
    window.__ownerQa = () => timing;
    document.addEventListener('click', event => {
      if (event.target.closest('#task-form button[type=submit], #builder-task-properties button[type=submit]')) {
        timing = {started: performance.now(), confirmed: null};
      }
    }, true);
    new MutationObserver(records => {
      if (records.some(record => record.target === document.querySelector('#toast')) &&
          timing.started !== null && timing.confirmed === null &&
          /^Saved\./.test(document.querySelector('#toast')?.textContent ?? '')) {
        const sample = timing;
        requestAnimationFrame(() => { sample.confirmed ??= performance.now() - sample.started; });
      }
    }).observe(document, {subtree:true, childList:true, characterData:true, attributes:true});
  });
  for (const [mode, index] of [['graph', 1], ['modal', 2]]) {
    const task = await createFixture(state, index);
    const patchUrl = origin + '/api/workspace-v2/tasks/' + task.id + '/';
    let writes = 0;
    let refreshes = 0;
    function observe(request) {
      if (request.url() === patchUrl && request.method() === 'PATCH') writes++;
      if (request.url() === origin + '/api/workspace-v2/state/' && request.method() === 'GET') refreshes++;
    }
    page.on('request', observe);
    const route = mode === 'graph' ? path : path + '&task=' + task.id;
    await page.goto(origin + route);
    const form = page.locator(mode === 'graph' ? '#builder-task-properties' : '#task-form');
    for (let i = 0; i < 30; i++) {
      if (mode === 'graph') {
        // The graph infers project ownership for some unassigned tasks and
        // does not show a clear-owner choice once a person is selected.
        const current = await api('GET', boardTask(task.id));
        await api('PATCH', '/api/workspace-v2/tasks/' + task.id + '/', {
          owner_id: null, expected_updated_at: current.task.updated_at,
        });
        await page.reload();
        await page.locator('[data-action="editor"]').first().click();
        await page.locator('.canvas .node[data-value="' + task.id + '"]').click();
      }
      if (mode === 'modal') {
        await page.waitForFunction(() => !document.body.innerText.includes('Loading task details…'));
        await page.locator('[data-action="edit-task"][data-value="' + task.id + '"]').click();
      }
      const owner = mode === 'graph' || i % 2 ? state.actor.id : alternate;
      if (mode === 'graph') await form.locator('[name=owner]').selectOption(String(owner ?? ''));
      else await form.locator('label:has(input[name=owners][value="' + (owner ?? '') + '"])').click();
      const priorWrites = writes;
      const priorRefreshes = refreshes;
      const wait = page.waitForResponse(r => r.url() === patchUrl && r.request().method() === 'PATCH');
      await form.locator('button[type=submit]').click();
      const response = await wait;
      assert.equal(response.status(), 200);
      const payload = await response.json();
      assert.equal(payload.canonical_sync, 'pending');
      await page.waitForFunction(() => window.__ownerQa().confirmed !== null);
      const visible = await page.evaluate(() => window.__ownerQa().confirmed);
      assert.equal(writes - priorWrites, 1);
      const persisted = await api('GET', boardTask(task.id));
      assert.equal(persisted.task.owner_id, owner);
      assert.equal(persisted.task.project_id, project);
      const apiMs = response.request().timing().responseEnd;
      assert.ok(apiMs >= 0);
      rows.push({mode, sample: i + 1, api_ms: apiMs, visible_ms: visible, refreshes: refreshes - priorRefreshes});
    }
    page.off('request', observe);
    await page.reload();
    const final = await api('GET', '/api/workspace-v2/state/');
    assert.equal(final.tasks.filter(t => t.id === task.id && t.title === task.title && t.owner_id === state.actor.id).length, 1);
    let reconciled = false;
    for (let i = 0; i < 24; i++) {
      const result = await api('GET', boardTask(task.id));
      if (!result.task.canonical_sync && !result.canonical_sync) {
        reconciled = true;
        break;
      }
      await new Promise(resolve => setTimeout(resolve, 5000));
    }
    assert.ok(reconciled, 'The synchronization job did not settle on the active staging worker');
  }
  evidence = Object.fromEntries(['graph', 'modal'].map(mode => {
    const samples = rows.filter(row => row.mode === mode);
    return [mode, {api: distribution(samples.map(row => row.api_ms)), visible: distribution(samples.map(row => row.visible_ms))}];
  }));
  assert.ok(Object.values(evidence).every(result => result.api.n === 30 && result.api.p95_ms < 500 && result.visible.p95_ms < 1000),
    'Live staging P95 did not meet the release criteria');
} finally {
  try {
    for (const task of created) {
      const live = await api('GET', '/api/staging/release/');
      assert.equal(live.environment, 'staging');
      assert.equal(live.revision, revision);
      const detail = await api('GET', boardTask(task.id));
      assert.equal(detail.task.title, task.title);
      assert.equal(detail.task.project_id, project);
      assert.equal(detail.task.source_metadata?.studio_create_key, task.key);
      const removed = await api('DELETE', boardTask(task.id));
      assert.equal(removed.ok, true);
      await api('GET', boardTask(task.id), undefined, 404);
    }
    cleanupDone = true;
  } finally {
    const result = {revision, browser: browser.version(), evidence, rows, fixture_cleanup_verified: cleanupDone};
    console.log(JSON.stringify(result));
    writeFileSync(process.env.QA_RESULTS, JSON.stringify(result, null, 2));
    await browser.close();
  }
}
