import assert from 'node:assert/strict';
import { qaTopic } from './forum-qa-topic.mjs';
import { setTimeout as delay } from 'node:timers/promises';

// A Discourse link tap can start a navigation that Chromium supersedes.
// Observe committed URLs and rendered content. Never tap twice on a timeout.
export async function returnToTopic({page, source, root, open, firstPost, original, activate,
  forum, link, topicId, content, step, evidence}) {
  step('tap original annotation');
  await activate(original);
  step('exact reader return URL');
  const end = Date.now() + 20000;
  while (page.url() !== source && Date.now() < end) {
    const origin = new URL(page.url()).origin;
    assert(origin === forum || origin === new URL(source).origin, 'Unexpected return origin');
    await delay(100);
  }
  assert.equal(page.url(), source, 'Wrong return destination');
  step('selected reader annotation');
  await root.waitFor({state:'visible'});
  assert.equal(page.url(), source);
  evidence.readerReturned = true;
  step('unchanged reader Forum link');
  assert.equal(await open.getAttribute('href'), link);
  step('second Open in Forum tap');
  await activate(open);
  step('second native post content');
  await firstPost.waitFor({state:'visible'});
  await content.waitFor({state:'visible'});
  step('second native topic and post identity');
  assert.equal(qaTopic(page.url(), forum, 1), topicId);
  evidence.reopenedTopic = topicId;
}
