const length = 6;
const names = {weight:'Weight', normal:'Normal', inward:'Into slope', parallel:'Downhill', friction:'Friction'};
const fmt = x => x.toFixed(2);

export function forces(p,v) {
  const theta = p.angle*Math.PI/180, weight=p.mass*p.gravity;
  const normal=weight*Math.cos(theta), parallel=weight*Math.sin(theta);
  const held=!v && parallel<=normal*p.static+1e-10;
  const friction=held ? parallel : normal*p.kinetic;
  return {weight,normal,inward:normal,parallel,friction,held,a:(parallel-friction)/p.mass,theta};
}

// Exact constant-acceleration segments. End at the first event inside a frame.
export function advance(s,dt) {
  const {held,a}=forces(s.settings,s.v);
  if (held) return 'held';
  const stop=a<0 ? -s.v/a : Infinity;
  const delta=s.v*s.v+2*a*(length-s.x);
  const finish=delta>=0 ? 2*(length-s.x)/(s.v+Math.sqrt(delta)) : Infinity;
  const h=Math.min(stop,finish,dt);
  s.x+=s.v*h+a*h*h/2;
  s.t+=h;
  s.v=Math.max(0,s.v+a*h);
  if (h===finish) {s.x=length;return 'finish';}
  if (h===stop) {s.v=0;return 'held';}
}

// The scale changes with the tilt to keep the six metre track in frame.
// All vectors in one frame share one newton-to-pixel scale.
export function mount(root, select) {
  const ticks=Array.from({length:61},(_,i)=>`<path vector-effect="non-scaling-stroke" d="M${i/10} 0v${i%10?5:12}"/>`).join('');
  root.innerHTML=`
    <div class="readout"><span></span><span>6 m track</span></div>
    <svg role="img" aria-label="Inclined plane and forces. Select a force below to isolate it." viewBox="0 0 720 380">
    <defs>
      <pattern id="grid" width="32" height="32" patternUnits="userSpaceOnUse"><path d="M32 0H0V32" fill="none" stroke="currentColor" opacity=".09"/></pattern>
      <linearGradient id="glass" x2="0" y2="1"><stop stop-color="var(--g-accent)" stop-opacity=".28"/><stop offset="1" stop-color="var(--g-accent)" stop-opacity=".03"/></linearGradient>
      <linearGradient id="ceramic" x2=".32" y2="1"><stop stop-color="var(--g-white-tint)"/><stop offset="1" stop-color="var(--g-sisal)"/></linearGradient>
    </defs>
    <rect width="720" height="380" fill="url(#grid)"/>
    <path d="M42 282H678" stroke="currentColor" opacity=".4"/>
    <path id="ramp" fill="url(#glass)" stroke="var(--g-accent)" stroke-width="1.5"/>
    <path id="arc" fill="none" stroke="currentColor" stroke-width="2"/>
    <text id="angle" fill="currentColor" font-size="24"></text>
    <g id="rail"><path id="track" stroke="currentColor" stroke-width="3"/><g id="ticks" stroke="currentColor" opacity=".7">${ticks}</g>
    <path id="trail" stroke="var(--g-accent)" stroke-width="6" stroke-linecap="round"/></g>
    <g id="body"><rect x="-29" y="-19" width="58" height="38" rx="6" fill="url(#ceramic)" stroke="var(--g-cosmos-300)" stroke-width="2"/>
    <path d="M-21 -12h42" stroke="white" opacity=".7" stroke-width="3"/></g>
    <g id="arrows"></g><circle id="origin" r="4" fill="var(--g-cosmos-900)" stroke="var(--g-white-tint)"/>
    </svg>
    <div class="meters">${['Distance','Speed','Acceleration','Time'].map(k=>`<div>${k}<b></b></div>`).join('')}</div>
    <div class="vectors" role="group" aria-label="Inspect forces in newtons"></div>`;
  const q=x=>root.querySelector(x);
  const vectors=Object.keys(names).map(key=>{
    const g=document.createElementNS('http://www.w3.org/2000/svg','g');
    const component=['parallel','inward'].includes(key);
    g.innerHTML='<path stroke="currentColor" stroke-width="4"/><path fill="currentColor" d="M0 0L-13 -6V6Z"/>';
    if(component) g.firstChild.setAttribute('stroke-dasharray','6 4');
    const button=document.createElement('button');
    g.style.color=button.style.color=key==='weight'?'var(--g-text)':component?'var(--g-accent)':'var(--g-text-muted)';
    button.innerHTML=names[key]+'<b></b>';
    g.onclick=button.onclick=()=>select(key);
    q('#arrows').append(g);
    q('.vectors').append(button);
    return {key,g,button};
  });
  const meters=[...root.querySelectorAll('.meters b')];
  return s=>{
    const p=s.settings,f=forces(p,s.v),c=Math.cos(f.theta),d=Math.sin(f.theta);
    const span=Math.min(490,166/Math.max(.01,d));
    const x=360-span*c/2,y=282-span*d,end=x+span*c;
    const bx=x+c*span*s.x/length+19*d, by=y+d*span*s.x/length-19*c;
    const attr=(id,k,v)=>q(id).setAttribute(k,v);
    attr('#ramp','d',`M${x} ${y}L${end} 282H${x}Z`);
    attr('#rail','transform',`translate(${x} ${y}) rotate(${p.angle})`);
    attr('#track','d',`M-30 0H${span+30}`);
    attr('#ticks','transform',`scale(${span/length} 1)`);
    attr('#trail','d',`M0 0H${span*s.x/length}`);
    attr('#arc','d',`M${end-70} 282A70 70 0 0 1 ${end-70*c} ${282-70*d}`);
    attr('#angle','x',end-99);attr('#angle','y',320);
    q('#angle').textContent=p.angle+'°';
    attr('#body','transform',`translate(${bx} ${by}) rotate(${p.angle})`);
    attr('#origin','cx',bx);attr('#origin','cy',by);
    const angle={weight:90,normal:p.angle-90,inward:p.angle+90,parallel:p.angle,friction:p.angle+180};
    for(const {key,g,button} of vectors){
      const on=s.focus===key, size=86*f[key]/f.weight;
      g.style.display=size<.01?'none':'';
      g.setAttribute('transform',`translate(${bx} ${by}) rotate(${angle[key]})`);
      g.firstChild.setAttribute('d',`M0 0H${size}`);
      g.lastChild.setAttribute('transform',`translate(${size} 0) scale(${Math.min(1,size/15)})`);
      g.style.opacity=on||s.focus==='block'||(s.focus==='normal'&&key==='inward')?1:.2;
      button.setAttribute('aria-pressed',String(on));
      button.lastChild.textContent=fmt(f[key])+' N';
    }
    q('.readout span').textContent=s.x>=length?'Finish line':s.v?(s.running&&!s.paused?'Sliding':'Paused'):s.finished?'At rest':'Ready';
    [s.x,s.v,f.a,s.t].forEach((v,i)=>meters[i].textContent=fmt(v)+[' m',' m/s',' m/s²',' s'][i]);
  };
}

export const incline={
  mount, advance, targets:['block',...Object.keys(names)],
  valid:p=>p.kinetic<=p.static,
  adjust(p,key){
    if(key==='kinetic') p.static=Math.max(p.static,p.kinetic);
    else p.kinetic=Math.min(p.static,p.kinetic);
  },
  summary(s){
    const p=s.settings;
    return `${p.angle}° · ${p.mass} kg · g ${p.gravity} · μs ${p.static} · μk ${p.kinetic}  /  ${s.x===length?fmt(s.t)+' s':'At rest'} · ${fmt(forces(p,s.v).a)} m/s²`;
  },
  explain(s){
    const f=forces(s.settings,s.v), cap=f.normal*s.settings.static;
    const focus=names[s.focus];
    return (focus?focus+' = '+fmt(f[s.focus])+' N. ':'')+
      (f.held?`Static friction supplies ${fmt(f.parallel)} N of its ${fmt(cap)} N limit. What angle would start a slide?`:
      `Downhill pull is ${fmt(f.parallel)} N. Subtract ${fmt(f.friction)} N of sliding friction and divide by ${s.settings.mass} kg to get ${fmt(f.a)} m/s².`);
  }
};
