/* Persistent public-site navigation. Pages remain server-rendered for SEO and
   deep links, while compatible same-origin document links update only #main.
   The header, account controls, saved drawer and footer stay mounted. */
(function () {
  'use strict';
  if (window.__GQ_NAVIGATION__) return;
  window.__GQ_NAVIGATION__ = true;
  var main = document.getElementById('main');
  // Topic 01 has a stateful editor/reader lifecycle. Its own scripts own
  // hash navigation and data loading, so preserve that contextual surface
  // instead of replacing its main element through the generic shell.
  if (!main || !window.fetch || !window.DOMParser || document.querySelector('[data-topic-01-shell]')) return;
  var pending = null;
  var cache = new Map();
  var sharedScripts = /(?:^|\/)(?:site|public-session|production-bridge|production-bridge-core|navigation)\.js(?:\?|$)/;
  var external = function (url) { return url && new URL(url, location.href).origin === location.origin; };
  function eligible(a, url) {
    // Hash links on the current document must remain native. This preserves
    // section scrolling and avoids refetching the whole page when a URL carries
    // a campaign query string that the anchor itself omits.
    if (!a || !url || url.origin !== location.origin || (url.pathname === location.pathname && url.hash)) return false;
    // The persistent shell owns site-wide section navigation. Content-local
    // links keep their page-specific lifecycle and native anchor behavior.
    if (!a.closest('.g-header, .g-footer')) return false;
    if (a.target && a.target !== '_self' || a.hasAttribute('download') || a.closest('[data-no-spa]')) return false;
    if (/^(?:mailto:|tel:|javascript:)/i.test(a.href) || /^\/api\//.test(url.pathname)) return false;
    if (/\.(?:pdf|zip|png|jpe?g|gif|svg|webp|mp4)$/i.test(url.pathname)) return false;
    return true;
  }
  function syncHead(doc, url) {
    document.title = doc.title;
    ['description','og:type','og:url','og:title','og:description','og:image','twitter:card','twitter:title','twitter:description','twitter:image'].forEach(function (key) {
      var selector = key.indexOf('og:') === 0 ? 'meta[property="' + key + '"]' : 'meta[name="' + key + '"]';
      var source = doc.head.querySelector(selector), target = document.head.querySelector(selector);
      if (source && target) target.setAttribute('content', source.getAttribute('content') || '');
      else if (source) document.head.appendChild(source.cloneNode(true));
    });
    var canonical = doc.head.querySelector('link[rel="canonical"]');
    if (canonical) {
      var current = document.head.querySelector('link[rel="canonical"]');
      if (current) current.href = canonical.href; else document.head.appendChild(canonical.cloneNode(true));
    }
    document.documentElement.lang = doc.documentElement.lang || document.documentElement.lang;
    history.replaceState(history.state, '', url.href);
  }
  function runPageScripts(doc) {
    var pendingScripts = [];
    Array.prototype.forEach.call(doc.querySelectorAll('script'), function (old) {
      var src = old.src;
      if (src && sharedScripts.test(src)) return;
      var script = document.createElement('script');
      // Preserve the execution contract of the source document. In
      // particular, lab.html contains an inline module and copy-published.js
      // carries data-copy-page. Dropping either attribute turns a module into
      // a classic script or makes the public copy endpoint request
      // `/copy/undefined/` during shell navigation.
      Array.prototype.forEach.call(old.attributes, function (attr) {
        if (!['src', 'async', 'defer'].includes(attr.name)) script.setAttribute(attr.name, attr.value);
      });
      if (src && external(src)) {
        script.src = src;
        script.async = false;
        pendingScripts.push(new Promise(function (resolve) {
          script.addEventListener('load', resolve, { once: true });
          script.addEventListener('error', resolve, { once: true });
        }));
      } else if (!src) script.textContent = old.textContent;
      else return;
      script.async = false;
      document.body.appendChild(script);
    });
    return Promise.all(pendingScripts);
  }
  function makeContentVisible() {
    // Shell navigation replaces #main without rerunning the shared site.js.
    // Reveal classes from the fetched document must never leave the new page
    // blank while page-specific scripts start up.
    if (window.gravitasRevealContent) window.gravitasRevealContent(main);
    else main.querySelectorAll('.rv').forEach(function (element) { element.classList.add('in'); });
  }
  function load(url) {
    if (pending) pending.abort();
    pending = new AbortController();
    var request = pending;
    document.documentElement.classList.add('gq-navigating');
    return (cache.get(url.href) || fetch(url.href, { credentials: 'same-origin', headers: { Accept: 'text/html' }, signal: request.signal }).then(function (r) {
      if (!r.ok) throw new Error('navigation ' + r.status);
      return r.text();
    }).then(function (html) { var d = new DOMParser().parseFromString(html, 'text/html'); cache.set(url.href, d); return d; }))
      .then(function (doc) {
        var next = doc.getElementById('main');
        if (!next) throw new Error('missing main');
        var y = window.scrollY;
        main.replaceChildren.apply(main, Array.prototype.slice.call(next.childNodes).map(function (node) { return document.importNode(node, true); }));
        main.className = next.className;
        Array.prototype.slice.call(next.attributes).forEach(function (attr) { if (attr.name !== 'id' && attr.name !== 'class') main.setAttribute(attr.name, attr.value); });
        syncHead(doc, url);
        document.querySelectorAll('.g-nav a').forEach(function (link) { link.toggleAttribute('aria-current', new URL(link.href, location.href).pathname === url.pathname); });
        makeContentVisible();
        runPageScripts(doc);
        window.scrollTo({ top: url.hash ? (document.querySelector(url.hash)?.offsetTop || 0) : 0, behavior: 'instant' });
        window.dispatchEvent(new CustomEvent('gq:navigation', { detail: { url: url.href } }));
      }).finally(function () { if (pending === request) pending = null; document.documentElement.classList.remove('gq-navigating'); });
  }
  document.addEventListener('click', function (event) {
    var a = event.target.closest && event.target.closest('a');
    if (!eligible(a, a && new URL(a.href, location.href))) return;
    event.preventDefault();
    var url = new URL(a.href, location.href);
    history.pushState({ gq: true }, '', url.href);
    load(url).catch(function () { location.href = url.href; });
  });
  window.addEventListener('popstate', function () { load(new URL(location.href)).catch(function () { location.reload(); }); });
})();
