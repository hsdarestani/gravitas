/* Public document enhancement. A direct load still starts the shipped scripts.
   Subsequent routes load only the factories named here, never response scripts. */
(() => {
  'use strict';
  if (window.GQPages || !window.fetch || !window.AbortController || !AbortSignal.any) return;
  const topic = 'topic-answer-that-looked-right';
  const copy = 'ws/copy-published';
  const routes = new Map(Object.entries({
    index: ['hero','landing','topic-01-live','topic-01-essay','topic-rail','forum-live',copy],
    learn: ['hero','learn-hero','landing','public-integrations',copy],
    lab: ['hero','lab-hero','lab-learning-workspace','lab-studio','landing','experiment',copy],
    topics: ['hero','topics-hero','cms-live',copy],
    [topic]: ['topic-talk','topic-annotations','topic-viewpoints','topic-mobile','topic-01-live','topic-01-essay'],
    topic: ['topic-live','forum-live'],
    community: ['hero','community-hero','community-page','forum-live',copy],
    about: ['about-page',copy],
    'prelaunch-feedback': ['prelaunch-feedback'],
    newsletter: [], privacy: [], impressum: []
  }));
  const factories = new Map();
  const owned = ['GQTopic01','GQTopicFeedback','GQTopicArt','GQTopicToc','GQAnnotations',
    'GQTalk','GQViewpoints','GraviLabLearning'];
  const metadata = 'title,meta[name="description"],meta[property^="og:"],meta[name^="twitter:"],link[rel="canonical"]';
  const pageKey = url => url.pathname + url.search;
  const view = path => {
    if (path === '/' || path === '/site') return 'index';
    if (path === '/topic-is-ai-reliable-in-research') return topic;
    return path.slice(1);
  };

  // Each mount owns its side effects. No changes to window methods, prototypes,
  // the persistent shell's event listeners or unrelated network requests.
  function lifetime() {
    const controller = new AbortController();
    const {signal} = controller;
    const disposers = [];
    const cleanup = fn => signal.aborted ? fn() : disposers.push(fn);
    const listen = (target, type, fn, options) => {
      if (signal.aborted) return;
      if (target === window && type === 'load' && document.readyState === 'complete') {
        queueMicrotask(() => { if (!signal.aborted) fn(); });
        return;
      }
      target.addEventListener(type, fn, options);
      cleanup(() => target.removeEventListener(type, fn, options));
    };
    const observer = Type => Type && function (callback, options) {
      const instance = new Type((...args) => { if (!signal.aborted) callback(...args); }, options);
      cleanup(() => instance.disconnect());
      return instance;
    };
    function timers(start, stop, repeat = false) {
      const pending = new Set();
      const cancel = id => { pending.delete(id); stop(id); };
      cleanup(() => pending.forEach(cancel));
      return [function (fn, ...args) {
        if (signal.aborted) return;
        const id = start((...values) => {
          if (!repeat) pending.delete(id);
          if (!signal.aborted) fn(...values);
        }, ...args);
        pending.add(id);
        return id;
      }, cancel];
    }
    const [later, cancel] = timers(window.setTimeout, window.clearTimeout);
    const [every, stop] = timers(window.setInterval, window.clearInterval, true);
    const [frame, cancelFrame] = timers(window.requestAnimationFrame, window.cancelAnimationFrame);
    return {
      signal, cleanup, listen, setTimeout:later, clearTimeout:cancel, setInterval:every,
      clearInterval:stop, requestAnimationFrame:frame, cancelAnimationFrame:cancelFrame,
      ResizeObserver:observer(window.ResizeObserver), MutationObserver:observer(window.MutationObserver),
      IntersectionObserver:observer(window.IntersectionObserver),
      appendOverlay(...nodes) {
        document.body.append(...nodes);
        cleanup(() => nodes.forEach(node => node.remove()));
      },
      async fetch(resource, options = {}) {
        // Preserve writes already submitted. Discard obsolete read results,
        // including their error UI, once their owning view has been removed.
        const read = /^(GET|HEAD)$/i.test(options.method || resource.method || 'GET');
        const original = options.signal || resource.signal;
        try {
          const response = await window.fetch(resource, read ? {...options,
            signal:original ? AbortSignal.any([signal, original]) : signal} : options);
          if (!signal.aborted) return response;
        } catch (error) {
          if (!signal.aborted) throw error;
        }
        // No retained resolver. The disposed promise chain is collectible.
        return new Promise(() => {});
      },
      dispose() {
        controller.abort();
        for (const fn of disposers.reverse()) {
          try { fn(); } catch (error) { console.warn('Page cleanup', error); }
        }
        for (const name of owned) delete window[name];
      }
    };
  }

  let life = lifetime(), ready = false, current = pageKey(location), pending;
  window.GQPages = Object.freeze({
    replace(path) {
      const url = new URL(path, location.href);
      if (!ready || url.origin !== location.origin || !routes.has(view(url.pathname))) return false;
      navigate(url, false, true);
      return true;
    },
    define(name, mount) {
      if (factories.has(name)) return;
      factories.set(name, mount);
      if (!ready) mount(life);
    }
  });

  async function prepare(name) {
    const jobs = routes.get(name).filter(id => !factories.has(id))
      .map(id => import('/assets/' + id + '.js?v=spa3'));
    if (name === 'lab' || name === topic) {
      if (!window.GravitasIcons) jobs.push(import('./gravitas-icons.js?v=20261121-src1'));
    }
    if (name === 'lab') {
      if (!window.GraviScienceCoach) jobs.push(import('./science-pulsar-guide.js?v=guided-experiment'));
      if (!window.GraviLabController) jobs.push(import('./lab-controller.js?v=scoped-commands-v1'));
      if (!window.GraviLabUsage) jobs.push(import('./lab-usage.js?v=20261102-admin1'));
      jobs.push(import('./ws/ws-select.js?v=20261016-task1').then(m => m.installSelects()));
      if (!window.GravitasConsent) {
        window.GRAVITAS_OPTIONAL_ANALYTICS = true;
        window.GRAVITAS_CONSENT_INLINE = true;
        jobs.push(import('./consent.js?v=20261102-lab-usage1'));
      }
    }
    await Promise.all(jobs);
    if (!routes.get(name).every(id => factories.has(id))) throw Error('Missing page initializer');
  }

  // Load page styles without changing the currently visible document.
  const styles = new Map();
  async function stylesFor(doc, url, signal) {
    signal.throwIfAborted();
    const wanted = new Set();
    await Promise.all(Array.from(doc.querySelectorAll('head link[rel="stylesheet"]'), el => {
      const href = new URL(el.getAttribute('href'), url);
      if (href.origin !== location.origin || !/^\/assets\/[\w-]+\.css$/.test(href.pathname)) return;
      wanted.add(href.href);
      if (styles.has(href.href)) return;
      return new Promise((resolve, reject) => {
        const link = document.createElement('link');
        link.rel = 'stylesheet';
        link.media = 'not all';
        link.href = href.href;
        const failed = () => { link.remove(); reject(Error('Stylesheet unavailable')); };
        signal.addEventListener('abort', failed, {once:true});
        link.onerror = failed;
        link.onload = () => {
          signal.removeEventListener('abort', failed);
          styles.set(href.href, link);
          resolve();
        };
        document.head.append(link);
      });
    }));
    return wanted;
  }

  function syncHead(doc, url) {
    const nodes = [...doc.head.querySelectorAll(metadata)];
    document.head.querySelectorAll(metadata).forEach(el => el.remove());
    for (const node of nodes) {
      if (node.localName === 'link') node.href = new URL(node.getAttribute('href'), url).href;
      document.head.append(document.importNode(node, true));
    }
    document.documentElement.lang = doc.documentElement.lang || 'en';
    document.querySelectorAll('.g-nav a').forEach(link => {
      if (link.pathname === url.pathname) link.setAttribute('aria-current','page');
      else link.removeAttribute('aria-current');
    });
  }

  const positions = new Map();
  function remember() {
    const key = history.state?.gqEntry;
    if (key) positions.set(key, scrollY);
    if (positions.size > 100) positions.delete(positions.keys().next().value);
  }
  function position(url, y) {
    if (y != null) return scrollTo({top:y, behavior:'instant'});
    const anchor = url.hash && document.getElementById(decodeURIComponent(url.hash.slice(1)));
    if (anchor) anchor.scrollIntoView({behavior:'instant'});
    else scrollTo({top:0, behavior:'instant'});
  }

  async function navigate(url, back, replace = false) {
    pending?.abort();
    const request = pending = new AbortController();
    const {signal} = request;
    const destination = back ? positions.get(history.state?.gqEntry) : null;
    const fallback = () => {
      if (pending !== request) return;
      pending = null;
      request.abort();
      if (back || location.href === url.href) location.reload();
      else if (replace) location.replace(url.href);
      else location.assign(url.href);
    };
    const timeout = setTimeout(fallback, 12000);
    try {
      const response = await fetch(url, {signal, credentials:'same-origin', headers:{Accept:'text/html'}});
      if (!response.ok || !response.headers.get('content-type')?.includes('text/html'))
        throw Error('Not a public page');
      const name = view(url.pathname);
      const target = response.redirected ? new URL(response.url) : url;
      if (target.origin !== location.origin || view(target.pathname) !== name)
        throw Error('Unexpected public redirect');
      if (response.redirected) target.hash = url.hash;
      const doc = new DOMParser().parseFromString(await response.text(), 'text/html');
      const next = doc.querySelector('main#main');
      if (!next || next.dataset.gqPage !== name || !doc.title || doc.querySelectorAll('#main').length !== 1)
        throw Error('Unexpected public document');
      // Script elements in a parsed response are never used as instructions.
      next.querySelectorAll('script,base').forEach(el => el.remove());
      for (const el of [next, ...next.querySelectorAll('*')]) {
        for (const attr of el.attributes) {
          if (/^on|^srcdoc$/i.test(attr.name) || /^javascript:/i.test(attr.value.replace(/\s/g,'')))
            throw Error('Unsupported active markup');
        }
      }
      const [wanted] = await Promise.all([stylesFor(doc,target,signal), prepare(name)]);
      if (signal.aborted) return;
      const main = document.importNode(next, true);
      const old = document.querySelector('main#main');
      if (!back) {
        remember();
        history[replace ? 'replaceState' : 'pushState']({gqEntry:crypto.randomUUID()}, '', target.href);
      } else if (target.href !== url.href) {
        history.replaceState(history.state, '', target.href);
      }
      current = pageKey(target);
      life.dispose();
      life = lifetime();
      life.copyPage = name === 'index' ? 'home' : name;
      for (const [href,link] of styles) link.media = wanted.has(href) ? 'all' : 'not all';
      // Restore the server's cascade order even after visiting a page twice.
      // Moving a <link> makes the browser apply its sheet again a moment later.
      const restyled = Promise.all(Array.from(wanted, href => new Promise(resolve => {
        const link = styles.get(href);
        link.addEventListener('load', resolve, {once:true});
        link.addEventListener('error', resolve, {once:true});
        document.head.append(link);
      })));
      document.body.toggleAttribute('data-forum-community', name === 'community');
      syncHead(doc, target);
      old.replaceWith(main);
      factories.get('site-content')(life);
      for (const id of routes.get(name)) factories.get(id)(life);
      window.GravitasChat?.updateContext?.({page:target.pathname});
      if (!main.hasAttribute('tabindex')) main.tabIndex = -1;
      main.focus({preventScroll:true});
      position(target, destination);
      // An anchor measured before those sheets apply is thousands of pixels
      // out, so it is found again once they have.
      if (target.hash && destination == null) restyled.then(() => {
        if (main.isConnected && location.href === target.href) position(target);
      });
      if (!matchMedia('(prefers-reduced-motion: reduce)').matches && main.animate) {
        main.animate([{opacity:0.94,translate:'0 4px'},{opacity:1,translate:'0 0'}],
          {duration:160, easing:'ease-out'});
      }
      window.dispatchEvent(new CustomEvent('gq:navigation', {detail:{url:target.href, page:name}}));
    } catch (error) {
      if (!signal.aborted) { console.warn("Native navigation fallback", error); fallback(); }
    } finally {
      clearTimeout(timeout);
      if (pending === request) pending = null;
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    ready = true;
    const name = document.querySelector('main#main')?.dataset.gqPage;
    if (!routes.has(name) || !factories.has('site-content') || !crypto.randomUUID) return;
    document.querySelectorAll('head link[rel="stylesheet"]').forEach(link => {
      const url = new URL(link.href);
      if (url.origin === location.origin && url.pathname.startsWith('/assets/')) styles.set(link.href, link);
    });
    current = pageKey(location);
    history.replaceState({...history.state,gqEntry:crypto.randomUUID()}, '', location.href);
    document.addEventListener('click', event => {
      if (event.defaultPrevented || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const a = event.target.closest?.('a[href]');
      if (!a || a.target && a.target !== '_self' || a.hasAttribute('download') ||
          a.closest('[data-no-spa],[contenteditable]') || a.relList.contains('external')) return;
      if (!(a instanceof HTMLAnchorElement)) return;
      const url = new URL(a.href, location.href);
      if (url.origin !== location.origin || !routes.has(view(url.pathname))) return;
      if (pageKey(url) === pageKey(location) && (pageKey(url) === current || url.hash)) {
        pending?.abort();
        if (!url.hash && !location.hash) { event.preventDefault(); position(url); }
        return;
      }
      event.preventDefault();
      navigate(url, false);
    });
    window.addEventListener('scroll', () => { if (!pending) remember(); }, {passive:true});
    window.addEventListener('popstate', () => {
      pending?.abort();
      if (pageKey(location) === current) return;
      if (routes.has(view(location.pathname))) navigate(new URL(location.href), true);
      else location.reload();
    }, true);
    window.addEventListener('pagehide', () => pending?.abort());
  }, {once:true});
})();
