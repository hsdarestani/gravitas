import {request} from './studio-api.js';

const fields = [
  ['title','Meeting title'], ['date','Date'], ['start','Start time or timestamp'], ['end','End time or timestamp'],
  ['duration','Duration in minutes'], ['organizer','Organizer'], ['participants','Participants'], ['agenda','Agenda'],
  ['notes','Notes'], ['decisions','Decisions'], ['actions','Action items or task IDs'], ['area','Work area'],
  ['project','Project'], ['workflow','Workflow'], ['recurrence','Recurrence'], ['repeat_end','Repeat through'],
];

export const meetingImportForm = `<form data-meeting-import>
  <div data-import-source>
    <label class="field">CSV, XLSX, ICS or JSON file<input type="file" name="source" accept=".csv,.xlsx,.ics,.json"></label>
    <label class="field">Or paste a table or structured meeting data
      <textarea name="pasted" rows="6" placeholder="title,date,start,participants" maxlength="2097152"></textarea>
    </label>
    <p class="dim">Use ISO dates (YYYY-MM-DD) and 24-hour times. Times without a time zone are interpreted in Tehran. Up to 100 meetings and 2 MB per import.</p>
  </div>
  <div data-import-mapping hidden></div>
  <div data-import-preview hidden></div>
  <p class="form-error" role="alert" hidden></p>
  <p role="status" data-import-status></p>
  <div class="form-actions">
    <button class="btn ghost" type="button" data-import-back hidden>Back</button>
    <button class="btn primary" type="submit">Map fields</button>
  </div>
</form>`;

export function attachMeetingImport(form, {esc, onComplete, formatDate}) {
  const source = form.querySelector('[data-import-source]');
  const mapping = form.querySelector('[data-import-mapping]');
  const preview = form.querySelector('[data-import-preview]');
  const status = form.querySelector('[data-import-status]');
  const error = form.querySelector('.form-error');
  const back = form.querySelector('[data-import-back]');
  const submit = form.querySelector('[type=submit]');
  const labels = ['Map fields', 'Preview import', 'Import meetings'];
  let step = 0;
  let ready = 0;
  let committed = false;

  function show(next) {
    step = next;
    source.hidden = step !== 0;
    mapping.hidden = step !== 1;
    preview.hidden = step !== 2;
    back.hidden = step === 0;
    submit.disabled = step === 2 && !ready;
    submit.textContent = labels[step];
  }

  back.addEventListener('click', () => {
    error.hidden = true;
    status.textContent = '';
    show(step - 1);
  });
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (form.hasAttribute('aria-busy') || committed) return;
    const body = new FormData(form);
    body.set('mode', ['columns', 'preview', 'import'][step]);
    body.set('mapping', JSON.stringify(Object.fromEntries(fields.flatMap(([field]) => {
      const column = body.get('map-' + field);
      return column ? [[field, column]] : [];
    }))));
    form.setAttribute('aria-busy', 'true');
    submit.disabled = back.disabled = true;
    error.hidden = true;
    status.textContent = step === 2 ? 'Importing meetings…' : 'Reading meeting data…';
    try {
      const result = await request('/api/workspace-v2/meetings/import/', 'POST', body);
      if (step === 0) {
        mapping.innerHTML = `<p>${result.count} meetings found. Select which source fields to import.</p>
          <div class="form-grid">${fields.map(([field,label]) => `<label class="field">${label}
          <select name="map-${field}"><option value="">Skip field</option>${result.columns.map(column =>
            `<option value="${esc(column)}"${result.mapping[field] === column ? ' selected' : ''}>${esc(column)}</option>`).join('')}</select></label>`).join('')}</div>`;
        show(1);
      } else if (step === 1) {
        ready = result.rows.filter(row => row.status === 'ready').length;
        const duplicates = result.rows.filter(row => row.status === 'duplicate').length;
        preview.innerHTML = `<p>${ready} ready · ${duplicates} duplicates · ${result.rows.length - ready - duplicates} invalid</p>
          <p class="dim">Only ready rows will be imported. No external invitations will be sent.</p>
          <ul class="checks">${result.rows.map(row => `<li><div><strong>${esc(row.title || `Row ${row.row}`)}</strong>
            <div class="dim">${row.date ? `${esc(formatDate(row.date))} · ${esc(row.time)} · ${row.duration} min · ${row.participants} additional participants${row.recurrence?' · Weekly':''}` : ''}</div>
            <small>${esc(row.error || (row.status === 'duplicate' ? 'Existing meeting or duplicate row' : 'Ready to import'))}</small>
            ${(row.warnings || []).map(warning => `<div class="dim">${esc(warning)}</div>`).join('')}</div></li>`).join('')}</ul>`;
        show(2);
      } else {
        committed = true;
        const count = result.created.length;
        status.textContent = `${count} ${count === 1 ? 'meeting' : 'meetings'} imported.`;
        await onComplete(result.created);
      }
      if (!committed) status.textContent = '';
    } catch (problem) {
      error.textContent = committed ? 'Meetings were imported. Reload the workspace to see them.' : problem.message;
      error.hidden = false;
      if (!committed) status.textContent = '';
    } finally {
      form.removeAttribute('aria-busy');
      back.disabled = committed;
      submit.disabled = committed || (step === 2 && !ready);
    }
  });
}
