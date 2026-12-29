const actions = {
  'task.created':'Review assignment', 'task.contributor_assigned':'View assignment',
  'task.mentioned':'Read mention', 'task.comment_added':'Read comment',
  'task.qa_submit':'Review submission', 'task.qa_request_changes':'Make corrections',
  'task.qa_approve':'Give final approval', 'task.due_today':'Due today',
  'task.due_tomorrow':'Due tomorrow', 'workflow_review.submitted':'Review workflow',
  'workflow_review.changes_requested':'Revise workflow', 'workflow_review.rejected':'Review decision',
  'task-nudge':'Check task', 'pulsar.kr_unmatched':'Review KR link',
};

export function inboxCopy(event, member, context, legacyLabel) {
  const reason=event.reason || '';
  const automatic=['task.due_today','task.due_tomorrow','pulsar.kr_unmatched','daily.checkin','pulsar.reminder'].includes(reason);
  const name=event.actorName==='Former member'?'Former member':
    member?.name || (event.actor ? (event.actorName || 'A team member') : '');
  const title=legacyLabel || event.text || reason.replace(/[._-]/g,' ') || 'Workspace activity';
  const action=event.actionable===false?'':actions[reason] || (reason==='task.updated' && title==='Task reassigned' ? 'Check assignment' : '');
  const detail=reason.startsWith('task.qa_')?'workflow':
    ['task.comment_added','task.mentioned'].includes(reason)?'notes':'details';
  const actor=name || (automatic?'GraviQuest':'');
  const reference=[actor,...context.filter(value=>value&&!title.endsWith(': '+value))].filter(Boolean).join(' · ');
  return {title,reference,action,detail};
}
