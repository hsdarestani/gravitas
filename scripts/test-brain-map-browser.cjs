/* Run against a staging revision or the disposable local fixture; see the release notes. */
const assert = require('node:assert/strict');
const path = require('node:path');
const { chromium } = require('playwright');

const origin = process.env.BRAIN_MAP_URL || 'http://127.0.0.1:8951';
const liveProvider = process.env.BRAIN_MAP_LIVE_PROVIDER || '';
const output = process.env.BRAIN_MAP_SCREENSHOTS;
const scenarios = [
  ['Show me the frontal lobe.', '#frontal_lobe'],
  ['Highlight the parts involved in visual processing.', '#occipital_lobe'],
  ['Show me the cerebellum.', '#cerebellum'],
  ['لوب پیشانی را نشان بده', '#frontal_lobe'],
  ['Zeige den Frontallappen.', '#frontal_lobe'],
];

(async () => {
  const browser = await chromium.launch({
    ...(process.env.BRAIN_MAP_CHROMIUM ? {executablePath:process.env.BRAIN_MAP_CHROMIUM} : {}),
    args:['--no-sandbox'],
  });
  const evidence = [];
  try {
    const context = await browser.newContext({
      storageState:process.env.BRAIN_MAP_STORAGE_STATE,
      viewport:{width:1440,height:1000},
    });
    const page = await context.newPage();
    const failures = [];
    page.on('pageerror', error => failures.push(error.message));
    await page.goto(origin + '/lab?lab=brain-map');
    const frame = page.frameLocator('iframe[title="Brain Map · simulation"]');
    const log = page.getByRole('log', {name:'Pulsar conversation'});
    const ask = page.getByRole('textbox', {name:'Ask Pulsar',exact:true});
    await page.getByText('Map connected',{exact:true}).waitFor();
    assert.equal(await page.locator('iframe[title="Brain Map · simulation"]').getAttribute('sandbox'), 'allow-scripts');
    if (output) await page.screenshot({path:path.join(output,'Brain-Map-Desktop-Before.png'),fullPage:true});

    async function question(text, status='succeeded') {
      const initial = page.waitForResponse(response => response.url().endsWith('/controller/')
        && response.request().method() === 'POST' && !!response.request().postDataJSON().question);
      const submittedReceipts = [];
      const recordReceipt = networkResponse => {
        if (!networkResponse.url().endsWith('/controller/') || networkResponse.request().method() !== 'POST') return;
        const submitted = networkResponse.request().postDataJSON().receipt;
        if (submitted) submittedReceipts.push({submitted, networkResponse});
      };
      page.on('response', recordReceipt);
      try {
        await ask.fill(text);
        await ask.press('Enter');
        let response = await (await initial).json();
        const firstCommand = response.command;
        if (status === 'answered') assert.equal(firstCommand, undefined);
        else {
          assert.equal(response.status, 'accepted', JSON.stringify(response));
          assert.ok(firstCommand?.command_id && firstCommand.command);
          assert.equal(response.reply, undefined);
          for (let i = 0; i < 4 && response.status === 'accepted'; i++) {
            const command = response.command;
            const exchange = submittedReceipts.find(row => row.submitted.command_id === command.command_id)?.networkResponse
              || await page.waitForResponse(candidate =>
                candidate.url().endsWith('/controller/') && candidate.request().method() === 'POST'
                && candidate.request().postDataJSON().receipt?.command_id === command.command_id,
                {timeout: 30000},
              );
            assert.ok(exchange, 'The browser must submit a receipt for each accepted command.');
            const receipt = exchange.request().postDataJSON().receipt;
            assert.equal(receipt.previous_state_revision, command.expected_state_revision);
            assert.equal(receipt.state_revision, receipt.observed_state.revision);
            response = await exchange.json();
          }
        }
        assert.equal(response.status,status,JSON.stringify(response));
        if (liveProvider) assert.equal(response.provider,liveProvider);
        if (response.receipt) {
          const last = submittedReceipts.find(row => row.submitted.command_id === response.receipt.command_id);
          assert.equal(last?.submitted.state_revision, response.receipt.state_revision);
        }
        await log.getByText(response.reply,{exact:true}).last().waitFor();
        evidence.push({question:text,provider:response.provider,status:response.status,receipt:response.receipt,
          firstCommand:firstCommand?.command,
          observations:submittedReceipts.map(row => row.submitted.observed_state)});
        return response;
      } finally {
        page.off('response', recordReceipt);
      }
    }

    for (const [text, selector] of scenarios) {
      await question(text);
      assert.equal(await frame.locator(selector).getAttribute('aria-pressed'),'true');
      if (selector === '#occipital_lobe') assert.equal(await frame.locator('.region.is-active').count(),3);
    }
    const beforeRead = await frame.locator('.region.is-active').evaluateAll(nodes => nodes.map(node => node.id));
    await question('What does this region do?','answered');
    await question('Compare the frontal and temporal lobes.','answered');
    assert.deepEqual(await frame.locator('.region.is-active').evaluateAll(nodes => nodes.map(node => node.id)), beforeRead);
    await question('Show me how visual information reaches the visual cortex.');
    assert.equal(await frame.getByRole('region',{name:'Primary visual pathway'}).isVisible(),true);
    await frame.getByRole('button',{name:'Pause',exact:true}).click();
    await question('Show that process step by step.');
    assert.equal(await frame.locator('li[aria-current=step]').count(),1);
    await frame.getByRole('button',{name:'Anatomy',exact:true}).click();
    await frame.getByRole('button',{name:'Temporal lobe',exact:true}).last().press('Enter');
    assert.equal(await frame.locator('#temporal_lobe').getAttribute('aria-pressed'),'true');
    await question('Focus on the previous region.');
    assert.notEqual(await frame.locator('svg#cortex').getAttribute('viewBox'),'0 0 640 400');
    if (output) await page.screenshot({path:path.join(output,'Brain-Map-Desktop.png'),fullPage:true});
    await question('Remove the highlights.');
    assert.equal(await frame.locator('.region.is-active').count(),0);
    await question('Reset the brain map.');
    assert.equal(await frame.locator('svg#cortex').getAttribute('viewBox'),'0 0 640 400');
    assert.deepEqual(failures,[]);

    const mobile = await browser.newContext({storageState:process.env.BRAIN_MAP_STORAGE_STATE,
      viewport:{width:390,height:844},isMobile:true,hasTouch:true,deviceScaleFactor:1});
    const mobilePage = await mobile.newPage();
    await mobilePage.goto(origin + '/lab?lab=brain-map');
    const mobileMap = mobilePage.frameLocator('iframe[title="Brain Map · simulation"]');
    await mobileMap.getByRole('button',{name:'Visual pathway',exact:true}).click();
    await mobileMap.getByRole('button',{name:'Next stage',exact:true}).click();
    assert.equal(await mobileMap.locator('li[aria-current=step]').textContent(),'Retina');
    assert.equal(await mobilePage.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1),true);
    if (output) await mobilePage.screenshot({path:path.join(output,'Brain-Map-Mobile.png'),fullPage:true});
    console.log(JSON.stringify({origin,liveProvider:liveProvider||null,scenarios:evidence,mobile:true},null,2));
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
