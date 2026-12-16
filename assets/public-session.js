/* One authoritative session read shared by the public page's consumers.
   The short-lived cookie controls presentation only. */
(function () {
  'use strict';
  var root = document.documentElement;
  var pending, confirmed, validatedHint, timer, publishedHint;
  var nativeFetch = window.fetch.bind(window);

  function hint() {
    var match = document.cookie.match(/(?:^|;\s*)__Host-gq-session-ui=(guest|[a-f0-9]{24})\.(\d{10})(?:;|$)/);
    if (!match || Number(match[2]) * 1000 <= Date.now()) return null;
    return { key: match[1], until: Number(match[2]) * 1000 };
  }

  function publish() {
    var value = hint();
    var next = !value ? 'pending' : value.key === 'guest' ? 'guest' : 'member';
    var previous = root.dataset.publicSession;
    root.dataset.publicSession = next;
    clearTimeout(timer);
    if (value) timer = setTimeout(refresh, value.until - Date.now() + 50);
    var key = value && value.key;
    if (previous !== next || publishedHint !== key) {
      publishedHint = key;
      window.dispatchEvent(new Event('gq-public-session'));
    }
    return value;
  }

  function get(force) {
    var current = hint();
    if (pending) return pending;
    if (!force && current && confirmed && current.key === validatedHint) return Promise.resolve(confirmed);
    pending = nativeFetch('/api/auth/me/', {
      credentials: 'same-origin', cache: 'no-store', headers: { Accept: 'application/json' }
    }).then(function (response) {
      if (!response.ok) throw new Error('Session temporarily unavailable');
      return response.json();
    }).then(function (data) {
      confirmed = data;
      var value = publish();
      validatedHint = value && value.key;
      return data;
    }).finally(function () { pending = null; });
    return pending;
  }

  function refresh() {
    var current = publish();
    if (!current || (confirmed && current.key !== validatedHint)) {
      get().catch(function () {});
    }
  }

  function changed() {
    confirmed = null;
    publish();
    try { localStorage.setItem('gq-session-change', String(Date.now())); } catch (error) {}
  }

  window.GQPublicSession = { get: get, changed: changed, hint: hint };
  window.addEventListener('storage', function (event) {
    if (event.key !== 'gq-session-change') return;
    confirmed = null;
    refresh();
  });
  window.addEventListener('pageshow', refresh);
  document.addEventListener('visibilitychange', function () { if (!document.hidden) refresh(); });
  publish();
})();
