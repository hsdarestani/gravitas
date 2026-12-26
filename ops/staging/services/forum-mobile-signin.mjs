import assert from 'node:assert/strict';

/** Verify the normal browser login without persisting identities or cookie values. */
export async function confirmMobileSignin({ response, context, website, expectedId, readSession, evidence }) {
  const status = response.status();
  evidence.httpStatus = status;
  const result = await response.json().catch(() => null);
  if (status === 401) {
    assert.fail('Staging rejected the supplied Annotation QA credentials (HTTP 401).');
  }
  if (status === 403 && result?.error === 'email_not_verified') {
    assert.fail('Staging refused sign-in because the Annotation QA account email is unverified.');
  }
  if (status === 403) {
    assert.fail('Staging denied the browser sign-in POST (HTTP 403). Check CSRF and browser origin.');
  }
  assert(status === 200 && result?.ok === true, 'Staging did not return a successful sign-in result.');

  evidence.loginMatchesAuthor = result.user?.id === expectedId;
  evidence.loginAuthorVerified = result.user?.email_verified === true;
  assert(evidence.loginMatchesAuthor, 'Staging accepted the credential pair for a different account than the Annotation author.');
  assert(evidence.loginAuthorVerified, 'The signed-in Annotation author is missing verified email status.');

  const host = new URL(website).hostname;
  const cookies = await context.cookies(website);
  const sessionCookie = cookies.find(cookie => cookie.name === 'gravitas_staging_sessionid');
  const csrfCookie = cookies.find(cookie => cookie.name === 'gravitas_staging_csrftoken');
  evidence.stagingSessionCookie = Boolean(sessionCookie?.secure && sessionCookie.httpOnly && sessionCookie.domain === host);
  evidence.stagingCsrfCookie = Boolean(csrfCookie?.secure && csrfCookie.domain === host);
  assert(evidence.stagingSessionCookie, 'The successful login did not establish the protected Staging session cookie.');
  assert(evidence.stagingCsrfCookie, 'The Staging CSRF cookie was unavailable after successful login.');

  const me = await readSession();
  evidence.sessionAuthenticated = me.authenticated === true;
  evidence.sessionMatchesAuthor = me.user?.id === expectedId;
  evidence.sessionAuthorVerified = me.user?.email_verified === true;
  assert(evidence.sessionAuthenticated, 'Staging did not recognize the authenticated browser session.');
  assert(evidence.sessionMatchesAuthor && evidence.sessionAuthorVerified,
    'The browser session did not retain the same verified Annotation author.');
}
