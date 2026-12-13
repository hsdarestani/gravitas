const assert = require('node:assert/strict');
const {randomBytes, randomUUID} = require('node:crypto');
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
    const body = await response.json().catch(() => ({}));
    const reason = body.error === 'password_invalid' && [
      [/too similar/i, 'similarity'],
      [/too short/i, 'length'],
      [/too common/i, 'common password'],
      [/entirely numeric/i, 'numeric password'],
    ].find(([pattern]) => body.messages?.some(message => pattern.test(message)))?.[1];
    const error = body.error ? ` · ${body.error}` : '';
    assert.equal(response.status(), expected, `${new URL(response.url()).pathname}${error}${reason ? ` (${reason})` : ''}`);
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
  let fixture, published, restored, restoration, evidence;
  const checkoutRequests = [];
  const submit = (page, label) => page.getByRole('button', {name: label, exact: true}).click();
  const changeID = page => Number(new URL(page.url()).searchParams.get('change'));

  async function checkStagingRevision() {
    if (local) return;
    const meta = await checked(await owner.request.get(origin + '/api/staging/release/'));
    assert.equal(meta.revision, revision);
  }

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
    await home.locator('[data-amount="50"]').click();
    await home.locator('#submit').click();
    await home.locator('dialog[open]').waitFor();
    assert.match(await home.locator('#confirmation').innerText(), /Monthly contribution:\s*€50/);
    await home.locator('#close').click();
    assert.deepEqual(checkoutRequests, []);

    await signIn(owner, process.env.STAGE_OWNER_EMAIL, process.env.STAGE_OWNER_PASSWORD);
    await checkStagingRevision();
    const roster = await checked(await owner.request.get(origin + team));
    assert.ok(roster.counts.core_admins >= 1, 'An existing active Core manager is required for fixture cleanup');
    const fixtureEmail = `support-qa-${randomUUID()}@example.com`;
    // UUID-shaped passwords can be similar to UUID-shaped usernames under Django's validator.
    const password = randomBytes(32).toString('base64url') + '!A9';
    const person = await write(owner, team, {
      name: 'Support Browser QA', email: fixtureEmail, role: 'member', password, send_setup: false,
      create_account: !local,
    }, 'POST', 201);
    fixture = person.member.id;
    assert.equal(person.created_user, true);
    assert.equal(person.email_sent, false);
    await signIn(admin, fixtureEmail, password);
    assert.equal((await admin.request.get(origin + visual)).status(), 403);
    await reviewer.goto(origin + '/support');
    assert.equal(await reviewer.getByRole('link', {name: 'Edit Page'}).count(), 0);
    await write(owner, team + fixture + '/', {
      name: 'Support Browser QA', email: fixtureEmail, role: 'admin', is_active: true,
    }, 'PATCH');
    await reviewer.goto(origin + '/support');
    await reviewer.getByRole('link', {name: 'Edit Page'}).waitFor();
    const adminCatalog = await checked(await admin.request.get(origin + visual));
    assert.deepEqual(adminCatalog.capabilities, {author: true, review: true, rehearse: true});

    await author.goto(origin + '/support');
    await capture(author, 'support-desktop-dark');
    await author.getByRole('link', {name: 'Edit Page'}).click();
    const inspector = author.getByLabel('Element or property');
    const proposed = author.getByLabel('Proposed value');
    const frame = author.frameLocator('iframe[title="Editable page preview"]');
    const field = id => frame.locator(`[data-visual-field="${id}"]`);
    const readField = (surface, id) => surface.locator(`[data-visual-field="${id}"]`).evaluate(element => {
      const attribute = element.dataset.visualAttribute;
      if (attribute) return element.getAttribute(attribute);
      if (element instanceof HTMLMetaElement) return element.content;
      return element.textContent;
    });
    await inspector.waitFor();
    await field('heading').waitFor();
    assert.equal(await author.getByLabel('Page', {exact: true}).inputValue(), 'support');
    const catalog = await checked(await owner.request.get(origin + visual));
    assert.deepEqual(catalog.capabilities, {author: true, review: true, rehearse: true});
    const support = catalog.pages.find(row => row.id === 'support');
    const fieldIDs = support.fields.map(spec => spec.id);
    assert.equal(fieldIDs.length, 88);
    assert.equal(new Set(fieldIDs).size, 88);
    assert.deepEqual(await inspector.locator('option').evaluateAll(options => options.map(option => option.value)), fieldIDs);
    assert.deepEqual((await frame.locator('[data-visual-field]').evaluateAll(markers =>
      markers.map(marker => marker.dataset.visualField))).sort(), [...fieldIDs].sort());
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
    const originalValues = {heading_accent: original};
    const draftValues = {heading_accent: first};
    for (const spec of support.fields) {
      if (spec.id === 'heading_accent') continue;
      assert.equal(spec.type, 'text', spec.id);
      await inspector.selectOption(spec.id);
      originalValues[spec.id] = await proposed.inputValue();
      assert.ok(originalValues[spec.id], spec.id);
      const candidate = `QA ${spec.id.replaceAll('_', ' ')}`.slice(0, spec.limit);
      draftValues[spec.id] = candidate === originalValues[spec.id] ? 'QA verified copy' : candidate;
      await proposed.fill(draftValues[spec.id]);
      assert.equal(await readField(frame, spec.id), draftValues[spec.id], spec.id);
    }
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
    const draft = (await checked(await owner.request.get(origin + changes + id + '/'))).change;
    assert.equal(draft.state, 'draft');
    assert.deepEqual(draft.before, originalValues);
    assert.deepEqual(draft.after, draftValues);
    await author.reload();
    await author.getByRole('heading', {name: title}).waitFor();
    await author.getByRole('link', {name: 'Revise in Visual Editor'}).click();
    for (const id of fieldIDs) {
      await inspector.selectOption(id);
      assert.equal(await proposed.inputValue(), draftValues[id], id);
      assert.equal(await readField(frame, id), draftValues[id], id);
      if (id !== 'heading_accent') await proposed.fill(originalValues[id]);
    }
    await inspector.selectOption('heading_accent');
    assert.equal(await proposed.inputValue(), first);
    await proposed.fill(second);
    await submit(author, 'Save and submit');
    await author.getByRole('link', {name: 'Open draft preview'}).waitFor();
    const submitted = (await checked(await owner.request.get(origin + changes + id + '/'))).change;
    assert.equal(submitted.state, 'submitted');
    assert.deepEqual(submitted.after, {heading_accent: second});
    const draftPreview = await author.getByRole('link', {name: 'Open draft preview'}).getAttribute('href');
    const preview = await owner.newPage();
    await preview.goto(origin + draftPreview);
    assert.equal(await preview.locator('[data-visual-field="heading_accent"]').textContent(), second);
    await preview.close();
    await author.getByText('Review history and versions', {exact: true}).click();
    await author.getByText(/^Revision 1 · /).waitFor();
    await author.getByText(/^Revision 2 · /).waitFor();
    assert.equal(await author.getByRole('button', {name: 'Start validation'}).count(), 0);
    const ownReview = await write(owner, changes + id + '/', {
      action: 'validate', sequence: submitted.sequence,
    }, 'POST', 403);
    assert.equal(ownReview.error, 'independent_reviewer_required');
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
    evidence = {
      origin, revision: revision || 'local', editableFields: fieldIDs.length,
      verifiedFields: fieldIDs,
      publicDesktopAndMobile: true, mockCheckout: true, accessChecks: true,
      undoRedo: true, savedAndReloaded: true, independentReview: true, originalCopyRestored: true,
      change: id, restoration,
    };
  } finally {
    try {
      if (published && !restored) {
        const {change} = await checked(await owner.request.get(origin + changes + published + '/'));
        if (change.state === 'released') await restorePublicCopy();
      }
    } finally {
      try {
        if (fixture) {
          const endpoint = team + fixture + '/';
          const disabled = await write(owner, endpoint, {is_active: false, role: 'member'}, 'PATCH');
          assert.equal(disabled.member.is_active, false);
          assert.equal(disabled.member.role, 'member');
          const removed = await write(owner, endpoint, {}, 'DELETE');
          assert.equal(removed.removed_from_core, true);
          assert.equal((await owner.request.get(origin + endpoint)).status(), 404);
          assert.equal((await admin.request.get(origin + visual)).status(), 401);
          console.log('Temporary reviewer deactivated and removed from Core Team.');
        }
        await checkStagingRevision();
      } finally {
        await browser.close();
      }
    }
  }
  if (output) {
    await fs.writeFile(path.join(output, 'acceptance.json'), JSON.stringify({
      ...evidence, temporaryReviewerRemoved: true,
    }, null, 2));
  }
  console.log(`Support browser acceptance passed. Verified ${evidence.editableFields} editable fields, change ${evidence.change}, restoration ${restoration}.`);
}

run().catch(error => { console.error(error); process.exitCode = 1; });
