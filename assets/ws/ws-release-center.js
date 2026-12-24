import { call } from './ws-platform.js?v=20261016-task1&patch=20261027reliability1';

const CENTER = '/workspace/core/releases';
const EDITOR = '/workspace/core/copy-studio';
const API = '/release-center/';
const stylesheet = '/assets/ws/ws-release-center.css';
const stateLabels = {
  draft: 'Draft', submitted: 'Submitted', awaiting_validation: 'Awaiting validation',
  ready_for_qa: 'Ready for QA', in_review: 'In review', changes_requested: 'Changes requested',
  approved: 'Approved', released: 'Rehearsed', rejected: 'Rejected', rolled_back: 'Restored',
};
const actions = {
  draft: [['submit', 'Submit for review']],
  submitted: [['validate', 'Start validation']],
  awaiting_validation: [['ready', 'Ready for QA']],
  ready_for_qa: [['review', 'Start review']],
  in_review: [['approve', 'Approve'], ['corrections', 'Request corrections'], ['reject', 'Reject']],
  approved: [['rehearse', 'Publish to isolated preview']],
  released: [['restore', 'Draft a restoration']],
};

function node(tag, value, attrs = {}) {
  const el = document.createElement(tag);
  if (value != null) el.textContent = value;
  for (const [key, val] of Object.entries(attrs)) el.setAttribute(key, val);
  return el;
}

function link(label, href) {
  return node('a', label, {href, class: 'g-btn g-btn--secondary g-btn--sm'});
}

function button(label, handler, primary = false) {
  const el = node('button', label, {type: 'button', class: `g-btn g-btn--${primary ? 'primary' : 'secondary'} g-btn--sm`});
  el.addEventListener('click', handler);
  return el;
}

function field(label, input) {
  const el = node('label', label, {class: 'gq-release-field'});
  input.setAttribute('aria-label', label);
  el.append(input);
  return el;
}

function status(message) {
  return node('p', message, {role: 'status', 'aria-live': 'polite', class: 'gq-release-status'});
}

function shell(host, heading, description, target) {
  if (!document.querySelector(`link[href="${stylesheet}"]`)) {
    document.head.append(node('link', null, {rel: 'stylesheet', href: stylesheet}));
  }
  const main = node('section', null, {class: 'gq-release'});
  const header = node('header', null, {class: 'gq-release-header'});
  const headingGroup = node('div');
  headingGroup.append(node('h1', heading), node('p', description));
  header.append(headingGroup);
  if(target!==EDITOR || location.hostname==='staging.graviquest.com')
    header.append(link(target === EDITOR ? 'Copy Studio' : 'Release Center', target));
  main.append(header);
  host.replaceChildren(main);
  return main;
}

async function perform(control, message, work) {
  control.disabled = true;
  message.textContent = 'Saving…';
  try {
    await work();
  } catch (error) {
    message.textContent = error?.data?.error || error.message || 'The request could not be saved.';
  } finally {
    control.disabled = false;
  }
}

function selection(items, value) {
  const select = node('select');
  for (const [key, label] of items) select.append(node('option', label, {value: key}));
  select.value = value ?? items[0]?.[0] ?? '';
  return select;
}

function compare(change, section) {
  if (change.kind !== 'visual') {
    if (change.pr) section.append(link(`GitHub PR #${change.pr}`, `https://github.com/hsdarestani/gravitas/pull/${change.pr}`));
    if (change.sha) section.append(node('p', `Proposed commit ${change.sha}`));
    if (change.previous_sha) section.append(node('p', `Previous commit ${change.previous_sha}`));
    return;
  }
  const table = node('table', null, {class: 'gq-release-compare'});
  const head = node('thead');
  const headers = node('tr');
  for (const label of ['Property', 'Previous', 'Proposed']) headers.append(node('th', label, {scope: 'col'}));
  head.append(headers);
  table.append(head);
  const body = node('tbody');
  for (const [key, value] of Object.entries(change.after)) {
    const row = node('tr');
    row.append(node('th', key.replaceAll('_', ' '), {scope: 'row'}), node('td', change.before[key]), node('td', value));
    body.append(row);
  }
  table.append(body);
  section.append(table, link('Open draft preview', `/api${API}visual/${change.page}/preview/?change=${change.id}`));
  if (change.state === 'released' || change.state === 'rolled_back') {
    section.append(link('Open isolated publication', `/api${API}visual/${change.page}/preview/?target=rehearsal`));
    if (change.page === 'support') section.append(link('Open staging Support page', '/support'));
  }
}

function publicationLabel(item) {
  if(item.state==='rolled_back')return 'Restored';
  return item.publications?.map(e=>'Published to '+(e.action==='published_staging'?'Staging':'Production')).join(' · ') || stateLabels[item.state] || item.state;
}

async function details(id, holder, capabilities, userId, refresh) {
  holder.replaceChildren(status('Loading change…'));
  try {
    const {change} = await call(`${API}changes/${id}/`);
    const heading = node('h2', change.title);
    const label = publicationLabel(change);
    holder.replaceChildren(heading, node('p', `Change #${change.id} · Revision ${change.revision} · ${label} · ${change.author}`));
    if (change.description) holder.append(node('p', change.description));
    if (change.task) holder.append(node('p', `Development task #${change.task}`));
    if (change.affected) holder.append(node('p', `Affected: ${change.affected}`));
    if (change.source_reference) holder.append(node('p', `Source reference: ${change.source_reference}`));
    if (change.acceptance) holder.append(node('p', change.acceptance));
    compare(change, holder);
    const actorIsAuthor = userId === change.author_id;
    const message = status('');
    const note = node('textarea', null, {rows: '2', maxlength: '2000'});
    const controls = node('div', null, {class: 'gq-release-actions'});
    const ciRun = node('input', null, {inputmode: 'numeric', pattern: '[0-9]+', maxlength: '16'});
    if (change.kind === 'development' && (change.sha || ['development','github'].includes(change.source)) && change.state === 'awaiting_validation' && capabilities.review && !actorIsAuthor) {
      holder.append(field('Successful Platform CI run ID', ciRun));
    }
    for (const [action, text] of actions[change.state] || []) {
      const visible = action === 'submit' ? capabilities.author && actorIsAuthor :
        action === 'rehearse' ? capabilities.rehearse && change.kind === 'visual' :
        action === 'restore' ? capabilities.author && change.kind === 'visual' :
        capabilities.review && !actorIsAuthor;
      if (!visible) continue;
      const control = button(text, () => perform(control, message, async () => {
        const {change: updated} = await call(`${API}changes/${id}/`, {
          method: 'POST', body: {sequence: change.sequence, action, note: note.value,
            ...(ciRun.value ? {ci_run:Number(ciRun.value)} : {})},
        });
        await refresh(updated.id);
      }), action === 'approve' || action === 'submit');
      controls.append(control);
    }
    if (controls.children.length) holder.append(field('Review or validation note', note), controls, message);
    if (actorIsAuthor && capabilities.author && change.kind === 'visual' && !change.restore_of &&
        !['released', 'rolled_back', 'scheduled', 'releasing'].includes(change.state)) {
      holder.append(link('Revise in Copy Studio', `${EDITOR}?change=${change.id}`));
    }
    const history = node('details');
    history.append(node('summary', 'Review history and versions'));
    const events = node('ol');
    for (const event of change.history) {
      events.append(node('li', `${event.action.replaceAll('_', ' ')} · revision ${event.revision} · ${event.actor__username} · ${new Date(event.created_at).toLocaleString()}${event.evidence.note ? ` — ${event.evidence.note}` : ''}`));
    }
    history.append(events);
    for (const version of change.versions) {
      const revision = node('details');
      revision.append(node('summary', `Revision ${version.number} · ${version.author__username}`));
      if (change.kind === 'visual') {
        const comparison = node('div');
        compare({...change, ...version.payload}, comparison);
        comparison.querySelectorAll('a').forEach(el => el.remove());
        revision.append(comparison);
      } else revision.append(node('p', version.payload.title));
      history.append(revision);
    }
    holder.append(history);
  } catch (error) {
    holder.replaceChildren(status(error?.data?.error || error.message));
  }
}

function developmentForm(container, refresh) {
  const box = node('details');
  box.append(node('summary', 'Register development change'));
  const title = node('input', null, {maxlength: '220', required: ''});
  const description = node('textarea', null, {maxlength: '4000', rows: '4'});
  const source = selection([
    ['development','Development task'], ['github','GitHub pull request'], ['cms','CMS'],
    ['essay','Essay'], ['lab','Lab'], ['configuration','Configuration'], ['feature_flag','Feature flag'],
  ]);
  const sourceRef = node('input', null, {maxlength:'500'});
  const affected = node('input', null, {maxlength:'1000'});
  const pr = node('input', null, {type: 'number', min: '1'});
  const task = node('input', null, {type: 'number', min: '1'});
  const sha = node('input', null, {maxlength: '40'});
  const previous = node('input', null, {maxlength: '40'});
  const message = status('');
  const submit = button('Save draft', () => perform(submit, message, async () => {
    const {change} = await call(API + 'changes/', {method: 'POST', body: {
      kind: 'development', title: title.value, description: description.value,
      source: source.value, source_reference: sourceRef.value, affected: affected.value,
      pr: pr.value ? Number(pr.value) : null, task: task.value ? Number(task.value) : null,
      sha: sha.value, previous_sha: previous.value,
    }});
    box.open = false;
    await refresh(change.id);
  }), true);
  box.append(field('Title', title), field('Requested change', description), field('Change source', source),
    field('Canonical source reference', sourceRef), field('Affected pages or entities', affected),
    field('GitHub pull request number', pr), field('Existing development task ID', task),
    field('Exact proposed SHA', sha), field('Previous SHA', previous), submit, message);
  container.append(box);
}

export async function renderReleaseCenter(host) {
  const main = shell(host, 'Release Center', 'Register, compare and review staging changes.', EDITOR);
  const changes = node('div', null, {class: 'gq-release-list', 'aria-label': 'Changes'});
  const inspector = node('article', null, {class: 'gq-release-panel'});
  const split = node('div', null, {class: 'gq-release-split'});
  split.append(changes, inspector);
  try {
    let initial = true;
    async function refresh(selected) {
      const data = await call(API + 'changes/');
      const table = node('ul');
      for (const item of data.changes) {
        const option = button(`#${item.id} · ${item.title}`, () => details(item.id, inspector, data.capabilities, data.user_id, refresh));
        const row = node('li');
        row.append(option, node('small', publicationLabel(item)));
        table.append(row);
      }
      changes.replaceChildren(table);
      if (!data.changes.length) changes.append(status('No visible changes yet.'));
      if (initial) {
        main.append(node('p', 'Production release authority requires independent activation.', {class: 'gq-release-notice'}));
        if (data.capabilities.author) developmentForm(main, refresh);
        main.append(split);
        initial = false;
      }
      if (selected || data.changes.length) {
        await details(selected || data.changes[0].id, inspector, data.capabilities, data.user_id, refresh);
      } else inspector.replaceChildren(status('Select a change to inspect its revision.'));
    }
    const selected = new URLSearchParams(location.search).get('change');
    await refresh(/^\d+$/.test(selected || '') ? selected : undefined);
    const operational = status('Checking environment health…');
    main.insertBefore(operational, changes.parentElement);
    try {
      const evidence = await call(API + 'status/');
      operational.textContent = `Staging ${evidence.staging_health} · revision ${evidence.staging?.revision || 'unverified'} · Production ${evidence.production_health} · revision unverified`;
    } catch {
      operational.textContent = 'Environment status is temporarily unavailable.';
    }
  } catch (error) {
    main.append(status(error?.data?.error || error.message));
  }
}

export async function renderVisualEditor(host) {
  if(location.hostname!=='staging.graviquest.com'){
    location.replace('/workspace/core/admin');return;
  }
  const url = new URL(location.href);
  url.pathname = EDITOR;
  url.searchParams.delete('copy');
  history.replaceState(history.state, '', url);
  try {
    const module = await import('./copy-studio.js?v=20261224f');
    await module.mountCopyStudio(host, call);
  } catch (error) {
    host.replaceChildren(status(error?.data?.error || error.message));
  }
}
