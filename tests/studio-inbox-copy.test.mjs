import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const source=readFileSync(new URL('../assets/workspace-v2/inbox-copy.js',import.meta.url));
const {inboxCopy}=await import('data:text/javascript;base64,'+source.toString('base64'));

test('missing actors are not falsely labelled as departed members',()=>{
  const reminder=inboxCopy({reason:'task.due_today',text:'Task due today'},null,['Launch']);
  assert.equal(reminder.reference,'GraviQuest · Launch');
  const former=inboxCopy({reason:'task.updated',actor:'1',actorName:'Former member'},null,['Launch']);
  assert.equal(former.reference,'Former member · Launch');
  const author=inboxCopy({reason:'task.updated',actor:'1',actorName:'Writer'},null,['Launch']);
  assert.equal(author.reference,'Writer · Launch');
});
test('action labels and task destinations track the actual event',()=>{
  const request={reason:'workflow_review.submitted',text:'Workflow submitted for review'};
  assert.equal(inboxCopy(request,null,[]).action,'Review workflow');
  assert.equal(inboxCopy({...request,actionable:false},null,[]).action,'');
  assert.equal(inboxCopy({reason:'task.mentioned'},null,[]).detail,'notes');
  assert.equal(inboxCopy({reason:'task.qa_submit'},null,[]).detail,'workflow');
});
