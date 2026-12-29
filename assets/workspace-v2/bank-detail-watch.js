// Only the visible read-only dialog owns a timer. The server reads one local
// sync record. Reload the canonical workspace only after a material change.
export function syncLabel(sync, fallback) {
  if (sync.lastError !== 'notes_http_423') return fallback;
  if (sync.status === 'failed') return 'Nextcloud note locked. Close the editor, then retry.';
  if (['offline','pending'].includes(sync.status)) return 'Nextcloud note locked. Retrying automatically.';
  return fallback;
}

export function changed(sync, stamp) {
  if (!stamp?.ok) return false;
  return stamp.removed === true || (
    stamp.sharedId === sync.sharedId && typeof stamp.status === 'string' &&
    (stamp.revision !== sync.revision || stamp.status !== sync.status ||
     stamp.lastSyncedAt !== sync.lastSyncedAt || stamp.locked !== (sync.lastError === 'notes_http_423'))
  );
}

export function watchDetail({active,busy,read,refresh,apply,sync,doc=document,clock=globalThis}) {
  let timer, running=false, stopped=false, wait=4000;
  function stop() {
    stopped=true;
    clock.clearTimeout(timer);
    doc.removeEventListener('visibilitychange',schedule);
  }
  function schedule() {
    clock.clearTimeout(timer);
    if (stopped || !active()) return stop();
    if (!doc.hidden && !running) timer=clock.setTimeout(check,wait);
  }
  function usable() {return !stopped && active() && !busy() && !doc.hidden;}
  async function check() {
    if (!usable()) return schedule();
    running=true;
    try {
      const stamp=await read();
      if (usable() && changed(sync,stamp)) {
        await refresh();
        if (usable()) {apply(); stop();}
      }
      wait=Math.min(wait*2,20000);
    } catch {
      // A transport failure never initiates a write or reports success.
      wait=Math.min(wait*2,60000);
    } finally { running=false; schedule(); }
  }
  doc.addEventListener('visibilitychange',schedule);
  schedule();
  return stop;
}
