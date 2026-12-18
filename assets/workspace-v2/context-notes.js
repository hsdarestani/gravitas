import { renderNoteMarkup } from './note-markup.js';
import { mountAnnotations } from './note-annotations.js';
import {request} from './studio-api.js';

const endpoint='/api/workspace-v2/context-notes/';
const scopeKey=({type,id='',anchor=0})=>[type,id,anchor].join('/');
const routeKey=note=>note.context.url;
const time=stamp=>new Intl.DateTimeFormat(undefined,{dateStyle:'medium',timeStyle:'short'}).format(new Date(stamp));
const esc=value=>String(value??'').replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[char]);
const localNoteUrl=value=>typeof value==='string' && value.startsWith('/workspace-v2#') ? value : '';
const attachmentUrl=value=>typeof value==='string' && /^\/api\/workspace-v2\/context-notes\/\d+\/attachments\/\d+\/$/.test(value) ? value : '';
const noteError=error=>error.code==='note_revision_changed'?'Someone edited this note. Close and reopen the editor to compare.':error.message;

export function mentionDirectory() {
  const stored=new Map();
  return scope=>{
    const [type,id='',anchor='0']=scope.split('/');
    const existing=stored.get(scope);
    if (existing?.until>Date.now()) return existing.promise;
    const url='/api/workspace-v2/mentions/?'+new URLSearchParams({type,id,anchor});
    const promise=request(url).then(result=>result.members).catch(error=>{
      if (stored.get(scope)?.promise===promise) stored.delete(scope);
      throw error;
    });
    stored.set(scope,{promise,until:Date.now()+30000});
    return promise;
  };
}

export function mountContextNotes({contexts,modal,surface,navigate,icon,symbol,announce}) {
  const mount=document.createElement('div');
  mount.className='studio-context-notes';
  const launch=document.createElement('button');
  launch.className='btn studio-notes-launch';
  launch.type='button';
  launch.innerHTML=icon+'<span>Notes</span>';
  launch.setAttribute('aria-controls','studio-notes-panel');
  launch.setAttribute('aria-expanded','false');
  const panel=document.createElement('section');
  panel.className='studio-notes-panel';
  panel.setAttribute('role','region');
  panel.id='studio-notes-panel';
  panel.hidden=true;
  panel.setAttribute('aria-label','Contextual notes');
  mount.append(launch,panel);

  let options=[], context, notes=[], canPost=false, before, loading=false, trash=false, focusId;
  let mode=null, message='', writing=false, revision=0, opener=null;
  const drafts=new Map();
  const open=()=>!panel.hidden;
  const draftKey=()=>context&&scopeKey(context)+'/'+(mode?.action||'new')+'/'+(mode?.note.id||'');
  const pendingAnnotation=()=> {
    const saved=draft();
    return saved&&Object.hasOwn(saved,'annotation')?saved.annotation:mode?.action==='edit'?mode.note.annotation:null;
  };
  const annotationTools=mountAnnotations({mount,panel,symbol,surface,
    onPlace(annotation) {
      const saved=draft()||{body:mode?.note?.body||'',files:[]};
      saved.annotation=annotation;
      delete saved.clientId;
      drafts.set(draftKey(),saved);
      render();
      panel.querySelector('textarea')?.focus({preventScroll:true});
    },
    onSelect:focusNoteCard,
    onCancel() {
      render();
      panel.querySelector('[data-notes-action="place-pin"]')?.focus({preventScroll:true});
    },
  });
  function refreshAnnotations() {
    annotationTools.setState(trash?[]:notes.filter(note=>!note.resolved_at),pendingAnnotation(),focusId,open());
  }
  function focusNoteCard(id) {
    focusId=id;
    panel.querySelectorAll('[data-context-note]').forEach(element=>{
      element.classList.toggle('studio-context-focused',element.dataset.contextNote===String(id));
      if (element.dataset.contextNote===String(id)) {
        element.scrollIntoView({block:'nearest'});
        element.focus({preventScroll:true});
      }
    });
    refreshAnnotations();
  }
  const draft=()=>drafts.get(draftKey());
  const noteById=id=>notes.find(note=>String(note.id)===String(id));
  const scopeFor=entry=>({type:entry.type,id:entry.id,anchor:entry.anchor,page:entry.page,view:entry.view,title:entry.title});

  function syncHost() {
    const host=modal()||document.body;
    if (mount.parentElement!==host) host.append(mount);
    annotationTools.refresh();
  }

  function render() {
    if (!open()||panel.inert) return;
    const top=notes.filter(note=>!note.parent_id||!noteById(note.parent_id)).sort((left,right)=>
      Number(Boolean(right.pinned_at))-Number(Boolean(left.pinned_at))||
      String(right.pinned_at||right.created_at).localeCompare(String(left.pinned_at||left.created_at)));
    const thread=top.map(note=>{
      const replies=notes.filter(reply=>reply.parent_id!=null&&String(reply.parent_id)===String(note.id));
      return '<div class="studio-note-thread">'+card(note)+replies.map(reply=>card(reply,true)).join('')+'</div>';
    }).join('');
    const form=draft()||{body:mode?.action==='edit'?mode.note.body:'',files:[]};
    const canCompose=!trash && (canPost||mode?.action==='edit');
    const placement=pendingAnnotation();
    const canAnnotate=canCompose&&mode?.action!=='reply';
    const placementLabel=placement?.kind==='markup'?'Markup':'Pin';
    const scroll=panel.querySelector('.studio-notes-feed')?.scrollTop||0;
    panel.innerHTML=`
      <div class="studio-notes-head">
        <span class="studio-notes-mark" aria-hidden="true">${icon}</span><div class="studio-notes-name"><h2>${context.type==='personal'?'My notes':'Notes'}</h2>
          ${context.type==='personal'?'<small>Only you</small>':''}</div>
        <button type="button" class="icon-btn" data-notes-action="expand" aria-pressed="${panel.dataset.expanded === 'true'}" aria-label="Expand notes" title="Expand notes">${symbol('fit')}</button>
        <button type="button" class="icon-btn" data-notes-action="trash" aria-pressed="${trash}" aria-label="${trash?'Back to notes':'Open notes trash'}" title="${trash?'Back to notes':'Open notes trash'}">${symbol(trash?'left':'trash')}</button>
        <button type="button" class="icon-btn" data-notes-action="close" aria-label="Close notes">${symbol('close')}</button>
      </div>
      <label class="field studio-notes-context">Context<select data-notes-context>${options.map(entry=>
        `<option value="${esc(scopeKey(entry))}" ${scopeKey(entry)===scopeKey(context)?'selected':''}>${esc(entry.title)}</option>`).join('')}</select></label>
      <div class="studio-notes-feed" aria-busy="${loading}">
        ${message?`<p class="studio-notes-message" role="alert">${esc(message)}</p>`:''}
        ${loading&&!notes.length?'<p role="status">Loading notes…</p>':thread||'<div class="notes-empty">'+icon+'<p>'+(trash?'Trash is empty.':'No notes here yet.')+'</p></div>'}
        ${message&&!loading&&!notes.length?'<button type="button" class="btn ghost" data-notes-action="retry">Retry</button>':''}
        ${before?`<button type="button" class="btn ghost" data-notes-action="more" ${loading?'disabled':''}>Load older notes</button>`:''}
      </div>
      ${canCompose?`<form class="studio-note-compose">
        ${canAnnotate?`<div class="studio-annotation-tools" role="group" aria-label="Page annotation">
          <button type="button" class="btn ghost" data-notes-action="place-pin" ${writing?'disabled':''}>${symbol('pin')} Pin on page</button>
          <button type="button" class="btn ghost" data-notes-action="draw-markup" ${writing?'disabled':''}>${symbol('edit')} Draw markup</button>
        </div>`:''}
        ${placement?`<div class="studio-annotation-draft">${symbol(placement.kind==='pin'?'pin':'edit')}
          <span><small>${placementLabel} on</small><strong>${esc(placement.label)}</strong></span>
          <button type="button" class="icon-btn" data-notes-action="clear-annotation" aria-label="Remove annotation">${symbol('close')}</button></div>`:''}
        <label class="field">${mode?.action==='edit'?'Edit note':mode?'Reply to '+esc(mode.note.author.name):'Add note'}
          <textarea name="body" data-mentions data-mention-scope="${esc(scopeKey(context))}" rows="3" maxlength="6000"
                    placeholder="${context.type==='personal'?'Write something to remember':'Write a note or @mention someone'}" required>${esc(form.body)}</textarea></label>
        <div class="studio-note-controls">
          ${mode?.action==='edit'?'':`<label class="studio-note-files"><span>Attach files</span>
            <input name="files" type="file" multiple aria-describedby="studio-note-file-tip"></label>`}

          ${mode?'<button type="button" class="btn ghost" data-notes-action="cancel">Cancel</button>':''}
          <button type="submit" class="btn primary" ${writing?'disabled':''}>${writing?'Saving…':mode?.action==='edit'?'Save changes':mode?'Post reply':'Post note'}</button>
        </div>
        ${mode?.action==='edit'?'':`<small id="studio-note-file-tip" class="dim">${form.files.length?esc(form.files.map(file=>file.name).join(', ')):'Up to 3 files, 5 MB each.'}</small>`}
        </form>`:''}
    `;
    panel.querySelector('.studio-notes-feed').scrollTop=scroll;
    refreshAnnotations();
  }

  function card(note,reply=false) {
    const linked=localNoteUrl(routeKey(note));
    const files=note.attachments.filter(file=>attachmentUrl(file.url));
    return `<article class="studio-context-note ${reply?'studio-context-reply':''} ${focusId&&String(focusId)===String(note.id)?'studio-context-focused':''} ${note.pinned_at?'is-pinned':''}"
        data-context-note="${esc(note.id)}" tabindex="-1">
      <div class="studio-context-note-meta"><span class="context-note-avatar" aria-hidden="true">${esc(note.author.name?.trim().slice(0,1).toUpperCase())}</span><strong>${esc(note.author.name)}</strong>
        <time datetime="${esc(note.created_at)}">${esc(time(note.created_at))}</time>
        ${note.edited_at?`<small title="${esc(time(note.edited_at))}">Edited</small>`:''}
        ${note.resolved_at?'<small class="studio-note-resolved">Resolved</small>':''}
        ${note.pinned_at?'<small class="note-pin-label">Kept at top</small>':''}</div>
      ${note.annotation?`<button type="button" class="studio-annotation-location" data-notes-action="reveal-annotation"
        data-note="${esc(note.id)}">${symbol(note.annotation.kind==='pin'?'pin':'edit')}
        <span>${esc(note.annotation.label)}</span>${symbol('chevron')}</button>`:''}
      <div class="studio-context-note-body note-markup" dir="auto">${renderNoteMarkup(note.body)}</div>
      ${files.length?`<ul class="studio-note-attachments">${files.map(file=>`<li><a href="${esc(file.url)}">${esc(file.filename)}</a></li>`).join('')}</ul>`:''}
      <div class="studio-note-controls">
        ${trash?control('restore','Restore',note.id):`
          ${!reply&&canPost?control('reply','Reply',note.id):''}
          ${note.can_resolve?control(note.resolved_at?'reopen':'resolve',note.resolved_at?'Reopen':'Resolve',note.id):''}
          ${note.can_manage?control('edit','Edit',note.id)+control('delete','Move to Trash',note.id):''}
          ${linked?`<a href="${esc(linked)}">Link to note</a>`:''}`}
      </div></article>`;
  }

  function control(action,label,id) {
    return `<button type="button" class="btn ghost" data-notes-action="${action}" data-note="${esc(id)}">${label}</button>`;
  }

  async function load({older=false}={}) {
    const token=++revision;
    const query=new URLSearchParams({type:context.type,id:context.id??'',anchor:context.anchor??0});
    if (trash) query.set('trash','1');
    if (older&&before) query.set('before',before);
    if (!older) {
      notes=[];
      before=null;
    }
    message='';
    loading=true;
    render();
    try {
      const result=await request(endpoint+'?'+query);
      if (token!==revision) return;
      notes=[...notes,...result.notes.filter(note=>!noteById(note.id))];
      canPost=result.can_post;
      before=result.before;
      if (result.context.title!==context.title) {
        context.title=result.context.title;
      }
    } catch (error) {
      if (token===revision) message=noteError(error);
    } finally {
      if (token===revision) {
        loading=false;
        render();
        if (focusId&&panel.querySelector('.studio-context-focused')) panel.querySelector('.studio-context-focused').focus({preventScroll:true});
      }
    }
  }

  function targetOptions(preferred) {
    const fallback={type:'workspace',id:'',page:preferred?.page||'',view:preferred?.view||'',title:'General workspace notes'};
    return [...new Map([preferred,...contexts(),fallback].filter(Boolean).map(entry=>[scopeKey(entry),entry])).values()];
  }

  function setContext(preferred) {
    options=targetOptions(preferred);
    context=options.find(entry=>preferred&&scopeKey(entry)===scopeKey(preferred))||options[0];
    const current=options.indexOf(context);
    if (current>=0) options[current]={...context};
    context=options[current];
    mode=null;
    focusId=null;
    trash=false;
    canPost=false;
  }

  function show(preferred) {
    opener=document.activeElement;
    syncHost();
    panel.hidden=false;
    launch.setAttribute('aria-expanded','true');
    setContext(preferred);
    return load();
  }

  function close() {
    annotationTools.end();
    panel.hidden=true;
    refreshAnnotations();
    launch.setAttribute('aria-expanded','false');
    revision++;
    if (opener?.isConnected) opener.focus({preventScroll:true});
    else launch.focus({preventScroll:true});
  }

  async function openNote(id) {
    if (!/^\d+$/.test(String(id))) return;
    try {
      const {note}=await request(endpoint+id+'/');
      const preferred=scopeFor(note.context);
      const pending=show(preferred);
      focusId=id;
      await pending;
      if (open()&&scopeKey(context)===scopeKey(preferred)&&!noteById(id)) {
        notes.push(note);
        render();
      }
    } catch (error) {
      announce(noteError(error),'danger');
    }
  }

  function prepare(note,action) {
    mode={note,action};
    render();
    panel.querySelector('textarea')?.focus();
  }

  function payloadFor(draft) {
    const {type,id,anchor,page,view}=context;
    return {
      context:{type,id:id??'',anchor:anchor??0,page:page??'',view:view??''}, body:draft.body,
      client_id:draft.clientId, parent_id:mode?.action==='reply'?mode.note.id:null,
      ...(draft.annotation?{annotation:draft.annotation}:{}),
    };
  }

  async function mutate(note,action,values={}) {
    const method=action==='delete'?'DELETE':'PATCH';
    return request(endpoint+note.id+'/',method,{action,revision:note.revision,...values});
  }

  async function submit(form) {
    if (writing) return;
    const key=draftKey();
    const text=form.elements.body.value.trim();
    if (!text) return;
    const saved=draft()||{body:text,files:[]};
    if (!saved.clientId) saved.clientId=crypto.randomUUID();
    saved.body=text;
    drafts.set(key,saved);
    const previous=mode;
    const current=scopeKey(context);
    const data=payloadFor(saved);
    const beforeBody=saved.body;
    const beforeFiles=saved.files;
    const beforeAnnotation=saved.annotation;
    writing=true;
    form.querySelector('button[type="submit"]').disabled=true;
    try {
      let response;
      if (previous?.action==='edit') {
        response=await mutate(previous.note,'edit',{body:text,...(Object.hasOwn(saved,'annotation')?{annotation:saved.annotation}:{})});
      } else if (saved.files.length) {
        const multipart=new FormData();
        multipart.set('payload',JSON.stringify(data));
        saved.files.forEach(file=>multipart.append('attachments',file));
        response=await request(endpoint,'POST',multipart);
      } else {
        response=await request(endpoint,'POST',data);
      }
      const latest=drafts.get(key);
      if (latest?.body===beforeBody&&latest.files===beforeFiles&&latest.annotation===beforeAnnotation) drafts.delete(key);
      writing=false;
      if (open()&&scopeKey(context)===current) {
        if (previous===mode) mode=null;
        if (response?.note?.annotation) focusId=response.note.id;
        await load();
      }
      announce(previous?.action==='edit'?'Note updated':'Note posted');
    } catch (error) {
      writing=false;
      if (open()&&scopeKey(context)===current) {
        message=noteError(error);
        render();
      } else {
        announce(noteError(error),'danger');
      }
    }
  }

  launch.addEventListener('click',()=>open()?close():show());
  panel.addEventListener('input',event=>{
    if (event.target.name!=='body') return;
    const saved=draft()||{files:[]};
    if (saved.body!==event.target.value) delete saved.clientId;
    saved.body=event.target.value;
    drafts.set(draftKey(),saved);
  });
  panel.addEventListener('change',event=>{
    if (event.target.matches('[data-notes-context]')) {
      setContext(options.find(entry=>scopeKey(entry)===event.target.value));
      load();
    } else if (event.target.name==='files') {
      const files=[...event.target.files];
      if (files.length>3||files.some(file=>!file.size||file.size>5*1024*1024)) {
        message='Select up to three files, each under 5 MB.';
        render();
        return;
      }
      const saved=draft()||{body:panel.querySelector('textarea')?.value||''};
      saved.files=files;
      delete saved.clientId;
      drafts.set(draftKey(),saved);
      message='';
      render();
    }
  });
  panel.addEventListener('submit',event=>{
    if (!event.target.matches('.studio-note-compose')) return;
    event.preventDefault();
    submit(event.target);
  });
  panel.addEventListener('click',async event=>{
    const control=event.target.closest('[data-notes-action]');
    if (!control) return;
    const {notesAction:action,note:id}=control.dataset;
    const note=noteById(id);
    if (action==='close') return close();
    if (['place-pin','draw-markup'].includes(action)) {
      annotationTools.start(action==='place-pin'?'pin':'markup');
      return;
    }
    if (action==='clear-annotation') {
      const saved=draft()||{body:mode?.note?.body||'',files:[]};
      saved.annotation=null;
      delete saved.clientId;
      drafts.set(draftKey(),saved);
      render();
      panel.querySelector('[data-notes-action="place-pin"]')?.focus({preventScroll:true});
      return;
    }
    if (action==='reveal-annotation'&&note?.annotation) {
      if (note.annotation.route!==surface().route) navigate(note.annotation.route);
      focusNoteCard(id);
      if (!annotationTools.reveal(note.annotation)) announce('Open the original panel to see this annotation.');
      return;
    }
    if (action==='expand') {
      const expanded=panel.dataset.expanded!=='true';
      panel.dataset.expanded=String(expanded);
      panel.style.removeProperty('width');
      panel.style.removeProperty('height');
      control.setAttribute('aria-pressed',String(expanded));
      control.setAttribute('aria-label',expanded?'Compact notes':'Expand notes');
      control.title=expanded?'Compact notes':'Expand notes';
      return;
    }
    if (action==='retry') return load();
    if (action==='more') return load({older:true});
    if (action==='trash') {
      mode=null;trash=!trash;
      return load();
    }
    if (action==='cancel') {
      mode=null;
      return render();
    }
    if (action==='edit'||action==='reply') return prepare(note,action);
    if (!note) return;
    control.disabled=true;
    const key=scopeKey(context);
    try {
      await mutate(note,action,action==='pin'?{pinned:!note.pinned_at}:{});
      if (open()&&scopeKey(context)===key) {
        if (mode&&String(mode.note.id)===String(id)) mode=null;
        if (action==='delete'&&String(focusId)===String(id)) focusId=null;
        await load();
      }
    } catch (error) {
      if (!open()||scopeKey(context)!==key) return;
      message=noteError(error);
      render();
    }
  });
  panel.addEventListener('keydown',event=>{
    if (event.key!=='Escape' || event.defaultPrevented) return;
    event.preventDefault();
    event.stopPropagation();
    close();
  });
  document.addEventListener('click',event=>{
    const trigger=event.target.closest('[data-context-notes]');
    if (!trigger) return;
    const {noteType:type,noteId:id,noteAnchor:anchor,noteTitle:title,notePage:page,noteView:view,noteMode,noteRoute}=trigger.dataset;
    if (noteRoute&&noteRoute!==surface().route) navigate(noteRoute);
    const pending=show(type?{type,id,anchor,page,view,title:title||trigger.getAttribute('aria-label')||'Selected work'}:undefined);
    if (noteMode==='pin') pending.then(()=>{if (open()&&canPost) annotationTools.start('pin');});
  });
  window.addEventListener('hashchange',()=>{
    const id=new URLSearchParams(location.hash.slice(1)).get('contextNote');
    if (id) openNote(id);
  });
  const modalWatch=new MutationObserver(syncHost);
  for (const element of document.querySelectorAll('dialog')) modalWatch.observe(element,{attributes:true,attributeFilter:['open']});
  return {syncHost,openNote};
}
