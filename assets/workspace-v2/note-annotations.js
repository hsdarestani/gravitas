const controls='button, a[href], input, select, textarea, summary, [role="button"], [role="tab"]';
const regions='[data-note-region], section[aria-label], [role="region"][aria-label]';
const validPoint=point=>Array.isArray(point)&&point.length===2&&point.every(value=>Number.isFinite(value)&&value>=0&&value<=1);
const validText=(value,max)=>typeof value==='string'&&value.length<=max;

export function validAnnotation(annotation) {
  if (!annotation||!['pin','markup'].includes(annotation.kind)||
      !validText(annotation.route,550)||!validText(annotation.surface,180)||
      !validText(annotation.label,120)) return false;
  const target=annotation.target;
  if (!target||!['root','explicit','id','action','name','region'].includes(target.kind)||
      !validText(target.key,180)||!validText(target.value,180)) return false;
  if (annotation.kind==='pin') return validPoint(annotation.point);
  return Array.isArray(annotation.strokes)&&annotation.strokes.length>0&&annotation.strokes.length<=8&&
    annotation.strokes.every(stroke=>Array.isArray(stroke)&&stroke.length>=2&&stroke.length<=350&&stroke.every(validPoint));
}

const compact=value=>String(value||'').replace(/\s+/g,' ').trim();
function labelFor(element) {
  return compact(element.getAttribute('data-note-label')||element.getAttribute('aria-label')||
    element.getAttribute('title')||element.labels?.[0]?.textContent||
    element.querySelector('h2,h3,legend')?.textContent||element.textContent).slice(0,120);
}
function describe(element,root) {
  if (element===root) return {kind:'root',key:'',value:''};
  if (element.dataset.noteTarget||element.dataset.noteRegion) {
    return {kind:'explicit',key:element.dataset.noteTarget||element.dataset.noteRegion,value:''};
  }
  if (element.id) return {kind:'id',key:element.id,value:''};
  if (element.dataset.action) return {kind:'action',key:element.dataset.action,value:element.dataset.value||''};
  if (element.name) return {kind:'name',key:element.name,value:element.form?.getAttribute('id')||''};
  if (element.getAttribute('aria-label')) return {kind:'region',key:element.getAttribute('aria-label'),value:element.tagName};
  return {kind:'root',key:'',value:''};
}
function findTarget(root,target) {
  if (target.kind==='root') return root;
  const candidates={
    explicit:'[data-note-target], [data-note-region]',id:'[id]',action:'[data-action]',
    name:'[name]',region:'[aria-label]',
  }[target.kind];
  if (!candidates) return null;
  return [...root.querySelectorAll(candidates)].find(element=>{
    const found=describe(element,root);
    return found.kind===target.kind&&found.key===target.key&&found.value===target.value&&element.getClientRects().length;
  });
}
function clamp(value) {return Math.max(0,Math.min(1,value));}
function normalPoint(rect,x,y) {
  return [clamp((x-rect.left)/rect.width),clamp((y-rect.top)/rect.height)].map(value=>Math.round(value*10000)/10000);
}
function visibleAt(element,x,y,overlay,root) {
  if (x<0||y<0||x>=innerWidth||y>=innerHeight) return false;
  const hit=document.elementsFromPoint(x,y).find(node=>!overlay.contains(node));
  return Boolean(hit&&root.contains(hit)&&(element.contains(hit)||hit.contains(element)));
}

export function mountAnnotations({mount,panel,symbol,surface,onPlace,onSelect,onCancel}) {
  const overlay=document.createElement('div');
  overlay.className='studio-annotation-layer';
  overlay.hidden=true;
  overlay.innerHTML=`<canvas aria-hidden="true"></canvas><div class="studio-annotation-markers"></div>
    <div class="studio-annotation-input" aria-hidden="true" hidden></div>
    <div class="studio-annotation-outline" aria-hidden="true" hidden></div>
    <div class="studio-annotation-hud" hidden>
      <span class="studio-annotation-icon">${symbol('pin')}</span>
      <span><strong></strong><small></small></span>
      <button class="icon-btn" type="button" data-placement="undo" title="Undo stroke" aria-label="Undo stroke">${symbol('undo')}</button>
      <button class="btn ghost" type="button" data-placement="cancel">Cancel</button>
      <button class="btn primary" type="button" data-placement="done">Use markup</button>
    </div>`;
  mount.prepend(overlay);

  const canvas=overlay.querySelector('canvas');
  const painter=canvas.getContext('2d');
  const markers=overlay.querySelector('.studio-annotation-markers');
  const input=overlay.querySelector('.studio-annotation-input');
  const outline=overlay.querySelector('.studio-annotation-outline');
  const hud=overlay.querySelector('.studio-annotation-hud');
  const finishButton=hud.querySelector('[data-placement="done"]');
  const undoButton=hud.querySelector('[data-placement="undo"]');
  const cancelButton=hud.querySelector('[data-placement="cancel"]');

  let notes=[], draft=null, focused='', placing=null, activeSurface=null, drawing=null, strokePointer=null;
  let frame=0, observing=null, currentTarget=null, visible=false;
  const resize=new ResizeObserver(queue);
  const markerNodes=new Map();

  function queue() {
    if (!frame&&visible) frame=requestAnimationFrame(draw);
  }
  function active() {
    return surface();
  }
  function matching(annotation,location) {
    return location?.root&&annotation.route===location.route&&annotation.surface===location.key;
  }
  function locate(annotation,location) {
    if (!matching(annotation,location)) return null;
    const element=findTarget(location.root,annotation.target);
    if (!element) return null;
    const rect=element.getBoundingClientRect();
    if (!rect.width||!rect.height||rect.bottom<0||rect.top>innerHeight||rect.right<0||rect.left>innerWidth) return null;
    return {element,rect};
  }
  function path(rect,strokes,selected) {
    painter.strokeStyle=selected?'#f4cb80':'#ebae5a';
    painter.lineWidth=selected?4:3;
    painter.lineCap='round';
    painter.lineJoin='round';
    painter.shadowColor='#061622';
    painter.shadowBlur=4;
    for (const stroke of strokes) {
      painter.beginPath();
      for (const [index,[x,y]] of stroke.entries()) {
        painter[index?'lineTo':'moveTo'](rect.left+rect.width*x,rect.top+rect.height*y);
      }
      if (stroke.length>1) painter.stroke();
    }
    painter.shadowBlur=0;
  }
  function marker(id,x,y,label,kind,selected) {
    let element=markerNodes.get(id);
    if (!element) {
      element=document.createElement('button');
      element.type='button';
      element.className='studio-annotation-pin';
      element.dataset.annotationId=id;
      if (id==='draft') {
        element.disabled=true;
        element.tabIndex=-1;
      }
      markerNodes.set(id,element);
      markers.append(element);
    }
    const text=id==='draft'?'Draft annotation':kind==='pin'?'Open note pinned to '+label:'Open markup note on '+label;
    element.setAttribute('aria-label',text);
    element.title=text;
    element.hidden=false;
    element.classList.toggle('is-selected',selected);
    element.classList.toggle('is-markup',kind==='markup');
    if (element.dataset.iconKind!==kind) {
      element.innerHTML=symbol(kind==='pin'?'pin':'edit');
      element.dataset.iconKind=kind;
    }
    element.style.transform=`translate(${Math.round(x)}px,${Math.round(y)}px)`;
  }
  function draw() {
    frame=0;
    if (!visible) return;
    const location=active();
    if (placing&&(!matching(activeSurface,location)||activeSurface.root!==location.root)) end(true);
    if (observing!==location?.root) {
      resize.disconnect();
      observing=location?.root;
      if (observing) resize.observe(observing);
    }
    const width=innerWidth,height=innerHeight,pixel=Math.min(devicePixelRatio||1,2);
    if (canvas.width!==Math.round(width*pixel)||canvas.height!==Math.round(height*pixel)) {
      canvas.width=Math.round(width*pixel);
      canvas.height=Math.round(height*pixel);
    }
    painter.setTransform(pixel,0,0,pixel,0,0);
    painter.clearRect(0,0,width,height);
    for (const element of markerNodes.values()) element.hidden=true;
    const entries=[...notes,draft&&{id:'draft',annotation:draft}].filter(Boolean);
    const placed=entries.flatMap(entry=>{
      if (!entry.annotation) return [];
      const located=locate(entry.annotation,location);
      return located?[{...entry,...located}]:[];
    });
    const featured=placed.find(entry=>entry.id==='draft')||placed.find(entry=>String(entry.id)===focused)||placed[0];
    panel.dataset.annotationVisible=String(Boolean(featured));
    const point=featured?.annotation.kind==='pin'?featured.annotation.point:featured?.annotation.strokes[0][0];
    const right=featured&&featured.rect.left+featured.rect.width*point[0]>width*.62;
    if (featured&&width<=650) {
      const anchorY=featured.rect.top+featured.rect.height*point[1];
      const above=anchorY>height*.58;
      panel.dataset.annotationVertical=above?'top':'bottom';
      panel.style.setProperty('--annotation-mobile-space',Math.max(160,above?anchorY-58:height-anchorY-78)+'px');
    }
    panel.dataset.annotationEdge=right&&width>=950&&location.key==='page'?'left':'right';
    if (right&&location.key==='page') {
      const viewbar=location.root.querySelector('.project-viewbar');
      const bottom=viewbar?.getBoundingClientRect().bottom||0;
      const top=bottom>0&&bottom<height*.5?bottom+12:96;
      panel.style.setProperty('--annotation-dock-top',top+'px');
      panel.style.setProperty('--annotation-dock-left',Math.max(12,location.root.getBoundingClientRect().left+10)+'px');
    }
    for (const {id,annotation,element,rect} of placed) {
      const selected=id==='draft'||String(id)===focused;
      const [relativeX,relativeY]=annotation.kind==='pin'?annotation.point:annotation.strokes[0][0];
      const x=rect.left+rect.width*relativeX;
      const y=rect.top+rect.height*relativeY;
      if (annotation.kind==='markup') path(rect,annotation.strokes,selected);
      if (visibleAt(element,x,y,overlay,location.root)) marker(String(id),x,y,annotation.label,annotation.kind,selected);
    }
    if (drawing) {
      const located=locate(drawing,location);
      if (located) path(located.rect,drawing.strokes,true);
    }
    showOutline(currentTarget);
  }

  function setState(entries,pending,selected,isOpen) {
    notes=entries;
    draft=pending;
    focused=String(selected||'');
    visible=isOpen||Boolean(placing);
    overlay.hidden=!visible;
    for (const [id,element] of markerNodes) {
      if (id!=='draft'&&!notes.some(note=>String(note.id)===id)||id==='draft'&&!draft) {
        element.remove();
        markerNodes.delete(id);
      }
    }
    if (visible) queue();
    else {
      resize.disconnect();
      observing=null;
    }
  }
  function targetUnder(x,y) {
    const root=activeSurface?.root;
    if (!root) return null;
    return document.elementsFromPoint(x,y).find(element=>root.contains(element)&&!mount.contains(element))||null;
  }
  function pinTarget(from) {
    if (!from) return null;
    const root=activeSurface.root;
    const exact=from.closest('[data-note-target], '+controls);
    if (exact&&root.contains(exact)&&describe(exact,root).kind!=='root') return exact;
    const nearby=from.closest('[id], '+regions);
    return nearby&&root.contains(nearby)?nearby:root;
  }
  function markupTarget(from) {
    const root=activeSurface.root;
    const region=from.closest(regions);
    return region&&root.contains(region)?region:root;
  }
  function annotationFor(kind,element) {
    const {route,surface:key,root,label}=activeSurface;
    return {kind,route,surface:key,target:describe(element,root),label:element===root?label:labelFor(element)||label};
  }
  function showOutline(target) {
    outline.hidden=!placing||!target||!target.isConnected;
    if (outline.hidden) return;
    const {left,top,width,height}=target.getBoundingClientRect();
    Object.assign(outline.style,{left:left+'px',top:top+'px',width:width+'px',height:height+'px'});
  }
  function updateDrawingControls() {
    const hasStroke=Boolean(drawing?.strokes.some(stroke=>stroke.length>=2));
    finishButton.disabled=!hasStroke;
    undoButton.disabled=!hasStroke;
  }
  function start(kind) {
    const current=active();
    if (!current?.root) return false;
    placing=kind;
    activeSurface={...current,surface:current.key};
    visible=true;
    mount.classList.add('placing-annotation');
    panel.inert=true;
    overlay.hidden=false;
    overlay.dataset.mode=kind;
    input.hidden=false;
    currentTarget=null;
    drawing=null;
    strokePointer=null;
    hud.hidden=false;
    hud.querySelector('.studio-annotation-icon').innerHTML=symbol(kind==='pin'?'pin':'edit');
    hud.querySelector('strong').textContent=kind==='pin'?'Place a pin':'Draw markup';
    hud.querySelector('small').textContent=kind==='pin'?'Click the exact spot, or Tab to a control and press Enter.':'Drag to mark the page. You can add more than one stroke.';
    finishButton.hidden=kind!=='markup';
    undoButton.hidden=kind!=='markup';
    updateDrawingControls();
    cancelButton.focus({preventScroll:true});
    queue();
    return true;
  }
  function end(cancelled=false) {
    if (!placing) return;
    placing=null;
    activeSurface=null;
    currentTarget=null;
    drawing=null;
    strokePointer=null;
    mount.classList.remove('placing-annotation');
    panel.inert=false;
    delete overlay.dataset.mode;
    input.hidden=hud.hidden=outline.hidden=true;
    queue();
    if (cancelled) onCancel();
  }
  function place(annotation) {
    end();
    onPlace(annotation);
  }
  function placePin(target,x,y) {
    if (!target) return;
    const rect=target.getBoundingClientRect();
    if (rect.width&&rect.height) place({...annotationFor('pin',target),point:normalPoint(rect,x,y)});
  }
  input.addEventListener('pointermove',event=>{
    if (placing==='pin') {
      currentTarget=pinTarget(targetUnder(event.clientX,event.clientY));
      queue();
      return;
    }
    if (event.pointerId!==strokePointer||!drawing) return;
    const target=findTarget(activeSurface.root,drawing.target);
    if (!target) return;
    const stroke=drawing.strokes.at(-1);
    const point=normalPoint(target.getBoundingClientRect(),event.clientX,event.clientY);
    if (stroke.length<350&&point.join(',')!==stroke.at(-1).join(',')) {
      stroke.push(point);
      queue();
    }
  });
  input.addEventListener('click',event=>{
    event.preventDefault();
    event.stopPropagation();
    if (placing==='pin') placePin(pinTarget(targetUnder(event.clientX,event.clientY)),event.clientX,event.clientY);
  });
  input.addEventListener('pointerdown',event=>{
    if (placing!=='markup'||event.button!==0||strokePointer!==null||drawing?.strokes.length>=8) return;
    const under=targetUnder(event.clientX,event.clientY);
    if (!under) return;
    const target=drawing?findTarget(activeSurface.root,drawing.target):markupTarget(under);
    const rect=target?.getBoundingClientRect();
    if (!rect?.width||!rect.height||event.clientX<rect.left||event.clientX>rect.right||
        event.clientY<rect.top||event.clientY>rect.bottom) return;
    if (!drawing) drawing={...annotationFor('markup',target),strokes:[]};
    strokePointer=event.pointerId;
    drawing.strokes.push([normalPoint(rect,event.clientX,event.clientY)]);
    input.setPointerCapture(event.pointerId);
    event.preventDefault();
  });
  const finishStroke=event=>{
    if (event.pointerId!==strokePointer) return;
    if (event.type==='pointercancel'||drawing?.strokes.at(-1)?.length<2) drawing?.strokes.pop();
    strokePointer=null;
    if (!drawing?.strokes.length) drawing=null;
    updateDrawingControls();
    queue();
  };
  input.addEventListener('pointerup',finishStroke);
  input.addEventListener('pointercancel',finishStroke);
  input.addEventListener('lostpointercapture',finishStroke);
  hud.addEventListener('click',event=>{
    const action=event.target.closest('[data-placement]')?.dataset.placement;
    if (action==='cancel') end(true);
    if (action==='undo') {
      drawing?.strokes.pop();
      if (!drawing?.strokes.length) drawing=null;
      updateDrawingControls();
      queue();
    }
    if (action==='done'&&drawing&&strokePointer===null&&validAnnotation(drawing)) place(drawing);
  });
  document.addEventListener('keydown',event=>{
    if (!placing) return;
    if (event.key==='Escape') {
      event.preventDefault();
      event.stopImmediatePropagation();
      end(true);
    } else if (placing==='pin'&&(event.key==='Enter'||event.key===' ')&&activeSurface.root.contains(event.target)&&
        event.target.matches(controls)&&!mount.contains(event.target)) {
      const rect=event.target.getBoundingClientRect();
      event.preventDefault();
      event.stopImmediatePropagation();
      placePin(pinTarget(event.target),rect.left+rect.width/2,rect.top+rect.height/2);
    }
  },true);
  document.addEventListener('focusin',event=>{
    if (placing==='pin'&&activeSurface.root.contains(event.target)&&!mount.contains(event.target)) {
      currentTarget=pinTarget(event.target);
      queue();
    }
  });
  markers.addEventListener('click',event=>{
    const marker=event.target.closest('[data-annotation-id]');
    if (marker&&!placing&&marker.dataset.annotationId!=='draft') onSelect(marker.dataset.annotationId);
  });
  window.addEventListener('scroll',queue,{passive:true,capture:true});
  window.addEventListener('resize',queue,{passive:true});
  document.addEventListener('click',queue);

  function reveal(annotation) {
    const location=active();
    if (!matching(annotation,location)) return false;
    const element=findTarget(location.root,annotation.target);
    if (!element) return false;
    element.dataset.annotationReveal='';
    element.scrollIntoView({block:innerWidth<=650?'start':'nearest',inline:'nearest'});
    delete element.dataset.annotationReveal;
    queue();
    return true;
  }
  return {start,end,reveal,setState,refresh:queue};
}
