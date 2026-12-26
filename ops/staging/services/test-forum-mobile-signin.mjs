import assert from 'node:assert/strict';
import test from 'node:test';
import { confirmMobileSignin } from './forum-mobile-signin.mjs';

const website = 'https://staging.graviquest.com';
const domain = new URL(website).hostname;
const author = { id: 6, email_verified: true };
const browserCookies = [
  { name: 'gravitas_staging_sessionid', secure: true, httpOnly: true, domain },
  { name: 'gravitas_staging_csrftoken', secure: true, domain },
];

function input({ status = 200, result = { ok: true, user: author }, cookies = browserCookies,
  session = { authenticated: true, user: author } } = {}) {
  return {
    response: { status: () => status, json: async () => result },
    context: { cookies: async () => cookies },
    website, expectedId: 6, readSession: async () => session, evidence: {},
  };
}

test('recognizes the exact verified account and stable session', async () => {
  const args = input();
  await confirmMobileSignin(args);
  assert.deepEqual(args.evidence, {
    httpStatus: 200, loginMatchesAuthor: true, loginAuthorVerified: true,
    stagingSessionCookie: true, stagingCsrfCookie: true,
    sessionAuthenticated: true, sessionMatchesAuthor: true, sessionAuthorVerified: true,
  });
});

test('distinguishes incorrect credentials, email verification and a forbidden POST', async () => {
  await assert.rejects(confirmMobileSignin(input({ status: 401 })), /rejected the supplied/);
  await assert.rejects(confirmMobileSignin(input({ status: 403, result: { error: 'email_not_verified' } })), /unverified/);
  await assert.rejects(confirmMobileSignin(input({ status: 403, result: null })), /Check CSRF/);
});

test('rejects a successful sign-in by a different account before checking the session', async () => {
  const args = input({ result: { ok: true, user: { ...author, id: 7 } } });
  args.readSession = () => assert.fail('Wrong account must never reach the session check.');
  await assert.rejects(confirmMobileSignin(args), /different account/);
  assert.equal(args.evidence.loginMatchesAuthor, false);
});

test('rejects missing verification, a missing session cookie, and an anonymous second response', async () => {
  await assert.rejects(confirmMobileSignin(input({ result: { ok: true, user: { ...author, email_verified: false } } })),
    /missing verified email status/);
  await assert.rejects(confirmMobileSignin(input({ cookies: [] })), /protected Staging session cookie/);
  await assert.rejects(confirmMobileSignin(input({ session: { authenticated: false } })), /did not recognize/);
});
