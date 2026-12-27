(globalThis.GQPages?.define || ((name, mount) => mount()))('cms-live', function (pageLife) {
  const { fetch, setTimeout, clearTimeout } = pageLife || globalThis;
(function () {
  'use strict';
  if (location.pathname !== '/topics') return;
  var target=document.querySelector('[data-filterable]');
  if (!target || target.hasAttribute('data-cms-topics-mounted')) return;
  target.setAttribute('data-cms-topics-mounted', '');

  function esc(value){return String(value==null?'':value).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#039;');}
  function dateLabel(value){if(!value)return'';var d=new Date(value);return Number.isNaN(d.getTime())?'':d.toLocaleDateString('en-GB',{year:'numeric',month:'short',day:'numeric'});}
  function href(item){var page=(item.topic_data||{}).page_url;return /^\/[a-z0-9-]+(?:\.html)?$/.test(page||'')?page.replace(/\.html$/,''):'/topic?slug='+encodeURIComponent(item.slug);}

  var parent=target.parentElement;
  if(parent){var filters=parent.querySelector('.filters');if(filters)filters.remove();var empty=parent.querySelector('.empty');if(empty)empty.remove();}
  /* Bones in the shape of the cards below (the brand book's Skeletons: a
     card, loading), two of them, so nothing jumps when the cards arrive. */
  var one='<div class="g-card g-video-card"><span class="g-video-card__thumb"></span><div class="g-video-card__content"><span class="skel__line skel__line--title"></span><span class="skel__line"></span><span class="skel__line skel__line--meta"></span></div></div>';
  var bone='<div class="skel g-grid g-grid--3 tp-shelf" role="status"><span class="g-visually-hidden">Loading published Topics</span>'+one+one+'</div>';
  function load() {
    target.innerHTML = bone;
    target.setAttribute('aria-busy', 'true');
    var controller = new AbortController();
    var timeout = setTimeout(function () { controller.abort(); }, 12000);
    return fetch('/api/content/?kind=topic&limit=50', {
      credentials: 'same-origin', cache: 'no-store', signal: controller.signal
    }).then(function (response) {
      if (!response.ok) throw new Error('topics');
      return response.json();
    }).then(function (data) {
      if (!Array.isArray(data.items)) throw new Error('topics');
      render(data.items);
    }).catch(function () {
      target.innerHTML = '<div class="g-cms-empty"><p class="g-muted" role="status">Published topics are temporarily unavailable.</p>' +
        '<button type="button" class="g-btn g-btn--secondary g-btn--sm">Try again</button></div>';
      target.querySelector('button').addEventListener('click', load, { once: true });
    }).finally(function () {
      clearTimeout(timeout);
      target.removeAttribute('aria-busy');
    });
  }

  /* ---- The shelf (2026-12-17) ---------------------------------------------
     Each Topic used to be one text row, the same .entry an essay gets. It is
     now the brand book's video card (.g-card.g-video-card: a 16:9 frame over
     the card body), three to a row in .g-grid--3, and the row ends on a card
     for the Topics still to come, which took over the "What should we weigh
     next?" callout that sat under the list. Nothing here is a component of
     its own: frame, tags, badge, well and Planned chip are all in the book.

     Everything on the card comes from the record:
     - The picture is the first video's poster, then the first still. A Topic
       with neither keeps the empty frame, the deep-space gradient the book
       names for empty media, with the spacetime well in it.
     - A video counts once it is playable. The CMS keeps a titled slot with no
       source for the next one; that slot used to be counted ("3 videos" with
       two to watch) and is now what says the Topic is still growing.
     - "Updated" is the record's updated_at. Nothing promises how often
       something is added, because nothing decides that.
     No eyebrow: on the Topics page every card is a Topic. The card stays an
     a.entry with an .entry__meta, which is what the reader library's Follow
     control looks for on a card. */
  function playable(v){return v&&(v.youtube_url||v.self_hosted_url)&&v.source_type!=='none';}
  function planned(v){return v&&!playable(v)&&String(v.title||'').trim();}
  // Only serve same-origin media; reject protocol-relative and backslash URLs.
  function localUrl(value){
    return typeof value==='string' && /^\/(?![\/\\])[^\s"'<>\\]*$/.test(value) ? value : '';
  }
  function pictures(topic, videos){
    var stills=Array.isArray(topic.stills)?topic.stills:[];
    var urls=videos.filter(playable).map(function(v){return v.poster_url;})
      .concat(stills.map(function(still){return still&&still.image_url;}));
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
    var layers=[];
    if(ready>1)layers.push(ready+' videos');
    else if(ready===1)layers.push(watch[0].duration?watch[0].duration+' video':'Video');
    if((topic.essay||{}).overview_html||(topic.essay||{}).indepth_html||topic.essay_source==='publication')layers.push('Essay');
    if((topic.timeline||[]).length)layers.push('Timeline');
    if((topic.sources||[]).length)layers.push('Sources');
    if((topic.simulation||{}).code)layers.push('Simulation');
    if(((topic.exercise||{}).answers||[]).length)layers.push('Exercise');

    var updated=dateLabel(item.updated_at);

    var a=document.createElement('a');
    a.className='g-card g-video-card entry tp-card';
    a.href=href(item);
    a.innerHTML=
      '<span class="g-video-card__thumb">'+EMPTY_FRAME+
        (coming?'<span class="g-video-card__duration">+'+coming+' video'+(coming>1?'s':'')+' in the works</span>':'')+
      '</span>'+
      '<span class="g-video-card__content">'+
        '<h3 class="g-card__title">'+esc(item.title)+'</h3>'+
        '<p class="g-card__body">'+esc(item.summary||'')+'</p>'+
        '<span class="tp-card__tags">'+layers.map(function(l){return '<span class="g-tag">'+esc(l)+'</span>';}).join('')+'</span>'+
        '<span class="g-card__meta entry__meta"><span class="g-badge g-badge--positive">Open, still growing</span>'+
          (updated?'<span>Updated '+esc(updated)+'</span>':'')+'</span>'+
      '</span>';
    mountPicture(a.querySelector('.g-video-card__thumb'),pictures(topic,videos));
    return a;
  }

  /* The Topics still to come: the book's card that is not a link, with its
     Planned chip, over the empty frame. It names no question, because none is
     chosen until members have weighed in, and links to where that happens. */
  function soon(){
    var el=document.createElement('div');
    el.className='g-card g-video-card tp-card';
    el.innerHTML=
      '<span class="g-video-card__thumb">'+EMPTY_FRAME+'</span>'+
      '<span class="g-video-card__content">'+
        '<h3 class="g-card__title">More Topics on the Way</h3>'+
        '<p class="g-card__body">Every Topic starts as one question. Members propose them and vote on which one we take on next. <a href="/community">See how that works</a>.</p>'+
        '<span class="g-card__meta"><span class="g-tag">Planned</span></span>'+
      '</span>';
    return el;
  }

  function render(items) {
    target.innerHTML='';
    if(!items.length){target.innerHTML='<div class="g-cms-empty"><h2>No published topics yet.</h2></div>';return;}
    var shelf=document.createElement('div');
    shelf.className='g-grid g-grid--3 tp-shelf';
    items.forEach(function(item){shelf.appendChild(card(item));});
    shelf.appendChild(soon());
    target.appendChild(shelf);
    // Keep the original editorial callout as a no-JS / API-failure fallback.
    var callout=parent&&parent.querySelector('[data-topic-shelf-fallback]');
    if(callout)callout.hidden=true;
  }

  load();
})();
});
