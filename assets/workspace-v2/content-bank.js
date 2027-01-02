import {watchDetail, syncLabel} from './bank-detail-watch.js';
import {syncResult} from './bank-receipts.js';
import { markupButtons, renderNoteMarkup } from './note-markup.js';

const kinds={note:['Note','message'],link:['Link','link'],markdown:['Markdown','file'],image:['Image','image']};
export const threadIcons={video:'Video',journal:'Journal',book:'Research',image:'Visuals',light:'Ideas',target:'Planning',link:'Links',messages:'Discussion'};
export const threadTones={violet:'Mist',blue:'Sky',mint:'Slate',amber:'Sisal',rose:'Ocean'};
const maxMarkdown=160*1024;
const initialContentBank=()=>({threads:[],cards:[],sync:{lastSuccessfulSync:null}});
const syncLabels={synced:'Synced',local_changes:'Local changes',incoming_changes:'Incoming changes',syncing:'Syncing',conflict:'Conflict',pending:'Pending',offline:'Offline',failed:'Sync failed',deleted:'Deleted'};
async function imageBlob(id){
  const response=await fetch('/api/workspace-v2/content-bank/images/'+encodeURIComponent(id)+'/');
  return response.ok?response.blob():null;
}
export function contentLink(value) {
  try {
    const url=new URL(value);
    return ['http:','https:'].includes(url.protocol)&&!url.username&&!url.password?url:null;
  } catch {return null;}
}

export function contentBankUI({app,dialog,data,esc,symbol,avatar,person,button,iconButton,textField,option,
  showDialog,formDialog,formError,workspaceApi,runWrite,announce,refreshBank,writingBank,renderBank,keepUrl,projectChoices,openIdeaTask}) {
  function writeAndTrack(request,complete,form=null) {
    return runWrite(async()=>{
      const result=await request();
      if (result.outbox_id||result.outbox_ids?.length) announce('Synchronization queued…');
      return {...result,settlement:await syncResult(result,workspaceApi.contentBankReceipts)};
    },result=>{
      complete?.(result);
      const messages={
        complete:'Synchronization complete.',empty:'No eligible notes to sync.',local:'Saved.',
        pending:'Queued. Synchronization is still pending.',
        failed:'Synchronization needs attention. Check the card for a conflict or retry.',
        unknown:'Queued. Could not confirm synchronization. Check the card before retrying.',
      };
      announce(messages[result.settlement],['failed','unknown'].includes(result.settlement)?'danger':
        result.settlement==='complete'?'success':undefined);
    },form,{scope:'bank-sync',silent:true});
  }
  function syncCard(action,id) {
    const detail=dialog.querySelector('.bank-card-detail');
    return writeAndTrack(()=>workspaceApi.contentBankSync(action,id),()=>{
      // A late response must never replace a new dialog or an unsaved edit.
      if (dialog.open&&detail?.isConnected) {
        if (cardById(id)) openCard(id);
        else dialog.close();
      }
    });
  }
  function postCard(file,payload){
    if (!file?.size||payload.kind!=='image') return workspaceApi.contentBank(payload);
    const form=new FormData();
    form.set('payload',JSON.stringify(payload));
    form.set('image',file);
    return workspaceApi.contentBank(form);
  }
  let scope='workspace';
  const board=()=>data.contentBank[scope]||initialContentBank(scope);
  const threadById=id=>board().threads.find(item=>item.id===id);
  const cardById=id=>board().cards.find(item=>item.id===id);
  const typeOf=card=>kinds[card.kind]||kinds.note;
  const cover=(card,preview=false)=>card.kind==='image'?`<div class="bank-image${preview?' bank-image-large':''}">
      <img data-bank-image="${esc(card.asset)}" alt="${esc(card.title)}" hidden><span>${symbol('image')}</span>
    </div>`:'';
  const caption=card=>card.kind==='link'?contentLink(card.url)?.hostname:
    card.kind==='markdown'?card.filename:card.kind==='image'?card.filename:card.body?.split('\n').find(Boolean)?.replace(/[*_=`]/g,'');
  const marker=card=>`<span class="bank-kind bank-kind-${esc(card.kind)}">${symbol(typeOf(card)[1])} ${typeOf(card)[0]}</span>`;
  const toneOf=(thread,index=0)=>Object.hasOwn(threadTones,thread.tone)?thread.tone:Object.keys(threadTones)[index%5];
  const iconOf=(thread,index=0)=>Object.hasOwn(threadIcons,thread.icon)?thread.icon:['video','journal','book'][index%3];
  const appearance=(thread,index)=>`data-bank-tone="${toneOf(thread,index)}"`;

  function cardView(card) {
    const author=person(String(card.author));
    return `<button type="button" class="bank-card" data-action="bank-open-card" data-value="${esc(card.id)}" aria-label="${esc(card.title)}" aria-haspopup="dialog">
      ${cover(card)}<span class="bank-card-body">${marker(card)}
      <strong>${esc(card.title)}</strong>${caption(card)?`<small>${esc(caption(card).slice(0,115))}</small>`:''}
      <span class="bank-card-footer">
        ${card.sync?`<span class="bank-sync-state bank-sync-${esc(card.sync.status)}" title="${esc(card.sync.lastError||'')}">${symbol(card.sync.status==='conflict'?'alert':'refresh')} ${esc(syncLabel(card.sync,syncLabels[card.sync.status]||'Pending'))}</span>`:''}
        ${author?`<span class="bank-card-person" title="${esc(author.name)}">${avatar(author,'small')}</span>`:''}
      </span></span>
    </button>`;
  }

  function threadCards(thread) {
    const cards=board().cards.filter(card=>card.thread===thread.id);
    return `<div class="bank-cards">${cards.map(cardView).join('')}</div>
      ${thread.legacy?'':button('bank-new-card','Add material','plus','ghost bank-add',thread.id)}`;
  }

  function lane(thread,index,hasWorkflow) {
    const children=board().threads.filter(child=>child.parent===thread.id);
    const total=board().cards.filter(card=>card.thread===thread.id||children.some(child=>child.id===card.thread)).length;
    return `<section class="bank-lane" data-bank-thread="${esc(thread.id)}" ${appearance(thread,index)} aria-label="${esc(thread.title)}">
      <header class="bank-lane-head">
        <span class="bank-lane-icon">${symbol(iconOf(thread,index))}</span>
        <h3>${esc(thread.title)}</h3><span class="bank-count">${total}</span>
      </header>
      ${!thread.legacy&&hasWorkflow?button('bank-thread-workflow','Add thread to workflow','flow','ghost',thread.id):''}
      ${threadCards(thread)}
      ${children.map(child=>{
        const count=board().cards.filter(card=>card.thread===child.id).length;
        return `<details class="bank-subthread" data-bank-thread="${esc(child.id)}" ${appearance(child)} open>
          <summary><span class="bank-subthread-icon">${symbol(iconOf(child))}</span><strong>${esc(child.title)}</strong><span class="bank-count">${count}</span></summary>
          ${hasWorkflow?button('bank-thread-workflow','Add to workflow','flow','ghost',child.id):''}
          ${threadCards(child)}</details>`;
      }).join('')}
      ${thread.legacy?'':button('bank-new-thread','New subthread','messages','ghost bank-subthread-add',thread.id)}
    </section>`;
  }

  function page(nextScope='workspace') {
    scope=nextScope;
    const hasWorkflow=workflows().length>0;
    const rows=board().threads.filter(thread=>!thread.parent);
    return `<section class="content-bank" aria-label="Content bank">
      <header class="bank-head"><span class="bank-head-emblem">${symbol('layout')}</span><div>
        <h2>Content bank</h2><p>${board().cards.length} saved ${board().cards.length===1?'item':'items'}${board().sync?.lastSuccessfulSync?` · Last synced ${new Date(board().sync.lastSuccessfulSync).toLocaleString()}`:''}</p></div>
        ${button('bank-deleted','Deleted items','trash','ghost')}
        ${button('bank-sync-now','Sync now','refresh','ghost')} ${button('bank-new-thread','New thread','plus','primary')}</header>
      <div class="content-bank-board" role="region" aria-label="Content threads" tabindex="0">
        ${rows.map((row,index)=>lane(row,index,hasWorkflow)).join('')}
      </div>
    </section>`;
  }

  async function populateImages(root=app) {
    for (const image of root.querySelectorAll('img[data-bank-image]')) {
      const blob=await imageBlob(image.dataset.bankImage).catch(()=>null);
      if (!blob||!image.isConnected) continue;
      const url=URL.createObjectURL(blob);
      keepUrl(url);
      image.src=url;
      image.hidden=false;
    }
  }

  function newThread(parent) {
    const row=threadById(parent);
    if (parent&&!row) return;
    formDialog(row?'New subthread':'New thread','content-bank-thread-form',
      `<input type="hidden" name="parent" value="${esc(parent)}">
      <input type="hidden" name="scope" value="${esc(scope)}">
      ${row?`<p class="dim">Inside ${esc(row.title)}</p>`:''}
      <div class="bank-thread-preview" data-bank-tone="${toneOf(row||{})}"><span class="bank-lane-icon" data-thread-preview-icon>${symbol(row?iconOf(row):'light')}</span><strong data-thread-preview-name>${row?'New subthread':'New thread'}</strong></div>
      ${textField('title','Thread name','',70)}
      <fieldset class="bank-thread-choices"><legend>Icon</legend>${Object.entries(threadIcons).map(([id,label])=>
        `<label title="${esc(label)}"><input type="radio" name="icon" value="${id}" aria-label="${esc(label)}" ${id===(row?iconOf(row):'light')?'checked':''}><span>${symbol(id)}</span></label>`).join('')}</fieldset>
      <fieldset class="bank-thread-choices"><legend>Color</legend>${Object.entries(threadTones).map(([id,label])=>
        `<label data-bank-tone="${id}" title="${label}"><input type="radio" name="tone" value="${id}" aria-label="${label}" ${id===toneOf(row||{})?'checked':''}><span class="bank-tone-swatch"></span></label>`).join('')}</fieldset>`,'Create thread');
    const form=dialog.querySelector('#content-bank-thread-form');
    form.addEventListener('input',()=>{
      form.querySelector('.bank-thread-preview').dataset.bankTone=form.elements.tone.value;
      form.querySelector('[data-thread-preview-icon]').innerHTML=symbol(form.elements.icon.value);
      form.querySelector('[data-thread-preview-name]').textContent=form.elements.title.value.trim()||'New '+(row?'subthread':'thread');
    });
  }

  function editCard(threadId,previous) {
    const thread=threadById(threadId);
    if (!thread) return;
    formDialog(previous?'Edit material':'Add material','content-bank-card-form',
      `<input type="hidden" name="scope" value="${esc(scope)}">
      <label class="field">Category<select name="thread" required>${board().threads.filter(t=>!t.legacy).map(t=>
        `<option value="${esc(t.id)}" ${t.id===threadId?'selected':''}>${esc(t.parent?(threadById(t.parent)?.title+' / '+t.title):t.title)}</option>`).join('')}</select></label>
      <input type="hidden" name="expected_revision" value="${esc(previous?.sync?.revision||'')}">
      <input type="hidden" name="id" value="${esc(previous?.id)}">
      <div class="bank-editor-context">${symbol('layout')} ${esc(thread.title)}</div>
      <fieldset class="bank-type-picker"><legend class="sr-only">Material type</legend>
        ${Object.entries(kinds).map(([key,[label,icon]])=>`<label>
          <input type="radio" name="kind" value="${key}" ${(previous?.kind||'note')===key?'checked':''}
            ${previous&&previous.kind!==key?'disabled':''}>
          <span>${symbol(icon)} ${label}</span></label>`).join('')}</fieldset>
      <label class="field">Title<input name="title" maxlength="120" value="${esc(previous?.title)}" required></label>
      <label class="field" data-bank-link hidden>Web address<input name="url" type="url" value="${esc(previous?.url)}" placeholder="https://"></label>
      <label class="field" data-bank-file hidden><span>File</span><input name="file" type="file"><small data-bank-file-help></small></label>
      <label class="field"><span data-bank-copy-label>Note</span>
        <textarea name="body" rows="5" maxlength="${maxMarkdown}" placeholder="Add context, a draft, or a caption">${esc(previous?.body)}</textarea></label>
      ${markupButtons()}`,previous?'Save material':'Add to thread');
    const form=dialog.querySelector('#content-bank-card-form');
    function syncFields() {
      const kind=form.elements.kind.value;
      const file=form.elements.file;
      file.accept=kind==='image'?'image/png,image/jpeg,image/webp,image/gif,image/avif':'.md,.markdown,.txt,text/markdown,text/plain';
      file.parentElement.hidden=!['markdown','image'].includes(kind);
      file.disabled=file.parentElement.hidden;
      file.required=kind==='image'&&!previous;
      form.elements.url.parentElement.hidden=kind!=='link';
      form.elements.url.disabled=kind!=='link';
      form.elements.url.required=kind==='link';
      form.elements.body.maxLength=kind==='markdown'?maxMarkdown:6000;
      form.querySelector('[data-bank-file-help]').textContent=kind==='image'?'PNG, JPEG, WebP, GIF or AVIF · up to 12 MB':
        'Upload a Markdown file or write Markdown below.';
      form.querySelector('[data-bank-copy-label]').textContent=kind==='markdown'?'Markdown':kind==='note'?'Note':'Description';
    }
    form.addEventListener('change',event=>{
      if (event.target.name==='kind') {form.elements.file.value='';syncFields();}
      if (event.target.name==='file'&&event.target.files[0]&&!form.elements.title.value) {
        form.elements.title.value=event.target.files[0].name.replace(/\.[^.]+$/,'').slice(0,120);
      }
    });
    syncFields();
  }

  const canEdit=card=>card&&!card.legacy&&(String(card.author)===data.actor||
    data.team.some(member=>member.id===data.actor&&member.role==='Admin'));

  let stopWatching;
  function openCard(id) {
    stopWatching?.();
    const card=cardById(id),url=card&&contentLink(card.url);
    if (!card) return;
    const collision=card.sync?.lastError==='native_identity_already_bound';
    const editable=canEdit(card)&&!collision;
    showDialog(card.title,`<article class="bank-card-detail">
      <header>${marker(card)}<small>${esc(threadById(card.thread)?.title)}</small></header>
      ${cover(card,true)}
      ${url?`<a class="bank-external" href="${esc(url.href)}" target="_blank" rel="noopener noreferrer">${symbol('link')}${esc(url.hostname)} ${symbol('chevron')}</a>`:''}
      ${card.body?`<div class="bank-preview-note note-markup">${renderNoteMarkup(card.body)}</div>`:''}
      ${collision?'<p role="status">This note is linked to another card. Sync and edits are paused to protect both histories. Ask an administrator to verify the file links.</p>':''}
      <div class="form-actions">
        ${card.kind==='markdown'||card.kind==='image'?button('bank-download','Download file','download','ghost',id):''}
        ${workflows().length?button('bank-card-workflow','Add to workflow','flow','primary',id):''}
        ${projectChoices().length?button('bank-send-project','Save as project idea','plus','ghost',id):''}
        ${editable?button('bank-edit-card','Edit material','edit','ghost',id)+iconButton('bank-remove-card','Remove material','trash',id):''}
        ${card.sync?`<div class="bank-sync-actions"><span class="bank-sync-state bank-sync-${esc(card.sync.status)}">${esc(syncLabel(card.sync,syncLabels[card.sync.status]||'Pending'))}</span>
          ${editable?button('bank-push-card','Push','upload','ghost',id)+button('bank-pull-card','Pull','download','ghost',id):''}
          ${button('bank-history-card','Version history','clock','ghost',id)} ${editable&&card.sync.conflictId?button('bank-resolve-card','Resolve conflict','alert','primary',card.sync.conflictId):''}</div>`:''}
      </div></article>`,typeOf(card)[1]);
    populateImages(dialog);
    if (!card.sync?.sharedId || card.legacy) return;
    const detail=dialog.querySelector('.bank-card-detail');
    const active=()=>dialog.open && detail.isConnected;
    stopWatching=watchDetail({
      active,busy:writingBank,sync:card.sync,read:()=>workspaceApi.contentBankStamp(id),
      refresh:refreshBank,
      apply:()=>{
        const focus=document.activeElement?.dataset.action;
        const scroll=dialog.querySelector('.dialog-body').scrollTop;
        renderBank();
        if (!cardById(id)) {
          dialog.close();
          announce('This item is no longer in the content bank.');
          return;
        }
        openCard(id);
        dialog.querySelector('.dialog-body').scrollTop=scroll;
        if (focus) [...dialog.querySelectorAll('[data-action]')].find(el=>el.dataset.action===focus)?.focus({preventScroll:true});
      },
    });
  }

  const workflows=()=>projectChoices().filter(flow=>flow.state==='active');
  function addToWorkflow(id,thread) {
    const item=thread?threadById(id):cardById(id), projects=workflows();
    if (!item||!projects.length) return announce('You need an active workflow you can edit.','danger');
    stopWatching?.();
    formDialog('Add to workflow','content-bank-workflow-form',`<p>${esc(item.title)}</p>
      <input type="hidden" name="id" value="${esc(id)}">
      <input type="hidden" name="source" value="${thread?'thread':'card'}">
      <label class="field">Workflow<select name="project" required>${projects.map(f=>option(f.id,f.title)).join('')}</select></label>
      <label class="field">Task owner<select name="owner" required>${data.team.map(p=>option(p.id,p.name)).join('')}</select></label>
      <label class="field">Start after<select name="after"></select></label>
      <small>${thread?'Creates one task summarizing this thread and its subthreads.':'Creates a task linked to the source material.'} Adding the same source twice opens the existing task.</small>`,'Add task');
    const {project,owner,after}=dialog.querySelector('#content-bank-workflow-form').elements;
    function update() {
      const flow=projects.find(row=>row.id===project.value);
      if (flow) owner.value=flow.owner;
      const candidates=data.tasks.filter(t=>t.project===project.value&&!t.archived&&t.status!=='idea'&&t.visibility!=='private');
      after.innerHTML=option('','Start immediately')+candidates.map(t=>option(t.id,t.title)).join('');
    }
    project.addEventListener('change',update);
    update();
  }

  function sendToProject(id) {
    const card=cardById(id), projects=projectChoices();
    if (!card||!projects.length) return;
    formDialog('Add to project as idea','content-bank-project-form',`<input type="hidden" name="id" value="${esc(id)}">
      <input type="hidden" name="scope" value="${esc(scope)}">
      <div class="bank-editor-context">${marker(card)} <strong>${esc(card.title)}</strong></div>
      <label class="field">Project<select name="project" aria-label="Project" required>${projects.map(flow=>option(flow.id,flow.title)).join('')}</select></label>`, 'Add idea');
  }

  function chooseMaterial(projectId) {
    const flow=projectChoices().find(row=>row.id===projectId);
    const bank=data.contentBank.workspace||initialContentBank('workspace');
    if (!flow) return;
    if (!bank.cards.length) return showDialog('Add an idea from the content bank','<p>Add materials in Ideas to use them in a project.</p>');
    formDialog('Add an idea from the content bank','content-bank-project-form',`
      <input type="hidden" name="project" value="${esc(projectId)}"><input type="hidden" name="scope" value="workspace">
      <div class="bank-editor-context">${symbol('flow')} ${esc(flow.title)}</div>
      <label class="field">Material<select name="id" aria-label="Material" required>${bank.threads.map(thread=>{
        const cards=bank.cards.filter(card=>card.thread===thread.id);
        return cards.length?`<optgroup label="${esc(thread.title)}">${cards.map(card=>option(card.id,card.title+' · '+typeOf(card)[0])).join('')}</optgroup>`:'';
      }).join('')}</select></label>`, 'Add idea');
  }

  async function saveCard(form,fields) {
    if (form.dataset.saving) return;
    const kind=fields.get('kind'),file=fields.get('file'),id=fields.get('id'),prior=cardById(id);
    const title=fields.get('title').trim();
    let body=fields.get('body').trim(),asset=prior?.asset,filename=prior?.filename;
    const url=kind==='link'?contentLink(fields.get('url')):null;
    if (!title||!kinds[kind]||kind==='link'&&!url) return formError(form,'Enter a title and a valid web address if adding a link.');
    form.dataset.saving='true';

    try {
      if (file?.size&&kind==='markdown') {
        if (file.size>maxMarkdown||!(/\.(md|markdown|txt)$/i.test(file.name))) throw new Error('Choose a Markdown or text file up to 160 KB.');
        body=(await file.text()).trim();
        filename=file.name;
      }
      if (file?.size&&kind==='image') {
        asset=undefined;
        filename=file.name;
      }
      if (['note','markdown'].includes(kind)&&!body||kind==='image'&&!asset&&!file?.size) throw new Error('Add the note or choose a file.');
      await writeAndTrack(()=>postCard(file,{action:'save-card',scope:fields.get('scope'),
        thread:fields.get('thread'),expected_revision:fields.get('expected_revision'),id,kind,title,body,url:url?.href,asset,filename}),result=>{
        if (form.isConnected) openCard(String(result.id));
      },form);
    } catch(error) {
      if(form.isConnected) formError(form,error.message);
    } finally {
      delete form.dataset.saving;
    }
  }

  async function download(id) {
    const card=cardById(id);
    if (!card) return;
    const blob=card.kind==='image'?await imageBlob(card.asset).catch(()=>null):new Blob([card.body],{type:'text/markdown'});
    if (!blob) return announce('The image is unavailable in this browser.','danger');
    const url=URL.createObjectURL(blob);
    const anchor=document.createElement('a');
    anchor.href=url;
    anchor.download=card.filename||(card.title+'.md');
    anchor.click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
  }

  return {page,populateImages,actions:{
    'bank-new-thread':newThread,
    'bank-new-card':id=>editCard(id),
    'bank-open-card':openCard,
    'bank-source-card':value=>{const [previous,id]=JSON.parse(value);scope=previous;openCard(id);},
    'bank-send-project':sendToProject,
    'bank-thread-workflow':id=>addToWorkflow(id,true),
    'bank-card-workflow':id=>addToWorkflow(id,false),
    'bank-pick-material':chooseMaterial,
    'bank-edit-card':id=>{const card=cardById(id);if(card) editCard(card.thread,card);},
    'bank-download':download,
    'bank-sync-now':()=>writeAndTrack(()=>workspaceApi.contentBankSync('sync-now')),
    'bank-push-card':id=>syncCard('push',id),
    'bank-pull-card':id=>syncCard('pull',id),
    'bank-deleted':async before=>{
      const {items,before:next}=await workspaceApi.contentBankDeleted(before);
      const entries=items.map(row=>`<li><strong>${esc(row.title)}</strong>
        <small>${esc(new Date(row.removed_at).toLocaleString())}</small>
        ${button('bank-history-card','Version history','clock','ghost',row.id)}
        ${row.conflict?button('bank-resolve-card','Resolve conflict','alert','primary',row.conflict):
          button('bank-restore-version','Restore item','undo','ghost',JSON.stringify([row.id,row.revision,row.revision]))}</li>`);
      showDialog('Deleted items',entries.length?
        `<ol class="bank-history">${entries.join('')}</ol>${next?button('bank-deleted','More items','chevron','ghost',next):''}`:
        '<p>No deleted items available to restore.</p>','trash');
    },
    'bank-history-card':async id=>{
      const result=await workspaceApi.contentBankHistory(id);
      const rows=result.items||[];
      const editable=result.can_restore??canEdit(cardById(id));
      showDialog('Version history', rows.length?`<ol class="bank-history">${rows.map((row,index)=>`<li><strong>${esc(row.title)}</strong><small>${esc(row.source)} · ${new Date(row.created_at).toLocaleString()}</small>${row.tombstone?'<em>Deleted</em>':''}${rows[index+1]?button('bank-diff','Compare with previous','history','ghost',JSON.stringify([id,rows[index+1].id,row.id])):''}${editable?button('bank-restore-version','Restore this version','undo','ghost',JSON.stringify([id,row.id,result.state.revision])):''}</li>`).join('')}</ol>`:'<p>No versions recorded yet.</p>','history');
    },
    'bank-diff':async value=>{
      const [id,from,to]=JSON.parse(value);
      const result=await workspaceApi.contentBankDiff(id,'?'+new URLSearchParams({from,to}));
      const changes=Object.entries(result.fields||{}).map(([field,change])=>
        `<h3>${esc(field)}</h3><pre style="white-space:pre-wrap;overflow-wrap:anywhere">${esc(change.lines?change.lines.join('\n'):[change.from,change.to].join(' → '))}</pre>`).join('');
      showDialog('Version differences',changes||'<p>No changes.</p>','history');
    },
    'bank-restore-version':value=>{
      const [id,revision,expected]=JSON.parse(value);
      const history=dialog.querySelector('.bank-history');
      return writeAndTrack(()=>workspaceApi.contentBankRestore(id,revision,expected),()=>{
        if (history?.isConnected) openCard(id);
      });
    },
    'bank-resolve-card':async id=>{
      const result=await workspaceApi.contentBankConflict(id);
      const fields=(result.fields||[]).map(field=>`<li>${esc(field)}</li>`).join('');
      const view=(name,snapshot)=>`<section><h3>${name}</h3><p>${esc(snapshot?.title||'')} · ${esc(snapshot?.category||'')}</p>
        <pre style="white-space:pre-wrap;overflow-wrap:anywhere;max-height:14rem;overflow:auto">${esc(snapshot?.retired?'Deleted':snapshot?.body||'')}</pre></section>`;
      showDialog('Resolve conflict',`<ul>${fields}</ul>${view('Nextcloud',result.nextcloud)}${view('Work Studio',result.studio)}
        <div class="form-actions"><button type="button" data-resolution="keep_nextcloud" ${result.nextcloud?.unavailable?'disabled':''}>Keep Nextcloud</button><button type="button" data-resolution="keep_studio">Keep Work Studio</button></div>
        <details><summary>Merge manually</summary><label class="field">Title<input name="merge-title" maxlength="120" value="${esc(result.studio.title)}"></label>
          <label class="field">Category<input name="merge-category" value="${esc(result.studio.category)}"></label>
          <label class="field">Merged text<textarea name="merge-body" rows="8" maxlength="${maxMarkdown}">${esc(result.studio.body)}</textarea></label>
          <button type="button" data-resolution="merge">Save merged idea</button></details>`,'history');
      dialog.querySelectorAll('[data-resolution]').forEach(control=>control.addEventListener('click',()=>{
        const strategy=control.dataset.resolution;
        const field=name=>dialog.querySelector('[name="merge-'+name+'"]').value;
        const snapshot=strategy==='merge'?{title:field('title'),category:field('category'),body:field('body'),retired:false}:undefined;
        return writeAndTrack(()=>workspaceApi.contentBankConflict(id,{strategy,snapshot}),()=>{if(control.isConnected) dialog.close();});
      }));
    },
    'bank-remove-card':id=>{
      const card=cardById(id);
      const detail=dialog.querySelector('.bank-card-detail');
      if (!card||!confirm('Remove this material from the content bank?')) return;
      return writeAndTrack(()=>workspaceApi.contentBank({action:'remove-card',scope,id,expected_revision:card.sync?.revision}),()=>{
        if (detail?.isConnected) dialog.close();
      });
    },
  },forms:{
    'content-bank-thread-form':(form,fields)=>runWrite(()=>workspaceApi.contentBank({action:'add-thread',
      title:fields.get('title').trim(),parent:fields.get('parent'),scope:fields.get('scope'),
      icon:fields.get('icon'),tone:fields.get('tone')}),()=>dialog.close(),form),
    'content-bank-workflow-form':(form,fields)=>runWrite(()=>workspaceApi.contentBank({
      action:fields.get('source')+'-to-workflow',scope,id:fields.get('id'),project:fields.get('project'),
      owner:fields.get('owner'),after:fields.get('after')
    }),result=>openIdeaTask({...result,workflow:true}),form),
    'content-bank-project-form':(form,fields)=>runWrite(()=>workspaceApi.contentBank({action:'add-to-project',
      scope:fields.get('scope'),id:fields.get('id'),project:fields.get('project')}),result=>openIdeaTask(result),form),
    'content-bank-card-form':saveCard,
  }};
}
