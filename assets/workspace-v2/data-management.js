import {request} from './studio-api.js';

const endpoint = '/api/workspace-v2/data-management/';
const emptyResult = 'No records match this view.';

export function dataManagement({esc, showDialog, closeDialog, areas, isAdmin, announce, refreshWorkspace}) {
  let host;
  let kinds = [];
  let current = {kind: 'area', query: '', trash: false, items: [], next: null};
  let loadId = 0;
  let pending = false;
  let selected = new Set();
  let preview = [];
  let confirmationId = 0;

  const command = (action, items, confirm) => request(endpoint, 'POST', {action, items, confirm});
  const idOf = row => current.trash ? row.trash_id : row.id;
  const label = kind => kinds.find(row => row.id === kind)?.label || kind;
  const stamp = date => date ? new Date(date).toLocaleString(undefined, {dateStyle:'medium',timeStyle:'short'}) : '';

  function draw(status = '') {
    if (!host?.isConnected) return;
    const managed = host.dataset.studioDataManagement === 'admin';
    const rowActions = current.trash ? ['restore', 'purge'] : ['trash'];
    const button = (action, text, disabled = false, details = '') => '<button class="btn ghost" type="button" data-data-action="' +
      action + '" ' + (disabled ? 'disabled ' : '') + details + '>' + esc(text) + '</button>';
    host.innerHTML = `<header class="panel-head"><h2>${current.trash ? 'Trash' : 'Data Management'}</h2>
      <div class="tools">${managed ? button('switch', current.trash ? 'Browse records' : 'Open Trash', pending) : ''}
      ${current.trash && managed && current.items.length ? button('empty', 'Empty Trash', pending) : ''}</div></header>
      <form class="admin-filter-bar" data-data-filters><div>
        <label class="field">Record type<select name="kind">
          ${current.trash ? '<option value="">All record types</option>' : ''}
          ${kinds.map(({id, label: name}) => `<option value="${esc(id)}" ${id === current.kind ? 'selected' : ''}>${esc(name)}</option>`).join('')}
        </select></label>
        ${current.trash ? '' : `<label class="field">Search<input name="query" type="search" value="${esc(current.query)}" maxlength="100"></label>`}
        <button type="submit" class="btn ghost" ${pending ? 'disabled' : ''}>Filter</button>
      </div></form>
      <div class="admin-filter-bar"><div>
        <label><input type="checkbox" data-select-page ${current.items.length && current.items.every(row => selected.has(idOf(row))) ? 'checked' : ''}> Select page</label>
        ${rowActions.map(action => button(action, {
          trash:'Move selected to Trash', restore:'Restore selected', purge:'Permanently delete selected',
        }[action], !selected.size || pending)).join('')}
      </div></div>
      <p class="admin-result-count" role="status">${esc(status)}</p>
      <div class="admin-activity-table">
        ${current.items.map(row => `<div class="admin-index-row">
          <label><input type="checkbox" data-record-id="${idOf(row)}" ${selected.has(idOf(row)) ? 'checked' : ''}>
            <strong>${esc(row.title)}</strong></label>
          <small>${esc(label(row.kind))} · #${row.id}${row.removed_at ? ' · ' + esc(stamp(row.removed_at)) : ''}</small>
          <div class="tools">${rowActions.map(action => button(action, {
            trash:'Move to Trash', restore:'Restore', purge:'Permanently delete',
          }[action], pending, 'data-row-id="' + idOf(row) + '"')).join('')}</div>
        </div>`).join('') || (!status && !pending ? `<p class="detail-empty">${emptyResult}</p>` : '')}
      </div>
      ${current.next ? `<div class="admin-more">${button('next','Next page',pending)}</div>` : ''}`;
  }

  async function load(after = null, status = '') {
    const id = ++loadId;
    const query = new URLSearchParams({kind:current.kind});
    if (current.trash) query.set('trash', '1');
    if (current.query) query.set('q', current.query);
    if (after) query.set('after', after);
    pending = true;
    selected.clear();
    draw('Loading records…');
    try {
      const result = await request(endpoint + '?' + query);
      if (id !== loadId) return;
      current.items = result.items;
      current.next = result.next;
      kinds = result.kinds;
      pending = false;
      draw(status);
    } catch (error) {
      if (id !== loadId) return;
      pending = false;
      draw(error.message);
    }
  }

  const choices = {retain:'Keep linked records', move:'Move to another work area', unassign:'Unassign linked records'};
  const previewKey = row => row.kind + ':' + row.id;

  function previewDetails(row) {
    const retained = row.choices.includes('retain');
    const dependencies = Object.entries(row.dependencies);
    return `<fieldset class="field" data-delete-plan="${esc(previewKey(row))}"><legend>${esc(row.title)}</legend>
      ${row.blocked ? `<p role="status">${esc(row.blocked)}</p>` : ''}
      ${dependencies.length ? `<ul>${dependencies.map(([name,count]) => `<li>${count} ${esc(name)}</li>`).join('')}</ul>` :
        '<p>No dependent records were found.</p>'}
      ${row.kind === 'project' && dependencies.length ? '<p>Project records will be hidden with the project until it is restored.</p>' : ''}
      ${row.kind === 'series' ? '<p>Future recurring sessions will be removed. Existing sessions will remain available.</p>' : ''}
      ${!row.blocked && !retained ? `<label class="field">Dependent records
        <select data-delete-mode><option value="">Choose an action</option>${row.choices.map(mode => `<option value="${mode}">${choices[mode]}</option>`).join('')}</select>
        </label><label class="field">Destination for moved records<select data-delete-destination>
          <option value="">Select a work area</option>
          ${areas().filter(area => area.id !== row.id).map(area => `<option value="${area.id}">${esc(area.name)}</option>`).join('')}
        </select></label>` : ''}
    </fieldset>`;
  }

  async function openPreview(items) {
    const id = ++confirmationId;
    showDialog('Move to Trash', '<p role="status">Checking linked records…</p>', 'trash');
    try {
      const {results} = await command('preview', items);
      if (id !== confirmationId) return;
      preview = results.filter(row => row.ok && !row.blocked);
      showDialog('Move to Trash', results.map(row => row.ok
        ? previewDetails(row) : `<p role="status">${esc(row.message)}</p>`).join('') + (preview.length
        ? '<p class="form-error" data-trash-error role="alert" hidden></p><button class="btn primary" type="button" data-action="studio-trash-confirm">Move to Trash</button>' : ''), 'trash');
    } catch (error) {
      if (id === confirmationId) showDialog('Move to Trash', `<p role="alert">${esc(error.message)}</p>`, 'trash');
    }
  }

  async function commit(action, items, confirm) {
    const id = ++confirmationId;
    try {
      const result = await command(action, items, confirm);
      const failures = result.results.filter(row => !row.ok);
      const past = {trash:'moved to Trash', restore:'restored', purge:'permanently deleted', empty:'permanently deleted'}[action];
      const messages = [...new Set(failures.map(row => row.message))];
      const summary = `${result.changed} ${past}.${messages.length ? ' ' + messages.join(' ') : ''}`;
      if (id === confirmationId) closeDialog();
      announce(summary, failures.length ? 'danger' : 'success');
      if (result.changed) await refreshWorkspace();
      if (host?.isConnected) await load(null, summary);
    } catch (error) {
      announce(error.message, 'danger');
    }
  }

  function confirmTrash(control) {
    const dialog = control.closest('dialog');
    const error = dialog.querySelector('[data-trash-error]');
    const items = preview.map(row => {
      const field = [...dialog.querySelectorAll('[data-delete-plan]')].find(item => item.dataset.deletePlan === previewKey(row));
      const mode = field?.querySelector('[data-delete-mode]')?.value ?? 'retain';
      const rawDestination = field?.querySelector('[data-delete-destination]')?.value;
      return {id:row.id, kind:row.kind, mode, ...(rawDestination ? {destination:Number(rawDestination)} : {})};
    });
    if (items.some(row => !row.mode || (row.mode === 'move' && !row.destination))) {
      error.textContent = 'Choose a destination or unassign the linked records.';
      error.hidden = false;
      return;
    }
    control.disabled = true;
    void commit('trash', items).finally(() => { control.disabled = false; });
  }

  let permanentItems = [];
  function confirmPermanent(mode, items) {
    permanentItems = items;
    const word = mode === 'empty' ? 'EMPTY' : 'DELETE';
    const scope = mode === 'empty' ? 'all eligible records in Trash' : `${items.length} selected record${items.length === 1 ? '' : 's'}`;
    showDialog(mode === 'empty' ? 'Empty Trash' : 'Permanently delete records',
      `<p>Permanently delete ${scope}? This cannot be undone.</p>
       <label class="field">Enter ${word}<input type="text" data-purge-word autocomplete="off"></label>
       <p class="form-error" data-trash-error role="alert" hidden></p>
       <button class="btn primary" type="button" data-action="studio-purge-confirm" data-value="${mode}">Permanently delete</button>`, 'trash');
  }

  function purge(control) {
    const dialog = control.closest('dialog');
    const word = control.dataset.value === 'empty' ? 'EMPTY' : 'DELETE';
    if (dialog.querySelector('[data-purge-word]').value !== word) {
      const error = dialog.querySelector('[data-trash-error]');
      error.textContent = `Enter ${word} to confirm.`;
      error.hidden = false;
      return;
    }
    control.disabled = true;
    void commit(control.dataset.value, permanentItems, word).finally(() => { control.disabled = false; });
  }

  function click(event) {
    const control = event.target.closest('[data-data-action]');
    if (!control || pending) return;
    const action = control.dataset.dataAction;
    if (action === 'switch') {
      current = {kind:current.trash ? 'area' : '', query:'', trash:!current.trash, items:[], next:null};
      void load();
      return;
    }
    if (action === 'next') { void load(current.next); return; }
    const rowId = Number(control.dataset.rowId);
    const rows = current.items.filter(row => rowId ? idOf(row) === rowId : selected.has(idOf(row)));
    if (!rows.length && action !== 'empty') return;
    if (action === 'trash') { void openPreview(rows.map(({kind,id}) => ({kind,id}))); return; }
    const items = rows.map(row => ({trash_id:row.trash_id}));
    if (action === 'restore') {
      control.disabled = true;
      void commit('restore', items).finally(() => { control.disabled = false; });
      return;
    }
    if (action === 'purge' || (action === 'empty' && isAdmin())) confirmPermanent(action, items);
  }

  function mount(element) {
    if (!element || host === element) return;
    host = element;
    if (host.dataset.studioDataManagement === 'trash' && !current.trash) {
      current = {kind:'', query:'', trash:true, items:[], next:null};
    }
    host.addEventListener('click', click);
    host.addEventListener('change', event => {
      const input = event.target;
      if (input.matches('[data-select-page]')) selected = new Set(input.checked ? current.items.map(idOf) : []);
      else if (input.matches('[data-record-id]')) {
        const id = Number(input.dataset.recordId);
        input.checked ? selected.add(id) : selected.delete(id);
      } else return;
      draw();
      host.querySelector(input.matches('[data-select-page]') ? '[data-select-page]' : `[data-record-id="${Number(input.dataset.recordId)}"]`)?.focus();
    });
    host.addEventListener('submit', event => {
      if (!event.target.matches('[data-data-filters]')) return;
      event.preventDefault();
      const fields = new FormData(event.target);
      current.kind = fields.get('kind');
      current.query = String(fields.get('query') || '').trim();
      current.items = [];
      void load();
    });
    void load();
  }

  return {mount, openPreview, confirmTrash, purge, cancel: () => { confirmationId++; }};
}
