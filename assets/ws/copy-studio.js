const api = '/release-center/';
const editor = '/workspace/core/visual-editor';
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
  if (!document.querySelector('link[href="/assets/ws/copy-studio.css"]')) {
    const css = tag('link');
    css.rel = 'stylesheet';
    css.href = '/assets/ws/copy-studio.css';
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
  let undo = [], redo = [];
  const own = () => !change || change.author_id === catalog.user_id;
  const writable = () => catalog.capabilities.author && own() && !change?.restore_of &&
    (!change || ['draft','changes_requested'].includes(change.state));
  const spec = id => page.fields.find(f => f.id === id);
  const fields = p => p.fields.filter(f => f.type === 'text');
  const baseline = id => change?.before[id] ?? spec(id).value;
  const value = id => edits[id] ?? baseline(id);
  const original = id => version?.payload.after[id] ?? baseline(id);
  const confirmLeave = () => !dirty || confirm('Discard unsaved edits?');
  const report = error => { status.textContent = error?.data?.error || error.message; };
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
  function open(p, id, item = null) {
    if (!confirmLeave()) return;
    change = item;
    page = catalog.pages.find(x => x.id === p);
    active = fields(page).find(x => x.id === id)?.id || 'heading';
    edits = {...item?.after};
    dirty = false; undo = []; redo = []; version = null;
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
    const body = saving ? {
      title: change?.title || page.label+' · '+spec(active).label,
      description: change?.description || '', acceptance: change?.acceptance || '',
      risk: change?.risk || 'low', affected: change?.affected || '',
      kind:'visual',page:page.id,edits
    } : {action,...args};
    if (change) body.sequence = change.sequence;
    busy = true; root.inert = true;
    status.textContent = 'Saving…';
    try {
      const result = await call(path, {method: saving && change ? 'PATCH' : 'POST',body});
      dirty = false;
      const saved = result.change;
      changes = [saved,...changes.filter(c=>c.id!==saved.id)];
      open(saved.page, active, saved);
      status.textContent = 'Saved · revision '+saved.revision;
      await refresh();
    } finally {busy = false; root.inert = false;}
  }
  const home = button('Inspector', () => render());
  const back = tag('a','Visual Editor'); back.href = editor;
  back.onclick = e => { if (!confirmLeave()) e.preventDefault(); };
  top.append(tag('strong','Copy Studio'),home,button('Copy Bank',()=>bank(false)),
    button('Review & drafts',()=>bank(true)),status,back);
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
          const label = '#'+c.id+' · '+c.state+' · '+c.title+' · '+c.author+' · v'+c.revision;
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
    shell.replaceChildren(body); populate(); input.focus();
  }
  function render() {
    status.textContent = dirty ? 'Unsaved edits' : change ? '#'+change.id+' · '+change.state+' · v'+change.revision : 'New draft';
    const side = tag('aside',null,'side'), middle = tag('div',null,'middle');
    inspector = tag('aside',null,'inspector');
    side.append(tag('h2','Pages'));
    for (const p of catalog.pages) {
      const btn = button(p.label,()=>open(p.id,'heading'));
      btn.setAttribute('aria-pressed',String(p.id===page.id)); side.append(btn);
    }
    side.append(tag('h3','Recent drafts'));
    for (const c of changes.filter(x=>x.page===page.id).slice(0,8))
      side.append(button('#'+c.id+' · '+c.title,()=>load(c.id)));
    const tools = tag('div',null,'tools'), frames = tag('div',null,'frames');
    tools.append(select('Device',Object.entries(presets).map(([k,v])=>[v,k+' · '+v]),width,v=>{width=Number(v);render();}),
      button(compare?'Single view':'Compare',()=>{compare=!compare;render();}),
      button('Undo',()=>replay(undo,redo)),button('Redo',()=>replay(redo,undo)));
    middle.append(tools,frames);
    shell.replaceChildren(side,middle,inspector);
    function pane(readonly) {
      const wrap = tag('div',null,'pane'), el = tag('iframe');
      el.title = readonly?'Before':'Editable copy preview';
      el.setAttribute('sandbox','allow-same-origin');
      el.style.width = width+'px';
      el.onload = () => {
        if (!el.isConnected) return;
        const doc = el.contentDocument;
        if (!doc?.querySelector('[data-visual-field]')) {status.textContent='Preview unavailable';return;}
        doc.documentElement.dataset.visualPreview = 'copy';
        for (const key of new Set([...Object.keys(edits),...Object.keys(change?.before || {})]))
          paint(doc,key,readonly?original(key):value(key));
        doc.addEventListener('submit',e=>e.preventDefault());
        doc.addEventListener('click',e=>{
          e.preventDefault();
          const target=e.target.closest('[data-visual-field],[data-visual-ref]');
          const key=target?.dataset.visualField || target?.dataset.visualRef;
          if (spec(key)?.type==='text') {active=key; inspect(false);}
        });
        doc.addEventListener('dblclick',e=>{
          e.preventDefault();
          if (readonly || !writable()) return;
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
      el.src='/api/release-center/visual/'+page.id+'/preview/?target=rehearsal';
      if(compare)wrap.append(tag('small',readonly?(version?'Version '+version.number:'Before'):'After','caption'));
      wrap.append(el);frames.append(wrap);
      const fit=()=>{const scale=Math.min(1,wrap.clientWidth/width);if(scale){el.style.transform='scale('+scale+')';wrap.style.overflow='hidden';el.style.height=(wrap.clientHeight-(wrap.querySelector('.caption')?.offsetHeight||0))/scale+'px';}};
      const observer=new ResizeObserver(()=>{if(!wrap.isConnected)observer.disconnect();else fit();});
      observer.observe(wrap);fit();
      return el;
    }
    before = compare ? pane(true) : null;
    frame = pane(false);
    inspect(false);
  }
  function selectTarget(el,reveal) {
    const doc=el?.contentDocument;
    if(!doc)return;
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
    undo.push({key,edits:{...edits}});redo=[];
    edits[key]=text; dirty=true;
    paint(frame.contentDocument,key,text);
    status.textContent='Unsaved edits';checks();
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
    const f=spec(active);
    selectTarget(frame,reveal);selectTarget(before,reveal);
    inspector.replaceChildren(tag('h2','Inspector'),select('Field',fields(page).map(x=>[x.id,x.label]),active,id=>{active=id;inspect(true);}),
      tag('small',f.content_id+(active.startsWith('shared_')?' · Shared across pages':'')));
    if(writable())inspector.append(tag('small','Double-click text in the preview to edit it. Press Enter to apply or Escape to cancel.'));
    const input=tag('textarea');input.value=value(active);input.readOnly=!writable();
    input.setAttribute('aria-label','Website copy');input.oninput=()=>update(active,input.value);
    inspector.append(input,tag('p',null,'quality'));
    if(writable())inspector.append(button('Save draft',()=>write('save'),'primary'));
    if(change){
      const caps=catalog.capabilities;
      const next={draft:'submit',submitted:'validate',awaiting_validation:'ready',ready_for_qa:'review',in_review:'approve',approved:'rehearse'}[change.state];
      const labels={submit:'Submit for review',validate:'Start validation',ready:'Ready for QA',review:'Start review',approve:'Approve',rehearse:'Publish to isolated preview'};
      const note=tag('textarea');note.placeholder='Comment, @username or review note';note.setAttribute('aria-label','Comment or review note');
      inspector.append(tag('h3','Review · '+change.state),note,button('Add comment',()=>write('comment',{field:active,note:note.value})));
      const review=!own() && caps.review;
      if(next && (next==='submit'?own()&&caps.author:next==='rehearse'?caps.rehearse:review))
        inspector.append(button(labels[next],()=>write(next,{note:note.value}),'primary'));
      if(review && next==='approve')inspector.append(button('Request changes',()=>write('corrections',{note:note.value})));
      if(change.state==='released'){
        if(catalog.production_admin && catalog.user_id!==change.author_id && page.id!=='support' &&
            !change.history.some(h=>h.action==='published_production'))
          inspector.append(button('Publish on graviquest.com',()=>{
            if(confirm('Publish this reviewed revision on graviquest.com?')) return write('publish_production');
          },'primary'));
        if(catalog.staging_admin && !change.history.some(h=>h.action==='published_staging'))
          inspector.append(button('Publish on staging',()=>write('publish_staging'),'primary'));
        if(caps.author)inspector.append(button('Draft restoration',()=>write('restore')));
      }
      for(const h of change.history.filter(x=>x.action==='comment'?x.evidence.field===active:x.evidence.note))
        inspector.append(tag('p',h.actor__username+' · v'+h.revision+' · '+h.action+'\n'+h.evidence.note,'note'));
      inspector.append(tag('h3','Version history'),select('Compare version',[['','Original'],...change.versions.map(v=>[v.number,'v'+v.number+' · '+v.author__username])],version?.number || '',n=>{
        version=change.versions.find(v=>v.number===Number(n));compare=true;render();
      }));
    }
    const pair=tag('div',null,'pair');
    pair.append(tag('p',original(active)),tag('p',value(active)));
    inspector.append(tag('h3',(version?'v'+version.number:'Before')+' / After'),pair);
    checks();
  }
  await refresh();
  const selected = new URLSearchParams(location.search).get('page');
  open(catalog.pages.some(p => p.id === selected) ? selected : 'home', 'heading');root.inert = false;
}
