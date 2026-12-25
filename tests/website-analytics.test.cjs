const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('assets/website-analytics.js', 'utf8');
const KEY = 'gravitas:website-analytics:v1';
const settle = () => new Promise(resolve => setImmediate(resolve));

function fixture({url='https://graviquest.com/', webdriver=false, referrer="", member=false, stored=null, family='', framed=false, authFailure=false}={}) {
  const events = new Map(), elements = new Map(), storage = new Map();
  const scripts = [], cookieWrites = [], requests = [];
  if (stored) storage.set(KEY, JSON.stringify(stored));
  let location = new URL(url), reloads = 0;
  location.reload = () => reloads++;
  function element(tag) {
    return { tagName:tag, dataset:{}, listeners:{}, style:{},
      setAttribute(){}, addEventListener(name,fn){this.listeners[name]=fn;},
      remove(){elements.delete(this.id);}, focus(){},
      querySelectorAll(){return this.buttons ||= ['no','yes'].map(choice => Object.assign(element('button'),{dataset:{choice}}));},
      querySelector(){return this.querySelectorAll()[0];}
    };
  }
  const document = { referrer, readyState:'complete', currentScript:{dataset:{pageFamily:family}},
    documentElement:{dataset:{publicSession:member?'member':'guest'}},
    createElement:element, getElementById:id=>elements.get(id),
    body:{appendChild(el){elements.set(el.id,el);}},
    head:{appendChild(el){scripts.push(el);elements.set(el.id,el);}},
    get cookie(){return '_ga=x; _ga_VFS0J0GFZB=x; csrftoken=y';},
    set cookie(v){cookieWrites.push(v);}
  };
  const emit = (name, detail={}) => (events.get(name)||[]).forEach(fn=>fn(detail));
  const history = {
    pushState(_s,_t,path){ if(path) location.href = new URL(path,location).href; },
    replaceState(_s,_t,path){ if(path) location.href = new URL(path,location).href; }
  };
  const window = { addEventListener(name,fn){events.set(name,[...(events.get(name)||[]),fn]);} };
  window.top = framed?{}:window; window.self = window;
  const localStorage = {getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v)};
  const fetch = async path => {requests.push(path); if(authFailure) throw Error('unavailable'); return {ok:true,json:async()=>({authenticated:member})};};
  const context = vm.createContext({window,document,location,history,localStorage,navigator:{webdriver},fetch,Date,Map,URL});
  const run = () => vm.runInContext(source,context);
  run();
  return {window,document,location,history,storage,scripts,cookieWrites,requests,emit,run,
    get reloads(){return reloads;},
    open(){elements.get('gq-analytics-manage').listeners.click();},
    click(choice){elements.get('gq-analytics-consent').querySelectorAll().find(b=>b.dataset.choice===choice).listeners.click();},
    views(){return (window.dataLayer||[]).filter(v=>v.event==='gq_page_view'||v.event==='page_view'||v[0]==='event');}};
}
const decision=(allowed,decidedAt=Date.now())=>({version:1,allowed,decidedAt});

test('no Google request on unknown, rejected, expired, malformed or Lab-only consent',async()=>{
  for(const stored of [null,decision(false),decision(true,Date.now()-181*864e5),{version:1,allowed:'true',decidedAt:Date.now()}]){
    const f=fixture({stored}); f.storage.set('gravitas:consent:v1',JSON.stringify({version:1,analytics:true,labUsage:true}));
    await settle(); assert.equal(f.scripts.length,0); assert.equal(f.window.dataLayer,undefined);
  }
  const f=fixture();f.click('no');await settle();assert.equal(f.scripts.length,0);assert.ok(f.cookieWrites.every(c=>/^_ga/.test(c)));
});
test('grant loads official async GTM once, consent precedes start and no manual page events',async()=>{
  const f=fixture(); f.click('yes'); await settle();
  assert.equal(f.scripts.length,1); assert.equal(f.scripts[0].src,'https://www.googletagmanager.com/gtm.js?id=GTM-TXJMFP72');
  assert.equal(f.scripts[0].async,true);assert.equal(f.scripts[0].referrerPolicy,'no-referrer');
  assert.equal(f.views().length,0);
  const layer=f.window.dataLayer;
  assert.equal(layer[0][0],'consent'); assert.equal(layer[0][2].analytics_storage,'denied');
  assert.equal(layer[2][2].analytics_storage,'granted'); assert.equal(layer[2][2].ad_user_data,'denied');
  assert.equal(layer[3].event,'gtm.js');
  f.run(); f.emit('pageshow'); f.history.replaceState({},'','#main'); await settle();
  assert.equal(f.scripts.length,1); assert.equal(f.views().length,0);
});
test('standard automatic measurement: no duplicate custom page events on navigation',async()=>{
  const f=fixture({stored:decision(true)});await settle();
  f.history.pushState({},'','/about');
  f.history.replaceState({},'','#main');
  f.emit('popstate'); f.history.pushState({},'','/topics'); f.history.pushState({},'','/about');
  assert.equal(f.scripts.length,1); assert.equal(f.views().length,0);
  assert.equal(f.window.dataLayer[1][1].send_page_view,undefined);
  assert.equal(f.reloads,0);
});
test('unsafe URL disables tag before leaving the public context; referrer is sanitized',async()=>{
  const f=fixture({stored:decision(true),referrer:'https://graviquest.com/login?token=SECRET'});await settle();
  assert.equal(f.window.dataLayer[1][1].page_referrer,'https://graviquest.com');
  f.history.pushState({},'','/about?token=SECRET&email=alice@example.org');
  assert.equal(f.window['ga-disable-G-VFS0J0GFZB'],true);
  assert.equal(f.reloads,1);
  assert.doesNotMatch(JSON.stringify(f.window.dataLayer),/SECRET|alice|token=/);
});
test('production host only, no staging, previews, iframe, webdriver, admin, login or account visitors',async()=>{
  for(const opts of [{url:'https://staging.graviquest.com/'},{url:'http://localhost:8000/'},{url:'https://graviquest.com.evil.example/'},{url:'https://graviquest.com/admin/'},{url:'https://graviquest.com/workspace'},{url:'https://graviquest.com/login'},{url:'https://graviquest.com/unknown'},{webdriver:true},{framed:true},{member:true},{authFailure:true},{url:'https://graviquest.com/?token=secret'}]){
    const f=fixture({...opts,stored:decision(true)});await settle();
    assert.equal(f.scripts.length,0,JSON.stringify(opts));
  }
});
test('saved consent enables dynamic published pages and public campaign parameters',async()=>{
  const f=fixture({url:'https://graviquest.com/content/some-public-slug/',family:'content',stored:decision(true)});await settle();
  assert.equal(f.scripts.length,1); assert.equal(f.views().length,0);
  const g=fixture({url:'https://graviquest.com/lab?lab=science-universe&utm_source=newsletter',stored:decision(true)});await settle();
  assert.equal(g.scripts.length,1);
});
test('withdrawal disables GA, clears only GA cookies, reloads and does not send another page view',async()=>{
  const f=fixture({stored:decision(true)});await settle();
  f.open();f.click('no');assert.equal(f.window['ga-disable-G-VFS0J0GFZB'],true);
  assert.equal(f.reloads,1);assert.ok(f.cookieWrites.every(c=>/^_ga/.test(c)));
  f.history.pushState({},'','/about');assert.equal(f.views().length,0);
  const next=fixture({stored:JSON.parse(f.storage.get(KEY))});await settle();assert.equal(next.scripts.length,0);
});
test('cross-tab withdrawal and entering a private route stop existing tag',async()=>{
  const f=fixture({stored:decision(true)});await settle();
  f.storage.set(KEY,JSON.stringify(decision(false)));f.emit('storage',{key:KEY});
  assert.equal(f.reloads,1);
  const g=fixture({stored:decision(true)});await settle();g.history.pushState({},'','/workspace');
  assert.equal(g.reloads,1);assert.equal(g.views().length,0);
});
test('all public HTML entry points have exactly one deferred shared script, private shells have none',()=>{
  const pages='index about topics topic topic-answer-that-looked-right lab learn community newsletter privacy impressum education education-de prelaunch-feedback lab-prompt-bias lab-protein-stability lab-scientific-visualization'.split(' ').map(p=>p+'.html');
  pages.push('backend/core/templates/core/content_page.html');
  for(const p of pages){
    const html=fs.readFileSync(p,'utf8');
    assert.equal((html.match(/website-analytics\.js/g)||[]).length,1,p);
    assert.match(html.split('</head>')[0],/<script src="\/assets\/website-analytics\.js[^"]*" defer/);
  }
  for(const p of ['account.html','workspace.html','brand.html','forum.html','forum-thread.html']){
    assert.doesNotMatch(fs.readFileSync(p,'utf8'),/website-analytics\.js/,p);
  }
});
