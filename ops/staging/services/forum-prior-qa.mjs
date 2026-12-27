import assert from 'node:assert/strict';
import { qaTopic } from './forum-qa-topic.mjs';

const forum = 'https://forum-staging.graviquest.com';
const source = 'https://staging.graviquest.com/topic-answer-that-looked-right?annotation=22#essay-1';
const body = 'QA mobile run 52083204156 | Which evidence distinguishes source-checking from citation formatting?';

// Only the original website owner can withdraw this exact disposable root.
// Never issue a native delete, including when a website row has already gone.
export async function inspectPrior(notes, read, audit) {
  const candidates = notes.filter(n => n.id === 22 || n.body === body);
  audit.present = candidates.length > 0;
  if (!candidates.length) {
    const results = await read(forum + '/search.json?q=' +
      encodeURIComponent('user:gq_6 "QA mobile run 52083204156"'));
    assert(Array.isArray(results.posts), 'Missing prior Forum search results');
    audit.searchMatches = results.posts.filter(p => p.username === 'gq_6' &&
      Number.isSafeInteger(p.topic_id) && p.topic_id > 1).length;
    return;
  }
  const [row] = candidates;
  assert(candidates.length === 1 && row.id === 22 && row.mine === true &&
    row.body === body && row.parent_id === null && row.discourse_url &&
    !notes.some(n => n.parent_id === 22), 'Prior annotation requires review');
  const id = qaTopic(row.discourse_url, forum, 1);
  assert(notes.every(n => n.id === 22 || n.discourse_url !== row.discourse_url));
  const topic = await read(forum + '/t/' + id + '.json');
  const stream = topic.post_stream;
  const post = stream?.posts?.[0];
  assert(topic.id === id && topic.posts_count === 1 && stream?.posts?.length === 1 &&
    stream.stream?.length === 1 && post.id === stream.stream[0] &&
    post.topic_id === id && post.post_number === 1 && post.username === 'gq_6' &&
    post.reply_count === 0 && post.cooked.includes(body) &&
    post.cooked.includes('href="' + source + '"'), 'Prior Forum mapping requires review');
  audit.verifiedTopic = id;
  return { id, url: row.discourse_url };
}
