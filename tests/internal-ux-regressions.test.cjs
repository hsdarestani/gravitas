const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');

test('public documents use native navigation and valid UTF-8', () => {
  for (const page of fs.readdirSync(root).filter(name => name.endsWith('.html'))) {
    const html = new TextDecoder('utf-8', { fatal: true }).decode(fs.readFileSync(path.join(root, page)));
    assert.doesNotMatch(html, /assets\/navigation\.js/);
  }
  assert.doesNotMatch(read('assets/navigation.js'), /runPageScripts|pushState|replaceChildren/);
});

test('motion never gates content visibility', () => {
  assert.match(read('assets/site.css'), /\.rv \{ opacity: 1; transform: none;/);
  assert.doesNotMatch(read('assets/site.css'), /\.rv\b[^{]*\{[^}]*opacity:\s*0\b/);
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
