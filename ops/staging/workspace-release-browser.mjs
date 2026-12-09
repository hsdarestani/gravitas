import assert from 'node:assert/strict';

const origin = 'https://staging.graviquest.com';
const {chromium} = await import(process.env.PLAYWRIGHT_MODULE);
const browser = await chromium.launch({executablePath: '/usr/bin/google-chrome', headless: true});

async function login(context) {
  assert.equal((await context.request.get(origin + '/api/auth/csrf/')).status(), 200);
  const csrf = (await context.cookies(origin)).find(cookie => cookie.name === 'gravitas_staging_csrftoken');
  assert.ok(csrf?.value);
  const login = await context.request.post(origin + '/api/auth/login/', {
    headers: {'X-CSRFToken': csrf.value, Origin: origin, Referer: origin + '/login'},
    data: {email: process.env.STAGE_OWNER_EMAIL, password: process.env.STAGE_OWNER_PASSWORD, keep: false},
    maxRedirects: 0,
  });
  assert.equal((await login.json()).ok, true);
  const release = await context.request.get(origin + '/api/staging/release/');
  assert.equal((await release.json()).revision, process.env.STAGE_EXPECTED_REVISION);
  const state = await (await context.request.get(origin + '/api/workspace-v2/state/')).json();
  const project = state.projects.find(entry => entry.title === `QA #452 · Managed performance (${state.actor.id})`);
  assert.ok(project?.can_edit && project.owner_id === state.actor.id && !project.archived);
  return project;
}

async function workspace(viewport, theme) {
  const context = await browser.newContext({viewport, reducedMotion: 'reduce'});
  try {
    const project = await login(context);
    await context.addInitScript(value => localStorage.setItem('gq-flow-theme', value), theme);
    const page = await context.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.name));
    const base = `${origin}/workspace-v2`;
    const projectRoute = `${base}#page=area&area=area-${project.process_id}&project=${project.id}`;
    await page.goto(projectRoute, {waitUntil: 'domcontentloaded'});
    const main = page.getByRole('main');
    await main.getByRole('heading', {name: project.title, exact: true}).waitFor();
    const projectViews = ['Flowchart', 'Stages', 'Board', 'Milestones & updates', 'Notes', 'Project report'];
    for (const name of projectViews) {
      await main.getByRole('tab', {name, exact: true}).click();
      await main.getByRole('tab', {name, exact: true, selected: true}).waitFor();
    }
    const width = await main.evaluate(element => element.getBoundingClientRect().right <= innerWidth + 1);
    assert.ok(width, 'Workspace content must fit its viewport');
    assert.equal(await page.locator('html').getAttribute('data-theme'), theme);
    await main.getByRole('button', {name: 'Manage access', exact: true}).click();
    await page.getByRole('dialog').filter({visible: true}).waitFor();
    await page.goto(base + '?acceptance=pulsar#page=admin&view=pulsar', {waitUntil: 'domcontentloaded'});
    const control = page.locator('pulsar-control');
    await control.getByRole('heading', {name: 'Pulsar Control Center'}).waitFor();
    await control.getByRole('button', {name: 'Feedback', exact: true}).click();
    await control.getByRole('heading', {name: 'Feedback over time', exact: true}).waitFor();
    assert.ok(await control.evaluate(element => element.getBoundingClientRect().right <= innerWidth + 1));
    assert.deepEqual(errors, []);
    console.log(JSON.stringify({theme, width: viewport.width, projectViews, manageAccess: true, pulsarAnalytics: true}));
  } finally {
    await context.close();
  }
}

try {
  await workspace({width: 1440, height: 900}, 'light');
  await workspace({width: 393, height: 873}, 'dark');
} finally {
  await browser.close();
}
