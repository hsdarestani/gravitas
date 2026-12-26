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
  /* Three rows in the shape of .entry (see the Skeletons section of the brand
     book), so the list does not jump when the real rows replace them. */
  var bone='<div class="entry"><span class="entry__type"><span class="skel__line skel__line--short"></span></span><div><span class="skel__line skel__line--title"></span><span class="skel__line skel__line--lead"></span><span class="skel__line skel__line--meta"></span></div></div>';
  function load() {
    target.innerHTML = '<div class="skel" role="status"><span class="g-visually-hidden">Loading published Topics</span>' + bone + bone + bone + '</div>';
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

  function render(items) {
    target.innerHTML='';
    if(!items.length){target.innerHTML='<div class="g-cms-empty"><h2>No published topics yet.</h2></div>';return;}
    items.forEach(function(item,index){
      var topic=item.topic_data||{};
      var parts=[];
      var videos=Array.isArray(topic.videos)?topic.videos:[];
      if(videos.length>1)parts.push(videos.length+' videos');
      else if((topic.video||{}).duration)parts.push((topic.video||{}).duration+' video');
      if((topic.essay||{}).overview_html|| (topic.essay||{}).indepth_html||topic.essay_source==='publication')parts.push('Essay');
      if((topic.timeline||[]).length)parts.push('Timeline');
      if((topic.sources||[]).length)parts.push('Sources');
      if((topic.simulation||{}).code)parts.push('Simulation');
      if(((topic.exercise||{}).answers||[]).length)parts.push('Exercise');
      var a=document.createElement('a');
      a.className='entry';
      a.href=href(item);
      a.innerHTML='<span class="entry__type">'+'Topic'+'</span><div>' +
        '<h3>'+esc(item.title)+'</h3><p>'+esc(item.summary||'')+'</p>' +
        '<div class="entry__meta"><span>'+esc(parts.join(' · ')||'Topic')+'</span><span>'+(item.published_at?esc(dateLabel(item.published_at)):'Open')+'</span></div></div>';
      target.appendChild(a);
    });
  }

  load();
})();
});
