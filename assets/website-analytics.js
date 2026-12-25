/* Shared public-site GA4 integration. Separate consent purpose from the
   first-party Lab usage statistics (gravitas:consent:v1). No Google requests
   before consent, including cookieless pings or a noscript iframe. */
(function () {
  'use strict';
  var CONTAINER = 'GTM-TXJMFP72';
  var DESTINATION = 'G-VFS0J0GFZB';
  var ORIGIN = 'https://graviquest.com';
  var KEY = 'gravitas:website-analytics:v1';
  var MAX_AGE = 180 * 24 * 60 * 60 * 1000;
  var PAGES = new Map([
    ['/', 'Home'], ['/about', 'About'], ['/topics', 'Topics'], ['/topic', 'Topic'],
    ['/topic-answer-that-looked-right', 'AI in research'],
    ['/topic-is-ai-reliable-in-research', 'AI in research'],
    ['/lab', 'Lab'], ['/learn', 'Learn'], ['/community', 'Community'],
    ['/newsletter', 'Newsletter'], ['/privacy', 'Privacy'], ['/impressum', 'Legal notice'],
    ['/education', 'Education'], ['/education-de', 'Education (German)'],
    ['/prelaunch-feedback', 'Prelaunch feedback'],
    ['/lab-prompt-bias', 'Prompt bias lab'], ['/lab-protein-stability', 'Protein stability lab'],
    ['/lab-scientific-visualization', 'Scientific visualization lab']
  ]);
  var family = document.currentScript && document.currentScript.dataset.pageFamily;
  if (location.origin !== ORIGIN || window.top !== window.self ||
      navigator.webdriver || window.GraviQuestWebsiteAnalytics) return;

  // Public-route allowlist prevents accidental tagging of private/admin shells.
  function page(pathname) {
    var path = (pathname || location.pathname).replace(/\.html$/, '').replace(/\/$/, '') || '/';
    if (path === '/index') path = '/';
    if (PAGES.has(path)) return { path: path, title: PAGES.get(path) };
    if (family === 'topic' && /^\/topic-[a-z0-9]+(?:-[a-z0-9]+)*$/.test(path))
      return { path: '/topic', title: 'Topic' };
    if (family === 'content' && /^\/content\/[a-zA-Z0-9_-]+$/.test(path))
      return { path: '/content', title: 'Published content' };
    return null;
  }

  function choice() {
    try {
      var value = JSON.parse(localStorage.getItem(KEY) || 'null');
      var age = Date.now() - (value && value.decidedAt);
      return value && value.version === 1 && typeof value.allowed === 'boolean' &&
        Number.isFinite(value.decidedAt) && age >= 0 && age < MAX_AGE ? value.allowed : null;
    } catch (_) { return null; }
  }

  function save(allowed) {
    try {
      localStorage.setItem(KEY, JSON.stringify({ version: 1, allowed: allowed, decidedAt: Date.now() }));
    } catch (_) { return false; }
    return choice() === allowed;
  }

  var loaded = false, stopped = false, pending = false, guest = false, revoked = false;
  var disableKey = 'ga-disable-' + DESTINATION;
  window[disableKey] = true;

  function queue() { window.dataLayer.push(arguments); }
  // Allow ordinary public route and campaign parameters, never arbitrary
  // search strings, authentication parameters or free-text user inputs.
  function safeUrl(url) {
    var safe = true;
    url.searchParams.forEach(function (value, key) {
      if (!/^(?:lab|slug|demo|interest|utm_source|utm_medium|utm_campaign|utm_id|utm_content|utm_term)$/.test(key) ||
          !/^[a-zA-Z0-9_-]{1,120}$/.test(value)) safe = false;
    });
    if (url.hash && !/^#[a-zA-Z][a-zA-Z0-9_-]{0,119}$/.test(url.hash)) safe = false;
    return safe;
  }
  function safeContext() { return page() && safeUrl(new URL(location.href)); }
  function safeReferrer() {
    // Drop query/hash and any path on a referrer outside the public origin.
    try {
      var ref = new URL(document.referrer);
      return ref.origin === ORIGIN && safeUrl(ref) && !ref.search && !ref.hash &&
        PAGES.has(ref.pathname) ? ref.origin + ref.pathname : ref.origin;
    } catch (_) { return ''; }
  }

  function load() {
    if (loaded || stopped || revoked || !guest || choice() !== true || !safeContext()) return;
    // Refuse to combine with any other tag installation or unknown data layer.
    if (window.dataLayer || document.getElementById('gq-gtm')) return;
    loaded = true;
    window[disableKey] = false;
    window.dataLayer = [];
    queue('consent', 'default', { analytics_storage: 'denied', ad_storage: 'denied',
      ad_user_data: 'denied', ad_personalization: 'denied' });
    // Keep advertising and user-provided data consent denied. The published
    // Google tag owns page views and enhanced measurement; do not emit manual
    // page_view events or install gtag.js separately.
    queue('set', { page_referrer: safeReferrer(), allow_google_signals: false,
      allow_ad_personalization_signals: false });
    queue('consent', 'update', { analytics_storage: 'granted', ad_storage: 'denied',
      ad_user_data: 'denied', ad_personalization: 'denied' });
    // Google's web GTM bootstrap: dataLayer start event and asynchronous
    // gtm.js in the head, delayed until a valid opt-in (basic consent mode).
    window.dataLayer.push({ 'gtm.start': Date.now(), event: 'gtm.js' });
    var script = document.createElement('script');
    script.id = 'gq-gtm';
    script.async = true;
    script.referrerPolicy = 'no-referrer';
    script.src = 'https://www.googletagmanager.com/gtm.js?id=' + CONTAINER;
    document.head.appendChild(script);
  }

  function clearCookies() {
    document.cookie.split(';').forEach(function (item) {
      var name = item.split('=')[0].trim();
      if (!/^_ga(?:_[A-Za-z0-9]+)?$/.test(name)) return;
      var expired = name + '=; Max-Age=0; Path=/; Secure; SameSite=Lax';
      document.cookie = expired;
      document.cookie = expired + '; Domain=graviquest.com';
    });
  }

  function stop(reload) {
    window[disableKey] = true;
    clearCookies();
    if (!loaded || stopped) return;
    stopped = true;
    // Removing a script element does not unload an executing third-party tag.
    // Reload with consent denied/excluded to end its entire JS context.
    if (reload !== false) location.reload();
  }

  function reconcile() {
    if (!safeContext() || revoked || choice() !== true || document.documentElement.dataset.publicSession === 'member') {
      guest = false;
      stop();
      return;
    }
    if (pending || stopped) return;
    if (guest) { load(); return; }
    // Fail closed on signed-in users (including Core/admin) and unavailable
    // session checks. Reuse the site's public session request when present.
    pending = true;
    var check = window.GQPublicSession ? window.GQPublicSession.get() :
      fetch('/api/auth/me/', { credentials: 'same-origin', cache: 'no-store' }).then(function (r) {
        if (!r.ok) throw new Error('Session unavailable');
        return r.json();
      });
    check.then(function (data) {
      guest = !!data && data.authenticated === false &&
        document.documentElement.dataset.publicSession !== 'member';
      if (guest && choice() === true && safeContext()) load();
    }).catch(function () {}).finally(function () { pending = false; });
  }

  // Separate, specific consent on the same privacy surface. Lab opt-in must
  // never imply Google opt-in (and vice versa).
  function close() {
    var panel = document.getElementById('gq-analytics-consent');
    if (panel) panel.remove();
  }
  function open() {
    if (!page()) return;
    close();
    var panel = document.createElement('section');
    panel.id = 'gq-analytics-consent';
    panel.setAttribute('role', 'dialog');
    panel.setAttribute('aria-label', 'Website analytics privacy choices');
    panel.style.cssText = 'position:fixed;z-index:9999;left:1rem;right:1rem;bottom:1rem;max-width:760px;margin:auto;padding:1rem;background:#111;color:#f5f2ed;border:1px solid #777;border-radius:16px;font:14px/1.45 system-ui,sans-serif';
    panel.innerHTML = '<strong>Website analytics (optional)</strong><p>Allow Google Analytics to measure public page visits and interactions? Google receives usage and device information and uses analytics cookies. This is separate from Lab usage statistics. You can withdraw at any time. <a href="/privacy#cookies-local-storage-and-consent" style="color:inherit">Privacy notice</a>.</p><div style="display:flex;gap:.6rem;flex-wrap:wrap"><button type="button" data-choice="no">Reject analytics</button><button type="button" data-choice="yes">Allow analytics</button></div>';
    panel.querySelectorAll('button').forEach(function (button) {
      button.style.cssText = 'padding:.65rem .9rem;border-radius:999px;border:1px solid #777;background:#f1efec;color:#111;cursor:pointer;font:inherit';
      button.addEventListener('click', function () {
        var allow = button.dataset.choice === 'yes';
        if (!save(allow)) {
          // A failed persistence operation must never turn on tracking.
          if (!allow) { revoked = true; stop(false); }
          close();
          return;
        }
        revoked = !allow;
        close();
        reconcile();
      });
    });
    document.body.appendChild(panel);
    panel.querySelector('button').focus();
  }
  function boot() {
    if (!page()) return;
    var button = document.createElement('button');
    button.id = 'gq-analytics-manage';
    button.type = 'button';
    button.textContent = 'Privacy choices';
    button.style.cssText = 'position:fixed;z-index:9998;left:.75rem;bottom:.75rem;padding:.45rem .7rem;border-radius:999px;border:1px solid #777;background:#111;color:#f5f2ed;font:12px/1 system-ui,sans-serif;cursor:pointer';
    button.addEventListener('click', open);
    document.body.appendChild(button);
    if (choice() === null) open();
    reconcile();
  }

  window.GraviQuestWebsiteAnalytics = { open: open };
  // Google handles history-based page views. These listeners only enforce
  // privacy and consent when the same document navigates.
  ['pushState', 'replaceState'].forEach(function (method) {
    var original = history[method];
    history[method] = function () {
      // Disable the destination before a history change could expose an
      // unsafe URL to Google's automatic history listener.
      if (loaded && arguments[2] != null) {
        try {
          var next = new URL(arguments[2], location.href);
          if (next.origin !== ORIGIN || !page(next.pathname) || !safeUrl(next)) window[disableKey] = true;
        } catch (_) { window[disableKey] = true; }
      }
      var result = original.apply(this, arguments);
      reconcile();
      return result;
    };
  });
  window.addEventListener('popstate', reconcile);
  window.addEventListener('hashchange', reconcile);
  window.addEventListener('pageshow', reconcile);
  window.addEventListener('focus', reconcile);
  window.addEventListener('gq-public-session', function () { guest = false; reconcile(); });
  window.addEventListener('storage', function (e) {
    if (e.key === KEY || e.key === null || e.key === 'gq-session-change') {
      if (e.key === 'gq-session-change') guest = false;
      else revoked = choice() !== true;
      reconcile();
    }
  });
  if (document.readyState === 'complete') boot();
  else document.addEventListener('DOMContentLoaded', boot, { once: true });
})();
