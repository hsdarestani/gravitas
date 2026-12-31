(globalThis.GQPages?.define || ((name, mount) => mount()))('topic-rail', function (pageLife) {
  const { requestAnimationFrame, setTimeout, clearTimeout, ResizeObserver } = pageLife || globalThis;
  const listen = pageLife?.listen || ((target, ...args) => target.addEventListener(...args));
/* Topic rail — the "Start here" reel under the landing hero -----------------
 *
 * The earlier version of this file did two things on top of the scroller: it
 * took the mouse wheel while the pointer was over the rail, and it paged the
 * rail on a timer while nobody was pointing at it. Both were reasons the
 * section was removed on 2026-11-02, and neither came back with it on
 * 2026-11-06. A vertical wheel always scrolls the page; nothing moves unless
 * the reader moves it.
 *
 * What is left is small:
 *
 * 1. The named steps, the arrow buttons and the Left/Right keys (with focus
 *    on the rail) move the rail one panel. A swipe or a sideways trackpad
 *    gesture moves it natively, without this file.
 * 2. The bar (steps, count, arrows, progress line) and the .is-current panel
 *    are redrawn from the rail's own scrollLeft, never from what we last
 *    asked for, so a swipe that bypassed this code still agrees with the bar.
 * 3. A panel can hold several videos or essays (data-rail-set). Choosing a row
 *    in its list swaps what the panel shows. The rows are real links, so
 *    without this script, or with a modified click, they go to the item's page.
 *    The click is handled on the rail because a list can arrive after this
 *    runs: Topic 01's essays are written in once their route answers.
 * 4. The reel is a loop: forward from the last panel is the first. It already
 *    was, but in user testing (December 2026) a reader pressed Back all the way
 *    home, because the last panel still showed a plain forward arrow and the
 *    jump gave no sign of direction. So the last panel now says so (.is-last:
 *    a return arrow and "Back to Overview"), and the rail visibly runs back,
 *    exactly as it does when the Overview step is pressed.
 * 5. Two fixes from the previous build stay, because the bugs they fixed are
 *    still real: scroll to the snap point itself (start less scroll-padding,
 *    clamped), and switch snapping off for the length of a programmatic
 *    scroll so Firefox cannot re-aim it mid-flight.
 */
(function () {
  'use strict';

  var root = document.querySelector('[data-rail]');
  if (!root) return;
  var rail = root.querySelector('.trail__rail');
  if (!rail) return;

  var panels = Array.prototype.slice.call(rail.querySelectorAll('.trail__panel'));
  var steps = Array.prototype.slice.call(root.querySelectorAll('.trail__step'));
  var prev = root.querySelector('[data-rail-prev]');
  var next = root.querySelector('[data-rail-next]');
  var count = root.querySelector('[data-rail-count]');
  var back = root.querySelector('[data-rail-back]');
  if (panels.length < 2) return;

  var reduce = window.matchMedia('(prefers-reduced-motion: reduce)');
  var index = -1;
  var heading = -1;   /* the panel a programmatic scroll is bound for */
  var settle = 0;
  var queued = false;

  function pad2(n) { return String(n).padStart(2, '0'); }
  function maxScroll() { return Math.max(0, rail.scrollWidth - rail.clientWidth); }

  function snapLeft(panel) {
    var pad = parseFloat(getComputedStyle(rail).scrollPaddingLeft) || 0;
    var x = panel.getBoundingClientRect().left - rail.getBoundingClientRect().left
      - rail.clientLeft + rail.scrollLeft - pad;
    return Math.round(Math.min(maxScroll(), Math.max(0, x)));
  }

  /* The panel whose snap point the rail is nearest. At the end of the track
     the last panel cannot reach the left edge, so the end is the answer. */
  function nearest(x) {
    if (x >= maxScroll() - 1) return panels.length - 1;
    var best = 0, bestD = Infinity;
    for (var i = 0; i < panels.length; i++) {
      var d = Math.abs(snapLeft(panels[i]) - x);
      if (d < bestD) { bestD = d; best = i; }
    }
    return best;
  }

  /* Below 900px each panel is as tall as what it holds (topic-rail.css),
     and the rail takes the height of the panel in view, so a short panel
     does not end in an empty block and the foot follows it (review of
     2026-11-23). Wider, every panel keeps the declared --panel-h. */
  var narrow = window.matchMedia('(max-width: 899px)');
  function fit() {
    if (!narrow.matches || index < 0) { rail.style.height = ''; return; }
    rail.style.height = panels[index].offsetHeight + 'px';
  }

  function setIndex(i) {
    if (i === index) return;
    index = i;
    fit();
    if (count) count.textContent = pad2(i + 1) + ' / ' + pad2(panels.length);
    /* Before the steps: the link takes room from their strip, and the current
       step is scrolled into what is left. */
    var last = i === panels.length - 1;
    root.classList.toggle('is-last', last);
    if (back) {
      /* A focused control that disappears drops the reader at the page top. */
      if (!last && document.activeElement === back) rail.focus({ preventScroll: true });
      back.hidden = !last;
    }
    if (next) next.setAttribute('aria-label', last ? 'Next panel, back to the first' : 'Next panel');
    steps.forEach(function (s, k) { s.setAttribute('aria-current', k === i ? 'true' : 'false'); });
    panels.forEach(function (p, k) { p.classList.toggle('is-current', k === i); });
    var cur = steps[i];
    if (cur && cur.parentNode.scrollWidth > cur.parentNode.clientWidth) {
      cur.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    }
  }

  function update() {
    var max = maxScroll();
    root.style.setProperty('--rail-p', max ? (rail.scrollLeft / max).toFixed(4) : '1');
    setIndex(heading >= 0 ? heading : nearest(rail.scrollLeft));
  }

  function landed() {
    clearTimeout(settle);
    settle = 0;
    heading = -1;
    rail.classList.remove('is-paging');
    update();
  }

  function goTo(i) {
    i = Math.max(0, Math.min(panels.length - 1, i));
    heading = i;
    rail.classList.add('is-paging');
    rail.scrollTo({ left: snapLeft(panels[i]), behavior: reduce.matches ? 'instant' : 'smooth' });
    setIndex(i);
    /* scrollend never fires when the rail was already there, or where it is
       not supported; this is the backstop. */
    clearTimeout(settle);
    settle = setTimeout(landed, 900);
  }

  function step(d) {
    var nextIndex = (heading >= 0 ? heading : index) + d;
    goTo((nextIndex + panels.length) % panels.length);
  }

  rail.addEventListener('scroll', function () {
    /* The run from the last panel to the first can outlast the backstop, so
       the backstop counts from the last movement, not from the click. */
    if (heading >= 0) { clearTimeout(settle); settle = setTimeout(landed, 900); }
    if (queued) return;
    queued = true;
    requestAnimationFrame(function () { queued = false; update(); });
  }, { passive: true });
  rail.addEventListener('scrollend', function () { if (heading >= 0) landed(); });

  steps.forEach(function (s, i) { s.addEventListener('click', function () { goTo(i); }); });
  if (prev) prev.addEventListener('click', function () { step(-1); });
  if (next) next.addEventListener('click', function () { step(1); });
  if (back) back.addEventListener('click', function () { goTo(0); });

  rail.addEventListener('keydown', function (e) {
    if (e.target !== rail) return;
    if (e.key === 'ArrowRight') { e.preventDefault(); step(1); }
    else if (e.key === 'ArrowLeft') { e.preventDefault(); step(-1); }
  });

  /* Tabbing into a panel that is only peeking brings it into view. */
  rail.addEventListener('focusin', function (e) {
    var panel = e.target.closest && e.target.closest('.trail__panel');
    var i = panel ? panels.indexOf(panel) : -1;
    if (i >= 0 && i !== index) goTo(i);
  });

  /* Clicking the peeking panel's edge moves to it, rather than following
     whatever link happened to be under the pointer. */
  panels.forEach(function (p, i) {
    p.addEventListener('click', function (e) {
      if (i === index) return;
      e.preventDefault();
      goTo(i);
    });
  });

  /* Several videos or essays in one panel ---------------------------------- */
  function setPoster(card, url) {
    var img = card.querySelector('.video__img');
    if (!url) { card.classList.remove('has-thumb'); return; }
    if (!img) {
      img = new Image();
      img.className = 'video__img';
      img.alt = '';
      card.insertBefore(img, card.firstChild);
    }
    img.src = url;
    card.classList.add('has-thumb');
  }

  function choose(panel, link) {
    Array.prototype.forEach.call(panel.querySelectorAll('.trail__set a'), function (l) {
      if (l === link) l.setAttribute('aria-current', 'true');
      else l.removeAttribute('aria-current');
    });
    ['title', 'say', 'open', 'meta'].forEach(function (key) {
      var el = panel.querySelector('[data-set-' + key + ']');
      if (!el || !link.hasAttribute('data-' + key)) return;
      el.textContent = link.getAttribute('data-' + key);
      if (key === 'meta') el.hidden = !el.textContent;
    });
    Array.prototype.forEach.call(panel.querySelectorAll('[data-set-href]'), function (el) {
      el.setAttribute('href', link.getAttribute('href'));
    });
    var card = panel.querySelector('[data-set-poster]');
    if (card && link.hasAttribute('data-poster')) setPoster(card, link.getAttribute('data-poster'));
  }

  rail.addEventListener('click', function (e) {
    var link = e.target.closest && e.target.closest('.trail__set a');
    if (!link || link.closest('.trail__set-more')) return;
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
    var panel = link.closest('.trail__panel');
    /* A click on a panel still peeking at the edge only brings it in. */
    if (!panel.classList.contains('is-current')) return;
    e.preventDefault();
    choose(panel, link);
  });

  listen(window, 'load', update);
  listen(window, 'resize', function () { update(); fit(); });
  if ('ResizeObserver' in window) {
    new ResizeObserver(update).observe(rail);
    /* A panel's content arrives after first paint (topic-01-live.js), so
       the height follows the panel, not only the window. */
    var watch = new ResizeObserver(fit);
    panels.forEach(function (p) { watch.observe(p); });
  }

  root.classList.add('is-live');
  update();
})();
});
