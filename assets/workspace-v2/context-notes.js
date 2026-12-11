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

export function mountContextNotes({contexts,modal,icon,announce}) {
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
  const draft=()=>drafts.get(draftKey());
  const noteById=id=>notes.find(note=>note.id===id);
  const scopeFor=entry=>({type:entry.type,id:entry.id,anchor:entry.anchor,page:entry.page,view:entry.view,title:entry.title});
  const bodyFor=note=>esc(note.body);

  function syncHost() {
    const host=modal()||document.body;
    if (mount.parentElement!==host) host.append(mount);
  }

  function render() {
    if (!open()) return;
    const top=notes.filter(note=>!note.parent_id||!noteById(note.parent_id));
    const thread=top.map(note=>{
      const replies=notes.filter(reply=>reply.parent_id===note.id);
      return '<div class="studio-note-thread">'+card(note)+replies.map(reply=>card(reply,true)).join('')+'</div>';
    }).join('');
    const form=draft()||{body:mode?.action==='edit'?mode.note.body:'',files:[]};
    const canCompose=!trash && (canPost||mode?.action==='edit');
    panel.innerHTML=`
      <div class="studio-notes-head">
        <span class="studio-notes-mark" aria-hidden="true">${icon}</span><h2>Notes</h2>
        <button type="button" class="btn ghost" data-notes-action="expand" aria-pressed="${panel.dataset.expanded === 'true'}">${panel.dataset.expanded === 'true' ? 'Compact' : 'Expand'}</button>
        <button type="button" class="btn ghost" data-notes-action="trash" aria-pressed="${trash}">${trash?'Back to notes':'Trash'}</button>
        <button type="button" class="icon-btn" data-notes-action="close" aria-label="Close notes">×</button>
      </div>
      <label class="field studio-notes-context">Linked to<select data-notes-context>${options.map(entry=>
        `<option value="${esc(scopeKey(entry))}" ${scopeKey(entry)===scopeKey(context)?'selected':''}>${esc(entry.title)}</option>`).join('')}</select></label>
      <div class="studio-notes-feed" aria-busy="${loading}">
        ${message?`<p class="studio-notes-message" role="alert">${esc(message)}</p>`:''}
        ${loading&&!notes.length?'<p role="status">Loading notes…</p>':thread||'<p class="dim">'+(trash?'Trash is empty.':'No notes here yet.')+'</p>'}
        ${message&&!loading&&!notes.length?'<button type="button" class="btn ghost" data-notes-action="retry">Retry</button>':''}
        ${before?`<button type="button" class="btn ghost" data-notes-action="more" ${loading?'disabled':''}>Load older notes</button>`:''}
      </div>
      ${canCompose?`<form class="studio-note-compose">
        <label class="field">${mode?.action==='edit'?'Edit note':mode?'Reply to '+esc(mode.note.author.name):'Add note'}
          <textarea name="body" data-mentions data-mention-scope="${esc(scopeKey(context))}" rows="3" maxlength="6000"
                    placeholder="Write a note or @mention someone" required>${esc(form.body)}</textarea></label>
        <div class="studio-note-controls">
          ${mode?.action==='edit'?'':`<label class="studio-note-files"><span>Attach files</span>
            <input name="files" type="file" multiple aria-describedby="studio-note-file-tip"></label>`}

          ${mode?'<button type="button" class="btn ghost" data-notes-action="cancel">Cancel</button>':''}
          <button type="submit" class="btn primary" ${writing?'disabled':''}>${writing?'Saving…':mode?.action==='edit'?'Save changes':mode?'Post reply':'Post note'}</button>
        </div>
        ${mode?.action==='edit'?'':`<small id="studio-note-file-tip" class="dim">${form.files.length?esc(form.files.map(file=>file.name).join(', ')):'Up to 3 files, 5 MB each.'}</small>`}
        </form>`:''}
    `;
  }

  function card(note,reply=false) {
    const linked=localNoteUrl(routeKey(note));
    const files=note.attachments.filter(file=>attachmentUrl(file.url));
    return `<article class="studio-context-note ${reply?'studio-context-reply':''} ${focusId===note.id?'studio-context-focused':''}"
        data-context-note="${esc(note.id)}" tabindex="-1">
      <div class="studio-context-note-meta"><strong>${esc(note.author.name)}</strong>
        <time datetime="${esc(note.created_at)}">${esc(time(note.created_at))}</time>
        ${note.edited_at?`<small title="${esc(time(note.edited_at))}">Edited</small>`:''}
        ${note.resolved_at?'<small class="studio-note-resolved">Resolved</small>':''}</div>
      <div class="studio-context-note-body" dir="auto">${bodyFor(note)}</div>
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
    panel.hidden=true;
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
    writing=true;
    form.querySelector('button[type="submit"]').disabled=true;
    try {
      if (previous?.action==='edit') {
        await mutate(previous.note,'edit',{body:text});
      } else if (saved.files.length) {
        const multipart=new FormData();
        multipart.set('payload',JSON.stringify(data));
        saved.files.forEach(file=>multipart.append('attachments',file));
        await request(endpoint,'POST',multipart);
      } else {
        await request(endpoint,'POST',data);
      }
      const latest=drafts.get(key);
      if (latest?.body===beforeBody&&latest?.files===beforeFiles) drafts.delete(key);
      writing=false;
      if (open()&&scopeKey(context)===current) {
        if (previous===mode) mode=null;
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
    if (action==='expand') {
      const expanded=panel.dataset.expanded!=='true';
      panel.dataset.expanded=String(expanded);
      panel.style.removeProperty('width');
      panel.style.removeProperty('height');
      control.setAttribute('aria-pressed',String(expanded));
      control.textContent=expanded?'Compact':'Expand';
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
      await mutate(note,action);
      if (open()&&scopeKey(context)===key) {
        if (mode?.note.id===id) mode=null;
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
    const {noteType:type,noteId:id,noteAnchor:anchor,noteTitle:title,notePage:page,noteView:view}=trigger.dataset;
    show(type?{type,id,anchor,page,view,title:title||trigger.getAttribute('aria-label')||'Selected work'}:undefined);
  });
  window.addEventListener('hashchange',()=>{
    const id=new URLSearchParams(location.hash.slice(1)).get('contextNote');
    if (id) openNote(id);
  });
  const modalWatch=new MutationObserver(syncHost);
  for (const element of document.querySelectorAll('dialog')) modalWatch.observe(element,{attributes:true,attributeFilter:['open']});
  return {syncHost,openNote};
}
