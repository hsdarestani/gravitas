const sections = [
  { title: 'Topics', kind: 'Topics', url: '/topics', summary: 'Published science and AI topics, essays, videos and sources' },
  { title: 'Interactive Lab', kind: 'Lab', url: '/lab', summary: 'Explore GraviQuest experiments and lab availability' },
  { title: 'Learning Paths', kind: 'Learn', url: '/learn', summary: 'Explore learning paths and course availability' },
  { title: 'GraviQuest Community', kind: 'Community', url: '/community', summary: 'Discussions, ways to participate and the newsletter' },
  { title: 'GraviQuest Forum', kind: 'Forum', url: 'https://forum.graviquest.com/', summary: 'Browse community threads and discussions' }
];

const slug = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;
const dedicatedSlug = 'answer-that-looked-right';
const validSlug = value => typeof value === 'string' && slug.test(value);

async function readCatalog(url) {
  const request = new AbortController();
  const timeout = setTimeout(() => request.abort(), 8000);
  try {
    const response = await fetch(url, { credentials: 'omit', cache: 'no-store', signal: request.signal });
    if (!response.ok) throw new Error('Public catalog failed');
    return await response.json();
  } finally {
    clearTimeout(timeout);
  }
}

function topicLink(item) {
  if (item.slug === dedicatedSlug && validSlug(item.public_slug)) return '/topic-' + item.public_slug;
  return '/topic?slug=' + encodeURIComponent(item.slug);
}

async function publicEntries() {
  const rows = [...sections];
  let partial = false;
  try {
    const data = await readCatalog('/api/content/?kind=topic&limit=100');
    if (!Array.isArray(data.items)) throw new Error('Public topic list was unavailable');
    const topics = data.items.filter(item => item?.kind === 'topic' && validSlug(item.slug) && typeof item.title === 'string' && item.title);
    for (const item of topics) {
      rows.push({ title: item.title, kind: 'Topic', url: topicLink(item), summary: typeof item.summary === 'string' ? item.summary : '' });
    }
    const dedicated = topics.find(item => item.slug === dedicatedSlug && validSlug(item.public_slug));
    if (dedicated) {
      try {
        const payload = await readCatalog('/api/topics/' + dedicatedSlug + '/essays/');
        if (!payload.essays || typeof payload.essays !== 'object') throw new Error('Public essay list was unavailable');
        const essays = new Map();
        for (const essay of Object.values(payload.essays)) {
          if (!Number.isSafeInteger(essay?.essay) || essay.essay < 1 || typeof essay.title !== 'string' || !essay.title) continue;
          if (!essays.has(essay.essay) || essay.level === 'researcher') essays.set(essay.essay, essay.title);
        }
        essays.forEach((title, number) => rows.push({
          title, kind: 'Essay', url: topicLink(dedicated) + '#essay-' + number, summary: dedicated.title
        }));
      } catch {
        partial = true;
      }
    }
  } catch {
    partial = true;
  }
  return { rows, partial };
}

function searchRows(rows, query) {
  const terms = query.toLocaleLowerCase().split(/\s+/);
  return rows.map(row => {
    const heading = (row.title + ' ' + row.kind).toLocaleLowerCase();
    const text = heading + ' ' + row.summary.toLocaleLowerCase();
    return { row, rank: terms.every(term => text.includes(term)) ?
      terms.reduce((score, term) => score + Number(heading.includes(term)), 1) : 0 };
  }).filter(result => result.rank > 0).sort((a, b) => b.rank - a.rank).slice(0, 15).map(result => result.row);
}

export function mountSearch(dialog) {
  const form = dialog.querySelector('form');
  const input = dialog.querySelector('input');
  const live = dialog.querySelector('[data-search-status]');
  const container = dialog.querySelector('[data-search-results]');
  let catalog;
  let generation = 0;

  function display(rows, query) {
    const results = document.createElement('ul');
    for (const row of rows) {
      const item = document.createElement('li');
      const link = document.createElement('a');
      link.href = row.url;
      link.textContent = row.title;
      const kind = document.createElement('span');
      kind.textContent = row.kind;
      item.append(link, kind);
      results.append(item);
    }
    const link = document.createElement('a');
    link.href = 'https://forum.graviquest.com/search?' + new URLSearchParams({ q: query });
    link.textContent = 'Search discussions on the Forum';
    container.replaceChildren(results, link);
  }

  form.addEventListener('submit', async event => {
    event.preventDefault();
    const query = input.value.trim().slice(0, 100);
    if (!query) { input.focus(); return; }
    const token = ++generation;
    live.textContent = 'Searching public content…';
    container.replaceChildren();
    catalog ??= publicEntries();
    const result = await catalog;
    if (token !== generation || !dialog.open) return;
    if (result.partial) catalog = null;
    const matches = searchRows(result.rows, query);
    display(matches, query);
    live.textContent = (matches.length ? matches.length + (matches.length === 1 ? ' result.' : ' results.') : 'No matching results.') +
      (result.partial ? ' Some public content could not be loaded. Submit the search again to retry.' : '');
  });
  dialog.addEventListener('close', () => {
    generation += 1;
    catalog = null;
    live.textContent = '';
    container.replaceChildren();
    form.reset();
  });
}
