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
let priorCleanupVerified = false;
const cleanupOnly = process.env.STAGE_QA_CLEANUP_ONLY === '1';
const cleanupReceipts = [];
// Never emit raw Playwright error messages: call logs can contain session cookies.
function safeError(error) {
  const type = error instanceof Error ? error.name : 'Error';
  const firstLine = String(error?.message ?? '').split('\n')[0];
  const message = type === 'TimeoutError' ? 'Request timed out' :
    type === 'AssertionError' && /^(GET|DELETE|PATCH|POST) \/api\/[a-zA-Z0-9_/-]+\/?(?: [a-z_]+)?$/.test(firstLine)
      ? firstLine : 'See phase and error type; raw error omitted to protect session credentials';
  return {type, message};
}
let benchmarkError = null;
const cleanupErrors = [];
let phase = 'login';
let actorId;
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
async function verifyAbsent(task) {
  await api('GET', boardTask(task.id), undefined, 404);
  const state = await api('GET', '/api/workspace-v2/state/');
  assert.ok(!state.tasks.some(item => item.id === task.id), 'Deleted fixture still in workspace state');
}
async function cleanupFixture(task, actorId) {
  const live = await api('GET', '/api/staging/release/');
  assert.equal(live.environment, 'staging');
  assert.equal(live.revision, revision);
  const detail = await api('GET', boardTask(task.id));
  assert.equal(detail.task.title, task.title);
  assert.equal(detail.task.project_id, project);
  assert.equal(detail.task.source_metadata?.studio_create_key, task.key);
  assert.equal(detail.task.source_metadata?.studio_create_actor, actorId);
  assert.ok(!detail.task.parent_id && !detail.task.dependency_id && !detail.task.meeting_id &&
    !detail.task.comment_count && !detail.task.attachment_count);
  // A deferred owner update may still be writing the native task. Never bypass the canonical guard.
  let settled = false;
  for (let attempt = 0; attempt < 24; attempt++) {
    const current = await api('GET', boardTask(task.id));
    if (!current.task.canonical_sync && !current.canonical_sync) {
      settled = true;
      break;
    }
    await new Promise(resolve => setTimeout(resolve, 5000));
  }
  assert.ok(settled, 'Synthetic task native synchronization did not settle before cleanup');
  const storage = await api('GET', '/api/platform/projects/' + project + '/structure/');
  assert.equal(storage.enabled, true);
  assert.equal(storage.root, 'GRV-' + String(project).padStart(6, '0'));
  let timedOut = false;
  try {
    const removed = await api('DELETE', boardTask(task.id));
    assert.equal(removed.ok, true);
  } catch (error) {
    if (error?.name !== 'TimeoutError') throw error;
    timedOut = true;
  }
  // An HTTP timeout is not proof of rollback. Do not retry a write with an unknown outcome.
  if (timedOut) {
    let absent = false;
    for (let attempt = 0; attempt < 12; attempt++) {
      const current = await context.request.get(origin + boardTask(task.id), {timeout: 10000});
      if (current.status() === 404) { absent = true; break; }
      assert.equal(current.status(), 200);
      await new Promise(resolve => setTimeout(resolve, 5000));
    }
    assert.ok(absent, 'Timed out deletion not independently confirmed; no retry attempted');
  }
  await verifyAbsent(task);
  cleanupReceipts.push({id:task.id, result:timedOut?'absent_after_timeout':'deleted_and_verified'});
}
try {
  assert.match(revision, /^[a-f0-9]{40}$/);
  const state = await login(context);
  actorId = state.actor.id;
  const scopedArea = state.areas.find(x => x.id === area);
  assert.equal(scopedArea?.name, 'QA #452 · Managed staging (' + state.actor.id + ')');
  assert.equal(scopedArea.owner_id, state.actor.id);
  phase = 'verify provisioned fixture storage';
  const storage = await api('GET', '/api/platform/projects/' + project + '/structure/');
  assert.equal(storage.enabled, true, 'The fixture needs an active canonical Team Folder before any writes');
  assert.equal(storage.root, 'GRV-' + String(project).padStart(6, '0'));
  phase = 'reconcile prior synthetic fixture';
  assert.equal(project, 32);
  for (const [id, title] of [
    [189, 'QA-Workspace-browser-49144652734-1-355626b-1'],
    [190, 'QA-Workspace-browser-49147511385-1-355626b-1'],
    [193, 'QA-Workspace-browser-49150077099-1-355626b-1'],
    [194, 'QA-Workspace-browser-49150077099-1-355626b-2'],
  ]) {
    const oldFixture = state.tasks.find(item => item.id === id);
    if (!oldFixture) {
      await verifyAbsent({id});
      cleanupReceipts.push({id,result:'already_absent_verified'});
      continue;
    }
    assert.equal(oldFixture.project_id, project);
    assert.equal(oldFixture.title, title);
    await cleanupFixture({id, title, key: fixtureClientId(title)}, state.actor.id);
  }
  priorCleanupVerified = true;
  if (!cleanupOnly) {
  const alternate = state.members.find(member => member.qa_assignment_identity && member.id !== state.actor.id)?.id;
  assert.ok(Number.isInteger(alternate), 'A reserved staging assignment identity is required');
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
    phase = mode + ' create synthetic fixture';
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
      phase = mode + ' sample ' + (i + 1) + ' prepare a distinct test owner';
      const current = await api('GET', boardTask(task.id));
      const reset = await api('PATCH', '/api/workspace-v2/tasks/' + task.id + '/', {
        owner_id: alternate, expected_updated_at: current.task.updated_at,
      });
      assert.equal(reset.task?.owner_id, alternate);
      phase = mode + ' sample ' + (i + 1) + ' verify independent persisted owner';
      const verifiedBoard = await api('GET', boardTask(task.id));
      assert.equal(verifiedBoard.task.owner?.id, alternate, 'Board detail differs from committed PATCH owner');
      const verifiedState = await api('GET', '/api/workspace-v2/state/');
      const verifiedTask = verifiedState.tasks.find(item => item.id === task.id);
      assert.equal(verifiedTask?.owner_id, alternate, 'Fresh Workspace state differs from committed PATCH owner');
      phase = mode + ' sample ' + (i + 1) + ' load fresh browser document';
      // Hash navigation can retain the old in-memory Workspace state.
      await page.goto(origin + route);
      const load = page.waitForResponse(r => r.url() === origin + '/api/workspace-v2/state/' && r.request().method() === 'GET');
      await page.reload({waitUntil:'domcontentloaded'});
      const stateResponse = await load;
      assert.equal(stateResponse.status(), 200);
      const browserState = await stateResponse.json();
      assert.equal(browserState.tasks.find(item => item.id === task.id)?.owner_id, alternate, 'Browser state response differs from committed owner');
      phase = mode + ' sample ' + (i + 1) + ' check actual editor owner';
      if (mode === 'graph') {
        await page.locator('[data-action="editor"]').first().click();
        await page.locator('.canvas .node[data-value="' + task.id + '"]').click();
        assert.equal(await form.locator('[name=owner]').inputValue(), String(alternate));
        await form.locator('[name=owner]').selectOption(String(state.actor.id));
      } else {
        await page.waitForFunction(() => !document.body.innerText.includes('Loading task details…'));
        await page.locator('[data-action="edit-task"][data-value="' + task.id + '"]').click();
        assert.equal(await form.locator('input[name=owners]:checked').inputValue(), String(alternate));
        await form.locator('label:has(input[name=owners][value="' + state.actor.id + '"])').click();
      }
      const owner = state.actor.id;
      phase = mode + ' sample ' + (i + 1) + ' measured save';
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
      assert.equal(persisted.task.owner?.id, owner);
      assert.equal(persisted.task.project_id, project);
      const timing = response.request().timing();
      const apiMs = timing.responseEnd;
      assert.ok(apiMs >= 0);
      const serverTiming = await response.headerValue('server-timing') || '';
      const taskWrite = /(?:^|,)\s*task_write\s*;\s*dur=([0-9.]+)/.exec(serverTiming);
      const taskWriteMs = taskWrite ? Number(taskWrite[1]) : null;
      const diff = (end, start) => Number.isFinite(timing[end]) && Number.isFinite(timing[start]) &&
        timing[start] >= 0 && timing[end] >= timing[start] ? timing[end] - timing[start] : null;
      assert.equal(refreshes - priorRefreshes, 0, 'Save must not refresh all Workspace state');
      rows.push({
        mode, sample: i + 1, api_ms: apiMs, visible_ms: visible, refreshes: refreshes - priorRefreshes,
        request_at_utc: new Date(timing.startTime).toISOString(),
        task_write_ms: taskWriteMs,
        before_request_ms: timing.requestStart >= 0 ? timing.requestStart : null,
        request_to_first_byte_ms: diff('responseStart', 'requestStart'),
        response_download_ms: diff('responseEnd', 'responseStart'),
        dns_ms: diff('domainLookupEnd','domainLookupStart'),
        connect_ms: diff('connectEnd','connectStart'),
        tls_ms: diff('connectEnd','secureConnectionStart'),
      });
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
    const metric = key => {
      const values = samples.map(row => row[key]).filter(value => Number.isFinite(value));
      return values.length ? distribution(values) : {n: 0};
    };
    return [mode, {
      api: metric('api_ms'), visible: metric('visible_ms'),
      task_write: metric('task_write_ms'), before_request: metric('before_request_ms'),
      request_to_first_byte: metric('request_to_first_byte_ms'), response_download: metric('response_download_ms'),
      slow_samples: samples.filter(row => row.api_ms >= 500 || row.visible_ms >= 1000),
    }];
  }));
  assert.ok(Object.values(evidence).every(result => result.api.n === 30 && result.api.p95_ms < 500 && result.visible.p95_ms < 1000),
    'Live staging P95 did not meet the release criteria');
  }
} catch (error) {
  benchmarkError = {phase, ...safeError(error)};
} finally {
  for (const task of created) {
    try {
      await cleanupFixture(task, actorId);
    } catch (error) {
      cleanupErrors.push({fixture: task.id, ...safeError(error)});
    }
  }
  cleanupDone = priorCleanupVerified && cleanupErrors.length === 0;
  const result = {
    revision, browser: browser.version(), evidence, rows, benchmark_error: benchmarkError,
    cleanup_errors: cleanupErrors, fixture_cleanup_verified: cleanupDone, measured_samples: rows.length,
    cleanup_only: cleanupOnly, cleanup_receipts: cleanupReceipts, prior_performance_run: cleanupOnly ? 49150077099 : null,
  };
  console.log(JSON.stringify(result));
  writeFileSync(process.env.QA_RESULTS, JSON.stringify(result, null, 2));
  await browser.close();
}
if (benchmarkError || cleanupErrors.length) process.exitCode = 1;
