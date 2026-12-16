const length = 6;
const names = {weight:'Weight', normal:'Normal', inward:'Into slope', parallel:'Downhill', friction:'Friction'};
const colors = ['#ffc477','#80dfd3','#b7abfb','#86cbff','#ff948a'];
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
  if (held) { s.t+=dt; return 'held'; }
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

export function mount(root,select) {
  root.innerHTML=`<svg role="img" aria-label="Block and force diagram on a six metre incline" viewBox="0 0 720 410">
    <defs><pattern id="grid" width="32" height="32" patternUnits="userSpaceOnUse"><path d="M32 0H0V32" fill="none" stroke="#ffffff13"/></pattern></defs>
    <rect width="720" height="410" fill="url(#grid)"/>
    <path id="ramp" fill="#32628355" stroke="#bdd5e2" stroke-width="2"/>
    <g id="body"><rect x="-27" y="-19" width="54" height="38" rx="6" fill="#f1efec" stroke="#80dfd3"/>
    <circle r="4" fill="#003049"/></g>
    <g id="arrows"></g><text x="24" y="36" fill="#e0eaf0" font-size="21"></text>
  </svg><div class="vectors"></div><div class="meters"></div>`;
  const q=x=>root.querySelector(x);
  const arrows=Object.keys(names).map((key,i)=>{
    const g=document.createElementNS('http://www.w3.org/2000/svg','g');
    g.innerHTML=`<path stroke="${colors[i]}" stroke-width="4"/><path fill="${colors[i]}" d="M0 0L-12 -7V7Z"/>`;
    g.style.cursor='pointer';
    g.onclick=()=>select(key);
    q('#arrows').append(g);
    const button=document.createElement('button');
    button.style.color=colors[i];
    button.onclick=()=>select(key);
    q('.vectors').append(button);
    return {key,g,button};
  });
  const body=q('#body'),ramp=q('#ramp'),label=q('text'),meters=q('.meters');
  return s=>{
    const p=s.settings,f=forces(p,s.v),c=Math.cos(f.theta),d=Math.sin(f.theta);
    const span=Math.min(490,199/Math.max(.01,d));
    const x=360-span*c/2,y=304-span*d;
    const bx=x+c*span*s.x/length+19*d, by=y+d*span*s.x/length-19*c;
    ramp.setAttribute('d',`M${x-32*c} ${y-32*d}L${x+span*c+32*c} ${304+32*d}H${x-32*c}Z`);
    body.setAttribute('transform',`translate(${bx} ${by}) rotate(${p.angle})`);
    body.firstChild.setAttribute('stroke-width',s.focus==='block'?5:1);
    const angle={weight:90,normal:p.angle-90,inward:p.angle+90,parallel:p.angle,friction:p.angle+180};
    for(const {key,g,button} of arrows){
      const on=s.focus===key, size=83*f[key]/f.weight;
      g.style.display=size<.01?'none':'';
      g.setAttribute('transform',`translate(${bx} ${by}) rotate(${angle[key]})`);
      g.firstChild.setAttribute('d',`M0 0H${size}`);
      g.firstChild.setAttribute('stroke-dasharray',['parallel','inward'].includes(key)?'6 3':'none');
      g.lastChild.setAttribute('transform',`translate(${size} 0) scale(${Math.min(1,size/15)})`);
      g.style.opacity=on||s.focus==='block'||(s.focus==='normal'&&key==='inward')?1:.32;
      button.setAttribute('aria-pressed',String(on));
      button.textContent=names[key]+' '+fmt(f[key])+' N';
    }
    label.textContent=p.angle+'°  ·  '+p.mass+' kg  ·  '+(s.x>=length?'Finish':f.held?'Balanced':s.v?'Sliding':'Ready');
    meters.textContent=`${fmt(s.x)} m   /   ${fmt(s.t)} s   /   ${fmt(s.v)} m/s   /   ${fmt(f.a)} m/s²`;
  };
}

export const incline={
  mount, advance, targets:['block',...Object.keys(names)],
  valid:p=>p.kinetic<=p.static,
  adjust(p,key){
    if(key==='kinetic') p.static=Math.max(p.static,p.kinetic);
    else p.kinetic=Math.min(p.static,p.kinetic);
  },
  summary:s=>`${s.settings.angle}° · ${s.settings.mass} kg · g ${s.settings.gravity} · μs ${s.settings.static} · μk ${s.settings.kinetic} — ${s.x===length?fmt(s.t)+' s': 'Held'}`,
  explain(s){
    const f=forces(s.settings,s.v);
    const focus=names[s.focus];
    return (focus?focus+' = '+fmt(f[s.focus])+' N. ':'')+
      (f.held?'Static friction balances the downhill component. Increase the angle to break free.':
      `Downhill pull minus sliding friction gives ${fmt(f.parallel-f.friction)} N. Divide by mass for ${fmt(f.a)} m/s².`);
  }
};
