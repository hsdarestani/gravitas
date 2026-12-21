import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const code = readFileSync(new URL('../assets/incline.js',import.meta.url),'utf8');
const {advance,forces} = await import('data:text/javascript;base64,'+Buffer.from(code).toString('base64'));
const baseline={angle:15,mass:2,gravity:9.81,static:.4,kinetic:.24};
const close=(a,b)=>assert.ok(Math.abs(a-b)<1e-8, `${a} vs ${b}`);
test('static threshold and kinetic friction are separate',()=>{
  const threshold={...baseline,angle:45,static:1};
  assert.equal(forces(threshold,0).held,true);
  assert.ok(forces(threshold,1).a>0);
  assert.equal(forces({...threshold,angle:46},0).held,false);
  const f=forces(baseline,0);
  close(f.normal,18.95146471179);
  close(f.friction,f.parallel);
  close(f.a,0);
});
test('speed, distance and time agree with the analytical crossing at every step size',()=>{
  for (const mass of [.5,2,10]) for (const dt of [.008,.05,.11,200]){
    const settings={...baseline,mass,angle:30,gravity:1,static:.57,kinetic:.57};
    const s={x:0,v:0,t:0,settings};
    const a=.5-.57*Math.cos(Math.PI/6);
    for(let i=0;i<20000&&advance(s,dt)!=='finish';i++){}
    close(s.x,6);
    close(s.t,Math.sqrt(12/a));
    close(s.v,Math.sqrt(12*a));
    assert.ok(s.t>7);
  }
});
test('friction stops a moving block exactly without reversal',()=>{
  const s={x:0,v:1,t:0,settings:{...baseline,angle:0}};
  assert.equal(advance(s,2),'held');
  close(s.v,0); close(s.x,1/(2*.24*9.81));
});
