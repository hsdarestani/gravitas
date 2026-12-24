/* Browser fixture tests. No real editorial accounts, services or public copy. */
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {chromium} = require('playwright');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const studio = readFileSync(join(__dirname,'../assets/ws/copy-studio.js'));
const css = readFileSync(join(__dirname,'../assets/ws/copy-studio.css'));
const initial = {id:5,kind:'visual',page:'home',author_id:1,author:'qa',state:'released',
  revision:1,sequence:2,title:'Prior published copy',before:{heading:'Original'},after:{heading:'Published'},
  publications:[{action:'published_staging',revision:1}],history:[{action:'published_staging',revision:1,actor__username:'qa',created_at:'2026-01-01',evidence:{verified:true}}],versions:[{number:1,author__username:'qa',payload:{after:{heading:'Published'}}}]};

async function fixture(t, options={}){
  const browser=await chromium.launch({...(process.env.CHROMIUM?{executablePath:process.env.CHROMIUM}:{}),headless:true,args:['--no-sandbox','--disable-dev-shm-usage']});
  t.after(async()=>{await browser.close();});
  const page=await browser.newPage({viewport:{width:1440,height:950}});
  page.setDefaultTimeout(7500);
  await page.route('http://copy-studio.test/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/copy-studio.js')return route.fulfill({contentType:'text/javascript',body:studio});
    if(path.includes('/preview/'))return route.fulfill({contentType:'text/html',body:'<h1 data-visual-field="heading">Published</h1><p data-visual-field="title">Title</p>'});
    if(path.endsWith('.css'))return route.fulfill({contentType:'text/css',body:css});
    return route.fulfill({contentType:'text/html',body:'<div id="host"></div>'});
  });
  const errors=[];page.on('pageerror',err=>errors.push(err.message));
  page.on('dialog',dlg=>dlg.accept());
  page.on('console',message=>{if(message.type()==='error')console.log(message.text());});
  await page.goto('http://copy-studio.test/?change=5');
  await page.evaluate(async({initial,options})=>{
    const {mountCopyStudio}=await import('/copy-studio.js');
    window.writes=[];let changes=[initial,...(options.existing?[{...initial,id:6,state:'draft',title:'Existing draft',before:{heading:'Published',title:'Title'},after:{title:'Keep this unsaved draft field'},publications:[],history:[],versions:[],sequence:3}]:[])];
    const fields=[{id:'heading',content_id:'home.heading',label:'Heading',type:'text',limit:220,value:'Published'},
      {id:'title',content_id:'home.title',label:'Title',type:'text',limit:220,value:'Title'}];
    const call=async(path,req)=>{
      if(path==='/release-center/visual/')return {pages:[{id:'home',label:'Homepage',fields}],capabilities:{author:true,review:true},user_id:1,environment:'staging',production_admin:true,staging_admin:true,links:[]};
      if(path==='/release-center/changes/'&&!req)return {changes,mentions:[]};
      if(path.includes('/compatibility/')){
        if(options.compatibility){throw Object.assign(Error(options.compatibility),{data:{error:options.compatibility}});}
        if(options.missingField)return {ok:true,fields:['title'],values:{title:'Production title'}};
        return {ok:true,fields:['heading','title'],values:{heading:'Production',title:'Production title'}};
      }
      if(path.includes('/history/'))return {publications:[]};
      if(!req && path.includes('/changes/'))return {change:changes.find(c=>String(c.id)===path.split('/').filter(Boolean).at(-1))};
      if(req){
        window.writes.push({path,method:req.method,body:req.body});
        const item={...initial,id:req.method==='PATCH'?6:7,state:'draft',before:req.body.staging_before,after:req.body.edits,
          production_before:req.body.production_before,revision:1,sequence:1,publications:[],history:[],versions:[]};
        changes=[item,...changes.filter(c=>c.id!==item.id)];
        return {change:item};
      }
      throw Error('Unexpected request '+path);
    };
    await mountCopyStudio(document.querySelector('#host'),call);
  },{initial,options});
  return {page,errors,editor:page.getByRole('textbox',{name:'Website copy'})};
}

test('published revision starts one new editable draft and keeps typed text',async t=>{
  const {page,errors,editor}=await fixture(t);
  assert.equal(await editor.inputValue(),'Published');
  assert.equal(await editor.isEditable(),true);
  await editor.fill('Corrected');
  await editor.fill('Corrected again');
  assert.equal(await editor.inputValue(),'Corrected again');
  // Historical preview is read-only and switching back keeps the unsaved draft.
  await page.getByLabel('View',{exact:true}).selectOption('published');
  await page.getByRole('button',{name:'Edit current copy',exact:true}).click();
  assert.equal(await editor.inputValue(),'Corrected again');
  await page.getByRole('button',{name:'Save draft',exact:true}).click();
  await page.waitForFunction(()=>window.writes.length===1);
  const writes=await page.evaluate(()=>window.writes);
  assert.equal(writes[0].method,'POST');
  assert.equal(writes[0].path,'/release-center/changes/');
  assert.deepEqual(writes[0].body.edits,{heading:'Corrected again'});
  assert.deepEqual(writes[0].body.staging_before,{heading:'Published'});
  assert.deepEqual(writes[0].body.production_before,{heading:'Production'});
  assert.deepEqual(errors,[]);
});
test('existing editable draft is resumed without dropping other fields',async t=>{
  const {page,editor,errors}=await fixture(t,{existing:true});
  await editor.fill('New headline');
  await page.getByRole('button',{name:'Save draft',exact:true}).click();
  await page.waitForFunction(()=>window.writes.length===1);
  const [write]=await page.evaluate(()=>window.writes);
  assert.equal(write.method,'PATCH');
  assert.equal(write.path,'/release-center/changes/6/');
  assert.equal(write.body.edits.title,'Keep this unsaved draft field');
  assert.equal(write.body.edits.heading,'New headline');
  assert.deepEqual(errors,[]);
});
for(const [error,reason] of [['unsupported_destination','This page is not available on Production.'],['production_unavailable','Production compatibility is temporarily unavailable. Try again.']]){
  test('destination '+error+' blocks Production but not Staging',async t=>{
    const {page,editor,errors}=await fixture(t,{compatibility:error});
    await editor.fill('Staging correction');
    await page.getByRole('button',{name:'Save draft',exact:true}).click();
    await page.getByText(reason,{exact:true}).waitFor();
    assert.equal(await page.getByRole('button',{name:'Publish to Production',exact:true}).isEnabled(),false);
    assert.equal(await page.getByRole('button',{name:'Publish to Staging',exact:true}).isEnabled(),true);
    assert.deepEqual(errors,[]);
  });
}

test('a missing changed field blocks the complete production change set',async t=>{
  const {page,editor,errors}=await fixture(t,{missingField:true});
  await editor.fill('Heading correction');
  await page.getByRole('button',{name:'Save draft',exact:true}).click();
  await page.getByText('Production does not support these fields yet: Heading',{exact:true}).waitFor();
  assert.equal(await page.getByRole('button',{name:'Publish to Production',exact:true}).isEnabled(),false);
  assert.equal(await page.getByRole('button',{name:'Publish to Staging',exact:true}).isEnabled(),true);
  assert.deepEqual(errors,[]);
});
