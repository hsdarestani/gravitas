const grid = 16;
const limit = 30;

export function gridCoordinate(value, minimum, maximum, snap) {
  const rounded = snap ? Math.round(value / grid) * grid : Math.round(value);
  return Math.min(maximum, Math.max(minimum, rounded));
}

export function moveSelection(entries, anchor, dx, dy, snap) {
  function offset(axis, delta, minimum) {
    const min = Math.max(...entries.map(entry => minimum(entry) - entry[axis]));
    const max = Math.min(...entries.map(entry => 3900 - entry[axis]));
    const origin = anchor[axis];
    return gridCoordinate(origin + delta, origin + min, origin + max, snap) - origin;
  }
  const x = offset('x', dx, entry => entry.item.targetProjectId ? 75 : 50);
  const y = offset('y', dy, () => 56);
  return entries.map(entry => ({item:entry.item, x:entry.x + x, y:entry.y + y}));
}

export function canvasHistory() {
  const undo = [];
  const redo = [];
  let revision;
  const advance = (base, next) => {
    if (revision !== base) {
      undo.length = 0;
      redo.length = 0;
    }
    revision = next;
  };
  const push = (stack, canvas) => {
    stack.push(structuredClone(canvas));
    if (stack.length > limit) stack.shift();
  };
  const stackFor = direction => direction === 'undo' ? undo : redo;
  return {
    previous(direction, current) {
      return current === revision ? stackFor(direction).at(-1) : undefined;
    },
    saved(base, next, canvas) {
      advance(base, next);
      push(undo, canvas);
      redo.length = 0;
    },
    restored(direction, base, next, canvas) {
      advance(base, next);
      stackFor(direction).pop();
      push(direction === 'undo' ? redo : undo, canvas);
    },
  };
}

export function sameCanvas(left, right) {
  function ordered(value) {
    if (Array.isArray(value)) return value.map(ordered);
    if (value && typeof value === 'object')
      return Object.fromEntries(Object.keys(value).sort().map(key => [key, ordered(value[key])]));
    return value;
  }
  return JSON.stringify(ordered(left)) === JSON.stringify(ordered(right));
}
