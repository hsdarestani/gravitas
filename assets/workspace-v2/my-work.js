export const defaultMyWorkColumns = [
  {status:'draft', label:'Inbox'},
  {status:'ready', label:'To Do'},
  {status:'active', label:'In Progress'},
  {status:'waiting', label:'Waiting'},
  {status:'done', label:'Done'},
];

export const myWorkPriorities = [
  ['p0','Critical'], ['p1','High'], ['p2','Normal'], ['p3','Low'],
];

const statusColumn = {blocked:'waiting', needs_review:'active', retest:'active'};
export const myWorkStatus = item => statusColumn[item.canonicalStatus] || item.canonicalStatus;
export const myWorkColumns = columns => columns?.length ? columns : defaultMyWorkColumns;

export function myWorkCandidates(items, actor) {
  return items.filter(item => item.project === 'unassigned' && item.owners.includes(actor)
    && item.canEdit && !item.archived && !item.parentId && item.workflowPosition == null);
}

export function workflowSuggestion(items) {
  const groups = new Map();
  for (const item of items) {
    if (item.canonicalStatus === 'done') continue;
    const title = item.title.toLocaleLowerCase().match(/[\p{L}\p{N}]+/gu) || [];
    const keys = item.labels.map(label => 'label:' + label.toLocaleLowerCase());
    if (title.length > 1) keys.push('title:' + title.slice(0, 2).join(' '));
    for (const key of new Set(keys)) {
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(item);
    }
  }
  return [...groups.values()].filter(group => group.length > 1).sort((a, b) => b.length - a.length)[0]?.slice(0, 40) || [];
}

export function filterMyWork(items, {query, project, priority}) {
  const text = query.trim().toLocaleLowerCase();
  return items.filter(item => (!project || item.project === project)
    && (!priority || item.priority === priority)
    && (!text || [item.title,item.description||'',...item.labels].some(value => value.toLocaleLowerCase().includes(text))));
}

export function myWorkBoard({items, columns, selected, suggestions, canPromote}, view) {
  const {esc, symbol, button, projectName, deadline, duration, owners, status, editable, linkable, deletable} = view;
  const priorityNames = Object.fromEntries(myWorkPriorities);
  const icons = {draft:'inbox',ready:'checklist',active:'play',waiting:'clock',done:'check'};
  const lanes = columns.map(column => ({column, items:items.filter(item => myWorkStatus(item) === column.status)}));
  const card = item => {
    const move = editable(item);
    const tools = [
      move && button('my-work-edit','Quick edit','edit','ghost',item.id),
      linkable(item) && button('my-work-attach','Link to project','link','ghost',item.id),
      deletable(item) && button('studio-trash-record','Move to Trash','trash','ghost',JSON.stringify({kind:'task',id:Number(item.id)})),
    ].filter(Boolean);
    return `<article class="my-work-card" data-my-work-task="${esc(item.id)}" ${move?'draggable="true"':''}>
      <header>
        <button type="button" class="my-work-title" data-action="task" data-value="${esc(item.id)}">${esc(item.title)}</button>
        ${canPromote && linkable(item) ? `<input type="checkbox" data-my-work-select="${esc(item.id)}"
            aria-label="Select ${esc(item.title)}" ${selected.has(item.id)?'checked':''}>` : ''}
      </header>
      <p class="my-work-project">${item.visibility==='private'?symbol('lock'):''}${esc(projectName(item))}</p>
      <div class="my-work-signals">${status(item)}${deadline(item)}${duration(item)}</div>
      ${item.labels.length?`<ul class="my-work-labels" aria-label="Labels">${item.labels.map(label=>`<li>${esc(label)}</li>`).join('')}</ul>`:''}
      <footer>${owners(item)}<small class="priority ${esc(item.priority)}">${esc(priorityNames[item.priority]||'Normal')}</small></footer>
      ${item.checklistCount?`<small class="my-work-project">${symbol('checklist')} ${item.checklistCount} checklist ${item.checklistCount===1?'item':'items'}</small>`:''}
      ${move || tools.length?`<div class="my-work-card-actions">
        ${move?`<label class="sr-only" for="my-work-move-${esc(item.id)}">Move ${esc(item.title)}</label>
          <select id="my-work-move-${esc(item.id)}" data-my-work-move="${esc(item.id)}">
            ${columns.map(column=>`<option value="${column.status}" ${myWorkStatus(item)===column.status?'selected':''}>${esc(column.label)}</option>`).join('')}
          </select>`:''}
        ${tools.length?`<details class="my-work-card-menu"><summary aria-label="Actions for ${esc(item.title)}">Actions</summary>
          <div>${tools.join('')}</div></details>`:''}
      </div>`:''}
    </article>`;
  };
  return `${canPromote && (selected.size || suggestions.length) ? `<div class="my-work-selection">
    ${selected.size ? `<span>${selected.size} selected</span>
      ${selected.size>1?button('my-work-promote','Create workflow','flow','primary'):''}
      ${button('my-work-clear','Clear selection','close','ghost')}`
    : `<span>Would you like to create a workflow for these tasks?</span>
      ${button('my-work-suggest',`Select ${suggestions.length} related tasks`,'flow','ghost')}`}
  </div>` : ''}
  <div class="my-work-board" role="region" aria-label="My Work Kanban board" tabindex="0">
    ${lanes.map(({column,items:tasks})=>`<section class="my-work-lane" data-my-work-lane="${column.status}" aria-label="${esc(column.label)}">
      <h2>${symbol(icons[column.status])} ${esc(column.label)} <span>${tasks.length}</span></h2>
      ${tasks.map(card).join('') || '<p class="dim my-work-empty">No tasks</p>'}
    </section>`).join('')}
  </div>`;
}

export function bindMyWorkBoard(root, {move, select}) {
  let dragged;
  let highlighted;
  const clearDrag = () => {
    highlighted?.classList.remove('drop-active');
    dragged = highlighted = null;
  };
  root.addEventListener('dragstart', event => {
    const card = event.target.closest('[data-my-work-task][draggable="true"]');
    if (!card || event.target.closest('button,input,select,summary')) return;
    dragged = card.dataset.myWorkTask;
    event.dataTransfer.setData('text/plain', dragged);
    event.dataTransfer.effectAllowed = 'move';
  });
  root.addEventListener('dragover', event => {
    const lane = event.target.closest('[data-my-work-lane]');
    if (!dragged || !lane) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = 'move';
    if (highlighted !== lane) {
      highlighted?.classList.remove('drop-active');
      lane.classList.add('drop-active');
      highlighted = lane;
    }
  });
  root.addEventListener('dragend', clearDrag);
  root.addEventListener('drop', event => {
    const lane = event.target.closest('[data-my-work-lane]');
    if (!dragged || !lane) return;
    event.preventDefault();
    const id = dragged;
    clearDrag();
    move(id, lane.dataset.myWorkLane);
  });
  root.addEventListener('change', event => {
    const field = event.target;
    if (field.dataset.myWorkMove) move(field.dataset.myWorkMove, field.value);
    if (field.dataset.myWorkSelect) select(field.dataset.myWorkSelect, field.checked);
  });
}

const transitionTarget = {draft:'idea', ready:'backlog', active:'doing', done:'done'};
const quickDefaults = {title:'',dueDate:'',durationDays:'',labels:'',priority:'p2',private:true};

export function myWorkUI(view) {
  const {app, dialog, data, ui, workspaceApi, esc, symbol, button, iconButton, option, textField, selectField,
    durationField, formDialog, formError, today, task, project, openProject, workingTasks, involved, canChange,
    canManageArea, canManageProject, isAdmin, announce, runWrite, updateConfirmedTask, insertConfirmedTask,
    taskMoveError, needsSchedule, scheduleTaskDialog, deadline, duration, owners, status} = view;
  const state = ui.myWork;
  const tasks = () => workingTasks().filter(involved);
  const workAreas = () => data.areas.filter(group => canManageArea(group.id));
  const canPromote = () => workAreas().length>0;
  const candidates = () => myWorkCandidates(tasks(), ui.actor);
  const linkable = item => item.project==='unassigned' && item.owners.includes(ui.actor)
    && canChange(item) && !item.parentId && item.workflowPosition == null;
  const editable = item => canChange(item) && item.workflowState!=='approved';
  const selection = () => new Set(candidates().filter(item => state.selected.has(item.id)).map(item => item.id));
  const suggestions = () => workflowSuggestion(filterMyWork(candidates(),state.filters));
  const columns = () => myWorkColumns(data.myWorkColumns);
  const labels = value => value.split(',').map(label=>label.trim()).filter(Boolean);
  const quickFields = item => `
    ${selectField('priority','Priority',myWorkPriorities.map(([code,label])=>option(code,label,item.priority)).join(''))}
    ${durationField(item.durationDays,Boolean(item.id && !needsSchedule(item)))}
    <label class="field">Deadline <input type="date" name="dueDate" value="${esc(item.recordedDue ?? item.dueDate)}"></label>
    <label class="field">Labels <input name="labels" maxlength="330" value="${esc(item.labels)}" placeholder="Separate labels with commas"></label>`;
  const board = () => myWorkBoard({
    items:filterMyWork(tasks(),state.filters), columns:columns(), selected:selection(),
    suggestions:canPromote()?suggestions():[], canPromote:canPromote(),
  }, {
    esc, symbol, button, deadline, duration, owners, status, editable, linkable,
    projectName:item=>item.project==='unassigned'?'Standalone':project(item.project)?.title,
    deletable:item=>item.workflowPosition==null && (isAdmin()||item.owners.includes(ui.actor)),
  });
  const page = () => {
    const draft = {...quickDefaults,...state.draft};
    const used = new Set(tasks().map(item=>item.project));
    const projects = data.projects.filter(flow=>used.has(flow.id));
    return `<section class="my-work-personal" data-my-work-page>
      ${data.canCreateTask?`<form id="my-work-quick-create" class="my-work-quick">
        <div class="my-work-quick-top">
          <label for="my-work-title" class="sr-only">New standalone task</label>
          <input id="my-work-title" type="text" name="title" maxlength="240" required
            value="${esc(draft.title)}" placeholder="Add a standalone task">
          <button type="submit" class="btn primary">${symbol('plus')} Add task</button>
        </div>
        <details data-my-work-quick-details ${state.expanded?'open':''}><summary>Task options</summary>
          <div class="my-work-quick-fields">${quickFields(draft)}
            <label class="my-work-consent"><input type="checkbox" name="private" ${draft.private?'checked':''}> Private task</label>
          </div>
        </details><p role="alert" class="form-error" hidden></p>
      </form>`:''}
      <div class="my-work-toolbar">
        <label><span class="sr-only">Search My Work</span>
          <input type="search" data-my-work-filter="query" placeholder="Search title or label" value="${esc(state.filters.query)}">
        </label>
        <label><span class="sr-only">Filter by project</span>
          <select data-my-work-filter="project">${option('','All projects',state.filters.project)}
          ${projects.map(flow=>option(flow.id,flow.id==='unassigned'?'Standalone':flow.title,state.filters.project)).join('')}</select>
        </label>
        <label><span class="sr-only">Filter by priority</span>
          <select data-my-work-filter="priority">${option('','All priorities',state.filters.priority)}
          ${myWorkPriorities.map(([code,label])=>option(code,label,state.filters.priority)).join('')}</select>
        </label>
        ${button('my-work-columns','Board settings','settings','ghost')}
      </div>
      <div data-my-work-results>${board()}</div>
    </section>`;
  };
  const refresh = (focusId='') => {
    const root = app.querySelector('[data-my-work-results]');
    if (!root) return;
    const scroll = root.querySelector('.my-work-board')?.scrollLeft || 0;
    root.innerHTML = board();
    root.querySelector('.my-work-board').scrollLeft = scroll;
    if (focusId) {
      [...root.querySelectorAll('[data-my-work-select]')].find(field=>field.dataset.myWorkSelect===focusId)?.focus({preventScroll:true});
    }
  };
  const applyTask = result => updateConfirmedTask(data,result);
  const move = (id, target) => {
    const item = task(id);
    if (!item || target===myWorkStatus(item)) return;
    if (!editable(item) || !columns().some(column=>column.status===target)) return refresh();
    const transition = transitionTarget[target];
    if (item.project!=='unassigned' || item.workflowState || item.workflowPosition!=null) {
      const issue = transition ? taskMoveError(item,transition)
        : item.status==='done' ? 'Reopen this task in To Do first.' : '';
      if (issue) {refresh();return announce(issue,'danger');}
      if (transition && target!=='draft' && needsSchedule(item)) {
        refresh();return scheduleTaskDialog(item.id,transition);
      }
    }
    runWrite(()=>workspaceApi.patch(item,{status:target}),null,null,{
      scope:'task:'+id,apply:applyTask,renderConfirmation:refresh,
    });
  };
  const bind = () => {
    const root = app.querySelector('[data-my-work-page]');
    if (!root) return;
    bindMyWorkBoard(root.querySelector('[data-my-work-results]'),{
      move, select(id, checked) {
        if (checked && state.selected.size<40) state.selected.add(id);
        else state.selected.delete(id);
        refresh(id);
      },
    });
    const form = root.querySelector('#my-work-quick-create');
    const details = form?.querySelector('[data-my-work-quick-details]');
    details?.addEventListener('toggle',()=>{state.expanded=details.open;});
    root.addEventListener('input',event=>{
      const field=event.target;
      if (field.dataset.myWorkFilter) {
        state.filters[field.dataset.myWorkFilter]=field.value;
        refresh();
      } else if (form && field.form===form) {
        state.draft[field.name]=field.type==='checkbox'?field.checked:field.value;
      }
    });
  };
  function taskChanges(fields) {
    const estimate = fields.get('durationDays');
    return {
      title:fields.get('title').trim(), priority:fields.get('priority'),
      due_date:fields.get('dueDate')||null, labels:labels(fields.get('labels')),
      ...(estimate?{duration_days:Number(estimate)}:{}),
    };
  }
  function snapshots(items) {
    return items.map(item=>({id:Number(item.id),expected_updated_at:item.updatedAt}));
  }
  const selectedSummary = items => `<ul class="my-work-chosen">${items.map(item=>`<li>${esc(item.title)}</li>`).join('')}</ul>`;
  const accessConsent = `<label class="my-work-consent">
    <input type="checkbox" name="confirmAccess" required> I reviewed who can access the destination project.
  </label><p class="dim">Tasks keep their privacy settings within that project's access rules.</p>`;
  const actions = {
    'my-work-edit':id=>{
      const item=task(id);
      if (!canChange(item)) return;
      formDialog('Quick edit task','my-work-edit-form',
        `<input type="hidden" name="id" value="${esc(item.id)}">
        <input type="hidden" name="expected" value="${esc(item.updatedAt)}">
        ${textField('title','Task name',item.title,240)}<div class="my-work-quick-fields">
          ${quickFields({...item,labels:item.labels.join(', ')})}</div>`,'Save changes');
    },
    'my-work-columns':()=>{
      const list=columns().map(column=>`<li data-my-work-column="${column.status}">
        <label class="sr-only" for="my-work-column-${column.status}">${esc(defaultMyWorkColumns.find(item=>item.status===column.status).label)} column name</label>
        <input id="my-work-column-${column.status}" name="column-${column.status}" maxlength="30" value="${esc(column.label)}" required>
        ${iconButton('my-work-column-order',`Move ${column.label} earlier`,'up','up')}
        ${iconButton('my-work-column-order',`Move ${column.label} later`,'down','down')}
      </li>`).join('');
      formDialog('Board settings','my-work-columns-form',
        `<input type="hidden" name="expected" value="${esc(JSON.stringify(data.myWorkColumns))}">
          <ul class="my-work-column-settings">${list}</ul>
          <label class="my-work-consent"><input type="checkbox" name="reset"> Restore defaults</label>`,
        'Save board settings');
    },
    'my-work-column-order':(direction,button)=>{
      const row=button.closest('[data-my-work-column]');
      if (direction==='up' && row.previousElementSibling) row.previousElementSibling.before(row);
      if (direction==='down' && row.nextElementSibling) row.nextElementSibling.after(row);
      button.focus();
    },
    'my-work-attach':id=>{
      const item=task(id);
      if (!item||!linkable(item)) return;
      const flows=data.projects.filter(flow=>flow.id!=='unassigned' && !flow.ideaId && canManageProject(flow));
      if (!flows.length) return announce('No editable projects are available.','danger');
      formDialog('Link to project','my-work-attach-form',`
        <input type="hidden" name="tasks" value="${esc(JSON.stringify(snapshots([item])))}">
        ${selectedSummary([item])}
        ${selectField('project','Project or workflow',flows.map(flow=>option(flow.id,flow.title)).join(''))}
        ${accessConsent}`,'Link task');
    },
    'my-work-clear':()=>{state.selected.clear();refresh();},
    'my-work-suggest':()=>{state.selected=new Set(suggestions().map(item=>item.id));refresh();},
    'my-work-promote':()=>{
      const selected=selection();
      if (selected.size<2 || !canPromote()) return;
      const items=candidates().filter(item=>selected.has(item.id));
      formDialog('Create workflow from tasks','my-work-promote-form',`
        <input type="hidden" name="tasks" value="${esc(JSON.stringify(snapshots(items)))}">
        ${textField('title','Workflow name','',220)}
        ${selectField('area','Work area',workAreas().map(group=>option(group.id,group.title)).join(''))}
        <label class="field">Workflow starts <input type="date" name="start" value="${today()}" required></label>
        ${selectedSummary(items)}${accessConsent}`,'Create workflow');
    },
  };
  const forms = {
    'my-work-quick-create':(form,fields)=>{
      if (!data.canCreateTask) return;
      const changes=taskChanges(fields);
      if (!changes.title) return formError(form,'Enter a task name.');
      const payload={...changes,status:'draft',visibility:fields.has('private')?'private':'workspace',
        definition_of_done:'Complete and verify this task.'};
      const signature=JSON.stringify(payload);
      if (state.createSignature!==signature) {
        state.createSignature=signature;
        state.createKey=crypto.randomUUID();
      }
      const draft=JSON.stringify(state.draft);
      const createKey=state.createKey;
      return runWrite(()=>workspaceApi.create({...payload,client_create_id:createKey}),()=>{
        if (state.createKey===createKey) delete state.createSignature;
        if (JSON.stringify(state.draft)===draft) state.draft={private:true};
      },form,{scope:'create:'+createKey,apply:result=>insertConfirmedTask(data,result)});
    },
    'my-work-edit-form':(form,fields)=>{
      const item=task(fields.get('id'));
      if (!canChange(item)) return;
      const changes=taskChanges(fields);
      if (!changes.title) return formError(form,'Enter a task name.');
      if ((changes.due_date||'')===(item.recordedDue||'')) delete changes.due_date;
      runWrite(()=>workspaceApi.patch({...item,updatedAt:fields.get('expected')},changes),()=>dialog.close(),form,
        {scope:'task:'+item.id,apply:applyTask});
    },
    'my-work-columns-form':(form,fields)=>{
      const columns=fields.has('reset')?[]:[...form.querySelectorAll('[data-my-work-column]')].map(row=>{
        const status=row.dataset.myWorkColumn;
        return {status,label:fields.get('column-'+status).trim()};
      });
      runWrite(()=>workspaceApi.myWork({action:'columns',columns,expected:JSON.parse(fields.get('expected'))}),
        ()=>dialog.close(),form,{scope:'my-work-columns',reconcile:false,apply:result=>{
          data.myWorkColumns=result.columns;return true;
        },renderConfirmation:refresh});
    },
    'my-work-attach-form':(form,fields)=>runWrite(()=>workspaceApi.myWork({
      action:'attach',project_id:Number(fields.get('project')), confirm_access:fields.has('confirmAccess'),
      tasks:JSON.parse(fields.get('tasks')),
    }),()=>dialog.close(),form),
    'my-work-promote-form':(form,fields)=>runWrite(()=>workspaceApi.myWork({
      action:'create_workflow',title:fields.get('title').trim(),start_date:fields.get('start'),
      process_id:fields.get('area')==='core'?null:Number(fields.get('area').slice(5)),
      confirm_access:fields.has('confirmAccess'),tasks:JSON.parse(fields.get('tasks')),
    }),result=>{
      state.selected.clear();
      dialog.close();
      openProject(String(result.project_id));
    },form),
  };
  return {page,bind,actions,forms};
}
