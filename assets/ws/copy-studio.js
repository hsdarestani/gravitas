const api = '/release-center/';

const presets = {Desktop:1280, Tablet:768, Mobile:390};
function tag(name, text, cls) {
  const el = document.createElement(name);
  if (text != null) el.textContent = text;
  if (cls) el.className = cls;
  return el;
}
function select(label, entries, value, onChange) {
  const el = tag('select');
  el.setAttribute('aria-label', label);
  for (const [id, text] of entries) el.add(new Option(text, id));
  el.value = value;
  el.onchange = () => onChange(el.value);
  return el;
}
function paint(doc, id, value) {
  const target = doc.querySelector('[data-visual-field="' + id + '"]');
  if (!target) return;
  if (target.dataset.visualAttribute) target.setAttribute(target.dataset.visualAttribute, value);
  else if (id === 'description') target.content = value;
  else if (id === 'cta_link') target.setAttribute('href', value);
  else if (id === 'hero_spacing') target.dataset.visualSpacing = value;
  else target.textContent = value;
  doc.querySelectorAll('[data-visual-ref="' + id + '"]').forEach(el => {el.textContent = value;});
}
export async function mountCopyStudio(host, call) {
  if (!document.querySelector('link[href="/assets/ws/copy-studio.css?v=20261224f"]')) {
    const css = tag('link');
    css.rel = 'stylesheet';
    css.href = '/assets/ws/copy-studio.css?v=20261224f';
    document.head.append(css);
  }
  const root = tag('section', null, 'gq-copy');
  const top = tag('div', null, 'top'), shell = tag('div', null, 'shell');
  const status = tag('span', 'Opening Copy Studio…');
  status.setAttribute('role','status');
  root.append(top, shell);root.inert = true;
  host.replaceChildren(root);
  let catalog, changes, mentions, change, page, active, width = 1280, compare = false;
  let edits = {}, dirty = false, busy = false, frame, inspector, before, version, search = '';
  let browse=false, published=false, tab='Copy', productionEvent=null;
  const params=new URLSearchParams(location.search);
  const remember=()=>{
    params.set('page',page.id);
    params.set('field',active);
    if(change)params.set('change',change.id);else params.delete('change');
    history.replaceState(history.state,'','?'+params+location.hash);
  };
  window.addEventListener('beforeunload',event=>{
    if(root.isConnected && dirty){event.preventDefault();event.returnValue='';}
  });
  let undo = [], redo = [];
  const own = () => !change || change.author_id === catalog.user_id;
  const editableDraft = item => item && item.author_id === catalog.user_id &&
    !item.restore_of && !item.promotion && !item.publications?.length &&
    ['draft','changes_requested'].includes(item.state);
  const immutable = () => !!change && !editableDraft(change);
  const writable = () => catalog.capabilities.author && !published && !version &&
    (!change || editableDraft(change));
  const canEdit = () => catalog.capabilities.author && !published && !version;
  const destination = new Map();
  let draftRequest = null;
  let compatibilityPending = null;
  const productionBaseline = keys => Object.fromEntries(keys.map(k =>
    [k,change.production_before?.[k] ?? change.before[k]]));
  function destinationReason(keys=[]){
    const c=destination.get(page.id);
    if(!c || c.pending)return 'Checking Production availability…';
    if(c.error==='unsupported_destination')return 'This page is not available on Production.';
    if(c.error==='production_admin_required'||c.error==='production_account_not_found')
      return 'Core Admin access on Production is required.';
    if(c.error)return 'Production compatibility is temporarily unavailable. Try again.';
    const missing=keys.filter(k=>!c.fields.includes(k));
    return missing.length?'Production does not support these fields yet: '+missing.map(k=>spec(k)?.label||k).join(', '):'';
  }
  async function checkDestination(p=page){
    if(!p||!catalog.production_admin)return;
    const id=p.id;
    destination.set(id,{pending:true});
    const pending=call(api+'compatibility/'+encodeURIComponent(id)+'/');
    compatibilityPending=pending;
    try{
      const data=await pending;
      destination.set(id,data);
    }catch(error){destination.set(id,{error:error.data?.error||'production_unavailable'});}
    if(compatibilityPending===pending)compatibilityPending=null;
    if(page?.id===id && tab==='Review')inspect(false);
  }
  const spec = id => page.fields.find(f => f.id === id);
  const fields = p => p.fields.filter(f => f.type === 'text');
  const baseline = id => (!immutable()?change?.before[id]:undefined) ?? spec(id).value;
  const value = id => edits[id] ?? baseline(id);
  const original = id => version?.payload.after[id] ?? baseline(id);
  const confirmLeave = () => !dirty || confirm('Discard unsaved edits?');
  const report = error => {
    const code=error?.data?.error;
    status.textContent=      code==='newer_publication_exists'?'A newer publication changed this text. Open the latest version in History.':code==='visual_base_conflict'?'Publication stopped. Review current text below.':
      code==='review_required'?'This revision needs independent approval or must be your saved draft to publish.':
      code==='already_published'?'This revision is already published to production.':
      code==='production_conflict'?'Production has changed. Review current and proposed text below.':
      code==='unsupported_destination'?'This page is not available on Production.':
      ['production_unavailable','invalid_production_response','destination_registry_unavailable'].includes(code)?'Production is temporarily unavailable. Try again.':
      code==='unsupported_copy_fields'?'Production does not support these fields yet: '+((error.data.fields||[]).join(', ')):
      code==='rehearsal_conflict'?'A different revision is in preview. Resolve that revision first.':
      code==='stale_copy_baseline'?'The published text has changed. Reopen this page before saving.':
      code==='stale_change_sequence'?'This change was updated. Reopen it before continuing.':code||error.message;
    if(error?.data?.conflicts){
      const proposed={...change?.after};
      for(const [key,current] of Object.entries(error.data.conflicts))
        inspector.append(tag('p',spec(key).label+' · Current: '+current+' · Proposed: '+proposed[key],'note'));
      if(catalog.capabilities.author)inspector.append(button('Compare as a new draft',async()=>{
        await refresh();open(page.id,active,null,true);
        for(const [k,v] of Object.entries(proposed))update(k,v);
        tab='Review';render();
      }));
    }
  };
  function button(label, fn, cls) {
    const el = tag('button',label,cls);
    el.type = 'button';
    el.onclick = async () => {
      if (busy) return;
      try { await fn(); } catch (e) { report(e); }
    };
    return el;
  }
  async function refresh() {
    const [data, list] = await Promise.all([call(api+'visual/'),call(api+'changes/')]);
    catalog = data;
    mentions = list.mentions;
    changes = list.changes.filter(x => x.kind === 'visual');
  }
  function open(p, id, item = null, forceNew = false) {
    if (!confirmLeave()) return;
    if(item && item.kind!=='visual')throw Error('Choose a copy revision.');
    if(!catalog.pages.some(x=>x.id===p))throw Error('Page unavailable');
    if(page && page.id!==p)params.delete('section');
    if(!item&&!forceNew){
      const existing=changes.find(c=>c.page===p && editableDraft(c));
      if(existing)item={...existing,history:existing.history||[],versions:existing.versions||[]};
    }
    change = item; published=false; tab='Copy'; productionEvent=null;
    page = catalog.pages.find(x => x.id === p);
    active = fields(page).find(x => x.id === id)?.id || 'heading';
    edits = editableDraft(item)?{...item.after}:{};
    dirty = false; undo = []; redo = []; version = null; draftRequest=null;
    render();
    void checkDestination();
  }
  function startEditing(){
    if(!canEdit())return false;
    if(!immutable())return true;
    const existing=changes.find(c=>c.page===page.id && editableDraft(c));
    if(existing){
      if(!confirm('You already have an editable draft for this page. Resume it and apply this edit?'))return false;
      // Preserve every existing field and the sequence; server rejects stale edits.
      change={...existing,history:existing.history||[],versions:existing.versions||[]};
      edits={...existing.after};
    }else{
      change=null;edits={};
    }
    version=null;published=false;productionEvent=null;undo=[];redo=[];
    remember();
    return true;
  }
  function returnToEditing(){
    published=false;version=null;compare=false;tab='Copy';
    render();
  }
  async function load(id, field) {
    if (busy) return;
    busy = true;
    try {
      const item = (await call(api+'changes/'+id+'/')).change;
      open(item.page, field || Object.keys(item.after)[0], item);
    } finally { busy = false; }
  }
  async function write(action, args = {}) {
    if (busy) return;
    if (action !== 'save' && dirty) throw Error('Save your changes first.');
    const path = api+'changes/'+(change ? change.id+'/' : '');
    const saving = action === 'save';
    if (saving && !Object.keys(edits).length) throw Error('Choose a field and make an edit first.');
    busy = true; root.inert = true;
    if(saving && compatibilityPending){
      try{await compatibilityPending;}catch{/* Staging remains editable offline. */}
    }
    if(saving && !draftRequest)draftRequest=globalThis.crypto?.randomUUID?.();
    const available=destination.get(page.id)?.values||{};
    const production_before=Object.fromEntries(Object.keys(edits)
      .filter(k=>typeof available[k]==='string')
      .map(k=>[k,available[k]]));
    const body = saving ? {
      title: change?.title || page.label+' · '+spec(active).label,
      description: change?.description || '', acceptance: change?.acceptance || '',
      risk: change?.risk || 'low', affected: change?.affected || '',
      kind:'visual',page:page.id,edits,production_before,draft_request:draftRequest,
      staging_before:Object.fromEntries(Object.keys(edits).map(k=>[k,baseline(k)]))
    } : {action,...args};
    if (change) body.sequence = change.sequence;
    status.textContent = 'Saving…';
    try {
      const result = await call(path, {method: saving && change ? 'PATCH' : 'POST',body});
      dirty = false;
      const saved = result.change;
      changes = [saved,...changes.filter(c=>c.id!==saved.id)];
      open(saved.page, active, saved);
      tab='Review';inspect(false);
      status.textContent=action==='restore_publication'?'Restored · new change #'+saved.id:action.startsWith('publish_')?'Published to '+action.slice(8)+' · v'+saved.revision:'Saved · revision '+saved.revision;
      await refresh();
      page=catalog.pages.find(p=>p.id===saved.page);
      render();
    } finally {busy = false; root.inert = false;}
  }

  function displayStatus(c){
    if(c.state==='rolled_back')return 'Restored';
    return c.publications?.length?c.publications.map(e=>'Published to '+(e.action==='published_staging'?'Staging':'Production')).join(' · '):
      c.state.replaceAll('_',' ').replace(/^./,x=>x.toUpperCase());
  }
  function dismiss(dialog){
    dialog.parentElement.remove();
    top.inert=shell.inert=false;
    dialog.trigger?.focus();
  }
  function present(dialog){
    const overlay=tag('div',null,'publication-overlay');
    dialog.trigger=document.activeElement;
    dialog.setAttribute('role','dialog');
    dialog.setAttribute('aria-modal','true');
    dialog.setAttribute('aria-label',dialog.querySelector('h2').textContent);
    top.inert=shell.inert=true;
    overlay.append(dialog);root.append(overlay);
    dialog.onkeydown=e=>{
      if(e.key==='Escape'){e.stopPropagation();dismiss(dialog);return;}
      if(e.key!=='Tab')return;
      const items=dialog.querySelectorAll('input,button:enabled');
      const first=items[0],last=items[items.length-1];
      if(e.shiftKey && e.target===first){e.preventDefault();last.focus();}
      if(!e.shiftKey && e.target===last){e.preventDefault();first.focus();}
    };
    dialog.querySelector('input,button').focus();
  }
  function historyPanel(){
    const target=catalog.environment;
    const event=change?.history.find(e=>e.action==='published_'+target);
    if(event){
      inspector.append(tag('h3','Published · '+target+' · v'+event.revision),
        tag('small',new Date(event.created_at).toLocaleString()+' · Author '+change.author+' · Publisher '+event.actor__username));
      const canRestore=catalog[target+'_admin']&&change.state==='released';
      const keys=Object.keys(change.after);
      for(const k of keys){
        const pair=tag('div',null,'pair');
        pair.append(tag('p',change.before[k]),tag('p',change.after[k]));
        inspector.append(tag('h3',spec(k).label),pair);
        if(canRestore)inspector.append(button('Restore this element',()=>publication(target,[k])));
      }
      if(canRestore)inspector.append(button('Restore entire change set',()=>publication(target,keys),'primary'));
    }
    if(productionEvent && productionEvent.page===page.id){
      const published=productionEvent;
      inspector.append(tag('h3','Published to Production · v'+published.revision),
        tag('small',new Date(published.timestamp).toLocaleString()+' · Author '+published.author+' · Publisher '+published.publisher));
      const canRestore=catalog.production_admin && published.state==='released';
      const keys=Object.keys(published.after);
      for(const k of keys){
        const label=spec(k)?.label || k;
        const pair=tag('div',null,'pair');
        pair.append(tag('p',published.before[k]),tag('p',published.after[k]));
        inspector.append(tag('h3',label),pair);
        if(canRestore){
          const restore=button('Restore this element',()=>restoreProduction(published,[k]));
          restore.disabled=!!destinationReason([k]);
          inspector.append(restore);
        }
      }
      if(canRestore){
        const restore=button('Restore entire change set',()=>restoreProduction(published,keys),'primary');
        const reason=destinationReason(keys);
        restore.disabled=!!reason;
        inspector.append(restore);
        if(reason)inspector.append(tag('small',reason),button('Recheck Production',async()=>{await checkDestination();inspect(false);}));
      }
    }
    const list=tag('div',null,'publication-list'),selectedPage=page.id;
    inspector.append(tag('h3','Publication history · '+page.label),list);
    async function more(cursor=''){
      const data=await call(api+'history/'+selectedPage+'/'+(cursor?'?before='+cursor:''));
      if(!list.isConnected)return;
      list.querySelector('.older')?.remove();
      for(const entry of data.publications){
        list.append(button('#'+entry.change+' · '+entry.title+' · v'+entry.revision+'\n'+
          new Date(entry.timestamp).toLocaleString()+'\nAuthor '+entry.author+' · Publisher '+entry.publisher,
          async()=>{await load(entry.change);if(change?.id===entry.change){tab='History';inspect(false);}}));
      }
      if(data.publications.length===25)list.append(button('Earlier publications',()=>more(data.publications.at(-1).id),'older'));
      if(!list.childElementCount)list.append(tag('small','No publications yet.'));
    }
    more().catch(report);
    if(catalog.environment==='staging' && catalog.production_admin){
      const liveList=tag('div',null,'publication-list');
      inspector.append(tag('h3','Production history · '+page.label),liveList);
      async function liveMore(cursor=''){
        const data=await call(api+'production-history/'+selectedPage+'/'+(cursor?'?before='+cursor:''));
        if(!liveList.isConnected)return;
        liveList.querySelector('.older')?.remove();
        for(const entry of data.publications){
          liveList.append(button('#'+entry.change+' · '+(entry.title||'Production publication')+' · v'+entry.revision+'\n'+
            new Date(entry.timestamp).toLocaleString()+'\nAuthor '+entry.author+' · Publisher '+entry.publisher,
            async()=>{
              productionEvent=await call(api+'production-history/'+selectedPage+'/'+entry.change+'/'+entry.revision+'/');
              tab='History';inspect(false);
            }));
        }
        if(data.publications.length===25)liveList.append(button('Earlier publications',()=>liveMore(data.publications.at(-1).id),'older'));
        if(!liveList.childElementCount)liveList.append(tag('small','No production publications yet.'));
      }
      liveMore().catch(error=>{if(liveList.isConnected)liveList.append(tag('small',destinationReason()||'Production history is temporarily unavailable.'));});
    }
  }
  async function remoteRestore(published,fields){
    if(busy)return;
    const pageId=page.id;
    busy=true;root.inert=true;
    status.textContent='Restoring Production…';
    try{
      const result=await call(api+'production-restore/',{method:'POST',body:{
        page:pageId,change:published.change,revision:published.revision,fields,confirm:'production',live:true}});
      productionEvent=null;
      await refresh();
      page=catalog.pages.find(p=>p.id===pageId);
      status.textContent='Restored Production · new change #'+result.change.id;
      tab='History';inspect(false);
    } finally {busy=false;root.inert=false;}
  }
  function restoreProduction(published,fields){
    if(dirty)throw Error('Save your draft before restoring.');
    const dialog=tag('section',null,'publish-dialog');
    const cancel=button('Cancel',()=>dismiss(dialog));
    const check=tag('input');check.type='checkbox';
    const confirmButton=button('Confirm restoration to Production',async()=>{
      if(!check.checked)return;
      dismiss(dialog);
      await remoteRestore(published,fields);
    },'primary');
    dialog.append(tag('h2','Restore · Production · graviquest.com'),
      tag('p','This changes the public website immediately.'),
      tag('h3',page.label),tag('small','Published revision '+published.revision+' · '+fields.length+' changed elements'));
    for(const k of fields){
      const label=spec(k)?.label || k;
      const pair=tag('div',null,'pair');
      pair.append(tag('p','Current\n'+published.after[k]),tag('p','Restored\n'+published.before[k]));
      dialog.append(tag('h3',label),pair);
    }
    const label=tag('label');label.append(check,' I confirm restoration on the live public website.');
    dialog.append(label);confirmButton.disabled=true;check.onchange=()=>confirmButton.disabled=!check.checked;
    cancel.autofocus=true;
    dialog.append(cancel,confirmButton);
    present(dialog);
  }
  async function publication(target,restoreFields=null){
    if(dirty)throw Error('Save your draft before publishing.');
    const live=target==='production', destination=live?'Production · graviquest.com':'Staging · staging.graviquest.com';
    const keys=restoreFields||Object.keys(change.after);
    if(live&&!restoreFields){
      await checkDestination();
      const reason=destinationReason(keys);
      if(reason)throw Error(reason);
      const current=destination.get(page.id).values;
      const expected=productionBaseline(keys);
      const conflicts=keys.filter(k=>current[k]!==expected[k]);
      if(conflicts.length){
        report({data:{error:'production_conflict',conflicts:Object.fromEntries(conflicts.map(k=>[k,current[k]]))}});
        return;
      }
    }
    const before=live&&!restoreFields?productionBaseline(keys):Object.fromEntries(keys.map(k=>[k,restoreFields?change.after[k]:change.before[k]]));
    const after=Object.fromEntries(keys.map(k=>[k,restoreFields?change.before[k]:change.after[k]]));
    const affected=catalog.pages.filter(p=>p.id===page.id ||
      keys.some(k=>k.startsWith('shared_') && p.fields.some(f=>f.id===k)));
    const dialog=tag('section',null,'publish-dialog');
    const cancel=button('Cancel',()=>dismiss(dialog));
    const check=tag('input');check.type='checkbox';
    const confirmButton=button(restoreFields?'Confirm restoration to '+target:live?'Publish to Production':'Publish to Staging',async()=>{
      if(live&&!check.checked)return;
      dismiss(dialog);
      await write(restoreFields?'restore_publication':'publish_'+target,{fields:keys,confirm:target,revision:change.revision,
        before,after,live:live&&check.checked});
    },'primary');
    dialog.append(tag('h2',(restoreFields?'Restore · ':'')+destination),tag('p',live?'This changes the public website immediately.':'Only staging visitors will see this change.'),
      tag('h3',affected.map(p=>p.label).join(' · ')),tag('small','Revision '+change.revision+' · '+keys.length+' changed elements'));
    for(const k of keys){
      const pair=tag('div',null,'pair');
      pair.append(tag('p','Previous\n'+before[k]),tag('p','Proposed\n'+after[k]));
      dialog.append(tag('h3',spec(k).label),pair);
    }
    if(live){
      const label=tag('label');label.append(check,' I confirm publication on the live public website.');
      dialog.append(label);confirmButton.disabled=true;check.onchange=()=>confirmButton.disabled=!check.checked;
    }
    cancel.autofocus=true;
    dialog.append(cancel,confirmButton);

    present(dialog);
  }
  function publicationActions(caps){
    const targets=catalog.environment==='staging'?['staging','production']:catalog.environment?[catalog.environment]:[];
    for(const target of targets){
      const label=target==='production'?'Production':'Staging';
      const event=change.history.find(h=>h.action==='published_'+target && h.revision===change.revision);
      if(event){
        inspector.append(tag('p','Published to '+label+' · v'+event.revision+' · '+event.actor__username+
          ' · '+new Date(event.created_at).toLocaleString()+(event.evidence.verified?' · Readback verified':''),'note'));
        continue;
      }
      const reviewed=['approved','released'].includes(change.state)&&change.approved_revision===change.revision;
      const direct=own()&&['draft','submitted'].includes(change.state)&&Object.keys(change.after).every(k=>spec(k)?.type==='text');
      const staged=change.state==='released'&&change.history.some(h=>h.action==='published_staging'&&h.revision===change.revision);
      const reason=!catalog[target+'_admin']?'Core Admin access required to publish.':
        target==='production'&&destinationReason(Object.keys(change.after))?destinationReason(Object.keys(change.after)):
        !(staged||reviewed||direct)?'Review required':
        dirty?'Save the draft first':'';
      const btn=button('Publish to '+label,()=>publication(target),'primary');
      btn.disabled=!!reason;inspector.append(btn);
      if(reason)inspector.append(tag('small',reason));
      if(target==='production'&&reason)inspector.append(button('Recheck Production',()=>checkDestination()));
    }
    if(change.publications?.length)inspector.append(button('History and restoration',()=>{tab='History';inspect(false);}));
  }
  const back = tag('a','Release Center'); back.href = '/workspace/core/releases';
  back.onclick = e => { if (!confirmLeave()) e.preventDefault(); };
  const rail=tag('nav',null,'rail');
  for(const [icon,label,fn] of [['⌖','Inspector',render],['▤','Copy Bank',()=>bank(false)],['☑','Review queue',()=>bank(true)]]){
    const btn=button(icon,fn);btn.title=label;btn.setAttribute('aria-label',label);rail.append(btn);
  }
  top.append(tag('strong','◈  Copy Studio'),tag('small','GraviQuest · Editorial workspace'),status,
    button('Undo',()=>replay(undo,redo)),button('Redo',()=>replay(redo,undo)),
    button('Review changes',()=>{tab='Review';render();},'primary'),back);
  function bank(queue) {
    const body = tag('section',null,'bank'), input = tag('input'), list = tag('div',null,'bank');
    input.type = 'search'; input.placeholder = 'Search pages, text or content ID';
    input.setAttribute('aria-label',input.placeholder);
    input.value = search;
    function populate() {
      list.replaceChildren();
      const matches = text => text.toLowerCase().includes(search.toLowerCase());
      if (queue) {
        for (const item of mentions) {
          if(matches(item.note)) list.append(button('Mention · #'+item.change_id+' · '+item.note,()=>load(item.change_id,item.field)));
        }
        for (const c of changes) {
          const label = '#'+c.id+' · '+displayStatus(c)+' · '+c.title+' · '+c.author+' · v'+c.revision;
          if (matches(label+' '+Object.values(c.after).join(' '))) list.append(button(label,()=>load(c.id)));
        }
      } else {
        const entries = new Map();
        for (const p of catalog.pages) for (const f of fields(p)) {
          if (!entries.has(f.content_id)) entries.set(f.content_id,{f,p,pages:[]});
          entries.get(f.content_id).pages.push(p.label);
        }
        for (const {p,f,pages} of entries.values()) {
          const label = pages.join(' · ')+'  /  '+f.content_id+'\n'+f.value;
          const drafts = changes.filter(c=> (c.page===p.id || f.id.startsWith('shared_')) && f.id in c.after && !['released','rolled_back'].includes(c.state));
          for (const draft of drafts) {
            const row = draft.state+' · #'+draft.id+' · '+f.content_id+'\n'+draft.after[f.id];
            if(matches(row+' '+pages.join(' ')))list.append(button(row,()=>load(draft.id,f.id)));
          }
          if (matches(label+' '+f.label)) list.append(button(label,()=>open(p.id,f.id)));
        }
      }
      if (!list.childElementCount) list.append(tag('p','No matching copy.'));
    }
    input.oninput = () => {search = input.value; populate();};
    body.append(tag('h2',queue?'Review & drafts':'Copy Bank'),input,list);
    shell.replaceChildren(rail,body); populate(); input.focus();
  }
  function render() {
    status.textContent = dirty ? 'Unsaved edits' : change ? '#'+change.id+' · '+displayStatus(change)+' · v'+change.revision : 'New draft';
    const side = tag('aside',null,'side'), middle = tag('div',null,'middle');
    inspector = tag('aside',null,'inspector');
    const searchBox=tag('input');searchBox.placeholder='Find page or element…';
    searchBox.oninput=()=>side.querySelectorAll('button').forEach(b=>b.hidden=!b.textContent.toLowerCase().includes(searchBox.value.toLowerCase()));
    side.append(tag('h2','Pages'),searchBox);
    for (const p of catalog.pages) {
      const btn = button(p.label,()=>open(p.id,'heading'));
      btn.setAttribute('aria-pressed',String(p.id===page.id)); side.append(btn);
    }
    side.append(tag('h3','Recent revisions'));
    for (const c of changes.filter(x=>x.page===page.id).slice(0,8))
      side.append(button('#'+c.id+' · '+c.title,()=>load(c.id)));
    side.append(tag('h3',page.label+' · Elements'));
    for(const f of page.fields)side.append(button(f.label,()=>{active=f.id;tab='Copy';inspect(true);}));
    const tools = tag('div',null,'tools'), frames = tag('div',null,'frames');
    for(const mode of ['Inspect','Browse']){
      const btn=button(mode,()=>{browse=mode==='Browse';render();});
      btn.setAttribute('aria-pressed',String(browse===(mode==='Browse')));tools.append(btn);
    }
    tools.append(select('Device',Object.entries(presets).map(([k,v])=>[v,k+' · '+v]),width,v=>{width=Number(v);render();}),
      button(compare?'Single view':'Compare',()=>{published=false;compare=!compare;render();}),
      select('View',[['draft','Edit current copy'],['published','Published preview (read-only)']],published?'published':'draft',v=>{published=v==='published';compare=false;version=null;render();}));
    middle.append(tools,frames);
    shell.replaceChildren(rail,side,middle,inspector);
    function pane(readonly) {
      const wrap = tag('div',null,'pane'), el = tag('iframe');
      el.title = readonly?'Before':'Editable copy preview';
      el.setAttribute('sandbox','allow-same-origin');
      el.style.width = width+'px';
      el.onload = () => {
        if (!el.isConnected) return;
        const doc = el.contentDocument;
        if (!doc?.querySelector('[data-visual-field]')) {status.textContent='Preview unavailable';return;}
        if(!browse)doc.documentElement.dataset.visualPreview = 'copy';
        if(!readonly || version)
        for (const key of new Set([...Object.keys(edits),...Object.keys(change?.before || {})]))
          paint(doc,key,readonly?original(key):value(key));
        doc.addEventListener('submit',e=>e.preventDefault());
        doc.addEventListener('click',e=>{
          e.preventDefault();
          if(browse){
            const href=e.target.closest('a')?.getAttribute('href');
            if(!href)return;
            if(href.startsWith('#'))return doc.getElementById(href.slice(1))?.scrollIntoView();
            const url=new URL(href,location.origin);
            const dest=catalog.pages.find(p=>p.id===(url.pathname.slice(1).replace(/\.html$/,'')||'home'));
            if(url.origin===location.origin && dest)open(dest.id,'heading');
            return;
          }
          tab='Copy';
          const target=e.target.closest('[data-visual-field],[data-visual-ref]');
          const key=target?.dataset.visualField || target?.dataset.visualRef;
          if (spec(key)?.type==='text') {active=key; inspect(false);}
        });
        doc.addEventListener('dblclick',e=>{
          e.preventDefault();
          if (browse || readonly || !canEdit()) return;
          const target=e.target.closest('[data-visual-field],[data-visual-ref]');
          if ((target?.dataset.visualField || target?.dataset.visualRef)!==active || target.dataset.visualAttribute) {
            inspector.querySelector('textarea')?.focus();return;
          }
          const initial=value(active), key=active;
          const rich=target.children.length>0;
          const nodes=[...target.childNodes].map(n=>n.cloneNode(true));
          if(rich)target.textContent=initial;
          target.contentEditable='plaintext-only';
          target.focus();
          target.onkeydown=ev=>{
            if (ev.key==='Escape') target.textContent=initial;
            if (['Enter','Escape'].includes(ev.key)){ev.preventDefault();target.blur();}
          };
          target.onblur=()=>{
            target.removeAttribute('contenteditable');
            if (target.textContent!==initial) update(key,target.textContent);
            else if(rich)target.replaceChildren(...nodes);
            target.onkeydown=null;target.onblur=null;
            inspect(false);
          };
        });
        const sync=()=>{
          const other=readonly?frame:before;
          if (!other?.contentWindow || !doc.hasFocus()) return;
          other.contentWindow.scrollTo(0,doc.defaultView.scrollY);
        };
        if(compare)doc.defaultView.addEventListener('scroll',sync);
        selectTarget(el,true);
        if (!readonly) {checks();doc.fonts.ready.then(checks);}
      };
      el.src='/api/release-center/visual/'+page.id+'/preview/?target=published';
      wrap.append(tag('small',readonly?(version?'Version '+version.number:'Published'):'Draft · '+page.label,'caption'));
      wrap.append(el);frames.append(wrap);
      const fit=()=>{const scale=Math.min(1,wrap.clientWidth/width);if(scale){el.style.transform='scale('+scale+')';wrap.style.overflow='hidden';el.style.height=(wrap.clientHeight-(wrap.querySelector('.caption')?.offsetHeight||0))/scale+'px';}};
      const observer=new ResizeObserver(()=>{if(!wrap.isConnected)observer.disconnect();else fit();});
      observer.observe(wrap);fit();
      return el;
    }
    before = compare ? pane(true) : null;
    frame = pane(published);
    inspect(false);
  }
  function selectTarget(el,reveal) {
    const doc=el?.contentDocument;
    if(!doc || browse)return;
    doc.querySelectorAll('[data-visual-selected]').forEach(n=>n.removeAttribute('data-visual-selected'));
    const target=doc.querySelector('[data-visual-field="'+active+'"]');
    if(!target)return;
    target.dataset.visualSelected='';
    if(reveal){
      for(let n=target.parentElement;n;n=n.parentElement)if(n.tagName==='DETAILS')n.open=true;
      target.scrollIntoView({block:'center'});
    }
  }
  function update(key,text) {
    if(!startEditing())return false;
    undo.push({key,edits:{...edits}});redo=[];
    edits[key]=text; dirty=true;
    if(frame?.contentDocument)paint(frame.contentDocument,key,text);
    status.textContent='Unsaved edits';checks();
    return true;
  }
  function replay(from,to) {
    if(!writable()||!from.length)return;
    const prev=from.pop();
    to.push({key:prev.key,edits});
    edits=prev.edits;active=prev.key;
    dirty=JSON.stringify(edits)!==JSON.stringify(change?.after || {});
    render();
  }
  function checks() {
    const out=inspector.querySelector('.quality');
    if(!out)return;
    const s=value(active), f=spec(active), warnings=[];
    const el=frame?.contentDocument?.querySelector('[data-visual-field="'+active+'"]');
    if(!s.trim() || /[<>\x00-\x1f]/.test(s)) warnings.push('Use nonempty, plain single-line copy.');
    if(s.length>f.limit)warnings.push('Over the character limit.');
    if(/\bgravi\s*quest\b/ig.test(s.replaceAll('GraviQuest','')))warnings.push('Use “GraviQuest”.');
    if(/^(click here|here|more|read more|learn more)[.!]?$/i.test(s.trim()))warnings.push('Name the destination for screen readers.');
    if(el?.dataset.visualAttribute==='aria-label' && s.length>100)warnings.push('Shorten the accessible name.');
    if(el && el.getClientRects().length){
      const box=el.getBoundingClientRect();
      if(box.right>width+1 || box.left< -1 || (el.clientWidth && el.scrollWidth>el.clientWidth+1) ||
        (el.clientHeight && el.scrollHeight>el.clientHeight+1 && el.ownerDocument.defaultView.getComputedStyle(el).overflowY!=="visible"))warnings.push('Overflow at '+width+' px.');
    } else warnings.push('Hidden or metadata field. Layout could not be measured.');
    out.textContent=s.length+' / '+f.limit+' characters · '+(s.trim()?s.trim().split(/\s+/).length:0)+' words\n'+
      (warnings.join('\n')||'No warnings at '+width+' px.');
    out.classList.toggle('warn',warnings.length>0);
    const diff=inspector.querySelector('.pair p:last-child'); if(diff)diff.textContent=s;
  }
  function inspect(reveal) {
    remember();const f=spec(active);
    selectTarget(frame,reveal);selectTarget(before,reveal);
    inspector.replaceChildren(tag('h2','Inspector'),select('Field',page.fields.map(x=>[x.id,x.label]),active,id=>{active=id;inspect(true);}),
      tag('small',f.content_id+(active.startsWith('shared_')?' · Shared across pages':'')));
    const tabs=tag('div',null,'tabs');
    for(const name of ['Copy','Comments','History','Review']){
      const btn=button(name,()=>{tab=name;inspect(false);});
      btn.setAttribute('aria-pressed',String(tab===name));tabs.append(btn);
    }
    inspector.append(tabs);
    if(tab==='Review'){
      const proposed=immutable()?change.after:edits;
      if(change?.promotion)inspector.append(tag('p','Staging #'+change.promotion.change+' · v'+change.promotion.revision+' → Production','note'));
      inspector.append(tag('h3','Proposed changes · '+Object.keys(proposed).length));
      for(const [key,text] of Object.entries(proposed))inspector.append(button(spec(key).label+'\n'+(immutable()?change.before[key]:baseline(key))+' → '+text,()=>{active=key;tab='Copy';inspect(true);}));
    }
    if(tab==='History')historyPanel();
    if(!change && tab!=='Copy' && tab!=='History')inspector.append(tag('p','Save a draft to start review and record comments.'));
    if(tab==='Copy' && (published||version)){
      inspector.append(tag('p','Historical preview · read-only'));
      if(catalog.capabilities.author)inspector.append(button('Edit current copy',returnToEditing,'primary'));
    }
    if(tab==='Copy' && !published && !version){
    if(immutable() && canEdit())inspector.append(tag('small','Editing starts a new draft. Published revisions remain unchanged.'));
    if(canEdit())inspector.append(tag('small','Double-click text in the preview to edit it. Press Enter to apply or Escape to cancel.'));
    const input=tag('textarea');input.value=value(active);input.readOnly=!canEdit();
    input.setAttribute('aria-label','Website copy');input.oninput=()=>{if(!update(active,input.value))input.value=value(active);};
    if(f.type==='text')inspector.append(input);
    else {
      const opts=f.type==='link'?catalog.links:['standard','compact','roomy'];
      const picker=select(f.label,opts.map(x=>[x,x]),value(active),v=>update(active,v));
      picker.disabled=!canEdit();inspector.append(picker);
    }
    inspector.append(tag('p',null,'quality'));
    }
    if(canEdit())inspector.append(button('Save draft',()=>{if(!writable())throw Error('Make an edit first.');return write('save');},'primary'));
    if(change){
      const caps=catalog.capabilities;
      const next={draft:'submit',submitted:'validate',awaiting_validation:'ready',ready_for_qa:'review',in_review:'approve'}[change.state];
      const labels={submit:'Submit for review',validate:'Start validation',ready:'Ready for QA',review:'Start review',approve:'Approve',rehearse:'Publish to isolated preview'};
      const note=tag('textarea');note.placeholder='Comment, @username or review note';note.setAttribute('aria-label','Comment or review note');
      if(tab==='Review'||tab==='Comments'){
      inspector.append(tag('h3',displayStatus(change)),tag('small','Author · '+change.author+' · Reviewer · '+(change.reviewer||'Unassigned')),note,button('Add comment',()=>write('comment',{field:active,note:note.value})));
      const review=!own() && caps.review && (!change.reviewer_id||change.reviewer_id===catalog.user_id);
      if(next && (next==='submit'?own()&&caps.author:next==='rehearse'?caps.rehearse:review))
        inspector.append(button(labels[next],()=>write(next,{note:note.value}),'primary'));
      if(review && next==='approve')inspector.append(button('Request changes',()=>write('corrections',{note:note.value})));
      if(tab==='Review')publicationActions(caps);
      for(const h of change.history.filter(x=>x.action==='comment'?x.evidence.field===active:x.evidence.note))
        inspector.append(tag('p',h.actor__username+' · v'+h.revision+' · '+h.action+'\n'+h.evidence.note,'note'));
      }
      if(tab==='History'){
      if(catalog.capabilities.author)inspector.append(button('Edit current copy',returnToEditing,'primary'));
      for(const h of change.history)inspector.append(tag('p',h.actor__username+' · '+h.action+' · v'+h.revision));
      inspector.append(tag('h3','Version history'),select('Compare version',[['','Original'],...change.versions.map(v=>[v.number,'v'+v.number+' · '+v.author__username])],version?.number || '',n=>{
        published=false;version=change.versions.find(v=>v.number===Number(n));compare=true;render();
      }));
    }
    }
    if(tab!=='Copy'||published||version)return;
    const pair=tag('div',null,'pair');
    pair.append(tag('p',original(active)),tag('p',value(active)));
    inspector.append(tag('h3',(version?'v'+version.number:'Before')+' / After'),pair);
    checks();
  }
  await refresh();
  top.querySelector('small').textContent+=' · '+(catalog.staging_admin||catalog.production_admin?'Admin':catalog.capabilities.review?'Reviewer':'Writer');
  if(params.has('change')){
    if(!/^\d+$/.test(params.get('change')))throw Error('Invalid revision');
    await load(params.get('change'),params.get('field'));
  }else open(params.get('page')||'home',params.get('field')||'heading');
  root.inert=false;
}
