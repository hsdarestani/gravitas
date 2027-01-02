/* The Topic page on a phone: the line under the header (the way back, and
   the open section, which opens the contents), the sheet, and the list of parts
   on Overview.

   The sheet is the contents rail itself (.tq-toc), not a copy, so its entries,
   its reading progress and its links stay the ones topic-01-live.js draws and
   routes. This file only opens and closes it. It listens for the section the
   page opens (gq:topic-section) and never decides one.

   Everything is drawn at every width and shown at 760px and under
   (topic-mobile.css), so turning a tablet needs no second pass here. It loads
   before topic-01-live.js, which announces the first section.

   public-router.js swaps pages without a reload, so everything set outside
   <main> here (listeners, the scrim, classes on html and body) is given back
   when the page leaves. */
(globalThis.GQPages?.define || ((name, mount) => mount()))('topic-mobile', function (pageLife) {
  const listen = pageLife?.listen || ((target, ...args) => target.addEventListener(...args));
  const appendOverlay = pageLife?.appendOverlay || ((...nodes) => document.body.append(...nodes));
(function () {
  'use strict';
  var shell = document.querySelector('[data-topic-01-shell]');
  var nav = shell && shell.querySelector('[data-t1-toc]');
  if (!nav) return;
  var phone = matchMedia('(max-width: 760px)');

  function svg(path) { return '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="' + path + '"/></svg>'; }
  function make(tag, cls, html) { var n = document.createElement(tag); n.className = cls; n.innerHTML = html || ''; return n; }
  function glyph(section) { return window.GravitasIcons ? window.GravitasIcons.icon(section.getAttribute('data-toc-icon'), '') : ''; }
  function sections() { return Array.prototype.slice.call(shell.querySelectorAll('.tq-sec:not([data-empty])')); }

  /* ---- The line under the header, and the sheet it opens ---- */
  var bar = make('div', 'tqm-bar', '<a class="tqm-back" href="/topics">' + svg('M14.5 6l-6 6 6 6') + '<span>Topics</span></a>' +
    '<button class="tqm-open" type="button" aria-haspopup="dialog" aria-expanded="false" aria-controls="tqm-contents"><b></b>' + svg('M6 9.5l6 6 6-6') + '</button>');
  var back = bar.firstChild, opener = bar.lastChild;
  shell.prepend(bar);
  var scrim = make('div', 'tqm-scrim');
  var head = make('div', 'tqm-sheet__head', '<b>In This Topic</b><button class="tqm-sheet__x" type="button" aria-label="Close">' + svg('M6 6l12 12M18 6L6 18') + '</button>');
  nav.id = 'tqm-contents';
  nav.prepend(head);
  appendOverlay(scrim);

  function close(refocus) {
    if (!nav.classList.contains('is-open')) return;
    nav.classList.remove('is-open'); scrim.classList.remove('is-open');
    document.documentElement.classList.remove('tqm-locked');
    nav.removeAttribute('role'); nav.removeAttribute('aria-modal');
    opener.setAttribute('aria-expanded', 'false');
    if (refocus) opener.focus({ preventScroll: true });
  }
  function open() {
    nav.classList.add('is-open'); scrim.classList.add('is-open');
    document.documentElement.classList.add('tqm-locked');
    nav.setAttribute('role', 'dialog'); nav.setAttribute('aria-modal', 'true');
    opener.setAttribute('aria-expanded', 'true');
    head.querySelector('button').focus({ preventScroll: true });
  }
  opener.addEventListener('click', open);
  scrim.addEventListener('click', function () { close(true); });
  nav.addEventListener('click', function (event) {
    if (event.target.closest('.tqm-sheet__x')) close(true);
    else if (event.target.closest('a')) close(false);
  });
  listen(document, 'keydown', function (event) {
    if (!nav.classList.contains('is-open')) return;
    if (event.key === 'Escape') { close(true); return; }
    if (event.key !== 'Tab') return;
    var stops = Array.prototype.filter.call(nav.querySelectorAll('a, button'), function (n) { return n.offsetParent !== null; });
    var first = stops[0], last = stops[stops.length - 1];
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
  });
  listen(phone, 'change', function () { close(false); });

  /* ---- Reading: down hides the line and Pulsar, up brings them back ----
     A few pixels of travel either way are ignored, or a resting thumb would
     flicker them. The ends of the page always show them. */
  var root = document.documentElement, mark = window.scrollY, revealTimer;
  var later = pageLife?.setTimeout || window.setTimeout;
  var cancelLater = pageLife?.clearTimeout || window.clearTimeout;
  function reading(on) {
    root.classList.toggle('tqm-reading', on);
    if (revealTimer) { cancelLater(revealTimer); revealTimer = undefined; }
    if (on) {
      /* WebKit can coalesce a short down/up pair into one scroll event. Keep
         the launcher out of the reading flow, then restore it after the
         browser has settled so it cannot remain inaccessible at rest. */
      revealTimer = later(function () {
        revealTimer = undefined;
        if (!root.classList.contains('tqm-locked') && phone.matches) reading(false);
      }, 700);
    }
  }
  listen(window, 'scroll', function () {
    if (root.classList.contains('tqm-locked')) return;
    var y = window.scrollY, end = root.scrollHeight - window.innerHeight;
    if (!phone.matches || y < 80 || y > end - 40) { mark = y; reading(false); return; }
    if (Math.abs(y - mark) < 12) return;
    reading(y > mark); mark = y;
  }, { passive: true });

  /* ---- Overview: every part, and the longer description on request ---- */
  function drawIndex(list) {
    var overview = shell.querySelector('#overview');
    if (!overview || overview.querySelector('.tqm-index')) return;
    var index = make('nav', 'tqm-index', '<h3>In This Topic</h3><ol>' + list.filter(function (s) { return s !== overview; }).map(function (s) {
      return '<li><a href="#' + s.id + '" data-toc-go="' + s.id + '"><span class="tqm-index__ic">' + glyph(s) + '</span><span><b></b><small></small></span>' + svg('M9.5 6l6 6-6 6') + '</a></li>';
    }).join('') + '</ol>');
    index.setAttribute('aria-label', 'Parts of this Topic');
    index.querySelectorAll('a').forEach(function (a) {
      var s = document.getElementById(a.getAttribute('data-toc-go'));
      a.querySelector('b').textContent = s.getAttribute('data-toc');
      a.querySelector('small').textContent = s.getAttribute('data-toc-hint') || '';
    });
    var body = overview.querySelector('[data-t1="overview"]');
    var desc = body.querySelector('.tq-ovw__desc');
    if (desc) {
      var more = make('button', 'tqm-more', 'Read More');
      more.type = 'button';
      desc.classList.add('is-short');
      more.addEventListener('click', function () { desc.classList.remove('is-short'); more.remove(); });
      body.append(more);
    }
    body.after(index);
  }

  pageLife?.cleanup(function () {
    if (revealTimer) cancelLater(revealTimer);
    root.classList.remove('tqm-reading', 'tqm-locked');
    document.body.classList.remove('tqm-inside');
  });

  listen(document, 'gq:topic-section', function (event) {
    var list = sections();
    var at = list.findIndex(function (s) { return s.id === event.detail.id; });
    if (at < 0) return;
    var inside = list[at].id !== 'overview';
    drawIndex(list);
    document.body.classList.toggle('tqm-inside', inside);
    reading(false); mark = window.scrollY;
    opener.querySelector('b').textContent = list[at].getAttribute('data-toc');
    opener.setAttribute('aria-label', list[at].getAttribute('data-toc') + ', part ' + (at + 1) + ' of ' + list.length + '. Open contents');
    back.querySelector('span').textContent = inside ? shell.querySelector('[data-t1="title"]').textContent : 'Topics';
    back.href = inside ? '#overview' : '/topics';
    if (inside) back.setAttribute('data-toc-go', 'overview'); else back.removeAttribute('data-toc-go');
  });
})();
});
