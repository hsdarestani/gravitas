import assert from 'node:assert/strict';

const web = 'https://staging.graviquest.com';
const forum = 'https://forum-staging.graviquest.com';
const phases = new Map([
  [web + '/api/forum/resume/', 'resume'],
  [forum + '/session/sso', 'challenge'],
  [web + '/api/forum/sso/', 'provider'],
  [forum + '/session/sso_login', 'callback'],
]);

export async function verifyNative(page, expected, desktop, evidence, checkpoint, poll) {
  const context = page.context();
  const audit = evidence.forum = { hops: [] };
  const observe = response => {
    const req = response.request();
    if (!req.isNavigationRequest() || req.frame() !== page.mainFrame() || audit.hops.length >= 16) return;
    const url = new URL(response.url());
    const phase = phases.get(url.origin + url.pathname) ||
      (url.origin === forum ? 'forum' : url.origin === web ? 'website' : 'outside');
    const hop = { phase, status: response.status() };
    if (phase === 'provider' || phase === 'callback')
      hop.hasSignedFields = Boolean(url.searchParams.get('sso') && url.searchParams.get('sig'));
    audit.hops.push(hop);
  };
  page.on('response', observe);
  try {
    checkpoint('Forum resume navigation');
    await page.goto(web + '/api/forum/resume/', { waitUntil: 'domcontentloaded' });
    checkpoint('Forum landing origin');
    await page.waitForURL(url => url.origin === forum && !url.pathname.startsWith('/session/'),
      { waitUntil: 'domcontentloaded' });
    checkpoint('Forum session response');
    await poll('Forum session', async () => {
      const response = await context.request.get(forum + '/session/current.json',
        { maxRedirects: 0, timeout: 10000 });
      audit.status = response.status();
      audit.attempts = (audit.attempts || 0) + 1;
      if ([403, 404].includes(audit.status)) return false;
      assert.equal(audit.status, 200, 'Unexpected Forum session status');
      const user = (await response.json()).current_user;
      audit.userPresent = Boolean(user);
      if (!user) return false;
      audit.usernameMatches = user.username === expected;
      assert(audit.usernameMatches, 'Unexpected native identity');
      return true;
    });
    evidence.nativeSession = true;
    checkpoint('Forum home navigation');
    await page.goto(forum + '/', { waitUntil: 'domcontentloaded' });
    assert.equal(new URL(page.url()).origin, forum);
    if (desktop) {
      checkpoint('Forum desktop avatar');
      const avatar = page.locator('.d-header .gq-account').getByRole('button',
        { name: 'Your account', exact: true });
      await avatar.waitFor();
      assert(await avatar.getAttribute('title') === expected, 'Unexpected avatar identity');
    } else {
      checkpoint('Forum mobile menu');
      await page.locator('.d-header .gq-menu').getByRole('button', { name: 'Menu', exact: true }).tap();
      checkpoint('Forum mobile account row');
      await page.locator('#gq-sheet button.gq-sheet__me').tap();
      checkpoint('Forum mobile profile');
      const panel = page.locator('#gq-sheet section[aria-label="Your account"]');
      await panel.locator('a[href="/u/' + encodeURIComponent(expected) + '/summary"]').waitFor();
    }
    audit.uiMatches = true;
  } finally {
    page.off('response', observe);
    // Never persist values, cookie names, challenge parameters, user records or URLs.
    const cookies = await context.cookies(forum);
    audit.forumHostSecureHttpOnly = cookies.some(c =>
      c.domain === new URL(forum).hostname && c.secure && c.httpOnly);
  }
}
