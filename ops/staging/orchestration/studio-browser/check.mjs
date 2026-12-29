export const origin = 'https://staging.graviquest.com';
export const root = '/api/workspace-v2/';
export const release = Object.freeze({
  revision:'ad6ff2c8a4f6a09cfc0ab65d683d1b6bdb3d2784',
  ref:'pr/908', run_id:'52510451923', environment:'staging', status:'healthy'
});
export function check(value) {
  if (!value) throw new Error('Rejected browser evidence');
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
  const id = data.outbox_ids[0];
  check(/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/.test(id));
  return id;
}
export function done(data) {
  check(data.ok === true && data.failed === 0 && [0,1].includes(data.pending));
  return data.pending === 0;
}
