const assert = require('node:assert/strict');
const {randomUUID} = require('node:crypto');
const fs = require('node:fs/promises');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright-core');

const origin = process.env.SUPPORT_QA_ORIGIN || 'https://staging.graviquest.com';
const local = /^http:\/\/127\.0\.0\.1:\d+$/.test(origin);
const output = process.env.SUPPORT_QA_OUTPUT;
const revision = process.env.SUPPORT_QA_REVISION;
const visual = '/api/release-center/visual/';
const changes = '/api/release-center/changes/';
const team = '/api/platform/team/';
const title = 'Support copy browser QA ' + randomUUID().slice(0, 8);

async function checked(response, expected = 200) {
  if (response.status() !== expected) {
    const error = (await response.json().catch(() => ({}))).error;
    assert.equal(response.status(), expected, `${new URL(response.url()).pathname}${error ? ' · ' + error : ''}`);
  }
  return response.json();
}

async function write(context, endpoint, data, method = 'POST', expected = 200) {
  const csrf = (await context.cookies()).find(cookie => cookie.name.endsWith('csrftoken'));
  assert.ok(csrf, 'CSRF cookie');
  return checked(await context.request.fetch(origin + endpoint, {
    method, data, headers: {Origin: origin, 'X-CSRFToken': csrf.value},
  }), expected);
}

async function signIn(context, email, password) {
  await checked(await context.request.get(origin + '/api/auth/csrf/'));
  const session = await write(context, '/api/auth/login/', {email, password, keep: false});
  assert.equal(session.ok, true);
}

function changeLink(id) {
  return `${origin}/workspace/core/releases?change=${id}`;
}

async function capture(page, name) {
  if (output) await page.screenshot({path: path.join(output, name + '.png')});
}

async function run() {
  assert.ok(local || origin === 'https://staging.graviquest.com', 'Support QA is staging-only');
  assert.ok(local || /^[a-f0-9]{40}$/.test(revision || ''), 'Exact staging SHA is required');
  if (output) await fs.mkdir(output, {recursive: true});
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM || undefined,
    args: local ? ['--no-proxy-server'] : [],
  });
  const guest = await browser.newContext({viewport: {width: 390, height: 900}});
  const owner = await browser.newContext({viewport: {width: 1440, height: 1000}});
  const admin = await browser.newContext({viewport: {width: 1440, height: 1000}});
  const home = await guest.newPage();
  const author = await owner.newPage();
  const reviewer = await admin.newPage();
  let fixture, published, restored, restoration;
  const checkoutRequests = [];
  const submit = (page, label) => page.getByRole('button', {name: label, exact: true}).click();
  const changeID = page => Number(new URL(page.url()).searchParams.get('change'));

  async function reviewOnPage(id, page, actor) {
    await page.goto(changeLink(id));
    for (const action of ['Start validation', 'Ready for QA', 'Start review', 'Approve']) {
      await page.getByRole('button', {name: action, exact: true}).waitFor();
      if (['Ready for QA', 'Approve'].includes(action)) {
        await page.getByLabel('Review or validation note').fill('Synthetic staging browser acceptance.');
      }
      const request = page.waitForResponse(response => new URL(response.url()).pathname === changes + id + '/'
        && response.request().method() === 'POST');
      await submit(page, action);
      await checked(await request);
    }
    await page.getByRole('button', {name: 'Publish to isolated preview'}).waitFor();
    await submit(page, 'Publish to isolated preview');
    await page.getByRole('link', {name: 'Open staging Support page'}).waitFor();
    const result = await checked(await actor.request.get(origin + changes + id + '/'));
    assert.equal(result.change.state, 'released');
  }

  async function restorePublicCopy() {
    const current = (await checked(await owner.request.get(origin + changes + published + '/'))).change;
    if (current.state === 'rolled_back') return;
    if (!restoration) {
      const prior = current.history.find(event => event.action === 'restoration_requested');
      if (prior) restoration = prior.evidence.restoration_change;
    }
    if (!restoration) {
      restoration = (await write(owner, changes + published + '/', {
        action: 'restore', sequence: current.sequence,
      }, 'POST', 201)).change.id;
    }
    let change = (await checked(await owner.request.get(origin + changes + restoration + '/'))).change;
    const steps = {
      draft: [owner, 'submit'],
      submitted: [admin, 'validate'],
      awaiting_validation: [admin, 'ready'],
      ready_for_qa: [admin, 'review'],
      in_review: [admin, 'approve'],
      approved: [admin, 'rehearse'],
    };
    for (let remaining = 6; change.state !== 'released' && remaining > 0; remaining--) {
      const [actor, action] = steps[change.state];
      change = (await write(actor, changes + change.id + '/', {
        action, sequence: change.sequence, note: 'Restore staging copy after browser acceptance.',
      })).change;
    }
    assert.equal(change.state, 'released', 'Staging copy restored');
  }

  try {
    assert.equal((await home.goto(origin + '/support')).status(), 200);
    await home.locator('#submit').waitFor();
    const orbit = home.locator('.orbit .satellite');
    assert.equal(await orbit.evaluate(node => getComputedStyle(node).animationName), 'rotate');
    assert.deepEqual(await home.locator('.amount').evaluateAll(nodes => nodes.map(node => node.dataset.amount)),
      ['5', '10', '25', '50']);
    assert.ok(await home.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    assert.equal(await home.getByRole('link', {name: 'Edit Page'}).count(), 0);
    assert.equal((await guest.request.get(origin + visual)).status(), 401);
    await capture(home, 'support-mobile-dark');
    await home.locator('#theme').click();
    assert.equal(await home.locator('html').getAttribute('data-theme'), 'light');
    await home.locator('#custom').fill('0.50');
    assert.equal(await home.locator('#submit').isDisabled(), true);
    await home.locator('#custom').fill('13.50');
    assert.equal(await home.locator('#once').getAttribute('aria-pressed'), 'true');
    home.on('request', request => checkoutRequests.push(request.url()));
    await home.locator('#submit').click();
    await home.locator('dialog[open]').waitFor();
    assert.match(await home.locator('#confirmation').innerText(), /One-time contribution:\s*€13\.5/);
    await capture(home, 'support-mobile-mock-checkout');
    await home.locator('#close').click();
    assert.deepEqual(checkoutRequests, []);
    await home.locator('#monthly').click();
    assert.equal(await home.locator('[data-amount="10"]').getAttribute('aria-pressed'), 'true');

    await signIn(owner, process.env.STAGE_OWNER_EMAIL, process.env.STAGE_OWNER_PASSWORD);
    if (!local) {
      const meta = await checked(await owner.request.get(origin + '/api/staging/release/'));
      assert.equal(meta.revision, revision);
    }
    const fixtureEmail = `support-qa-${randomUUID()}@example.com`;
    const password = 'Temporary-QA!8-' + randomUUID();
    const person = await write(owner, team, {
      name: 'Support Browser QA', email: fixtureEmail, role: 'member', password, send_setup: false,
    }, 'POST', 201);
    fixture = person.member.id;
    await signIn(admin, fixtureEmail, password);
    assert.equal((await admin.request.get(origin + visual)).status(), 403);
    await write(owner, team + fixture + '/', {
      name: 'Support Browser QA', email: fixtureEmail, role: 'admin', is_active: true,
    }, 'PATCH');
    await reviewer.goto(origin + '/support');
    await reviewer.getByRole('link', {name: 'Edit Page'}).waitFor();

    await author.goto(origin + '/support');
    await capture(author, 'support-desktop-dark');
    await author.getByRole('link', {name: 'Edit Page'}).click();
    const inspector = author.getByLabel('Element or property');
    const proposed = author.getByLabel('Proposed value');
    const frame = author.frameLocator('iframe[title="Editable page preview"]');
    const field = id => frame.locator(`[data-visual-field="${id}"]`);
    await inspector.waitFor();
    await field('heading').waitFor();
    assert.equal(await author.getByLabel('Page', {exact: true}).inputValue(), 'support');
    const catalog = await checked(await owner.request.get(origin + visual));
    const support = catalog.pages.find(row => row.id === 'support');
    assert.equal(await inspector.locator('option').count(), support.fields.length);
    assert.equal(await frame.locator('[data-visual-field]').count(), support.fields.length);
    for (const label of ['founding_patron_description', 'supporter_benefit', 'once_confirmation', 'custom_placeholder']) {
      await inspector.selectOption(label);
      assert.ok(await proposed.inputValue());
      assert.equal(await field(label).isVisible(), true);
    }
    await inspector.selectOption('heading_accent');
    const original = await proposed.inputValue();
    const first = 'space to explore.';
    const second = 'space to explore together.';
    await field('heading_accent').click();
    assert.equal(await inspector.inputValue(), 'heading_accent');
    await proposed.fill(first);
    assert.equal(await field('heading_accent').textContent(), first);
    await submit(author, 'Undo');
    assert.equal(await field('heading_accent').textContent(), original);
    await submit(author, 'Redo');
    assert.equal(await field('heading_accent').textContent(), first);
    await author.getByLabel('Preview theme').selectOption('light');
    await author.getByLabel('Preview width').selectOption('390');
    assert.equal(await frame.locator('html').getAttribute('data-theme'), 'light');
    assert.equal(await frame.locator('html').evaluate(node => node.clientWidth), 390);
    await capture(author, 'support-visual-editor');
    await author.getByLabel('Change title').fill(title);
    await submit(author, 'Save draft');
    await author.getByRole('heading', {name: title}).waitFor();
    const id = changeID(author);
    assert.ok(id);
    await author.reload();
    await author.getByRole('heading', {name: title}).waitFor();
    await author.getByRole('link', {name: 'Revise in Visual Editor'}).click();
    await inspector.selectOption('heading_accent');
    assert.equal(await proposed.inputValue(), first);
    await proposed.fill(second);
    await submit(author, 'Save and submit');
    await author.getByRole('link', {name: 'Open draft preview'}).waitFor();
    const draftPreview = await author.getByRole('link', {name: 'Open draft preview'}).getAttribute('href');
    const preview = await owner.newPage();
    await preview.goto(origin + draftPreview);
    assert.equal(await preview.locator('[data-visual-field="heading_accent"]').textContent(), second);
    await preview.close();
    await author.getByText('Review history and versions', {exact: true}).click();
    await author.getByText(/^Revision 1 · /).waitFor();
    await author.getByText(/^Revision 2 · /).waitFor();
    assert.equal(await author.getByRole('button', {name: 'Start validation'}).count(), 0);
    await capture(author, 'support-release-history');

    published = id;
    await reviewOnPage(id, reviewer, admin);
    await home.reload();
    assert.equal(await home.locator('[data-visual-field="heading_accent"]').textContent(), second);
    await author.goto(changeLink(id));
    await submit(author, 'Draft a restoration');
    await author.getByRole('heading', {name: 'Restore ' + title}).waitFor();
    await author.getByRole('link', {name: 'Open draft preview'}).waitFor();
    const restorePreview = await author.getByRole('link', {name: 'Open draft preview'}).getAttribute('href');
    restoration = Number(new URL(restorePreview, origin).searchParams.get('change'));
    assert.ok(restoration && restoration !== id);
    await submit(author, 'Submit for review');
    await reviewOnPage(restoration, reviewer, admin);
    restored = true;
    await home.reload();
    assert.equal(await home.locator('[data-visual-field="heading_accent"]').textContent(), original);
    await author.goto(changeLink(id));
    await author.getByText(/Revision 2 · Restored/).waitFor();
    await capture(author, 'support-release-restored');
    if (output) {
      await fs.writeFile(path.join(output, 'acceptance.json'), JSON.stringify({
        origin, revision: revision || 'local', editableFields: support.fields.length,
        publicDesktopAndMobile: true, mockCheckout: true, accessChecks: true,
        undoRedo: true, savedAndReloaded: true, independentReview: true, originalCopyRestored: true,
        change: id, restoration,
      }, null, 2));
    }
    console.log(`Support browser acceptance passed. Change ${id}, restoration ${restoration}.`);
  } finally {
    try {
      if (published && !restored) {
        const {change} = await checked(await owner.request.get(origin + changes + published + '/'));
        if (change.state === 'released') await restorePublicCopy();
      }
    } finally {
      try {
        if (fixture) await write(owner, team + fixture + '/', {is_active: false}, 'PATCH');
      } finally {
        await browser.close();
      }
    }
  }
}

run().catch(error => { console.error(error); process.exitCode = 1; });
