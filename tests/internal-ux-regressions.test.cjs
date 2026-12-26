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
    assert.match(read(page), /assets\/navigation\.js\?v=20261226-p0-ux/);
  }
});

test('shell navigation preserves page script semantics and reveals replaced content', () => {
  const source = read('assets/navigation.js');
  assert.match(source, /old\.attributes/);
  assert.match(source, /data-copy-page/);
  assert.match(source, /type/);
  assert.match(source, /gravitasRevealContent/);
  assert.match(source, /classList\.add\('in'\)/);
});

test('scroll reveal is progressive enhancement with a visible fallback', () => {
  const css = read('assets/site.css');
  const source = read('assets/site.js');
  assert.match(css, /\.rv \{ opacity: 1; transform: none;/);
  assert.match(css, /html\.gq-reveal-enabled \.rv/);
  assert.match(source, /window\.gravitasRevealContent/);
  assert.match(source, /setTimeout\(function \(\) \{ window\.gravitasRevealContent/);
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

test('static Topic shell does not supply competing social metadata', () => {
  const html = read('topic-answer-that-looked-right.html');
  assert.doesNotMatch(html, /og-topic\.jpg|property="og:image"|name="twitter:image"/);
  assert.match(read('assets/topic-01-live.js'), /searchParams\.set\('essay', essay\[1\]\)/);
});
