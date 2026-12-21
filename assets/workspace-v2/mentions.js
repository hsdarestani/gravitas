import {validPhoto} from './member-profile.js';

export function mentionToken(text, caret) {
  const match=/(?:^|[^\p{L}\p{N}_@])@([\p{L}\p{N}_.-]*)$/u.exec(text.slice(0,caret));
  if (!match) return null;
  return {query:match[1].toLowerCase(),start:caret-match[1].length-1,end:caret};
}

function visibleMember(member, query) {
  return [member.name,member.handle,member.roleTitle,member.role,member.membership]
    .some(value=>String(value||'').toLowerCase().includes(query));
}

export function installMentions({members,candidates}) {
  const menu=document.createElement('div');
  menu.className='studio-mention-menu';
  menu.id='studio-mention-suggestions';
  menu.setAttribute('role','listbox');
  menu.setAttribute('aria-label','People to mention');
  let field=null, options=[], active=0, token=null, sequence=0;
  const selector='input[data-mentions],textarea[data-mentions]';

  function dismiss() {
    sequence++;
    menu.remove();
    field?.removeAttribute('aria-controls');
    field?.removeAttribute('aria-activedescendant');
    field?.removeAttribute('aria-expanded');
    field=null;
    options=[];
    token=null;
  }

  function showActive() {
    if (!field) return;
    for (const [index,option] of [...menu.children].entries()) {
      option.setAttribute('aria-selected',String(index===active));
    }
    const selected=menu.children[active];
    if (selected) {
      selected.scrollIntoView({block:'nearest'});
      field.setAttribute('aria-activedescendant',selected.id);
    }
  }

  function select(index) {
    const member=options[index];
    if (!field||!token||!member) return;
    const target=field;
    const {start,end}=token;
    dismiss();
    target.setRangeText('@'+member.handle+' ',start,end,'end');
    target.dispatchEvent(new Event('input',{bubbles:true}));
    target.focus({preventScroll:true});
  }

  function fill(choices) {
    if (!field?.isConnected) return dismiss();
    options=(choices||[]).filter(member=>member.handle&&visibleMember(member,token.query)).slice(0,8);
    if (!options.length) return dismiss();
    active=0;
    menu.replaceChildren(...options.map((member,index)=>{
      const option=document.createElement('div');
      option.id='studio-mention-option-'+index;
      option.dataset.mentionIndex=String(index);
      option.setAttribute('role','option');
      option.className='studio-mention-option';
      const avatar=document.createElement('span');
      avatar.className='studio-mention-avatar';
      const photo=validPhoto(member.photo) ? member.photo : '';
      if (photo) {
        const image=document.createElement('img');
        image.src=photo;
        image.alt='';
        avatar.append(image);
      } else {
        avatar.textContent=String(member.name||member.handle).trim().split(/\s+/).slice(0,2).map(part=>part[0]).join('').toUpperCase();
      }
      const label=document.createElement('span');
      const name=document.createElement('strong');
      name.textContent=member.name||member.handle;
      const role=document.createElement('small');
      role.textContent=[member.roleTitle||member.role,member.membership].filter(Boolean).join(' · ');
      label.append(name,role);
      const handle=document.createElement('small');
      handle.className='studio-mention-handle';
      handle.textContent='@'+member.handle;
      option.append(avatar,label,handle);
      return option;
    }));
    const anchor=field.parentElement;
    anchor.classList.add('studio-mention-anchor');
    anchor.append(menu);
    field.setAttribute('aria-autocomplete','list');
    field.setAttribute('aria-controls',menu.id);
    field.setAttribute('aria-expanded','true');
    showActive();
  }

  async function update(target) {
    if (!target.matches(selector)||target.disabled||target.readOnly) return;
    const next=mentionToken(target.value,target.selectionStart);
    const current=++sequence;
    if (!next) return dismiss();
    if (field!==target) {
      field?.removeAttribute('aria-controls');
      field?.removeAttribute('aria-activedescendant');
      field?.removeAttribute('aria-expanded');
      menu.remove();
    }
    field=target;
    token=next;
    try {
      const scoped=target.dataset.mentionScope;
      const choices=scoped ? await candidates(scoped) : members();
      if (sequence===current && document.activeElement===target) fill(choices);
    } catch {
      if (sequence===current) dismiss();
    }
  }

  menu.addEventListener('pointerdown',event=>event.preventDefault());
  menu.addEventListener('click',event=>{
    const option=event.target.closest('[data-mention-index]');
    if (option) select(Number(option.dataset.mentionIndex));
  });
  document.addEventListener('input',event=>{if (!event.isComposing) update(event.target);});
  document.addEventListener('compositionend',event=>update(event.target));
  document.addEventListener('focusout',event=>{if (event.target===field) dismiss();});
  document.addEventListener('keydown',event=>{
    if (event.target!==field||!options.length||event.isComposing) return;
    if (!['Escape','ArrowDown','ArrowUp','Enter','Tab'].includes(event.key)) return;
    event.preventDefault();
    event.stopPropagation();
    if (event.key==='Escape') return dismiss();
    if (event.key==='Enter'||event.key==='Tab') return select(active);
    active=(active+(event.key==='ArrowDown'?1:options.length-1))%options.length;
    showActive();
  },true);
}
