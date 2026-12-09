const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright-core');

const origin = process.env.PULSAR_CONTROL_ORIGIN || 'https://staging.graviquest.com';
const url = `${origin}/workspace-v2#page=admin&view=pulsar`;
const screenshots = process.env.PULSAR_CONTROL_SCREENSHOTS;
const fixture = process.env.PULSAR_CONTROL_FIXTURE_SESSION;
if (fixture && !/^http:\/\/127\.0\.0\.1:\d+$/.test(origin)) {
  throw new Error('The local fixture session only works on loopback.');
}

const sections = {
  Overview: 'Request activity', 'Live requests': 'Request monitor', Feedback: 'Feedback over time', Knowledge: 'Published source inventory',
  Memory: 'Conversation threads', 'Providers & costs': 'Staging inference gateway',
  Evaluation: 'Offline retrieval benchmark', Diagnostics: 'Errors and fallback events',
};

async function run() {
  if (screenshots) await fs.mkdir(screenshots, {recursive:true});
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM || undefined});
  try {
    for (const [device, viewport] of Object.entries({desktop:{width:1440,height:1000}, mobile:{width:393,height:873}})) {
      const context = await browser.newContext({viewport, storageState:process.env.PULSAR_CONTROL_STORAGE_STATE});
      if (fixture) await context.addCookies([{name:'sessionid',value:(await fs.readFile(fixture,'utf8')).trim(),url:origin}]);
      const page = await context.newPage();
      const errors = [];
      page.on('pageerror', error=>errors.push(error.stack || error.message));
      await page.goto(url);
      const control = page.locator('pulsar-control');
      await control.getByRole('heading', {name:'Pulsar Control Center'}).waitFor();
      for (const [section, heading] of Object.entries(sections)) {
        await control.getByRole('button', {name:section, exact:true}).click();
        await control.getByRole('heading',{name:heading, exact:true}).waitFor();
        assert.equal(await control.evaluate(el=>el.getBoundingClientRect().right<=window.innerWidth+1),true,`${device}, ${section} must fit the viewport`);
        if (screenshots) await page.screenshot({path:path.join(screenshots,`${device}-${section.toLowerCase().replace(/[^a-z]+/g,'-')}.png`),fullPage:true});
        if (section==='Overview' && fixture) {
          await control.locator('.pulsar-bar').first().click();
          assert.match(await control.locator('.pulsar-chart-value').innerText(),/requests/);
        }
        if (section==='Live requests' && await control.locator('[data-pulsar="inspect"]').count()) {
          const first = fixture ? control.locator('tr').filter({hasText:'completed'}).locator('[data-pulsar="inspect"]').first() : control.locator('[data-pulsar="inspect"]').first();
          await first.click();
          await control.getByRole('heading', {name:'Context Inspector'}).waitFor();
          assert.equal(await control.locator('.pulsar-timeline details').count(),9);
          if (fixture) {
            await control.getByRole('button',{name:'Reveal recorded content'}).click();
            await control.getByText('Dispatched user context',{exact:true}).click();
            assert.match(await control.locator('.pulsar-content').innerText(),/Visitor question/);
          }
          if (screenshots) await page.screenshot({path:path.join(screenshots,`${device}-context-inspector.png`),fullPage:true});
          await control.getByRole('button',{name:'Close inspector'}).click();
          assert.equal(await control.locator('.pulsar-inspector').isVisible(),false);
        }
        if (section==='Feedback' && fixture) {
          const synthetic = control.locator('tr').filter({hasText:'Missing or incorrect sources'}).last();
          await synthetic.locator('[data-pulsar="inspect"]').click();
          await control.getByRole('heading', {name:'Context Inspector'}).waitFor();
          await control.getByRole('button', {name:'Reveal recorded content'}).click();
          await control.getByText('Feedback explanation',{exact:true}).click();
          assert.match(await control.locator('.pulsar-content').innerText(),/Synthetic reason/);
          await control.getByRole('button', {name:'Close inspector'}).click();
          await control.getByLabel('Provider', {exact:true}).fill('no-match');
          await control.getByRole('button', {name:'Apply', exact:true}).click();
          await control.getByText('No dislikes in this period.', {exact:true}).waitFor();
        }
        if (section==='Knowledge') {
          await control.getByLabel('Mode').selectOption('search');
          await control.getByLabel('Search',{exact:true}).fill('citation evidence');
          await control.getByRole('button',{name:'Search',exact:true}).click();
          await control.getByRole('heading',{name:'Retrieval results'}).waitFor();
        }
        if (section==='Evaluation' && fixture && device==='desktop') {
          await control.getByRole('button',{name:'Run offline benchmark'}).click();
          await control.getByRole('heading',{name:'Evaluation result'}).waitFor();
        }
      }
      assert.deepEqual(errors,[]);
      await context.close();
      console.log(`${device}: all eight sections and responsive width passed`);
    }
  } finally {await browser.close();}
}

run().catch(error=>{console.error(error);process.exitCode=1;});
