// Keep script locations and recognizable failure reasons. Never emit raw URLs,
// request data, response bodies, login fields or Playwright call logs.
export function describeFailure(error, step) {
  const message = String(error?.message ?? '');
  const kind = message.match(/strict mode violation|execution context was destroyed|navigation is interrupted|frame was detached|element is not attached|target page, context or browser has been closed|net::ERR_[A-Z_]+|timeout \d+ms exceeded|intercepts pointer events|not visible|not stable|did not complete within 60 seconds|fetch failed|expected values to be strictly equal|unexpected native topic URL or post|unsafe or system topic/i);
  const api = message.match(/^(?:locator|page|frame|apiRequestContext|browserContext|request)\.[a-zA-Z]+/);
  const frames = [...String(error?.stack ?? '').matchAll(/forum-[a-z-]+\.mjs:\d+:\d+/g)].map(m => m[0]).slice(0,6);
  const reason = {step, name: /^[A-Za-z]+Error$|^Error$/.test(error?.name) ? error.name : 'Error',
    operation: api?.[0], reason: kind?.[0] ?? 'see failing step and script frames', frames};
  if (error?.name === 'AssertionError') {
    for (const k of ['actual','expected']) {
      if (['boolean','number'].includes(typeof error[k])) reason[k] = error[k];
    }
  }
  if (error?.cause && error.cause !== error)
    reason.cause = String(error.cause.code || '').match(/^(?:E[A-Z_]+|UND_ERR_[A-Z_]+)$/)?.[0];
  return reason;
}
