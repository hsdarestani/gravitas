// Task-scoped writes can overlap. Cross-resource changes take an exclusive
// slot until they commit. All callers share one authoritative state refresh.
export function studioWrites(load, apply) {
  const active = new Set();
  let generation = 0;
  let refresh;
  let idle;
  let resolveIdle;

  function begin(scope) {
    if (active.has(scope) || active.has(null) || (scope === null && active.size)) return null;
    if (!active.size) idle = new Promise(resolve => { resolveIdle = resolve; });
    active.add(scope);
    generation++;
    let finished = false;
    return () => {
      if (finished) return;
      finished = true;
      active.delete(scope);
      if (!active.size) resolveIdle();
    };
  }

  async function reconcile() {
    for (;;) {
      while (active.size) await idle;
      const current = generation;
      let state;
      try {
        state = await load();
      } catch (error) {
        if (current !== generation) continue;
        throw error;
      }
      if (current === generation) {
        apply(state);
        return;
      }
    }
  }

  return {
    begin,
    busy: () => active.size > 0,
    invalidate: () => { generation++; },
    refresh: () => (refresh ||= reconcile().finally(() => { refresh = undefined; })),
  };
}

// A user can keep typing while the previously submitted text is in flight.
export function clearConfirmedNoteDraft(drafts, key, submitted) {
  const current = drafts.get(key);
  if (current !== undefined && current.trim() !== submitted) return false;
  drafts.delete(key);
  return true;
}
