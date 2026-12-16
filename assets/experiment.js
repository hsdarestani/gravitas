import {incline} from './incline.js?v=1';

const registry=new Map([['inclined-plane', {title:'Inclined plane', ...incline}]]);
const slug=new URLSearchParams(location.search).get('lab') || 'inclined-plane';
const model=registry.get(slug);
const key='gq:experiment:1:'+slug;
const endpoint='/api/labs/'+slug+'/demonstration/';
async function load(settings){
  const query=settings?'?settings='+encodeURIComponent(JSON.stringify(settings)):'';
  const response=await fetch(endpoint+query,{signal:AbortSignal.timeout(8000)});
  if(response.status===404 && !settings) return null;
  if(!response.ok) throw Error('Lesson unavailable');
  const plan=await response.json();
  if(plan.slug!==slug || !plan.steps.length) throw Error('Unexpected lesson');
  return plan;
}

function teach(plan,checkpoint){
  const root=document.createElement('section');
  root.id='experiment';
  root.innerHTML=`<header><h1></h1><span class="phase"></span></header>
    <div class="lesson"><div class="scene"></div>
    <aside><strong><img alt="" src="/assets/pulsar-mark.svg" width="26"> Pulsar</strong>
    <p aria-live="polite"></p>
    <div class="toolbar"><button id="toggle"></button><button id="replay">Replay</button>
    <button id="explore">Explore</button><button id="voice">Audio off</button>
    <button id="ask">Ask Pulsar</button></div>
    <div class="trials"></div></aside></div>
    <div class="controls"></div><div class="manual" hidden>
    <button id="run">Run</button><button id="reset">Reset</button>
    <button id="guide">Teach with these settings</button><span role="status"></span></div>`;
  const q=x=>root.querySelector(x);
  q('h1').textContent=model.title;
  const draw=model.mount(q('.scene'),focus=>{
    if(!exploring) explore(false);
    state.focus=focus;
    refresh();
  });
  const main=document.querySelector('main');
  const catalog=document.getElementById('lab-experiences');
  main.replaceChildren(root);
  if(catalog) main.append(catalog);
  let state, saved, index=0, paused=false, exploring=false, done=false, trials=[];
  let elapsed=0, last=0, voice=false, speaking=false, token=0, request=0;
  const speech=window.speechSynthesis;
  q('#voice').hidden=!speech;
  const fields={};
  for(const [name,[label,min,max,step,unit]] of Object.entries(plan.controls)){
    const row=document.createElement('label');
    row.append(label);
    const value=document.createElement('output'), input=document.createElement('input');
    Object.assign(input,{type:'range',min,max,step});
    input.oninput=()=>{
      const next=input.valueAsNumber;
      if(!exploring) explore();
      state.settings[name]=next;
      model.adjust(state.settings,name);
      if(state.finished) reset();
      if(state.t) state.mixed=true;
      refresh();
    };
    fields[name]={value,input,unit};
    row.append(value,input);
    q('.controls').append(row);
  }
  function silence(){
    token++;
    if(speaking) speech.cancel();
    speaking=false;
  }
  function narrate(){
    silence();
    if(!voice || paused || exploring || done) return;
    const id=token, line=new SpeechSynthesisUtterance(q('p').textContent);
    line.lang='en-US';
    line.onend=()=>{if(token===id) speaking=false;};
    line.onerror=()=>{
      if(token!==id)return;
      speaking=voice=false;
      q('#voice').textContent='Retry audio';
    };
    speaking=true;
    speech.speak(line);
  }
  function persist(){
    try{
      if(done) sessionStorage.removeItem(key);
      else sessionStorage.setItem(key,JSON.stringify({origin:plan.settings,index,trials}));
    }catch{}
  }
  function reset(){
    Object.assign(state,{x:0,t:0,v:0,running:false,finished:false,mixed:false});
  }
  function validate(p){
    return Object.keys(fields).length===Object.keys(p).length && model.valid(p) &&
      Object.keys(fields).every(k=>Number.isFinite(p[k]) && p[k]>=plan.controls[k][1] && p[k]<=plan.controls[k][2]);
  }
  const commands=new Map([
    ['reset',reset],
    ['set',p=>{if(!validate(p))throw Error('Invalid settings');state.settings={...p};}],
    ['focus',({target})=>{if(!model.targets.includes(target))throw Error('Invalid focus');state.focus=target;}],
    ['run',()=>state.running=true],['pause',()=>state.running=false],
    ['compare',()=>state.compare=true]
  ]);
  function enter(i){
    request++;
    index=i;
    paused=exploring=done=false;
    state={};
    elapsed=0;
    let revision=plan.steps.slice(0,i).reduce((n,step)=>n+step.commands.length,0);
    for(const envelope of plan.steps[i].commands){
      const {command,arguments:args,command_id,lab_id,session_id,expected_state_revision}=envelope;
      if(lab_id!==slug || session_id!==plan.session || expected_state_revision!==revision ||
         !plan.capabilities.includes(command) || !commands.has(command)) throw Error('Invalid command');
      commands.get(command)(args);
      state.revision=++revision;
      state.lastCommand=command_id;
    }
    refresh();
    narrate();
  }
  function refresh(){
    request++;
    q('.manual span').textContent='';
    q('.phase').textContent=exploring?'Exploration':done?'Lesson complete':(paused?'Paused':'Guided')+' · '+(index+1)+' / '+plan.steps.length;
    q('p').textContent=exploring?model.explain(state):plan.steps[index].caption;
    q('#toggle').textContent=exploring?'Return to lesson':paused?'Resume':'Pause';
    q('#toggle').hidden=done&&!exploring;
    q('#explore').hidden=exploring;
    q('.manual').hidden=!exploring;
    q('#run').textContent=state.running?'Pause':state.finished?'Run again':'Run';
    for(const [k,f] of Object.entries(fields)){
      f.input.value=state.settings[k];
      f.value.textContent=state.settings[k]+' '+f.unit;
    }
    q('.trials').replaceChildren();
    if(state.compare||exploring){
      for(const row of trials.filter(t=>exploring||t.guided).slice(-3)){
        const line=document.createElement('div');
        line.textContent=model.summary(row);
        q('.trials').append(line);
      }
    }
    draw(state);
    persist();
  }
  function explore(rewind=true){
    silence();
    saved={state,paused};
    state=structuredClone(state);
    if(rewind && state.finished) reset();
    state.running=false;
    exploring=true;
    refresh();
  }
  function interrupt(){
    if(exploring) state.running=false;
    else if(!done) paused=true;
    silence();
    refresh();
  }
  window.GraviLabSession={interrupt,snapshot:()=>({
    slug,index,exploring,origin:plan.settings,settings:state.settings,focus:state.focus,
    revision:state.revision, completed:done, running:state.running&&!paused,
    x:state.x,t:state.t,v:state.v,trials:trials.map(row=>row.settings)
  })};
  q('#toggle').onclick=()=>{
    if(exploring){
      exploring=false;
      ({state,paused}=saved);
    }else paused=!paused;
    refresh();
    narrate();
  };
  q('#replay').onclick=()=>{trials=[];enter(0);};
  q('#ask').onclick=()=>window.GravitasChat.open();
  q('#voice').onclick=()=>{
    voice=!voice;
    q('#voice').textContent=voice?'Audio on':'Audio off';
    narrate();
  };
  q('#explore').onclick=explore;
  q('#reset').onclick=()=>{reset();refresh();};
  q('#run').onclick=()=>{
    if(state.finished) reset();
    state.running=!state.running;
    refresh();
  };
  q('#guide').onclick=async()=>{
    state.running=false;
    refresh();
    const id=++request;
    q('.manual span').textContent='Preparing lesson…';
    try{
      const updated=await load(state.settings);
      if(id!==request) return;
      plan=updated;
      trials=[];
      enter(0);
    }catch{
      if(id===request) q('.manual span').textContent='Lesson unavailable. Try again.';
    }
  };
  function frame(now){
    const dt=Math.min(.1,(now-last)/1000);
    last=now;
    if(!document.hidden && (exploring||(!paused&&!done))){
      if(!exploring) elapsed+=dt;
      if(state.running){
        const event=model.advance(state,dt*(exploring?1:.6));
        if(event || (!exploring && state.t>=7)){
          state.running=false;
          state.finished=!!event;
          if(event && !state.mixed){
            state.guided=!exploring;
            trials.push(structuredClone(state));
            trials=trials.slice(-6);
          }
          refresh();
        }else draw(state);
      }
      const duration=Math.max(5,plan.steps[index].caption.split(/\s+/).length*.39);
      if(!exploring&&!state.running&&elapsed>=duration&&(!speaking||elapsed>duration+15)){
        if(index+1<plan.steps.length) enter(index+1);
        else {done=true;silence();refresh();}
      }
    }
    requestAnimationFrame(frame);
  }
  document.addEventListener('visibilitychange',()=>{
    if(document.hidden) silence();
    else narrate();
  });
  if(checkpoint && Number.isInteger(checkpoint.index)&&plan.steps[checkpoint.index] &&
     Array.isArray(checkpoint.trials)&&checkpoint.trials.every(row=>row && validate(row.settings)&&Number.isFinite(row.t))){
    index=checkpoint.index;
    trials=checkpoint.trials.slice(-6);
  }
  enter(index);
  requestAnimationFrame(frame);
}

if(model){
  document.documentElement.classList.add('loading-lesson');
  let checkpoint;
  try{checkpoint=JSON.parse(sessionStorage.getItem(key));}catch{}
  load(checkpoint?.origin).catch(error=>{
    if(checkpoint){checkpoint=null;return load();}
    throw error;
  }).then(plan=>plan && teach(plan,checkpoint)).finally(()=>{
    document.documentElement.classList.remove('loading-lesson');
  }).catch(()=>{
    const retry=document.createElement('a');
    retry.className='g-btn g-btn--primary';
    retry.textContent='Retry guided Lab';
    retry.href=location.href;
    document.querySelector('main').prepend(retry);
  });
}
