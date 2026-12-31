// A successful enqueue only confirms local persistence. Read the resulting
// jobs by primary key, never the entire bank or the Nextcloud collection.
export async function syncResult(result,read,pause=ms=>new Promise(resolve=>setTimeout(resolve,ms))) {
  let ids=result.outbox_ids||(result.outbox_id?[result.outbox_id]:[]);
  if (!ids.length) return result.queued===0?'empty':'local';
  try {
    let failed=false;
    for (const delay of [250,500,900,1400,2000]) {
      await pause(delay);
      const pending=[];
      for (let i=0;i<ids.length;i+=32) {
        const batch=ids.slice(i,i+32);
        const status=await read(batch);
        if (!Number.isInteger(status.pending)||!Number.isInteger(status.failed)) return 'unknown';
        if (status.failed) failed=true;
        if (status.pending) pending.push(...batch);
      }
      if (!pending.length) return failed?'failed':'complete';
      ids=pending;
    }
    return failed?'failed':'pending';
  } catch {
    // The local write already committed. Do not retry it on a read timeout.
    return 'unknown';
  }
}
