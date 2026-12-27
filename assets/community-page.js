(globalThis.GQPages?.define || ((name, mount) => mount()))('community-page', function (pageLife) {
  const { requestAnimationFrame } = pageLife || globalThis;
  const listen = pageLife?.listen || ((target, ...args) => target.addEventListener(...args));

(function(){
  var p=new URLSearchParams(location.search),v=p.get("newsletter");
  function section(){return document.getElementById("newsletter");}
  /* Centred in the part of the window below the sticky header. Computed by
     hand: scrollIntoView({block:"center"}) also applies the scroll-margin
     site.css gives every :target, which left it about 70px low. */
  function centre(smooth){var s=section();if(!s)return;var hd=document.querySelector(".g-header"),h=hd?hd.offsetHeight:0,r=s.getBoundingClientRect();
    window.scrollTo({top:Math.max(0,scrollY+r.top-h-Math.max(0,(innerHeight-h-r.height)/2)),behavior:smooth?"smooth":"auto"});}
  /* Re-centre while the layout settles; any reader input ends it. */
  function settle(){
    var stop=false,last=-1,end=Date.now()+3000;
    function quit(){stop=true;}
    ["wheel","touchstart","keydown","mousedown"].forEach(function(t){listen(window, t,quit,{once:true,passive:true});});
    (function tick(){if(stop||Date.now()>end)return;var h=document.documentElement.scrollHeight;
      if(h!==last){last=h;centre(false);}requestAnimationFrame(tick);})();
  }
  (function(){
    if(v==="1"||v==="0"){var n=document.querySelector("#newsletter [data-form-note]");
      if(n)n.textContent=v==="1"?"Confirmed. You are on the list.":"That link has expired. Your email can still be registered below.";
      if(history.replaceState)history.replaceState({},"",location.pathname+"#newsletter");}
    if(location.hash==="#newsletter")settle();
    /* The footer link on this same page: no reload, so centre it here. */
    listen(document, "click",function(e){
      var a=e.target.closest&&e.target.closest("a[href$=\"#newsletter\"]");
      if(!a||e.metaKey||e.ctrlKey||e.button!==0)return;
      e.preventDefault();if(history.replaceState)history.replaceState({},"",location.pathname+"#newsletter");centre(true);
    });
  })();
})();
});
