import test from 'node:test';
import assert from 'node:assert/strict';
import { dependencyChanges } from '../assets/workspace-v2/planning.js';

const items = new Map(['prep-a', 'prep-b', 'writing', 'review-a', 'review-b', 'unrelated']
  .map(id => [id, { project: 'website', title: id, status: 'backlog' }]));
const preprocess = ['prep-a', 'prep-b'];
const review = ['review-a', 'review-b'];
const groups = [{ title: 'Preprocess', members: preprocess }, { title: 'Review', members: review }];
const flow = edges => ({ id: 'website', edges, groups });
const change = (edges, from, to) => dependencyChanges(flow(edges), from, to, id => items.get(id), () => false);

test('expands group-to-task, task-to-group and group-to-group dependencies', () => {
  assert.deepEqual(change([['prep-a', 'writing']], preprocess, ['writing']).added, [['prep-b', 'writing']]);
  assert.deepEqual(change([], ['writing'], review).added, [['writing', 'review-a'], ['writing', 'review-b']]);
  assert.deepEqual(change([], preprocess, review).added, [
    ['prep-a', 'review-a'], ['prep-a', 'review-b'], ['prep-b', 'review-a'], ['prep-b', 'review-b']
  ]);
});

test('rejects overlap, new cycles and new ordering within a parallel group', () => {
  assert.match(change([], preprocess, ['prep-a']).error, /share a task/);
  assert.match(change([['writing', 'prep-b']], preprocess, ['writing']).error, /would create a cycle/);
  assert.match(change([['prep-a', 'writing']], ['writing'], ['prep-b']).error, /in Preprocess wait/);
});

test('allows an independent addition when a legacy edge already violates group independence', () => {
  assert.deepEqual(change([['review-a', 'review-b']], preprocess, ['writing']).added,
    [['prep-a', 'writing'], ['prep-b', 'writing']]);
});
