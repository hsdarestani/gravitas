export const defaultMyWorkColumns = [
  {status:'draft', label:'Inbox'},
  {status:'ready', label:'To Do'},
  {status:'active', label:'In Progress'},
  {status:'blocked', label:'Blocked'},
  {status:'waiting', label:'Waiting'},
  {status:'done', label:'Done'},
];

export const myWorkPriorities = [
  ['p0','Critical'], ['p1','High'], ['p2','Normal'], ['p3','Low'],
];

const statusColumn = {needs_review:'active', retest:'active'};
export const myWorkStatus = item => statusColumn[item.canonicalStatus] || item.canonicalStatus;
export function myWorkColumns(columns) {
  if (!columns?.length) return defaultMyWorkColumns;
  if (columns.some(column=>column.status==='blocked')) return columns;
  const blocked=defaultMyWorkColumns.find(column=>column.status==='blocked');
  const combined=columns.slice();
  const index=combined.findIndex(column=>['waiting','done'].includes(column.status));
  combined.splice(index<0?combined.length:index,0,blocked);
  return combined;
}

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

export function filterMyWork(items, {query, project, priority},lookup=()=>null) {
  const text = query.trim().toLocaleLowerCase();
  return items.filter(item => (!project || item.project === project)
    && (!priority || item.priority === priority)
    && (!text || [lookup(item.project)?.title||'',lookup(item.project)?.workAreaName||'',item.project==='unassigned'?'Standalone':'',item.title,item.description||'',...item.labels].some(value => value.toLocaleLowerCase().includes(text))));
}

export function myWorkBoard({items, columns, selected, suggestions, canPromote, columnFor}, view) {
  const {esc, symbol, button, projectName, deadline, duration, owners, status, editable, linkable, deletable} = view;
  const priorityNames = Object.fromEntries(myWorkPriorities);
  const icons = {draft:'inbox',ready:'checklist',active:'play',blocked:'lock',waiting:'clock',done:'check'};
  const lanes = columns.map(column => ({column, items:items.filter(item => columnFor(item) === column.status)}));
  const unmatched=items.filter(item=>!columns.some(column=>column.status===columnFor(item)));
  if (unmatched.length) lanes.push({column:{status:'other',label:'Other work'},items:unmatched});
  const card = item => {
    const move = editable(item);
    const tools = [
      view.focus?.(item),
      move && button('my-work-edit','Quick edit','edit','ghost',item.id),
      linkable(item) && button('my-work-attach','Link to project','link','ghost',item.id),
      deletable(item) && button('studio-trash-record','Move to Trash','trash','ghost',JSON.stringify({kind:'task',id:Number(item.id)})),
    ].filter(Boolean);
    return `<article class="my-work-card priority-${esc(item.priority)}" data-my-work-task="${esc(item.id)}" ${move?'draggable="true"':''}>
      <header>
        <button type="button" class="my-work-title" data-action="task" data-value="${esc(item.id)}">${esc(item.title)}</button>
        ${canPromote && linkable(item) ? `<input type="checkbox" data-my-work-select="${esc(item.id)}"
            aria-label="Select ${esc(item.title)}" ${selected.has(item.id)?'checked':''}>` : ''}
      </header>
      <p class="my-work-project">${item.visibility==='private'?symbol('lock'):''}${esc(projectName(item))}</p>
      <div class="my-work-signals">${status(item)}${deadline(item)}</div>
      ${item.labels.length?`<ul class="my-work-labels" aria-label="Labels">${item.labels.map(label=>`<li>${esc(label)}</li>`).join('')}</ul>`:''}
      <footer>${owners(item)}${priorityNames[item.priority]&&priorityNames[item.priority]!=='Normal'?`<small class="priority ${esc(item.priority)}">${esc(priorityNames[item.priority])}</small>`:''}</footer>
      ${item.checklistCount?`<div class="taskmeter13"><div class="meter13"><i style="width:${100*(item.workflowChecklist||[]).filter(x=>x.is_completed).length/item.checklistCount}%"></i></div><small>${(item.workflowChecklist||[]).filter(x=>x.is_completed).length}/${item.checklistCount}</small></div>`:''}
      ${move || tools.length?`<div class="my-work-card-actions">
        ${move?`<label class="sr-only" for="my-work-move-${esc(item.id)}">Move ${esc(item.title)}</label>
          <select id="my-work-move-${esc(item.id)}" data-my-work-move="${esc(item.id)}">
            ${columns.some(column=>columnFor(item)===column.status)?'':'<option selected disabled>Other work</option>'}
            ${columns.map(column=>`<option value="${esc(column.status)}" ${columnFor(item)===column.status?'selected':''}>${esc(column.label)}</option>`).join('')}
          </select>`:''}
        ${tools.length?`<details class="my-work-card-menu"><summary aria-label="Actions for ${esc(item.title)}" title="Task actions">${symbol('more')}</summary>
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
    ${lanes.map(({column,items:tasks})=>`<section class="my-work-lane" data-my-work-lane="${esc(column.status)}" aria-label="${esc(column.label)}">
      <header class="my-work-lane-head"><h2><span class="my-work-lane-mark">${symbol(icons[column.status]||'board')}</span>${esc(column.label)}</h2>
        <span class="my-work-lane-count" aria-label="${tasks.length} tasks">${tasks.length}</span></header>
      <div class="my-work-lane-cards">${tasks.map(card).join('') || '<p class="dim my-work-empty">No tasks</p>'}</div>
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
    if (!dragged || !lane || lane.dataset.myWorkLane==='other') return;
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

export function myWorkUI(view) {
  const {app, dialog, data, ui, workspaceApi, render, blocked, avatar, esc, symbol, button, iconButton, option, textField, selectField,
    formDialog, formError, today, task, project, openProject, workingTasks, involved, canChange,
    canManageArea, canManageProject, isAdmin, announce, runWrite, updateConfirmedTask,
    taskMoveError, deadline, duration, owners, status} = view;
  const state = ui.myWork;
  const peer=()=>isAdmin()?state.peer:null;
  const tasks = () => workingTasks().filter(item=>item.owners.includes(peer()?.id||ui.actor));
  const lookup = id => {
    const flow=project(id);
    return {title:flow?.title,workAreaName:data.areas.find(area=>area.id===flow?.area)?.title};
  };
  const workAreas = () => data.areas.filter(group => canManageArea(group.id));
  const canPromote = () => !peer()&&workAreas().length>0;
  const candidates = () => myWorkCandidates(tasks(), ui.actor);
  const linkable = item => !peer() && item.project==='unassigned' && item.owners.includes(ui.actor)
    && canChange(item) && !item.parentId && item.workflowPosition == null;
  const editable = item => !peer() && canChange(item) && item.workflowState!=='approved';
  const selection = () => new Set(candidates().filter(item => state.selected.has(item.id)).map(item => item.id));
  const suggestions = () => workflowSuggestion(filterMyWork(candidates(),state.filters,lookup));
  const columns = () => myWorkColumns(peer()?.columns||data.myWorkColumns);
  const columnFor=item=>{
    if (blocked(item)) return 'blocked';
    const placement=(peer()?.placements||data.myWorkPlacements)[item.id];
    return columns().some(column=>column.status===placement)?placement:myWorkStatus(item);
  };
  const labels = value => value.split(',').map(label=>label.trim()).filter(Boolean);
  const quickFields = item => `
    ${selectField('priority','Priority',myWorkPriorities.map(([code,label])=>option(code,label,item.priority)).join(''))}

    <label class="field">Deadline <input type="date" name="dueDate" value="${esc(item.recordedDue ?? item.dueDate)}"></label>
    <label class="field">Labels <input name="labels" maxlength="330" value="${esc(item.labels)}" placeholder="Separate labels with commas"></label>`;
  const board = () => myWorkBoard({
    items:filterMyWork(tasks(),state.filters,lookup), columns:columns(), selected:selection(), columnFor,
    suggestions:canPromote()?suggestions():[], canPromote:canPromote(),
  }, {
    esc, symbol, button, deadline, duration, owners, status, editable, linkable,
    focus:item=>!peer()&&['backlog','doing'].includes(item.status)&&!blocked(item)&&iconButton('focusTask15','Focus on task','target',item.id),
    projectName:item=>item.project==='unassigned'?'Standalone':project(item.project)?.title,
    deletable:item=>!peer()&&item.workflowPosition==null && (isAdmin()||item.owners.includes(ui.actor)),
  });
  const page = () => {
    const used = new Set(tasks().map(item=>item.project));
    const projects = data.projects.filter(flow=>used.has(flow.id));
    return `<section class="my-work-personal" data-my-work-page>
      ${peer()?`<div class="my-work-peer-card">${avatar(peer(),'large')}<div><strong>${esc(peer().name)}</strong>
        <small>Read-only board</small></div>${button('my-work-return','Back to my board','left','ghost')}</div>`:
        ''}
      <div class="my-work-toolbar">
        <label><span class="sr-only">Search My Work</span>
          <input type="search" data-my-work-filter="query" placeholder="Task, project, area or label" value="${esc(state.filters.query)}">
        </label>
        <label><span class="sr-only">Filter by project</span>
          <select data-my-work-filter="project">${option('','All projects',state.filters.project)}
          ${projects.map(flow=>option(flow.id,flow.id==='unassigned'?'Standalone':flow.title,state.filters.project)).join('')}</select>
        </label>
        <label><span class="sr-only">Filter by priority</span>
          <select data-my-work-filter="priority">${option('','All priorities',state.filters.priority)}
          ${myWorkPriorities.map(([code,label])=>option(code,label,state.filters.priority)).join('')}</select>
        </label>
        ${isAdmin()?button('my-work-members','Team boards','people','ghost'):''}
        ${!peer()?button('my-work-columns','Board settings','timeline','ghost'):''}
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
    const item=task(id);
    if (!item||target===columnFor(item)) return;
    if (!editable(item)||!columns().some(column=>column.status===target)) return refresh();
    const custom=target.startsWith('custom-');
    if (blocked(item)&&(custom||['ready','active','done','draft'].includes(target))&&item.canonicalStatus!=='blocked') {
      refresh();return announce('Finish the prerequisites before moving this task.','danger');
    }
    const transition=transitionTarget[target];
    if (!custom&&(item.project!=='unassigned'||item.workflowState||item.workflowPosition!=null)) {
      const issue=transition?taskMoveError(item,transition):item.status==='done'?'Reopen this task in To Do first.':'';
      if (issue) {refresh();return announce(issue,'danger');}
    }
    runWrite(()=>workspaceApi.myWork({action:'move',id:Number(id),target,expected_updated_at:item.updatedAt}),
      null,null,{scope:'task:'+id});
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
    root.addEventListener('input',event=>{
      const field=event.target;
      if (field.dataset.myWorkFilter) {
        state.filters[field.dataset.myWorkFilter]=field.value;
        refresh();
      }
    });
  };
  function taskChanges(fields) {
    return {
      title:fields.get('title').trim(), priority:fields.get('priority'),
      due_date:fields.get('dueDate')||null, labels:labels(fields.get('labels')),
    };
  }
  function snapshots(items) {
    return items.map(item=>({id:Number(item.id),expected_updated_at:item.updatedAt}));
  }
  const selectedSummary = items => `<ul class="my-work-chosen">${items.map(item=>`<li>${esc(item.title)}</li>`).join('')}</ul>`;
  const accessConsent = `<label class="my-work-consent">
    <input type="checkbox" name="confirmAccess" required> I reviewed who can access the destination project.
  </label><p class="dim">Tasks keep their privacy settings within that project's access rules.</p>`;
  function columnSettingsRow(column) {
    const status=esc(column.status);
    return `<li data-my-work-column="${status}">
      <label class="sr-only" for="my-work-column-${status}">${esc(column.label||'New')} column name</label>
      <input id="my-work-column-${status}" name="column-${status}" maxlength="30" value="${esc(column.label)}" placeholder="Column name" required>
      ${iconButton('my-work-column-order','Move column earlier','up','up')}
      ${iconButton('my-work-column-order','Move column later','down','down')}
      ${column.status!=='blocked'?iconButton('my-work-column-remove','Remove '+(column.label||'new')+' column','close'):''}
    </li>`;
  }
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
      if (peer()) return;
      formDialog('Board settings','my-work-columns-form',
        `<input type="hidden" name="expected" value="${esc(JSON.stringify(data.myWorkColumns))}">
         <ul class="my-work-column-settings">${columns().map(columnSettingsRow).join('')}</ul>
         ${button('my-work-column-add','Add column','plus','ghost')}
         <label class="my-work-consent"><input type="checkbox" name="reset"> Restore defaults</label>`,
        'Save board settings');
    },
    'my-work-column-order':(direction,trigger)=>{
      const row=trigger.closest('[data-my-work-column]');
      if (direction==='up'&&row.previousElementSibling) row.previousElementSibling.before(row);
      if (direction==='down'&&row.nextElementSibling) row.nextElementSibling.after(row);
      trigger.focus();
    },
    'my-work-column-remove':(_id,trigger)=>{
      const row=trigger.closest('[data-my-work-column]');
      if (row?.dataset.myWorkColumn==='blocked') return;
      row?.remove();
      dialog.querySelector('[data-action="my-work-column-add"]')?.focus();
    },
    'my-work-column-add':()=>{
      const list=dialog.querySelector('.my-work-column-settings');
      if (!list||list.children.length>=12) return announce('Your board can have up to 12 columns.','danger');
      list.insertAdjacentHTML('beforeend',columnSettingsRow({status:'custom-'+crypto.randomUUID(),label:''}));
      list.lastElementChild.querySelector('input').focus();
    },
    'my-work-members':()=>{
      if (!isAdmin()) return;
      const options=data.team.filter(member=>member.id!==ui.actor)
        .map(member=>option(member.id,member.name,peer()?.id)).join('');
      if (!options) return announce('There are no other team boards yet.');
      formDialog('Team boards','my-work-member-form',selectField('member','Team member',options),'Open board');
    },
    'my-work-return':()=>{
      state.peer=null;
      state.filters={query:'',project:'',priority:''};
      render();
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
    'my-work-member-form':async(form,fields)=>{
      if (!isAdmin()) return;
      const member=data.team.find(person=>person.id===fields.get('member')&&person.id!==ui.actor);
      if (!member) return formError(form,'Choose a team member.');
      try {
        const board=await workspaceApi.myWorkMember(member.id);
        if (!form.isConnected||!dialog.open) return;
        state.peer={...member,columns:board.columns,placements:board.placements};
        state.filters={query:'',project:'',priority:''};
        Object.assign(ui,{page:'mine',myView:'board',task:null,editor:false,mobileOpen:false});
        dialog.close();
        render();
      } catch(error) {if(form.isConnected) formError(form,error.message);}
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
      if (peer()) return;
      const columns=fields.has('reset')?[]:[...form.querySelectorAll('[data-my-work-column]')].map(row=>{
        const status=row.dataset.myWorkColumn;
        return {status,label:fields.get('column-'+status).trim()};
      });
      runWrite(()=>workspaceApi.myWork({action:'columns',columns,expected:JSON.parse(fields.get('expected'))}),
        ()=>dialog.close(),form,{scope:'my-work-columns',reconcile:false,apply:result=>{
          data.myWorkColumns=result.columns;data.myWorkPlacements=result.placements;return true;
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
