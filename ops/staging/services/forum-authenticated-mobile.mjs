import { returnToTopic } from './forum-return.mjs';
import { describeFailure } from './forum-qa-errors.mjs';
import { inspectPrior } from './forum-prior-qa.mjs';
import { verifyNative } from './forum-native-session.mjs';
import { qaTopic } from './forum-qa-topic.mjs';
import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { confirmMobileSignin } from './forum-mobile-signin.mjs';

const website = 'https://staging.graviquest.com';
const forum = 'https://forum-staging.graviquest.com';
const essayPath = '/topic-answer-that-looked-right';
const historical = website + essayPath + '?annotation=11&level=researcher#essay-1';
const commentsPath = '/api/community/comments/answer-that-looked-right-essay-1-annotations/';
const revision = process.env.STAGING_ANNOTATION_QA_REVISION;
assert(/^[a-f0-9]{40}$/.test(revision ?? ''), 'Missing the exact deployed Staging revision');
const ownerId = 6;
const nativeUsername = 'gq_' + ownerId;
const sectionId = 'essay-1-a-rate-not-a-scandal';
const sectionTitle = 'A rate, not a scandal';
const desktop = process.argv.includes('--desktop');
const layout = desktop ? 'desktop' : 'mobile';
const activate = target => desktop ? target.click() : target.tap();
const preflight = process.argv[2] === '--reader-preflight';
const { STAGING_ANNOTATION_QA_EMAIL, STAGING_ANNOTATION_QA_PASSWORD, GITHUB_RUN_ID, GQ_FORUM_EVIDENCE } = process.env;
assert(preflight || (STAGING_ANNOTATION_QA_EMAIL && STAGING_ANNOTATION_QA_PASSWORD), 'Missing the protected credential pair for the existing verified Staging Annotation author');
assert(/^[1-9][0-9]{0,19}$/.test(GITHUB_RUN_ID ?? ''), 'Missing the GitHub Actions run ID');
assert(GQ_FORUM_EVIDENCE, 'Missing the evidence folder');
const marker = 'QA ' + layout + ' run ' + GITHUB_RUN_ID;
const rootText = marker + ' | Which evidence distinguishes source-checking from citation formatting?';
const replyText = marker + ' reply | Compare each cited claim with the original paper.';
await mkdir(GQ_FORUM_EVIDENCE, { recursive: true });

const { chromium, devices } = await import(process.env.PLAYWRIGHT_MODULE);
const browser = await chromium.launch();
const context = await browser.newContext({ ...(desktop ? { viewport: { width: 1440, height: 1000 } } : devices['Pixel 7']), reducedMotion: 'reduce' });
context.setDefaultTimeout(20000);
const page = await context.newPage();
const evidence = { revision, layout, run: GITHUB_RUN_ID };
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
    'staging-annotation-worker.yml',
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
  return qaTopic(value, forum, post);
}

async function clean() {
  const roots = (await websiteNotes()).filter(item => item.body === rootText && item.mine && item.parent_id === null);
  if (!roots.length && !rootId) return;
  assert(roots.every(item => Number.isSafeInteger(item.id)), 'The QA row is missing a valid ID');
  if (rootId) assert(roots.every(item => item.id === rootId), 'The browser submission and cleanup IDs disagreed');
  for (const root of roots) {
    if (root.discourse_url) {
      const current = nativeURL(root.discourse_url, 1);
      if (topicId) assert.equal(current, topicId, 'Topic changed before cleanup');
      topicId = current;
    } else assert(!topicId, 'Published mapping disappeared before cleanup');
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

async function confirmMobileViewport() {
  if (desktop) {
    assert.deepEqual(page.viewportSize(), { width: 1440, height: 1000 });
    evidence.desktop = await page.evaluate(() => ({ width: innerWidth, finePointer: matchMedia('(pointer: fine)').matches }));
    assert(evidence.desktop.width === 1440 && evidence.desktop.finePointer);
    return;
  }
  evidence.mobile = await page.evaluate(() => ({
    width: window.innerWidth,
    height: window.innerHeight,
    coarsePointer: window.matchMedia('(pointer: coarse)').matches,
  }));
  assert.deepEqual(page.viewportSize(), devices['Pixel 7'].viewport);
  assert(evidence.mobile.width === devices['Pixel 7'].viewport.width && evidence.mobile.coarsePointer,
    'The browser is not using the Pixel 7 mobile layout and touch input');
}

async function openMobileHeadingComposer() {
  // The Annotation sheet must stay open because it renders the heading buttons.
  const panel = page.locator('[data-apanel]:not([hidden])');
  await panel.waitFor({ state: 'visible' });
  const heading = page.locator('#' + sectionId).getByRole('button', {
    name: /^(Annotate this section|\d+ annotations? on this section\. Add yours\.)$/,
  });
  if (desktop) {
    await heading.click();
    const form = panel.locator('form[data-an-form]');
    await form.getByText(sectionTitle, { exact: true }).waitFor();
    return form;
  }
  const exposure = [];
  evidence.headingExposure = exposure;
  for (const fraction of [0.5, 0.8, 0.2]) {
    const result = await heading.evaluate(async (button, fraction) => {
      const rail = document.querySelector('.tq-toc');
      const header = document.querySelector('.g-header');
      const sheet = document.querySelector('[data-apanel]:not([hidden])');
      const bounds = () => ({
        top: Math.max(0, rail?.getBoundingClientRect().bottom ?? 0, header?.getBoundingClientRect().bottom ?? 0),
        bottom: Math.min(window.innerHeight, sheet.getBoundingClientRect().top),
      });
      const { top, bottom } = bounds();
      const original = button.getBoundingClientRect();
      const target = top + (bottom - top) * fraction;
      window.scrollBy({ top: original.top + original.height / 2 - target, behavior: 'instant' });
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));

      const band = bounds();
      const rect = button.getBoundingClientRect();
      const visibleTop = Math.max(band.top, rect.top);
      const visibleBottom = Math.min(band.bottom, rect.bottom);
      const visibleLeft = Math.max(0, rect.left);
      const visibleRight = Math.min(window.innerWidth, rect.right);
      const hits = new Set();
      for (const row of [0.5, 0.75, 0.25]) {
        if (visibleBottom - visibleTop < 2 || visibleRight - visibleLeft < 2) break;
        const y = Math.floor(visibleTop + (visibleBottom - visibleTop) * row);
        for (const column of [0.5, 0.25, 0.75]) {
          const x = Math.floor(visibleLeft + (visibleRight - visibleLeft) * column);
          const hit = document.elementFromPoint(x, y);
          if (button.contains(hit)) return { exposed: true, x, y, band };
          hits.add(hit?.tagName ?? 'none');
        }
      }
      return { exposed: false, band, visibleTop, visibleBottom, hits: [...hits] };
    }, fraction);
    exposure.push(result);
    if (!result.exposed) continue;
    await page.touchscreen.tap(result.x, result.y);
    const form = panel.locator('form[data-an-form]');
    await form.getByText(sectionTitle, { exact: true }).waitFor();
    return form;
  }
  throw new Error('The mobile reader could not expose a touch target between the navigation and the open sheet');
}

if (preflight) {
  try {
    await page.goto(historical, { waitUntil: 'domcontentloaded' });
    await page.locator('#tk-c-11.is-on').waitFor();
    await confirmMobileViewport();
    await openMobileHeadingComposer();
    evidence.composerOpened = true;
  } finally {
    console.log(JSON.stringify(evidence, null, 2));
    await browser.close();
  }
  process.exit(0);
}

try {
  await context.route('**/*', route => {
    const url = new URL(route.request().url());
    const stage = url.origin === website || url.origin === forum;
    if (!stage && (route.request().isNavigationRequest() || !['GET', 'HEAD'].includes(route.request().method())))
      return route.abort();
    return route.continue();
  });
  await page.goto(website + '/login#in', { waitUntil: 'domcontentloaded' });
  assert.equal(new URL(page.url()).origin, website);
  await confirmMobileViewport();
  const login = page.locator('#p-in');
  await login.locator('#in-mail').fill(STAGING_ANNOTATION_QA_EMAIL);
  await login.locator('#in-pass').fill(STAGING_ANNOTATION_QA_PASSWORD);
  await login.getByRole('checkbox', { name: 'Keep me signed in' }).uncheck();
  const [response] = await Promise.all([
    page.waitForResponse(item =>
      item.url() === website + '/api/auth/login/' && item.request().method() === 'POST'),
    activate(login.getByRole('button', { name: 'Sign in', exact: true })),
  ]);
  evidence.login = {};
  await confirmMobileSignin({
    response, context, website, expectedId: ownerId,
    readSession: () => json(website + '/api/auth/me/'),
    evidence: evidence.login,
  });
  await currentRevision();
  evidence.existingVerifiedOwner = true;

  await verifyNative(page, nativeUsername, desktop, evidence, step => { checkpoint = step; }, poll);
  await currentRevision();

  if (!desktop) {
    checkpoint = 'inspect prior Staging QA annotation 22';
    const prior = evidence.prior22 = {};
    let match;
    try {
      match = await inspectPrior(await websiteNotes(), json, prior);
    } catch (error) {
      prior.exception = describeFailure(error, checkpoint);
      prior.needsReview = true;
    }
    if (match) {
      checkpoint = 'withdraw verified prior Staging QA annotation 22';
      await currentRevision();
      const again = await inspectPrior(await websiteNotes(), json, prior);
      assert(again && again.id === match.id && again.url === match.url, 'Prior mapping changed');
      const csrf = (await context.cookies(website)).find(c =>
        c.name === 'gravitas_staging_csrftoken' && c.domain === new URL(website).hostname);
      assert(csrf);
      const removed = await context.request.delete(website + commentsPath + '22/', {
        headers: { Origin: website, Referer: historical, 'X-CSRFToken': csrf.value }, maxRedirects: 0,
      });
      assert.equal(removed.status(), 200);
      assert(!(await websiteNotes()).some(n => n.id === 22));
      const guest = await browser.newContext();
      try {
        await poll('Prior QA topic removal', async () =>
          (await guest.request.get(forum + '/t/' + match.id + '.json', { maxRedirects: 0 })).status() === 404);
      } finally { await guest.close(); }
      prior.cleaned = true;
    }
  }

  checkpoint = 'create mobile annotation';
  await page.goto(historical, { waitUntil: 'domcontentloaded' });
  await page.locator('#tk-c-11.is-mine.is-on').waitFor();
  safeToCapture = true;
  const form = await openMobileHeadingComposer();
  await form.getByRole('textbox', { name: 'Your note', exact: true }).fill(rootText);
  await currentRevision();
  created = true;
  const createResponse = page.waitForResponse(response =>
    response.url() === website + commentsPath && response.request().method() === 'POST');
  await activate(form.getByRole('button', { name: 'Annotate', exact: true }));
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
    await activate(row.getByRole('button', { name: 'Publish', exact: true }));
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
  evidence.mapping = { root: rootId, topic: topicId, post: 1 };

  checkpoint = 'verify original annotation and native destination';
  await page.goto(qaSource(), { waitUntil: 'domcontentloaded' });
  const open = root.getByRole('link', { name: 'Open in Forum', exact: true })
    .and(page.locator('a[href="' + forum + '/t/' + topicId + '/1"]'));
  assert.equal(await open.getAttribute('href'), link);
  checkpoint = 'first Open in Forum tap';
  await activate(open);
  const firstPost = page.locator('#post_1');
  checkpoint = 'first native post and author';
  await firstPost.getByText(rootText, { exact: true }).waitFor();
  assert.equal(nativeURL(page.url(), 1), topicId);
  assert(await firstPost.getByRole('link', { name: nativeUsername + "'s profile", exact: true }).first().isVisible(),
    'The native author did not match the verified website identity');
  assert(await firstPost.getByText('Source section: ' + sectionTitle, { exact: true }).isVisible(),
    'The annotation lost its section context');
  checkpoint = 'native section backlink';
  const original = firstPost.getByRole('link', { name: /^Original annotation on GraviQuest(?:\s|$)/ });
  assert.equal((await original.innerText()).trim(), 'Original annotation on GraviQuest');
  assert.equal(await original.getAttribute('href'), qaSource());
  checkpoint = 'native source screenshot';
  await firstPost.locator('.cooked').screenshot({ path: join(GQ_FORUM_EVIDENCE, 'forum-mobile-source.png'), scale: 'css' });
  await returnToTopic({
    page, source: qaSource(), root: page.locator('#tk-c-' + rootId + '.is-mine.is-on'),
    open, firstPost, original, activate, forum, link, topicId,
    content: firstPost.getByText(rootText, { exact: true }), step: s => { checkpoint = s; }, evidence,
  });
  checkpoint = 'verify revision after second native visit';
  await currentRevision();

  checkpoint = 'submit the native reply from the mobile composer';
  await activate(page.locator('#post_1').getByRole('button', { name: /^Reply to post #1 by @gq_6$/ }));
  const composer = page.getByRole('dialog', { name: 'Reply to topic' });
  const editor = composer.locator('[contenteditable="true"], textarea.d-editor-input').filter({ visible: true });
  checkpoint = 'native reply editor';
  await editor.fill(replyText);
  await currentRevision();
  checkpoint = 'publish native reply';
  await activate(composer.getByRole('button', { name: 'Reply', exact: true }));
  checkpoint = 'native reply content and author';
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
  evidence.replyMapping = { reply: replyId, parent: synchronized.parent_id, topic: topicId, post: 2 };
  checkpoint = 'native post persistence and duplicate counts';
  await page.reload();
  await firstPost.getByText(rootText, { exact: true }).waitFor();
  assert.equal(await page.locator('.topic-post .cooked').getByText(rootText, { exact: true }).count(), 1);
  await nativeReply.getByText(replyText, { exact: true }).waitFor();
  assert.equal(await page.locator('.topic-post .cooked').getByText(replyText, { exact: true }).count(), 1);
  await page.goto(qaSource(), { waitUntil: 'domcontentloaded' });
  checkpoint = 'website reply persistence and link';
  const localReply = page.locator('#tk-c-' + replyId + '.is-mine');
  await localReply.getByText(replyText, { exact: true }).waitFor();
  await localReply.locator('.tk-body').screenshot({ path: join(GQ_FORUM_EVIDENCE, 'annotation-mobile-reply.png'), scale: 'css' });
  assert.equal(await localReply.getByRole('link', { name: 'Open in Forum', exact: true }).getAttribute('href'), synchronized.discourse_url);
  checkpoint = 'final mapping and duplicate checks';
  const finalRows = await websiteNotes();
  assert.deepEqual(finalRows.filter(item => item.body === replyText).map(item => item.id), [replyId]);
  const finalRoots = finalRows.filter(item => item.body === rootText);
  assert.deepEqual(finalRoots.map(item => item.id), [rootId]);
  assert.equal(finalRoots[0].discourse_url, link);
  await currentRevision();
  evidence.bidirectional = true;
  evidence.authorAndSource = true;
  evidence.author = nativeUsername;
  evidence.stableMappings = true;
  evidence.duplicateFree = true;
} catch (error) {
  failure = error;
  evidence.failure = describeFailure(error, checkpoint);
  console.error(JSON.stringify(evidence.failure));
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
    catch (error) {
      evidence.cleanupFailed = true;
      evidence.cleanupException = describeFailure(error, 'QA cleanup');
      console.error(JSON.stringify(evidence.cleanupException));
      failure ??= error;
    }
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
