(globalThis.GQPages?.define || ((name, mount) => mount()))('cms-live', function (pageLife) {
  const { fetch, setTimeout, clearTimeout } = pageLife || globalThis;
(function () {
  'use strict';
  if (location.pathname !== '/topics') return;
  var shelf=document.querySelector('[data-topic-shelf]');
  if (!shelf || shelf.hasAttribute('data-cms-topics-mounted')) return;
  shelf.setAttribute('data-cms-topics-mounted', '');

  function esc(value){return String(value==null?'':value).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#039;');}
  function dateLabel(value){if(!value)return'';var d=new Date(value);return Number.isNaN(d.getTime())?'':d.toLocaleDateString('en-GB',{year:'numeric',month:'short',day:'numeric'});}
  function href(item){var page=(item.topic_data||{}).page_url;return /^\/[a-z0-9-]+(?:\.html)?$/.test(page||'')?page.replace(/\.html$/,''):'/topic?slug='+encodeURIComponent(item.slug);}

  /* ---- The shelf ----------------------------------------------------------
     One grid holds every Topic: the published ones, which this file draws
     from the API in place of whatever carries [data-topic-live], and the
     planned ones after them, which are page copy in topics.html (so Copy
     Studio can edit them) and are never touched here. They stay in place while
     the published ones load, and if loading fails.

     Until 2026-12-28 the row ended on one "More Topics on the Way" card that
     named no question. Five questions are chosen now and have cards of their
     own; the invitation to propose another is the callout under the shelf. */
  /* A Topic's own picture is page art like the planned ones': the card in
     topics.html carries it with the Topic's slug, read once before the first
     redraw takes that card away. */
  var art={};
  [].forEach.call(shelf.querySelectorAll('[data-topic-picture]'),function(img){
    art[img.getAttribute('data-topic-picture')]=img.getAttribute('src');
  });
  function live(nodes){
    [].forEach.call(shelf.querySelectorAll('[data-topic-live]'),function(old){old.remove();});
    var after=shelf.querySelector('[data-topic-planned]');
    nodes.forEach(function(node){node.setAttribute('data-topic-live','');shelf.insertBefore(node,after);});
    search();
  }
  function element(html){var box=document.createElement('div');box.innerHTML=html;return box.firstElementChild;}

  /* A bone in the shape of the card (the brand book's Skeletons: a card,
     loading), so nothing jumps when the card arrives. */
  function bone(){
    return element('<div class="g-card g-video-card tp-card skel" role="status"><span class="g-visually-hidden">Loading published Topics</span>'+
      '<span class="g-video-card__thumb"></span><div class="g-video-card__content"><span class="skel__line skel__line--title"></span>'+
      '<span class="skel__line"></span><span class="skel__line skel__line--meta"></span></div></div>');
  }
  function failed(){
    var note=element('<div class="g-card tp-card tp-card--note"><p class="g-muted" role="status">Published topics are temporarily unavailable.</p>'+
      '<button type="button" class="g-btn g-btn--secondary g-btn--sm">Try again</button></div>');
    note.querySelector('button').addEventListener('click',load,{once:true});
    return note;
  }

  function load() {
    live([bone()]);
    shelf.setAttribute('aria-busy', 'true');
    var controller = new AbortController();
    var timeout = setTimeout(function () { controller.abort(); }, 12000);
    return fetch('/api/content/?kind=topic&limit=50', {
      credentials: 'same-origin', cache: 'no-store', signal: controller.signal
    }).then(function (response) {
      if (!response.ok) throw new Error('topics');
      return response.json();
    }).then(function (data) {
      if (!Array.isArray(data.items)) throw new Error('topics');
      live(data.items.map(card));
    }).catch(function () {
      live([failed()]);
    }).finally(function () {
      clearTimeout(timeout);
      shelf.removeAttribute('aria-busy');
    });
  }

  /* ---- A published Topic --------------------------------------------------
     Everything on the card comes from the record:
     - The picture is the Topic's own where the page has one, then the first
       video's poster, then the first still. A poster is made for YouTube, with
       a headline, a character and the logo on it; beside five pictures of one
       object each it read as an advert among the questions. A Topic with none
       of the three keeps the empty frame, the deep-space gradient the book
       names for empty media, with the spacetime well in it.
     - The tags are the Topic's own subjects, the same ones its page shows.
       What it holds (videos, essay, sources) is a line of text: as tags the
       two sets ran together into eight labels of one kind.
     - A video counts once it is playable. The CMS keeps a titled slot with no
       source for the next one; that slot is what says the Topic is growing.
       Pressing one filters this shelf (see Hashtags below). Here it is a span
       and not a link, because the whole card is already the link around it.
     - "Updated" is the record's updated_at. Nothing promises how often
       something is added, because nothing decides that.
     Follow is the reader library's own slot (production-bridge-core.js mounts
     the button), keyed as the Topic page keys it, so following in one place
     shows in the other. It sits beside the link, laid over the card's foot, so
     a button is never nested in a link. It used to be a small round button over
     the corner of the picture, where it covered the art and had no word. */
  function playable(v){return v&&(v.youtube_url||v.self_hosted_url)&&v.source_type!=='none';}
  function planned(v){return v&&!playable(v)&&String(v.title||'').trim();}
  // Only serve same-origin media; reject protocol-relative and backslash URLs.
  function localUrl(value){
    return typeof value==='string' && /^\/(?![\/\\])[^\s"'<>\\]*$/.test(value) ? value : '';
  }
  function pictures(slug, topic, videos){
    var stills=Array.isArray(topic.stills)?topic.stills:[];
    var urls=videos.filter(playable).map(function(v){return v.poster_url;})
      .concat(stills.map(function(still){return still&&still.image_url;}));
    urls.unshift(art[slug]);
    return urls.map(localUrl).filter(function(url,i,all){return url&&all.indexOf(url)===i;});
  }
  var EMPTY_FRAME='<span class="g-well g-well--faint" aria-hidden="true"></span>';
  function mountPicture(frame, urls){
    if(!urls.length)return;
    var img=document.createElement('img'), index=0;
    img.alt=''; img.loading='lazy'; img.decoding='async';
    img.addEventListener('error',function(){
      index++;
      if(index<urls.length)img.src=urls[index];
      else img.remove();
    });
    frame.insertBefore(img,frame.firstChild);
    img.src=urls[index];
  }

  function card(item){
    var topic=item.topic_data||{};
    var videos=Array.isArray(topic.videos)&&topic.videos.length?topic.videos:(topic.video?[topic.video]:[]);
    var watch=videos.filter(playable),ready=watch.length;
    var coming=videos.filter(planned).length;
    var tags=(Array.isArray(topic.tags)?topic.tags:[]).filter(function(tag){return typeof tag==='string'&&tag.trim();});
    var layers=[];
    if(ready>1)layers.push(ready+' videos');
    else if(ready===1)layers.push(watch[0].duration?watch[0].duration+' video':'Video');
    if((topic.essay||{}).overview_html||(topic.essay||{}).indepth_html||topic.essay_source==='publication')layers.push('Essay');
    if((topic.timeline||[]).length)layers.push('Timeline');
    if((topic.sources||[]).length)layers.push('Sources');
    if((topic.simulation||{}).code)layers.push('Simulation');
    if(((topic.exercise||{}).answers||[]).length)layers.push('Exercise');

    // Said in the line and not on the picture, where it lay over the object.
    if(coming)layers.push('+'+coming+' video'+(coming>1?'s':'')+' in the works');

    var updated=dateLabel(item.updated_at), url=href(item);
    var el=element(
      '<article class="tp-item"><a class="g-card g-video-card tp-card" href="'+esc(url)+'">'+
      '<span class="g-video-card__thumb">'+EMPTY_FRAME+'</span>'+
      '<span class="g-video-card__content">'+
        '<h3 class="g-card__title">'+esc(item.title)+'</h3>'+
        '<p class="g-card__body">'+esc(item.summary||'')+'</p>'+
        (tags.length?'<span class="tp-card__tags">'+tags.map(function(tag){return '<span class="g-tag g-tag--hash" data-tag="'+esc(tag)+'">'+esc(tag)+'</span>';}).join('')+'</span>':'')+
        (layers.length?'<p class="tp-card__has">'+layers.map(function(layer){return '<span class="tp-nobreak">'+esc(layer)+'</span>';}).join(' &middot; ')+'</p>':'')+
        '<span class="tp-card__state"><span class="g-badge g-badge--positive">Open, still growing</span>'+
          (updated?'<span>Updated '+esc(updated)+'</span>':'')+'</span>'+
      '</span></a>'+
      '<span class="rl-slot" data-rl-slot data-rl-relation="following" data-rl-kind="topic" data-rl-key="'+esc('topic-'+item.slug)+'"'+
        ' data-rl-title="'+esc(item.title)+'" data-rl-url="'+esc(url)+'" data-rl-summary="'+esc(topic.hero_lead||item.summary||'')+'"'+
        (tags.length?' data-rl-detail="'+esc(tags[0])+'"':'')+'></span></article>');
    mountPicture(el.querySelector('.g-video-card__thumb'),pictures(item.slug,topic,videos));
    return el;
  }

  /* ---- Search ---------------------------------------------------------------
     Over what a card says, plus a few related words a planned card carries in
     data-tags. Every word typed has to begin a word on the card: matched
     anywhere, "ai" would find "explain" and every card would answer.

     Hashtags. A query that starts with # looks at subjects only, never at the
     words of a card. A subject typed in full shows the Topics that carry
     exactly it, so #AI is not also #AI in biology; until then it matches as a
     beginning. A hashtag anywhere on the site links to /topics?tag=<subject>,
     which fills the box the same way, so what filtered the list is in sight
     and is cleared like any other search. On this page pressing one does it in
     place. The address keeps the tag: such a view can be shared, and Back from
     a Topic returns to it. */
  var bar=document.querySelector('[data-topic-search]'), empty=document.querySelector('[data-topic-empty]');
  var box=bar&&bar.querySelector('input'), count=bar&&bar.querySelector('.result-count');
  function words(text){return String(text).toLowerCase().split(/[^\p{L}\p{N}]+/u).filter(Boolean);}
  function phrase(text){return words(text).join(' ');}
  function subjects(el){return [].map.call(el.querySelectorAll('[data-tag]'),function(t){return phrase(t.getAttribute('data-tag'));});}
  function search(){
    if(!box)return;
    var query=words(box.value), open=0, soon=0, loading=false;
    var hash=box.value.trim().charAt(0)==='#'?phrase(box.value):'';
    var whole=hash&&subjects(shelf).indexOf(hash)>=0;
    [].forEach.call(shelf.children,function(el){
      if(el.matches('.skel, .tp-card--note')){loading=true;return;}
      var hit, hay=words(el.textContent+' '+(el.dataset.tags||''));
      if(hash)hit=subjects(el).some(function(s){return whole?s===hash:s.indexOf(hash)===0;});
      else hit=query.every(function(q){return hay.some(function(word){return word.indexOf(q)===0;});});
      el.classList.toggle('is-hidden',!hit);
      if(hit){if(el.hasAttribute('data-topic-planned'))soon++;else open++;}
    });
    var parts=[];
    if(open)parts.push(open+' open');
    if(soon)parts.push(soon+' planned');
    count.textContent=loading&&!query.length?'':parts.join(' \u00b7 ');
    if(empty)empty.classList.toggle('is-hidden',loading||!query.length||open+soon>0);
  }
  if(box){
    bar.hidden=false;
    var address=function(tag){
      var url=new URL(location.href);
      if((url.searchParams.get('tag')||'')===tag)return;
      if(tag)url.searchParams.set('tag',tag);else url.searchParams.delete('tag');
      history.replaceState(history.state,'',url.href);
    };
    var tagged=new URL(location.href).searchParams.get('tag');
    if(tagged&&phrase(tagged))box.value='#'+tagged.trim();
    box.addEventListener('input',function(){address('');search();});
    shelf.addEventListener('click',function(event){
      var tag=event.target.closest('[data-tag]');
      if(!tag||event.button||event.metaKey||event.ctrlKey||event.shiftKey||event.altKey)return;
      event.preventDefault();
      box.value='#'+tag.getAttribute('data-tag');
      address(tag.getAttribute('data-tag'));
      search();
      bar.scrollIntoView({block:'nearest',behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'});
    });
    if(empty)empty.querySelector('button').addEventListener('click',function(){box.value='';address('');search();box.focus();});
  }

  load();
})();
});
