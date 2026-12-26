import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { confirmMobileSignin } from './forum-mobile-signin.mjs';

const website = 'https://staging.graviquest.com';
const forum = 'https://forum-staging.graviquest.com';
const essayPath = '/topic-answer-that-looked-right';
const historical = website + essayPath + '?annotation=11&level=researcher#essay-1';
const commentsPath = '/api/community/comments/answer-that-looked-right-essay-1-annotations/';
const revision = '3fa62081b3315cf71a69a4a0decb3d22c769843c';
const ownerId = 6;
const nativeUsername = 'gq_' + ownerId;
const sectionId = 'essay-1-a-rate-not-a-scandal';
const sectionTitle = 'A rate, not a scandal';
const { STAGING_ANNOTATION_QA_EMAIL, STAGING_ANNOTATION_QA_PASSWORD, GITHUB_RUN_ID, GQ_FORUM_EVIDENCE } = process.env;
assert(STAGING_ANNOTATION_QA_EMAIL && STAGING_ANNOTATION_QA_PASSWORD, 'Missing the protected credential pair for the existing verified Staging Annotation author');
assert(/^[1-9][0-9]{0,19}$/.test(GITHUB_RUN_ID ?? ''), 'Missing the GitHub Actions run ID');
assert(GQ_FORUM_EVIDENCE, 'Missing the evidence folder');
const marker = 'QA mobile run ' + GITHUB_RUN_ID;
const rootText = marker + ' | Which evidence distinguishes source-checking from citation formatting?';
const replyText = marker + ' reply | Compare each cited claim with the original paper.';
await mkdir(GQ_FORUM_EVIDENCE, { recursive: true });

const { chromium, devices } = await import(process.env.PLAYWRIGHT_MODULE);
const browser = await chromium.launch();
const context = await browser.newContext({ ...devices['Pixel 7'], reducedMotion: 'reduce' });
context.setDefaultTimeout(20000);
const page = await context.newPage();
const evidence = { revision, mobile: devices['Pixel 7'].viewport, run: GITHUB_RUN_ID };
let checkpoint = 'open login';
let created = false;
let rootId;
let topicId;
let replyId;
let failure;
let safeToCapture = false;

async function json(url) {
  const response = await context.request.get(url, { maxRedirects: 0 });
  assert.equal(response.status(), 200, 'Unexpected status from ' + new URL(url).pathname);
  return response.json();
}

async function currentRevision() {
  assert(process.env.GITHUB_REPOSITORY === 'hsdarestani/gravitas' && process.env.GH_TOKEN,
    'Missing the read-only workflow status check');
  const mutatingWorkflows = new Set([
    'staging-managed.yml',
    'staging-self-service.yml',
    'platform-staging.yml',
    'staging-email-delivery.yml',
    'staging-sso-runtime-inspection.yml',
  ]);
  const workflowRuns = await fetch('https://api.github.com/repos/hsdarestani/gravitas/actions/runs?event=push&per_page=100', {
    headers: { Accept: 'application/vnd.github+json', Authorization: 'Bearer ' + process.env.GH_TOKEN },
    redirect: 'error',
    signal: AbortSignal.timeout(10000),
  });
  assert.equal(workflowRuns.status, 200, 'Could not check the active Staging workflows');
  const active = (await workflowRuns.json()).workflow_runs.some(run => {
    const file = run.path.split('@')[0].split('/').at(-1);
    return mutatingWorkflows.has(file) && run.status !== 'completed';
  });
  assert(!active, 'Staging maintenance is active. The mobile browser test yields to that operation.');
  const release = await json(website + '/api/staging/release/');
  assert(release.environment === 'staging' && release.status === 'healthy' && release.revision === revision,
    'The reviewed Staging revision is no longer active');
}

async function websiteNotes() {
  return (await json(website + commentsPath)).comments;
}

async function poll(description, read) {
  const end = Date.now() + 60000;
  do {
    const value = await read();
    if (value) return value;
    await new Promise(resolve => setTimeout(resolve, 1200));
  } while (Date.now() < end);
  throw new Error(description + ' did not complete within 60 seconds');
}

function qaSource() {
  return website + essayPath + '?annotation=' + rootId + '#essay-1';
}

function nativeURL(value, post) {
  const url = new URL(value);
  assert.equal(url.origin, forum);
  const match = url.pathname.match(/^\/t\/(?:[^/]+\/)?([1-9]\d*)(?:\/([1-9]\d*))?\/?$/);
  assert(match && Number(match[2] ?? 1) === post, 'Unexpected native topic URL');
  return Number(match[1]);
}

async function clean() {
  const roots = (await websiteNotes()).filter(item => item.body === rootText && item.mine && item.parent_id === null);
  if (!roots.length && !rootId) return;
  assert(roots.every(item => Number.isSafeInteger(item.id)), 'The QA row is missing a valid ID');
  if (rootId) assert(roots.every(item => item.id === rootId), 'The browser submission and cleanup IDs disagreed');
  for (const root of roots) {
    if (root.discourse_url) topicId = nativeURL(root.discourse_url, 1);
    const csrf = (await context.cookies(website)).find(cookie =>
      cookie.name === 'gravitas_staging_csrftoken' && cookie.domain === new URL(website).hostname);
    assert(csrf, 'Missing Staging CSRF for test cleanup');
    const deleted = await context.request.delete(website + commentsPath + root.id + '/', {
      headers: { Origin: website, Referer: qaSource(), 'X-CSRFToken': csrf.value },
      maxRedirects: 0,
    });
    assert.equal(deleted.status(), 200, 'The disposable note could not be removed');
  }
  assert(!(await websiteNotes()).some(item => item.body === rootText || item.body === replyText),
    'Disposable website content remained after cleanup');
  if (topicId) {
    const guest = await browser.newContext();
    try {
      await poll('Guest Forum removal', async () => {
        const response = await guest.request.get(forum + '/t/' + topicId + '.json', { maxRedirects: 0 });
        return response.status() === 404;
      });
    } finally { await guest.close(); }
  }
  evidence.cleaned = true;
}

try {
  await context.route('**/*', route => {
    const url = new URL(route.request().url());
    const stage = url.origin === website || url.origin === forum;
    if (!stage && (route.request().isNavigationRequest() || !['GET', 'HEAD'].includes(route.request().method())))
      return route.abort();
    return route.continue();
  });
  assert(devices['Pixel 7'].hasTouch && page.viewportSize().width < 500);
  await page.goto(website + '/login#in', { waitUntil: 'domcontentloaded' });
  assert.equal(new URL(page.url()).origin, website);
  const login = page.locator('#p-in');
  await login.locator('#in-mail').fill(STAGING_ANNOTATION_QA_EMAIL);
  await login.locator('#in-pass').fill(STAGING_ANNOTATION_QA_PASSWORD);
  await login.getByRole('checkbox', { name: 'Keep me signed in' }).uncheck();
  const [response] = await Promise.all([
    page.waitForResponse(item =>
      item.url() === website + '/api/auth/login/' && item.request().method() === 'POST'),
    login.getByRole('button', { name: 'Sign in', exact: true }).tap(),
  ]);
  evidence.login = {};
  await confirmMobileSignin({
    response, context, website, expectedId: ownerId,
    readSession: () => json(website + '/api/auth/me/'),
    evidence: evidence.login,
  });
  await currentRevision();
  evidence.existingVerifiedOwner = true;

  checkpoint = 'create mobile annotation';
  await page.goto(historical, { waitUntil: 'domcontentloaded' });
  await page.locator('#tk-c-11.is-mine.is-on').waitFor();
  safeToCapture = true;
  await page.locator('[data-an-close]').evaluate(element => element.click());
  await page.waitForTimeout(300);
  assert(!(await page.locator('[data-apanel]').isVisible()), 'The mobile annotation sheet did not close');
  const heading = page.locator('#' + sectionId).getByRole('button', {
    name: /^(Annotate this section|\d+ annotations? on this section\. Add yours\.)$/,
  });
    // Scroll the reader to expose the button between the sticky header and
  // the mobile annotations sheet before sending the touch action. The previous
  // check aimed at `panel.top - 18` only. On a Pixel viewport that point can
  // still be under the sticky header, so the loop then keeps checking the same
  // obstructed point and reports a false reader failure. Place the button's
  // centre in the actual unobstructed band and verify the hit target there.
  let exposed = false;
  const exposure = [];
  for (let attempt = 0; attempt < 8 && !exposed; attempt++) {
    const result = await heading.evaluate(element => {
      const box = element.getBoundingClientRect();
      const rect = { top: box.top, bottom: box.bottom, left: box.left, right: box.right };
      const x = box.left + box.width / 2;
      const y = box.top + box.height / 2;
      const header = document.querySelector('.g-header');
      const panel = document.querySelector('[data-apanel]:not([hidden])');
      const headerBottom = header ? header.getBoundingClientRect().bottom : 0;
      const panelTop = panel ? panel.getBoundingClientRect().top : window.innerHeight;
      const safeTop = Math.max(12, headerBottom + 12);
      const safeBottom = Math.min(window.innerHeight - 12, panelTop - 12);
      const point = document.elementFromPoint(x, y);
      const hit = element.contains(point);
      const inBand = x >= 0 && x <= window.innerWidth && y >= safeTop && y <= safeBottom;
      if (hit && inBand) return { exposed: true, box: rect, safeTop, safeBottom, hit: point?.tagName };
      const target = safeTop + Math.max(0, safeBottom - safeTop) / 2;
      window.scrollBy({ top: y - target, behavior: 'instant' });
      return {
        exposed: false, box: rect, safeTop, safeBottom, hit: point?.tagName,
        target, viewport: { width: window.innerWidth, height: window.innerHeight },
      };
    });
    exposure.push({ attempt, ...result });
    exposed = result.exposed;
    if (!exposed) await new Promise(resolve => setTimeout(resolve, 200));
  }
  evidence.headingExposure = exposure;
  assert(exposed, 'The mobile reader could not expose the heading annotation control');
await heading.tap();
  const form = page.locator('form[data-an-form]');
  await form.getByRole('textbox', { name: 'Your note', exact: true }).fill(rootText);
  await currentRevision();
  created = true;
  const createResponse = page.waitForResponse(response =>
    response.url() === website + commentsPath && response.request().method() === 'POST');
  await form.getByRole('button', { name: 'Annotate', exact: true }).tap();
  const createdResponse = await createResponse;
  assert.equal(createdResponse.status(), 201, 'The mobile annotation did not save');
  const comment = (await createdResponse.json()).comment;
  assert(Number.isSafeInteger(comment.id) && comment.id > 12 && comment.mine && comment.body === rootText,
    'The returned annotation did not match the test');
  rootId = comment.id;
  const root = page.locator('#tk-c-' + rootId + '.is-mine');
  await root.locator('.tk-pending').waitFor();
  assert.equal(comment.anchor.heading, sectionTitle);
  evidence.annotation = rootId;

  checkpoint = 'publish the exact QA row';
  const moderation = await context.newPage();
  try {
    await moderation.goto(website + '/workspace/core/admin/moderation', { waitUntil: 'domcontentloaded' });
    const row = moderation.locator('.adm-row').filter({
      has: moderation.getByText(rootText, { exact: true }),
    });
    await row.waitFor();
    await currentRevision();
    const review = moderation.waitForResponse(response =>
      response.url() === website + '/api/platform/admin/site/comments/' + rootId + '/' &&
      response.request().method() === 'PATCH');
    await row.getByRole('button', { name: 'Publish', exact: true }).tap();
    const reviewed = await review;
    assert.equal(reviewed.status(), 200, 'The moderator action did not save');
    assert.equal((await reviewed.json()).comment.status, 'published');
  } finally { await moderation.close(); }
  const link = await poll('Website to native Forum', async () => {
    const notes = (await websiteNotes()).filter(item => item.body === rootText);
    assert.equal(notes.length, 1, 'Duplicate website annotation');
    return notes[0].discourse_url;
  });
  topicId = nativeURL(link, 1);
  evidence.topic = topicId;

  checkpoint = 'sign in to the native Forum from the mobile session';
  await page.goto(website + '/api/forum/resume/', { waitUntil: 'domcontentloaded' });
  await page.waitForURL(forum + '/');
  await page.getByRole('button', { name: 'Your account', exact: true }).waitFor();
  await page.goto(qaSource(), { waitUntil: 'domcontentloaded' });
  const open = root.getByRole('link', { name: 'Open in Forum', exact: true });
  assert.equal(await open.getAttribute('href'), link);
  await open.tap();
  const firstPost = page.locator('#post_1');
  await firstPost.getByText(rootText, { exact: true }).waitFor();
  assert.equal(nativeURL(page.url(), 1), topicId);
  assert(await firstPost.getByRole('link', { name: nativeUsername + "'s profile", exact: true }).first().isVisible(),
    'The native author did not match the verified website identity');
  assert(await firstPost.getByText('Source section: ' + sectionTitle, { exact: true }).isVisible(),
    'The annotation lost its section context');
  const original = firstPost.getByRole('link', { name: /^Original annotation on GraviQuest(?:\s|$)/ });
  assert.equal((await original.innerText()).trim(), 'Original annotation on GraviQuest');
  assert.equal(await original.getAttribute('href'), qaSource());
  await firstPost.locator('.cooked').screenshot({ path: join(GQ_FORUM_EVIDENCE, 'forum-mobile-source.png'), scale: 'css' });
  await original.tap();
  await page.waitForURL(qaSource());
  await page.locator('#tk-c-' + rootId + '.is-mine.is-on').waitFor();
  await open.tap();

  checkpoint = 'submit the native reply from the mobile composer';
  await page.locator('#post_1').getByRole('button', { name: /^Reply to post #1 by @gq_6$/ }).tap();
  const composer = page.getByRole('dialog', { name: 'Reply to topic' });
  const editor = composer.locator('[contenteditable="true"], textarea.d-editor-input').filter({ visible: true });
  await editor.fill(replyText);
  await currentRevision();
  await composer.getByRole('button', { name: 'Reply', exact: true }).tap();
  const nativeReply = page.locator('#post_2');
  await nativeReply.getByText(replyText, { exact: true }).waitFor();
  assert(await nativeReply.getByRole('link', { name: nativeUsername + "'s profile", exact: true }).first().isVisible(),
    'The native reply author did not match the existing account');

  checkpoint = 'verify the synchronized reply and stable mappings';
  const synchronized = await poll('Native Forum to website', async () => {
    const matches = (await websiteNotes()).filter(item => item.body === replyText);
    assert(matches.length < 2, 'The reply was duplicated');
    return matches[0];
  });
  assert(synchronized.mine && synchronized.parent_id === rootId, 'The reply lost its website author or parent');
  assert.equal(nativeURL(synchronized.discourse_url, 2), topicId);
  replyId = synchronized.id;
  evidence.reply = replyId;
  await page.reload();
  await nativeReply.getByText(replyText, { exact: true }).waitFor();
  assert.equal(await page.locator('.topic-post .cooked').getByText(replyText, { exact: true }).count(), 1);
  await page.goto(qaSource(), { waitUntil: 'domcontentloaded' });
  const localReply = page.locator('#tk-c-' + replyId + '.is-mine');
  await localReply.getByText(replyText, { exact: true }).waitFor();
  await localReply.locator('.tk-body').screenshot({ path: join(GQ_FORUM_EVIDENCE, 'annotation-mobile-reply.png'), scale: 'css' });
  assert.equal(await localReply.getByRole('link', { name: 'Open in Forum', exact: true }).getAttribute('href'), synchronized.discourse_url);
  const finalRows = await websiteNotes();
  assert.deepEqual(finalRows.filter(item => item.body === replyText).map(item => item.id), [replyId]);
  const finalRoots = finalRows.filter(item => item.body === rootText);
  assert.deepEqual(finalRoots.map(item => item.id), [rootId]);
  assert.equal(finalRoots[0].discourse_url, link);
  await currentRevision();
  evidence.bidirectional = true;
  evidence.authorAndSource = true;
  evidence.stableMappings = true;
} catch (error) {
  failure = error;
  console.error('Authenticated mobile check failed at ' + checkpoint);
  if (safeToCapture && !page.url().startsWith(website + '/login')) {
    // Capture only the disposable text, never an account menu or a sign-in form.
    await page.getByText(rootText, { exact: true }).first().screenshot({
      path: join(GQ_FORUM_EVIDENCE, 'annotation-mobile-failure.png'), scale: 'css', timeout: 3000,
    }).catch(() => {});
  }
} finally {
  if (created) {
    try { await clean(); }
    catch (error) { evidence.cleanupFailed = true; failure ??= error; }
  }
  evidence.checkpoint = checkpoint;
  await writeFile(join(GQ_FORUM_EVIDENCE, 'acceptance.json'), JSON.stringify(evidence, null, 2));
  await browser.close();
}
if (failure) {
  // Avoid Playwright traces, request bodies and sign-in input values in the log.
  const reason = failure.name === 'AssertionError' ? failure.message.split('\n')[0] : failure.name;
  console.error('Mobile acceptance did not pass. ' + reason + (evidence.cleanupFailed ? '. QA cleanup needs review.' : ''));
  process.exitCode = 1;
} else {
  assert(evidence.bidirectional && evidence.cleaned);
  console.log('Authenticated mobile synchronization and QA cleanup passed.');
}
