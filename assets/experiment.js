import {incline,forces} from './incline.js?v=20261220a';

// Run each registered step against a fresh state. Do not display or narrate a
// caption until every command has produced its own matching execution receipt.
export function executeStep(plan,index,slug = "inclined-plane"){
  const model = slug === "inclined-plane" ? incline : null;
  const state={};
  let revision=plan.steps.slice(0,index).reduce((n,s)=>n+s.commands.length,0);
  const receipts=[];
  const commands={
    reset:()=>Object.assign(state,{x:0,t:0,v:0,running:false,finished:false}),
    set:p=>{
      if(!model.valid(p)||Object.keys(p).length!==Object.keys(plan.controls).length||
        !Object.entries(plan.controls).every(([k,[,lo,hi]])=>Number.isFinite(p[k])&&p[k]>=lo&&p[k]<=hi)) throw Error('Invalid settings');
      state.settings={...p};
    },
    focus:({target})=>{
      if(!model.targets.includes(target))throw Error('Invalid focus');
      state.focus=target;
    },
    run:()=>state.running=true,pause:()=>state.running=false,compare:()=>state.compare=true
  };
  const batch=plan.steps[index].commands;
  const order=['reset','set','focus',batch[3]?.command,'compare'];
  if(![4,5].includes(batch.length)||!['run','pause'].includes(order[3]))throw Error('Incomplete step');
  for(const [i,envelope] of batch.entries()){
    const {command,arguments:args,command_id,lab_id,session_id,expected_state_revision}=envelope;
    if(lab_id!==slug || !session_id || session_id!==plan.session || expected_state_revision!==revision ||
       command!==order[i] || !plan.capabilities.includes(command) || !/^[a-f0-9]{32}$/.test(command_id) ||
       receipts.some(r=>r.command_id===command_id) || !args || typeof args!=='object' ||
       (command!=='set' && Object.keys(args).length!==(command==='focus'?1:0))) throw Error('Invalid command');
    commands[command](args);
    state.revision=++revision;
    receipts.push({command_id,lab_id,session_id,previous_state_revision:revision-1,state_revision:revision,
      status:'succeeded',observed_state:structuredClone(state)});
  }
  return {state,receipts};
}

export function mountExperiment(pageLife) {
  const { fetch, requestAnimationFrame } = pageLife || globalThis;
  const listen = pageLife?.listen || ((target, ...args) => target.addEventListener(...args));
const slug=new URLSearchParams(location.search).get('lab') || 'inclined-plane';
const model=slug==='inclined-plane'?incline:null;
const key='gq:experiment:2:'+slug;
async function load(settings){
  const query=settings?'?settings='+encodeURIComponent(JSON.stringify(settings)):'';
  const response=await fetch('/api/labs/'+slug+'/demonstration/'+query,{cache:'no-store',signal:AbortSignal.timeout(8000)});
  if(!response.ok) throw Error('Lesson unavailable');
  const plan=await response.json();
  if(plan.slug!==slug || !plan.steps.length) throw Error('Unexpected lesson');
  return plan;
}

function teach(plan,checkpoint){
  const root=document.createElement('section');
  root.id='experiment';
  root.innerHTML=`
    <div class="lab-title"><div><div class="g-eyebrow">Lab · Mechanics</div><h1>Inclined plane</h1></div>
    <button id="explore">Explore freely</button></div>
    <div class="lesson"><div class="scene"></div>
    <aside aria-label="Pulsar"><div class="guide-head"><img alt="" src="/assets/pulsar-mark.svg" width="30" height="30"><strong>Pulsar</strong><span class="phase"></span></div>
    <progress aria-label="Lesson progress"></progress>
    <p class="caption" aria-live="polite"></p>
    <div class="predict"><button data-pick="held">Stays still</button><button data-pick="finish">Slides</button></div>
    <div class="result" role="status"></div>
    <div class="toolbar"><button id="toggle"></button><button id="next">Next</button><button id="replay">Replay</button>
    <button id="voice" aria-pressed="false">Audio off</button></div>
    <div class="manual" hidden><button id="run">Run</button><button id="reset">Reset</button><button id="guide">Guide me</button></div>
    <div class="questions"></div></aside></div>
    <div class="controls"></div>
    <details class="record"><summary>Trial log <span></span></summary><ol></ol></details>
    <details><summary>How the model works</summary>
    <p>A rigid block starts from rest on a straight 6 m ramp in uniform gravity. Weight is mg. The dashed arrows split it into mg sin θ down the slope and mg cos θ into the surface. The normal force N balances the inward component. The components replace weight in the calculation. Adding them to weight would count it twice.</p>
    <p>Static friction balances the downhill pull up to μs N. Above that limit, sliding friction is μk N and acceleration is g(sin θ − μk cos θ). The controls keep μk ≤ μs. Changing a setting resets the block so each trial has constant conditions.</p>
    <p>The clock and speed stop updating at the finish line. The display records crossing speed. Arrow lengths are relative to weight. No air drag, rolling, bounce or changing surfaces are modeled.</p></details>`;
  const q=x=>root.querySelector(x);
  const chat=document.querySelector('.gchat');
  if(!chat || !window.GravitasChat) throw Error('Pulsar unavailable');
  let state,saved,index=0,paused=false,exploring=false,done=false,trials=[],receipts=[],prediction='',feedback='';
  let elapsed=0,last=0,voice=false,speaking=false,token=0,request=0;
  const speech=window.speechSynthesis;
  q('#voice').hidden=!speech;
  const draw=model.mount(q('.scene'),focus=>{
    if(!exploring) explore();
    state.focus=state.focus===focus?'block':focus;
    refresh();
  });
  const fields={};
  for(const [name,[label,min,max,step,unit]] of Object.entries(plan.controls)){
    const row=document.createElement('label');
    const value=document.createElement('output'),input=document.createElement('input');
    Object.assign(input,{type:'range',min,max,step});
    input.setAttribute('aria-label',label);
    input.oninput=()=>{
      const next=input.valueAsNumber;
      if(!exploring) explore();
      state.settings[name]=next;
      model.adjust(state.settings,name);
      reset();
      refresh();
    };
    fields[name]={value,input,unit};
    row.append(label,value,input);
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
    const id=token, line=new SpeechSynthesisUtterance(q('.caption').textContent);
    line.lang='en-US';
    line.onend=()=>{if(token===id) speaking=false;};
    line.onerror=()=>{
      if(token!==id)return;
      speaking=voice=false;
      q('#voice').textContent='Retry audio';
      q('#voice').setAttribute('aria-pressed','false');
    };
    speaking=true;
    speech.speak(line);
  }
  function reset(){
    Object.assign(state,{x:0,t:0,v:0,running:false,finished:false});
    prediction=feedback='';
  }
  function enter(i){
    const step=executeStep(plan,i);
    ({state,receipts}=step);
    index=i;
    paused=exploring=done=false;
    elapsed=0;
    if(i===0) prediction=feedback='';
    refresh();
    narrate();
  }
  function refresh(){
    request++;
    q('.phase').textContent=exploring?'Free trial':done?'Complete':(paused?'Paused · ':'Step ')+(index+1)+' / '+plan.steps.length;
    q('progress').max=plan.steps.length;
    q('progress').value=index+1;
    q('progress').hidden=exploring;
    q('.caption').textContent=exploring?model.explain(state):plan.steps[index].caption;
    q('.predict').hidden=exploring?(state.running||state.finished||state.t>0):index!==0;
    for(const b of root.querySelectorAll('[data-pick]')) b.setAttribute('aria-pressed',String(prediction===b.dataset.pick));
    q('.result').textContent=feedback;
    q('#toggle').textContent=paused?'Resume':'Pause';
    q('#toggle').hidden=q('#next').hidden=exploring||done;
    q('#next').disabled=state.running;
    q('#next').textContent=index+1===plan.steps.length?'Finish':'Next';
    q('#explore').textContent=exploring?'Back to lesson':'Explore freely';
    q('.manual').hidden=!exploring;
    q('#run').textContent=state.running?'Pause':state.finished?'Run again':state.t?'Resume':'Run trial';
    for(const [k,f] of Object.entries(fields)){
      f.input.value=state.settings[k];
      f.value.textContent=state.settings[k]+' '+f.unit;
      f.input.setAttribute('aria-valuetext',f.value.textContent);
    }
    q('.record span').textContent='('+trials.length+')';
    q('ol').replaceChildren();
    for(const row of trials){
      const line=document.createElement('li');
      line.textContent=model.summary(row);
      q('ol').append(line);
    }
    if(!trials.length) q('ol').textContent='Run a trial, change one setting and repeat to compare.';
    draw({...state,paused});
    try{
      if(done) sessionStorage.removeItem(key);
      else sessionStorage.setItem(key,JSON.stringify({origin:plan.settings,index,trials}));
    }catch{}
  }
  function explore(){
    silence();
    saved={state,paused,prediction,feedback};
    state=structuredClone(state);
    paused=false;
    exploring=true;
    reset();
    refresh();
  }
  function interrupt(){
    if(exploring) state.running=false;
    else if(!done) paused=true;
    silence();
    refresh();
  }
  function advanceLesson(){
    if(index+1<plan.steps.length) enter(index+1);
    else {done=true;silence();refresh();}
  }
  window.GraviLabSession={interrupt,snapshot:()=>structuredClone({
    slug,index,exploring,origin:plan.settings,settings:state.settings,focus:state.focus,
    revision:state.revision, completed:done, running:state.running&&!paused,
    x:state.x,t:state.t,v:state.v,trials:trials.map(row=>row.settings),
    session:plan.session,receipts,prediction
  })};
  q('#toggle').onclick=()=>{paused=!paused;refresh();narrate();};
  q('#next').onclick=advanceLesson;
  q('#replay').onclick=()=>{trials=[];enter(0);};
  q('#voice').onclick=()=>{
    voice=!voice;
    q('#voice').textContent=voice?'Audio on':'Audio off';
    q('#voice').setAttribute('aria-pressed',String(voice));
    narrate();
  };
  q('#explore').onclick=()=>{
    if(!exploring) return explore();
    exploring=false;
    ({state,paused,prediction,feedback}=saved);
    refresh();narrate();
  };
  for(const b of root.querySelectorAll('[data-pick]')) b.onclick=()=>{
    prediction=b.dataset.pick;
    feedback='Prediction saved. Compare it with the first measurement.';
    refresh();
  };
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
    q('.result').textContent='Preparing lesson…';
    try{
      const updated=await load(state.settings);
      if(id!==request) return;
      executeStep(updated,0);
      plan=updated;
      trials=[];
      enter(0);
    }catch{
      if(id===request) q('.result').textContent='Lesson unavailable. Try again.';
    }
  };
  function frame(now){
    const dt=Math.min(.1,(now-last)/1000);
    last=now;
    if(!document.hidden && !paused && (exploring||!done)){
      if(!exploring) elapsed+=dt;
      if(state.running){
        const event=model.advance(state,dt*(exploring?1:.6));
        if(event){
          state.running=false;
          state.finished=true;
          const before=trials.at(-1);
          trials.push(structuredClone(state));
          trials=trials.slice(-12);
          const f=forces(state.settings,state.v);
          feedback=(prediction?(prediction===event?'Your prediction matched. ':'The result differed. '):'')+
            (event==='held'?'At rest. The pull stays within the static limit.':`6 m in ${state.t.toFixed(2)} s at ${state.v.toFixed(2)} m/s.`);
          if(exploring&&before){
            const changed=Object.keys(fields).filter(k=>state.settings[k]!==before.settings[k]);
            feedback+=changed.length===1?` Change in acceleration: ${(f.a-forces(before.settings,before.v).a).toFixed(2)} m/s². Why?`:
              ' Change one setting for a controlled comparison.';
          }
          prediction='';
          refresh();
        }else draw(state);
      }
      const duration=Math.max(7,plan.steps[index].caption.split(/\s+/).length*.43);
      if(!exploring&&!state.running&&elapsed>=duration&&(!speaking||elapsed>duration+15)){
        feedback='';
        advanceLesson();
      }
    }
    requestAnimationFrame(frame);
  }
  listen(document, 'visibilitychange',()=>document.hidden?silence():narrate());
  if(checkpoint && Number.isInteger(checkpoint.index)&&plan.steps[checkpoint.index] &&
     Array.isArray(checkpoint.trials)&&checkpoint.trials.every(row=>row?.settings&&Object.keys(fields).every(k=>Number.isFinite(row.settings[k]))&&Number.isFinite(row.t))){
    index=checkpoint.index;
    trials=checkpoint.trials.slice(-12);
  }
  enter(index);
  const main=document.querySelector('main');
  const catalog=document.getElementById('lab-experiences');
  main.replaceChildren(root);
  if(catalog) main.append(catalog);
  const origin = chat.parentNode;
  pageLife?.cleanup(() => {
    silence();
    origin.append(chat);
    window.GravitasChat.configure({openers:null, placeholder:null, greeting:null});
    delete window.GraviLabSession;
  });
  q('.questions').append(chat);
  window.GravitasChat.configure({openers:[],placeholder:'Ask about this trial…',greeting:'What would you like to investigate?'});
  listen(chat.querySelector('textarea'), 'focus',interrupt);
  requestAnimationFrame(frame);
}

if(model){

  let checkpoint;
  try{checkpoint=JSON.parse(sessionStorage.getItem(key));}catch{}
  load(checkpoint?.origin).catch(error=>{
    if(checkpoint){checkpoint=null;return load();}
    throw error;
  }).then(plan=>{ if (!pageLife?.signal.aborted) teach(plan,checkpoint); }).catch(()=>{
    if (pageLife?.signal.aborted) return;
    const retry=document.createElement('a');
    retry.className='g-btn g-btn--primary';
    retry.textContent='Retry guided Lab';
    retry.href=location.href;
    document.querySelector('main').prepend(retry);
  });
}
}

if (!globalThis.GQPages) mountExperiment();
else globalThis.GQPages.define("experiment", mountExperiment);
