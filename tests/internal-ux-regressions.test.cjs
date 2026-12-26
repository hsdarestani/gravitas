const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');

test('persistent navigation keeps the application shell mounted', () => {
  const source = read('assets/navigation.js');
  assert.match(source, /history\.pushState/);
  assert.match(source, /main\.replaceChildren/);
  assert.match(source, /gq:navigation/);
  for (const page of ['index.html', 'topics.html', 'learn.html', 'community.html', 'topic-answer-that-looked-right.html']) {
    assert.match(read(page), /assets\/navigation\.js\?v=20261226-shell/);
  }
});

test('avatar fallback uses a grapheme and broken image recovery', () => {
  const source = read('assets/production-bridge-core.js');
  assert.match(source, /firstIdentityCharacter/);
  assert.match(source, /Intl\.Segmenter/);
  assert.match(source, /img\.onerror/);
});

test('bookmark badge waits for coordinated forum state', () => {
  const source = read('assets/production-bridge-core.js');
  assert.match(source, /forumSaved\.state === 'idle'/);
  assert.match(source, /forumSaved\.state === 'loading' && !forumSaved\.verified/);
  assert.match(source, /Saved items loading/);
});

test('published topic metadata uses a versioned absolute image URL', () => {
  const html = read('topic-answer-that-looked-right.html');
  assert.match(html, /property="og:image" content="https:\/\/graviquest\.com\/assets\/img\/topic-01\/og-topic\.jpg\?v=20261226-production"/);
  assert.match(html, /property="og:image:width" content="1200"/);
  assert.match(html, /name="twitter:image" content="https:\/\/graviquest\.com\/assets\/img\/topic-01\/og-topic\.jpg\?v=20261226-production"/);
});
