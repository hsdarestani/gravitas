/* Runtime API exposed ONLY inside the sandboxed Lab iframe.
   Simulation authors never need an API key or direct contact with Pulsar.
   Usage: GraviLab.register({controls:[...],layers:[...],section:'intro'});
          GraviLab.emit('density_changed',{density:0.62},'observe');
          GraviLab.onControl(({key,value})=>...); */
(function(){
  'use strict';
  var schema='graviquest.lab.v1';
  var controlListeners=[],commandListeners=[],layerListeners=[],sectionListeners=[],experimentListeners=[],lessonListeners=[],comparisonListeners=[],levelListeners=[],didRegister=false;
  var validKey=/^[a-z][a-z0-9_-]{0,63}$/;
  // The host page owns the theme. It names it in the frame URL (#theme=light)
  // so the first paint is already right, and posts lab:theme when the reader
  // flips the header control. The sandbox cannot read the site's storage, and
  // following the operating system instead would put a dark Lab on a light
  // page, which is the mismatch this replaced.
  var themeListeners=[],modalOpen=false;
  function applyTheme(theme){
    if(theme!=='light'&&theme!=='dark')return false;
    if(document.documentElement.getAttribute('data-theme')===theme)return false;
    document.documentElement.setAttribute('data-theme',theme);return true;
  }
  applyTheme((/(?:^#|&)theme=(light|dark)(?:&|$)/.exec(location.hash)||[])[1]||'dark');
  function send(type,payload){
    if(window.parent===window)return;
    window.parent.postMessage(Object.assign({schema:schema,type:type},payload||{}),'*');
  }
  function cleanMetrics(value){
    var out={};if(!value||typeof value!=='object')return out;
    Object.keys(value).slice(0,12).forEach(function(k){
      var n=value[k];
      if(validKey.test(k)&&typeof n==='number'&&Number.isFinite(n)&&Math.abs(n)<1e12)out[k]=n;
    });return out;
  }
  function safeList(items,type){
    return (Array.isArray(items)?items:[]).slice(0,24).filter(function(x){
      return x&&typeof x==='object'&&validKey.test(String(x.key||''))&&
        (type==='layers'||(Number.isFinite(Number(x.min))&&Number.isFinite(Number(x.max))));
    }).map(function(x){
      return {key:String(x.key),label:String(x.label||x.key).slice(0,90),
        min:Number(x.min)||0,max:Number(x.max)||100,step:Number(x.step)||1,
        value:Number(x.value)||0,enabled:x.enabled!==false};
    });
  }
  // The host controls the iframe viewport. Report the document's natural
  // height so narrow screens can use one page scroll rather than nested scroll.
  // The iframe remains sandboxed; this message grants no DOM access.
  var resizePending=false, lastHeight=0;
  function reportHeight(){
    resizePending=false;
    var content=document.getElementById('universe-app')||document.body;
    // Measure content, never the viewport-sized html element: that feedback
    // made an expanded host frame become the next minimum content height.
    var height=content?Math.ceil(content.getBoundingClientRect().height):0;
    if(!Number.isFinite(height)||height<1||height===lastHeight)return;
    lastHeight=height;
    send('lab:resize',{height:height});
  }
  function queueHeight(){
    if(resizePending)return;
    resizePending=true;
    window.requestAnimationFrame(reportHeight);
  }
  function startSizeObserver(){
    queueHeight();
    if(typeof ResizeObserver==='function'){
      var observer=new ResizeObserver(queueHeight);
      observer.observe(document.documentElement);
      if(document.body)observer.observe(document.body);
    }
    window.addEventListener('resize',queueHeight,{passive:true});
    window.addEventListener('load',queueHeight,{once:true});
  }
  if(document.readyState==='loading')
    document.addEventListener('DOMContentLoaded',startSizeObserver,{once:true});
  else startSizeObserver();

  // The host provisions a unique channel for the current iframe. Capability
  // checks and effect deduplication also run inside the sandbox.
  var controllerRuntime=null;
  var controllerSession='';
  var receipts=new Map();
  var idPattern=/^[a-f0-9]{32}$/;
  function controllerArgs(runtime, command, args){
    var definition=Object.hasOwn(runtime.manifest.commands,command)?runtime.manifest.commands[command]:null;
    if(!definition||definition.confirmation||!args||typeof args!=='object'||Array.isArray(args))return false;
    var fields=Object.entries(definition.parameters);
    if(Object.keys(args).length!==fields.length)return false;
    function valid(value,type){
      var schema=runtime.manifest.parameter_types[type];
      if(schema.type==='boolean')return typeof value==='boolean';
      if(schema.type==='string')return typeof value==='string'&&(schema.enum?
        schema.enum.includes(value):Object.hasOwn(runtime.manifest[schema.enum_from],value));
      return Array.isArray(value)&&value.length>=schema.min_items&&value.length<=schema.max_items&&
        value.every(x=>valid(x,schema.items))&&new Set(value).size===value.length;
    }
    return fields.every(([key,type])=>Object.hasOwn(args,key)&&valid(args[key],type));
  }
  function controllerMessage(event,data){
    if(!controllerRuntime||event.origin!==location.origin)return;
    const runtime=controllerRuntime;
    if(data.type==='lab:controller:bind'){
      if(controllerSession||typeof data.session_id!=='string'||!idPattern.test(data.session_id)||
         data.lab_id!==runtime.manifest.lab_id||data.simulator_version!==runtime.manifest.simulator_version)return;
      controllerSession=data.session_id;
      window.GraviLab.publishControllerState(runtime.read());
      return;
    }
    const cmd=data.command;
    if(!cmd||cmd.session_id!==controllerSession||!controllerSession||cmd.lab_id!==runtime.manifest.lab_id||
       typeof cmd.command_id!=='string'||!idPattern.test(cmd.command_id))return;
    if(receipts.has(cmd.command_id)){
      send('lab:controller:receipt',{receipt:receipts.get(cmd.command_id)});
      return;
    }
    const previous=runtime.read().revision;
    const receipt={command_id:cmd.command_id,lab_id:cmd.lab_id,session_id:cmd.session_id,
      previous_state_revision:previous,status:'rejected'};
    if(typeof cmd.command==='string'&&previous===cmd.expected_state_revision&&controllerArgs(runtime,cmd.command,cmd.arguments)){
      try {
        runtime.execute(cmd.command,cmd.arguments);
        receipt.status='succeeded';
      } catch(_) {
        receipt.status='failed';
      }
    }
    receipt.observed_state=JSON.parse(JSON.stringify(runtime.read()));
    receipt.state_revision=receipt.observed_state.revision;
    receipts.set(cmd.command_id,receipt);
    if(receipts.size>64)receipts.delete(receipts.keys().next().value);
    send('lab:controller:receipt',{receipt:receipt});
  }

  window.GraviLab={
    registerController:function(manifest,read,execute){
      if(controllerRuntime||!manifest||!validKey.test(String(manifest.lab_id||''))||
         location.pathname!=='/lab-run/'+manifest.lab_id+'/'||typeof read!=='function'||typeof execute!=='function')return;
      controllerRuntime={manifest:manifest,read:read,execute:execute};
    },
    publishControllerState:function(state){
      if(controllerSession)send('lab:controller:state',{session_id:controllerSession,state:state});
    },
    usage:function(kind,data){if(validKey.test(String(kind||'')))send('lab:usage',{usage:{kind:kind,data:data||{}}});},
    shellAction:function(action){if(['catalog','tour','fullscreen','sources','navigate:home','navigate:topics','navigate:essays','navigate:learn','navigate:community','navigate:youtube','navigate:linkedin','navigate:instagram','navigate:about'].includes(action))send('lab:shell-action',{action:action});},
    companionLayout:function(payload){
      if(location.pathname.indexOf('/lab-run/science-universe/')!==0)return;
      const clean={};for(const key of ['left','top','width','height','dockTop','viewportWidth','viewportHeight']){const value=payload?.[key];if(!Number.isFinite(value)||Math.abs(value)>20000)return;clean[key]=value;}
      send('lab:companion-layout',{layout:clean});
    },
    learningProgress:function(progress){if(location.pathname.startsWith('/lab-run/science-universe/'))send('lab:learning-progress',{progress:progress});},
    onLevel:function(fn){if(typeof fn==='function')levelListeners.push(fn);},
    lessonState:function(payload){send('lab:lesson-state',{lesson:payload});},
    onLesson:function(fn){if(typeof fn==='function')lessonListeners.push(fn);},
    onComparison:function(fn){if(typeof fn==='function')comparisonListeners.push(fn);},
    note:function(payload){send('lab:note',{note:payload});},
    askPulsar:function(question){
      // Structured ask; the parent checks iframe source/origin and applies
      // the normal visitor rate limit and trial entitlement.
      if(location.pathname.indexOf('/lab-run/science-universe/')!==0)return;
      var text=String(question||'').trim().slice(0,320);
      if(text)send('lab:ask',{question:text});
    },
    openAtlas:function(){send('lab:open-atlas');},
    saveSnapshot:function(payload){send('lab:save-snapshot',{seed:payload?.seed});},
    register:function(details){
      didRegister=true;
      details=details||{};
      send('lab:ready',{controls:safeList(details.controls,'controls'),layers:safeList(details.layers,'layers'),
        section:validKey.test(String(details.section||''))?details.section:''});
    },
    emit:function(event,metrics,section){
      if(!validKey.test(String(event||'')))return;
      send('lab:event',{event:String(event),metrics:cleanMetrics(metrics),
        section:validKey.test(String(section||''))?section:''});
    },
    onControl:function(fn){if(typeof fn==='function')controlListeners.push(fn);},
    onCommand:function(fn){if(typeof fn==='function')commandListeners.push(fn);},
    onLayer:function(fn){if(typeof fn==='function')layerListeners.push(fn);},
    onSection:function(fn){if(typeof fn==='function')sectionListeners.push(fn);},
    onExperiment:function(fn){if(typeof fn==='function')experimentListeners.push(fn);},
    onTheme:function(fn){if(typeof fn==='function')themeListeners.push(fn);},
    modal:function(open){open=!!open;if(open===modalOpen)return;modalOpen=open;send('lab:modal',{open:open});},
    theme:function(){return document.documentElement.getAttribute('data-theme')||'dark';},
    context:function(payload){
      if(location.pathname.indexOf('/lab-run/science-universe/')!==0)return;
      if(!payload||typeof payload!=='object'||Array.isArray(payload))return;
      send('lab:context',{context:payload});
    },
    experimentResult:function(payload){
      if(location.pathname.indexOf('/lab-run/science-universe/')!==0)return;
      if(!payload||typeof payload!=='object'||Array.isArray(payload))return;
      send('lab:experiment:result',{result:payload});
    }
  };
  // Fixed, read-only focus targets: never accept arbitrary selectors from the host.
  // Only the published Science Universe uses this walkthrough; other Labs unaffected.
  var tourTargets=Object.freeze({
    overview:'network-a',play:'play',hypotheses:'hypotheses',policy:'settings',
    quality:'history-chart',network:'network-a',map:'map-help',fork:'fork',
    compare:'compare',limits:'methodology'
  });
  var tourTarget='', highlighted=null;
  function focusTourTarget(target){
    if(highlighted){highlighted.classList.remove('gq-lab-tour-highlight');highlighted=null;}
    tourTarget='';
    if(location.pathname.indexOf('/lab-run/science-universe/')!==0||target==='off')return;
    if(!Object.prototype.hasOwnProperty.call(tourTargets,target))return;
    var chosen=document.getElementById(tourTargets[target]);
    if(!chosen||!chosen.getClientRects().length)return;
    if(!document.getElementById('gq-lab-tour-styles')){
      var style=document.createElement('style');
      style.id='gq-lab-tour-styles';
      style.textContent='.gq-lab-tour-highlight{outline:2px solid var(--accent,#d4c9be)!important;outline-offset:4px!important;box-shadow:0 0 0 7px rgb(var(--tint,212 201 190) / .18)!important;}';
      document.head.append(style);
    }
    tourTarget=target;highlighted=chosen;
    chosen.classList.add('gq-lab-tour-highlight');
    chosen.scrollIntoView({block:'center',behavior:'smooth'});
    requestAnimationFrame(function(){
      if(tourTarget!==target)return;
      var rect=chosen.getBoundingClientRect();
      send('lab:tutorial:position',{target:target,top:Math.max(0,rect.top+window.scrollY)});
    });
  }
  document.addEventListener('click',function(event){
    if(!tourTarget||!highlighted)return;
    if(highlighted===event.target||highlighted.contains(event.target))
      send('lab:tutorial:done',{target:tourTarget});
  },true);
  window.addEventListener('message',function(e){
    if(e.source!==window.parent)return;
    var data=e.data;if(!data||data.schema!==schema)return;
    if(data.type==='lab:controller:bind'||data.type==='lab:controller:command'){
      controllerMessage(e,data);return;
    }
    if(data.type==='lab:measure'){lastHeight=0;queueHeight();return;}
    if(data.type==='lab:theme'){
      if(applyTheme(data.theme))themeListeners.forEach(function(fn){try{fn(data.theme);}catch(_){}});
      return;
    }
    if(data.type==='lab:tutorial'){focusTourTarget(String(data.target||''));return;}
    if(data.type==='lab:control'&&validKey.test(String(data.key||''))&&
       typeof data.value==='number'&&Number.isFinite(data.value))
      controlListeners.forEach(function(fn){try{fn({key:data.key,value:data.value});}catch(_){}});
    if(data.type==='lab:command'&&['play','pause','reset','replay'].includes(data.command))
      commandListeners.forEach(function(fn){try{fn(data.command);}catch(_){}});
    if(data.type==='lab:lesson'&&location.pathname.indexOf('/lab-run/science-universe/')===0&&['welcome','start','focus','observe','skip'].includes(data.action))lessonListeners.forEach(function(fn){try{fn({action:data.action,policy:String(data.policy||''),days:Number(data.days)});}catch(_){}});
    if(data.type==='lab:level'&&location.pathname.startsWith('/lab-run/science-universe/')&&['simple','medium','advanced'].includes(data.level))
      levelListeners.forEach(function(fn){try{fn({level:data.level,scenario:data.scenario,focus:data.focus===true});}catch(_){}});
    if(data.type==='lab:comparison'&&location.pathname.indexOf('/lab-run/science-universe/')===0)comparisonListeners.forEach(function(fn){try{fn(data);}catch(_){}});
    if(data.type==='lab:experiment'&&
       location.pathname.indexOf('/lab-run/science-universe/')===0&&
       ['review_bottleneck','selective_reporting','replication_capacity'].includes(data.id))
      experimentListeners.forEach(function(fn){try{fn(data.id);}catch(_){}});
    if(data.type==='lab:layer'&&validKey.test(String(data.key||'')))
      layerListeners.forEach(function(fn){try{fn({key:data.key,enabled:!!data.enabled});}catch(_){}});
    if(data.type==='lab:section'&&validKey.test(String(data.section||'')))
      sectionListeners.forEach(function(fn){try{fn(data.section);}catch(_){}});
  });
  if(document.readyState==='loading')
    document.addEventListener('DOMContentLoaded',function(){if(!didRegister)window.GraviLab.register({});},{once:true});
  else if(!didRegister)window.GraviLab.register({});
})();
