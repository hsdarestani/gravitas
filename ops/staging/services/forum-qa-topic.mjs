import assert from 'node:assert/strict';

export function qaTopic(value, origin, post) {
  const url = new URL(value);
  assert.equal(url.origin, origin);
  assert(!url.username && !url.password);
  // Website links are /t/ID/POST. Discourse may add a nonnumeric slug.
  const parts = url.pathname.replace(/\/$/, '').split('/');
  assert.equal(parts.shift(), '');
  assert.equal(parts.shift(), 't');
  if (parts[0] && !/^\d+$/.test(parts[0])) parts.shift();
  const [id, number = '1'] = parts;
  assert(parts.length <= 2 && /^[1-9]\d*$/.test(id) && number === String(post),
    'Unexpected native topic URL or post');
  assert(Number.isSafeInteger(Number(id)) && Number(id) > 1, 'Unsafe or system topic');
  return Number(id);
}
