export const origin = 'https://staging.graviquest.com';
export const root = '/api/workspace-v2/';
const releasePins = Object.freeze({
  '912': Object.freeze({
    revision:'d32892b3dffba0b22765ed07630efdbd4f0ba7cd',
    previous:'ad6ff2c8a4f6a09cfc0ab65d683d1b6bdb3d2784',
    ci:'52576413317', deployment:'52577534558', worker:'52578149998'
  }),
  '939': Object.freeze({
    revision:'91cfd8904d4ab579751d7962e6379e6b3d1a6d91',
    previous:'dd8acc9f277cf56b1cca9a356fa7151bff877dd8',
    ci:'52792379510', deployment:null, worker:null
  }),
  '932': Object.freeze({
    revision:'dd8acc9f277cf56b1cca9a356fa7151bff877dd8',
    previous:'1e8ff95dc78db88abacaa3532ee5958561f1a931',
    ci:'52701315859', deployment:null, worker:null
  }),
  '920': Object.freeze({
    revision:'1e8ff95dc78db88abacaa3532ee5958561f1a931',
    previous:'d32892b3dffba0b22765ed07630efdbd4f0ba7cd',
    ci:'52634327914', deployment:null, worker:null
  })
});
export function releaseEvidence(env) {
  const pr = String(env.STAGING_PR || '912');
  const pin = releasePins[pr];
  check(!!pin);
  const revision = env.STAGING_REVISION || pin.revision;
  const previous = env.STAGING_PREVIOUS_SHA || pin.previous;
  const ci = env.STAGING_CI_RUN || pin.ci;
  const deployment = env.STAGING_DEPLOYMENT_RUN || pin.deployment;
  const worker = env.STAGING_WORKER_REBIND_RUN || pin.worker;
  check(revision === pin.revision && previous === pin.previous && ci === pin.ci);
  check(/^[1-9][0-9]{0,18}$/.test(String(deployment || '')));
  check(/^[1-9][0-9]{0,18}$/.test(String(worker || '')));
  return {pr, revision, previous, ci, deployment:String(deployment), worker:String(worker)};
}
const selectedRelease = releaseEvidence(process.env);
export const release = Object.freeze({
  revision:selectedRelease.revision,
  ref:'pr/'+selectedRelease.pr,
  run_id:selectedRelease.deployment,
  environment:'staging',
  status:'healthy'
});
export function check(value) {
  if (!value) throw new Error('Rejected browser evidence');
}
export function contributorCredentials(env) {
  const email = env.STAGE_QA_CONTRIBUTOR_EMAIL;
  const password = env.STAGE_QA_CONTRIBUTOR_PASSWORD;
  check(typeof email === 'string' &&
        /^workspace-staging-qa-(?:member|contributor-[^@]+)@example\.test$/.test(email.trim().toLowerCase()));
  check(typeof password === 'string' && !!password);
  return {email:email.trim(),password,keep:false};
}
export function reviewCredentials(env, reviewMode) {
  const email = reviewMode ? env.STAGE_QA_OWNER_EMAIL : env.STAGE_OWNER_EMAIL;
  const password = reviewMode ? env.STAGE_QA_OWNER_PASSWORD : env.STAGE_OWNER_PASSWORD;
  check(typeof email === 'string' && !!email.trim() &&
        typeof password === 'string' && !!password);
  if (reviewMode)
    check(/^workspace-staging-qa-[^@]+@example\.test$/.test(email.trim().toLowerCase()));
  return {email:email.trim(),password,keep:false};
}
export function live(data) {
  for (const [k,v] of Object.entries(release)) check(data[k] === v);
}
export function hostCookie(cookies, name) {
  const found = cookies.filter(c => c.name === 'gravitas_staging_' + name);
  check(found.length === 1 && found[0].domain === new URL(origin).hostname &&
        found[0].secure && found[0].value);
  return found[0].value;
}
export function job(data) {
  check(data.ok === true && data.queued === 1 && data.outbox_ids?.length === 1);
  return receiptId(data.outbox_ids[0]);
}
export function receiptId(id) {
  check(typeof id === "string");
  check(/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/.test(id));
  return id;
}
export function done(data) {
  check(data.ok === true && data.failed === 0 && [0,1].includes(data.pending));
  return data.pending === 0;
}

export function allowCard(card, thread, actor, previous) {
  check(card?.id==='3' && card.title==='GQ QA 901 listener' && card.kind==='note' &&
    thread?.id===card.thread && thread.title==='GQ QA 901' &&
    String(actor)===String(card.author) && !!actor && !!card.sync?.revision &&
    !!card.sync.sharedId && !card.sync.conflictId && !!card.sync.nativeFileId);
  if (previous) check(card.body===previous.body && card.sync.sharedId===previous.sync.sharedId &&
    card.sync.revision===previous.sync.revision && card.sync.nativeFileId===previous.sync.nativeFileId);
  return card;
}

export function needsRetry(card, record) {
  check(record?.ok===true && record.pending===0);
  if (card.sync.status==='synced') {
    check(record.failed===0 && !card.sync.lastError);
    return false;
  }
  check(card.sync.status==='failed' && card.sync.lastError==='notes_http_423' && record.failed===1);
  return true;
}

export function checkMemberBinding(actor,subject,cloudUser) {
  check(actor?.role==='member' && actor.qa_assignment_identity===true &&
        Number.isSafeInteger(subject) && subject>0 && actor.id===subject &&
        cloudUser==='gravitas-u-'+subject);
}
