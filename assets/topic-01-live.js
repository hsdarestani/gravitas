(globalThis.GQPages?.define || ((name, mount) => mount()))('topic-01-live', function (pageLife) {
  const { fetch, requestAnimationFrame, setTimeout, clearTimeout, setInterval, clearInterval } = pageLife || globalThis;
  const listen = pageLife?.listen || ((target, ...args) => target.addEventListener(...args));
  const appendOverlay = pageLife?.appendOverlay || ((...nodes) => document.body.append(...nodes));
/* =========================================================================
   TOPIC 01 FROM ITS RECORD
   Everything a reader sees of Topic 01, on its own page and in the rail on the
   home page, comes from one ContentItem, the record the Topic editor under
   Platform Admin saves. The HTML holds headings and empty containers.

   It used to be written into both HTML files by hand, so an admin's save
   changed nothing and the two pages could disagree. There is deliberately no
   copy of the content here to fall back on: a fallback is a second source that
   quietly goes stale, and a failed read says so and offers a retry instead.

   window.GQTopic01 is a promise for the record, or for null when it could not
   be read. topic-01-essay.js waits on it for the essay covers and the sources,
   so this script loads before it.

   The page was rebuilt on 2026-11-12 from a design review. What it took from
   that review is behaviour, not looks: a contents rail, a picker for several
   videos, a timeline read one milestone at a time, a vote whose results open
   after you answer, one room per part of the Topic. Every number on the page
   is one the backend returned: vote counts from the poll route, room activity
   from the Forum, nothing estimated and nothing seeded. Where the backend has
   nothing yet, the page says that rather than drawing a plausible zero.

   window.GQTopicToc lets the essay script add its count and sub-entries to
   the rail, because the essays arrive from their own route after this runs,
   and open another section (Show in Sources, Back to reading).
   ========================================================================= */
(function () {
  'use strict';

  var SLUG = 'answer-that-looked-right';
  var PAGE = location.hostname === 'staging.graviquest.com'
    ? 'topic-answer-that-looked-right' : 'topic-is-ai-reliable-in-research';
  var CHANNEL = 'https://www.youtube.com/@GraviQuest';
  var ARROW = '<svg class="g-btn__icon" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h14M13 6l6 6-6 6"/></svg>';
  var BACK = '<svg class="g-btn__icon" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M19 12H5M11 6l-6 6 6 6"/></svg>';

  var shell = document.querySelector('[data-topic-01-shell]');
  var rail = document.querySelector('[data-rail][data-public-featured-topic]');

  /* A subject is shown in title case however the record spells it. */
  function subject(tag){return String(tag).trim().replace(/\S+/g,function(w,at){return at&&/^(a|an|and|as|at|by|for|in|of|on|or|the|to|with)$/.test(w)?w:w.charAt(0).toUpperCase()+w.slice(1);});}
  function esc(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#039;');
  }

  /* An address the record may point a reader at. Anything else renders as no
     link at all, because an admin's field is still not trusted markup. */
  function safeUrl(value) {
    var raw = String(value || '').trim();
    if (!raw) return '';
    if (raw.charAt(0) === '/' && raw.charAt(1) !== '/') return raw;
    try {
      var url = new URL(raw);
      return url.protocol === 'http:' || url.protocol === 'https:' ? url.href : '';
    } catch (err) { return ''; }
  }

  function rows(value) {
    return Array.isArray(value) ? value.filter(function (row) { return row && typeof row === 'object'; }) : [];
  }

  function external(url) { return /^https?:/.test(url) ? ' target="_blank" rel="noopener"' : ''; }

  /* Plain text with [label](url) links, which is all a timeline entry needs. */
  function inline(value) {
    return esc(value).replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, function (whole, label, href) {
      var url = safeUrl(href.replace(/&amp;/g, '&'));
      return url ? '<a href="' + esc(url) + '"' + external(url) + '>' + label + '</a>' : label;
    });
  }

  function image(url, alt, size) {
    var src = safeUrl(url);
    if (!src) return '';
    return '<img src="' + esc(src) + '" alt="' + esc(alt) + '" width="' + size[0] + '" height="' + size[1] + '" loading="lazy" decoding="async">';
  }

  function allVideos(data) {
    var list = rows(data.videos);
    if (list.length) return list;
    return data.video && typeof data.video === 'object' && Object.keys(data.video).length ? [data.video] : [];
  }

  /* Since 2026-11-22 one video can be the Topic's teaser (role "teaser"): it
     is drawn in Overview, at the head of the page and of the home-page reel,
     and never in Videos. The rest are the episodes. */
  function teaserOf(data) { return allVideos(data).filter(function (video) { return video.role === 'teaser'; })[0] || null; }
  function videos(data) { return allVideos(data).filter(function (video) { return video.role !== 'teaser'; }); }

  /* A video that is not published (source "none") holds its place in the
     list as Planned: the brand's pill, no player, nothing to save or share. */
  function isPlanned(video) { return !playable(video); }

  /* The address of the Forum thread for the whole Topic. The HTML's own
     fallback is the thread as it stands; the Forum's answer replaces it, so
     a moved thread is still found. One request for the page and the reel. */
  var TOPIC_THREAD = 'https://forum.graviquest.com/t/discussion-is-ai-reliable-in-research/21';
  var threadRequest;
  function topicDiscussion() {
    if (!threadRequest) threadRequest = getJSON('/api/forum/discussions/' + encodeURIComponent(SLUG) + '/')
      .catch(function (error) { threadRequest = null; throw error; });
    return threadRequest;
  }
  function topicThread() {
    return topicDiscussion().then(function (payload) {
      return safeUrl((payload.discussion || {}).url) || TOPIC_THREAD;
    }).catch(function () { return TOPIC_THREAD; });
  }

  /* A place for a Save or Follow control. production-bridge.js owns the
     reader's library and mounts the button into it (libMountSlots), so the
     toggle, the store and the header count stay one implementation. */
  function librarySlot(relation, item) {
    return '<span class="rl-slot" data-rl-slot data-rl-relation="' + relation + '" data-rl-key="' + esc(item.key) + '" data-rl-kind="' + esc(item.kind) + '"' +
      ' data-rl-title="' + esc(item.title) + '" data-rl-url="' + esc(item.url) + '"' +
      (item.summary ? ' data-rl-summary="' + esc(String(item.summary).slice(0, 400)) + '"' : '') +
      (item.detail ? ' data-rl-detail="' + esc(item.detail) + '"' : '') +
      (item.topic ? ' data-rl-topic="' + esc(item.topic) + '"' : '') +
      (item.poster ? ' data-rl-poster="' + esc(item.poster) + '"' : '') + '></span>';
  }
  var topicTitle = '';

  function youtubeId(address) {
    try {
      var url = new URL(address);
      if (url.hostname.indexOf('youtu.be') >= 0) return url.pathname.split('/').filter(Boolean)[0] || '';
      if (url.pathname.indexOf('/embed/') === 0) return url.pathname.split('/')[2] || '';
      return url.searchParams.get('v') || '';
    } catch (err) { return ''; }
  }

  function poster(video) {
    var src = safeUrl(video.poster_url);
    return src ? '<img class="video__img" alt="" decoding="async" src="' + esc(src) + '">' : '';
  }

  function pad2(n) { return String(n).padStart(2, '0'); }

  /* A video's own runtime as a player clock ("41 s" -> "0:41", "5 min 34 s"
     -> "5:34"). The record writes durations in words for the Topic page; the
     reel's tag is a clock. Anything it cannot read is shown as written. */
  function runtimeClock(duration) {
    var text = String(duration || '').trim();
    if (!text || /^\d+(:\d{2}){1,2}$/.test(text)) return text;
    var h = /(\d+)\s*h/i.exec(text), m = /(\d+)\s*min/i.exec(text), s = /(\d+)\s*s(?:ec)?\b/i.exec(text);
    if (!h && !m && !s) return text;
    var mins = m ? +m[1] : 0, secs = pad2(s ? +s[1] : 0);
    return h ? h[1] + ':' + pad2(mins) + ':' + secs : mins + ':' + secs;
  }

  function longDate(iso) {
    var date = new Date(iso || '');
    if (isNaN(date.getTime())) return '';
    return date.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
  }

  function plural(n, one, many) { return n + ' ' + (n === 1 ? one : many); }

  function cookie(name) {
    var match = document.cookie.match(new RegExp('(?:^|;\\s*)' + name + '=([^;]*)'));
    return match ? decodeURIComponent(match[1]) : '';
  }

  function getJSON(url) {
    return fetch(url, { credentials: 'same-origin', cache: 'no-store' }).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (data) {
        if (!response.ok) { data.status = response.status; throw data; }
        return data;
      });
    });
  }

  function post(url, payload) {
    return fetch('/api/auth/csrf/', { credentials: 'same-origin', cache: 'no-store' }).then(function () {
      return fetch(url, {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Accept': 'application/json', 'Content-Type': 'application/json', 'X-CSRFToken': cookie('csrftoken') || cookie('gravitas_staging_csrftoken') },
        body: JSON.stringify(payload || {})
      });
    }).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (data) {
        if (!response.ok) { data.status = response.status; throw data; }
        return data;
      });
    });
  }

  /* ---- Saying that a copy worked -------------------------------------------
     One way for every copy and share button on the page, the essay script's
     included (window.GQTopicFeedback). The button's mark turns into a tick
     for a moment and, where the button has a label, the label says what
     happened; an icon-only button keeps its size and its shape. A screen
     reader hears the same words from one polite status line.

     It replaced a helper that wrote "Copied" over the button's text node.
     On an icon-only button that text node was the whole button, so the icon
     was wiped and the round button stretched into a pill; and a second click
     inside the moment saved "Copied" as the label to go back to, so the
     button said Copied for good. */
  var CHECK = '<svg class="g-btn__icon" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="m5 12.5 4.5 4.5L19 7.5"/></svg>';
  var SHARE = '<svg class="g-btn__icon" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="18" cy="5.5" r="2.5"/><circle cx="6" cy="12" r="2.5"/><circle cx="18" cy="18.5" r="2.5"/><path d="M8.2 10.8l7.6-4M8.2 13.2l7.6 4"/></svg>';
  var idle = new WeakMap();
  var status = null;

  function announce(text) {
    if (!status) {
      status = document.createElement('p');
      status.className = 'g-visually-hidden';
      status.setAttribute('role', 'status');
      appendOverlay(status);
    }
    status.textContent = '';
    setTimeout(function () { status.textContent = text; }, 30);
  }

  function flash(button, text, failed) {
    if (!idle.has(button)) idle.set(button, button.innerHTML);
    clearTimeout(button.gqTimer);
    var label = button.querySelector('span');
    button.innerHTML = (failed ? '' : CHECK) + (label ? '<span>' + esc(text) + '</span>' : '');
    if (!label && failed) button.innerHTML = idle.get(button);
    button.classList.toggle('is-done', !failed);
    button.classList.toggle('is-failed', !!failed);
    announce(text);
    button.gqTimer = setTimeout(function () {
      button.innerHTML = button.dataset.nextIdle || idle.get(button);
      if (button.dataset.nextIdle) { idle.set(button, button.dataset.nextIdle); delete button.dataset.nextIdle; }
      idle.delete(button);
      button.classList.remove('is-done', 'is-failed');
    }, 1600);
  }

  /* A button's resting markup, changed while it may be saying Copied. */
  function relabel(button, markup) {
    if (button.classList.contains('is-done')) button.dataset.nextIdle = markup;
    else button.innerHTML = markup;
  }

  function copyText(button, text, done) {
    function fallback() {
      var area = document.createElement('textarea');
      area.value = text;
      area.setAttribute('readonly', '');
      area.style.cssText = 'position:fixed;top:0;left:0;opacity:0;pointer-events:none';
      appendOverlay(area);
      area.select();
      var ok = false;
      try { ok = document.execCommand('copy'); } catch (err) { ok = false; }
      area.remove();
      return ok;
    }
    var write = navigator.clipboard && window.isSecureContext ? navigator.clipboard.writeText(text) : Promise.reject();
    return write.then(function () { flash(button, done || 'Copied'); }, function () {
      if (fallback()) flash(button, done || 'Copied');
      else flash(button, 'Could not copy', true);
    });
  }

  function share(button, url, title) {
    var data = { title: title, url: url };
    if (!navigator.share || (navigator.canShare && !navigator.canShare(data))) {
      return copyText(button, url, 'Link copied');
    }
    return navigator.share(data).then(function () {
      flash(button, 'Link shared');
    }, function (error) {
      if (!error || error.name !== 'AbortError') return copyText(button, url, 'Link copied');
    });
  }

  function pageUrl(hash) {
    var canonical = document.querySelector('link[rel="canonical"]');
    var url = new URL(canonical ? canonical.href : '/' + PAGE, location.href);
    url.searchParams.delete('essay');
    var essay = /^essay-(\d+)$/.exec(hash || '');
    if (essay) url.searchParams.set('essay', essay[1]);
    url.hash = hash || '';
    return url.href;
  }

  window.GQTopicFeedback = { copy: copyText, flash: flash, relabel: relabel, share: share, pageUrl: pageUrl };

  /* ---- The well, as art ----------------------------------------------------
     Where the record has no picture for something (an essay without a cover,
     a milestone without an image), the page draws the brand's own figure
     rather than a stock photo or a grey box: a grid bent by one point mass,
     the spacetime well of the logo. The seed only moves the well; it says
     nothing about the content, so nothing is implied that is not there. The
     ink comes from tokens, so it follows the theme. window.GQTopicArt. */
  function rng(seed) { var s = seed * 9301 + 49297; return function () { s = (s * 9301 + 49297) % 233280; return s / 233280; }; }
  var artId = 0;
  function well(seed, opts) {
    opts = opts || {};
    var w = opts.w || 320, h = opts.h || 180, r = rng(seed || 1);
    var cx = opts.cx != null ? opts.cx * w : w * (0.28 + r() * 0.44);
    var cy = opts.cy != null ? opts.cy * h : h * (0.32 + r() * 0.36);
    var sigma = Math.min(w, h) * (0.28 + r() * 0.14), pull = 0.45 + r() * 0.3, id = 'gqw' + (++artId);
    function warp(x, y) { var dx = cx - x, dy = cy - y, f = pull * Math.exp(-(dx * dx + dy * dy) / (2 * sigma * sigma)); return [x + dx * f, y + dy * f]; }
    var nx = opts.n || 16, ny = Math.max(6, Math.round(nx * h / w)), paths = '';
    for (var i = 0; i <= nx; i++) { var d = ''; for (var j = 0; j <= 36; j++) { var p = warp(w * i / nx, h * j / 36); d += (j ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1); } paths += '<path d="' + d + '"/>'; }
    for (var k = 0; k <= ny; k++) { var e = ''; for (var m = 0; m <= 36; m++) { var q = warp(w * m / 36, h * k / ny); e += (m ? 'L' : 'M') + q[0].toFixed(1) + ' ' + q[1].toFixed(1); } paths += '<path d="' + e + '"/>'; }
    return '<svg class="gq-well" viewBox="0 0 ' + w + ' ' + h + '" preserveAspectRatio="xMidYMid slice" aria-hidden="true" focusable="false">' +
      '<defs><radialGradient id="' + id + '" cx="' + (cx / w).toFixed(2) + '" cy="' + (cy / h).toFixed(2) + '" r=".8"><stop offset="0" class="gq-well__hi"/><stop offset="1" class="gq-well__lo"/></radialGradient></defs>' +
      '<rect width="' + w + '" height="' + h + '" fill="url(#' + id + ')"/><g class="gq-well__grid" fill="none">' + paths + '</g>' +
      '<circle class="gq-well__body" cx="' + cx.toFixed(1) + '" cy="' + cy.toFixed(1) + '" r="' + (Math.min(w, h) * 0.035).toFixed(1) + '"/></svg>';
  }
  window.GQTopicArt = { well: well };

  /* ---- The Topic page --------------------------------------------------- */
  function fill(key, markup) {
    var node = shell.querySelector('[data-t1="' + key + '"]');
    if (node) node.innerHTML = markup;
    return node;
  }

  /* ---- Contents rail and the one open section ----------------------------
     Since the second pass of 2026-11-12 the page shows one section at a time,
     chosen in the rail, the way the workspace shows one screen beside its
     index. The rail is that index's row: a line mark, the name, one quiet line
     saying what the section holds, and the count the record has for it. The
     lit row's mark is set in orbit, a hairline ring with the accent body on
     it, exactly as ws-unified-design.css draws the workspace's.

     The sections were one long scroll before, which made the rail a table of
     contents and the reader's position a progress bar. Seven parts of very
     different length read better as places: the essays no longer push the
     discussion thousands of pixels down, and a link to #talk opens the
     Discussion rather than scrolling past everything above it.

     The section is the address. #video, #essay, #talk... open their section;
     #video-2 and #essay-2 open the section whose script reads its own choice
     from them; any other anchor opens the section holding it and scrolls to
     it. Choosing in the rail pushes a history entry, so Back returns to the
     section the reader came from. Each section ends with the one before and
     the one after, so the Topic can still be read in order. */
  var toc = { counts: {}, subs: {}, progress: {} };
  var current = '';
  var reduceMotion = matchMedia('(prefers-reduced-motion: reduce)');

  function sectionList() { return Array.prototype.slice.call(shell.querySelectorAll('.tq-sec:not([data-empty])')); }
  function glyph(name) { return window.GravitasIcons ? window.GravitasIcons.icon(name, 'tq-toc__svg') : ''; }

  /* The open section's own entries, under its name, since the review of
     2026-11-19: the videos, the essays (and, while one is read in depth, its
     sections and how far down the reader is), the milestones, the questions
     and the rooms. Each entry is an address the section reads for itself. */
  function subList(id, subs) {
    var progress = toc.progress[id] || { pct: 0, active: '' };
    /* An entry with a kicker (an essay: "Essay 1 · 12 min") is a parent: its
       kicker and title set it apart from its sections, which are numbered
       as the reader numbers them in the text (review of 2026-11-22: the
       essay's title and its sections read alike). The progress sits under
       the title it belongs to. */
    var parents = subs.some(function (sub) { return sub.kicker; });
    return '<div class="tq-toc__sub' + (parents ? ' has-parents' : '') + '"><ol>' + subs.map(function (sub) {
      var children = sub.children && sub.children.length
        ? (sub.progress ? '<div class="tq-toc__prog"><span class="tq-toc__bar" role="progressbar" aria-label="Reading progress" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' + progress.pct + '"><i style="width:' + progress.pct + '%"></i></span><span class="g-nums" data-toc-pct>' + progress.pct + '%</span></div>' : '') +
          '<ol class="tq-toc__kids" aria-label="Sections">' + sub.children.map(function (kid, k) {
          var on = progress.active ? kid.href === progress.active : k === 0;
          return '<li><a href="' + esc(kid.href) + '"' + (on ? ' aria-current="location"' : '') + '><i class="tq-toc__num g-nums" aria-hidden="true">' + pad2(k + 1) + '</i><span>' + esc(kid.label) + '</span></a></li>';
        }).join('') + '</ol>'
        : '';
      /* A disabled entry (a planned video) is listed but is not a link. */
      var tag = sub.disabled ? 'span' : 'a';
      return '<li class="' + (sub.kicker ? 'tq-toc__parent' : '') + (sub.current ? ' is-current' : '') + '"><' + tag +
        (sub.disabled ? ' class="is-disabled" aria-disabled="true"' : ' href="' + esc(sub.href) + '"') + (sub.current ? ' aria-current="true"' : '') + '>' +
        (sub.kicker ? '<small class="tq-toc__k">' + esc(sub.kicker) + '</small>' : '') +
        '<span>' + esc(sub.label) + '</span></' + tag + '>' + children + '</li>';
    }).join('') + '</ol></div>';
  }

  function drawToc() {
    var list = shell.querySelector('[data-t1-toc-list]');
    if (!list) return;
    list.innerHTML = sectionList().map(function (section) {
      var id = section.id;
      var subs = toc.subs[id] || [];
      var hint = section.getAttribute('data-toc-hint');
      return '<li data-for="' + id + '"><a class="tq-toc__link" href="#' + id + '" data-toc-go="' + id + '">' +
        '<span class="tq-toc__icon">' + glyph(section.getAttribute('data-toc-icon')) + '</span>' +
        '<span class="tq-toc__name">' + esc(section.getAttribute('data-toc')) + '</span>' +
        (hint ? '<span class="tq-toc__hint">' + esc(hint) + '</span>' : '') + '</a>' +
        (subs.length ? subList(id, subs) : '') + '</li>';
    }).join('');
    spy(false);
  }

  /* Reading progress moves on every scroll, so it repaints the bar and the
     lit section in place rather than redrawing the rail. */
  function paintProgress(id) {
    var item = shell.querySelector('[data-t1-toc-list] > li[data-for="' + id + '"]');
    var p = toc.progress[id];
    if (!item || !p) return;
    var bar = item.querySelector('.tq-toc__bar');
    if (bar) { bar.setAttribute('aria-valuenow', p.pct); bar.querySelector('i').style.width = p.pct + '%'; }
    var pct = item.querySelector('[data-toc-pct]');
    if (pct) pct.textContent = p.pct + '%';
    var kids = item.querySelectorAll('.tq-toc__kids a');
    kids.forEach(function (a, k) {
      var on = p.active ? a.getAttribute('href') === p.active : k === 0;
      if (on) a.setAttribute('aria-current', 'location'); else a.removeAttribute('aria-current');
    });
  }

  /* Marks the lit row. The orbit swings only when the section changes, not
     on every redraw a count arriving causes. */
  function spy(moved) {
    var list = shell.querySelector('[data-t1-toc-list]');
    if (!list) return;
    list.querySelectorAll(':scope > li').forEach(function (item) {
      var on = item.getAttribute('data-for') === current;
      item.classList.toggle('is-open', on);
      var link = item.querySelector(':scope > a');
      if (on) link.setAttribute('aria-current', 'page'); else link.removeAttribute('aria-current');
      link.classList.toggle('is-still', on && !moved);
      if (on && moved && list.scrollWidth > list.clientWidth + 1) {
        var box = link.getBoundingClientRect(), frame = list.getBoundingClientRect();
        list.scrollBy({ left: box.left - frame.left - (frame.width - box.width) / 2, behavior: reduceMotion.matches ? 'auto' : 'smooth' });
      }
    });
  }

  /* The way on from each section, in reading order. */
  function drawPagers() {
    var sections = sectionList();
    sections.forEach(function (section, index) {
      var pager = section.querySelector(':scope > .tq-pager');
      if (!pager) {
        pager = document.createElement('nav');
        pager.className = 'tq-pager';
        pager.setAttribute('aria-label', 'More of this Topic');
        section.append(pager);
      }
      var before = sections[index - 1], after = sections[index + 1];
      function link(target, label, cls) {
        return '<a class="tq-pager__link ' + cls + '" href="#' + target.id + '" data-toc-go="' + target.id + '">' +
          '<span class="tq-pager__k">' + (cls === 'is-prev' ? BACK : '') + label + (cls === 'is-next' ? ARROW : '') + '</span>' +
          '<span class="tq-pager__t">' + esc(target.getAttribute('data-toc')) + '</span></a>';
      }
      pager.innerHTML = (before ? link(before, 'Before', 'is-prev') : '<span></span>') +
        (after ? link(after, 'Next', 'is-next') : '');
    });
  }

  /* Which section an address means, and what in it to scroll to. */
  function resolve(hash) {
    var name = (hash || '').replace(/^#/, '');
    var sections = sectionList();
    var fallback = { id: sections[0] ? sections[0].id : '', target: null };
    if (!name) return fallback;
    /* A choice inside a section: the section opens and reads its own choice
       from the address (#video-2, #essay-1, #milestone-4, #viewpoint-2). */
    /* Essay section fragments are positioned by the reader after it renders the text. */
    if (/^essay-\d+-/.test(name)) return { id: 'essay', target: null, reading: true };
    var by = /^(video|essay|milestone|viewpoint)-\d+$/.exec(name);
    if (by) return { id: { video: 'video', essay: 'essay', milestone: 'timeline', viewpoint: 'views' }[by[1]], target: null };
    var node = null;
    try { node = document.getElementById(decodeURIComponent(name)); } catch (err) { node = null; }
    var section = node && node.closest('.tq-sec');
    /* An address that names nothing on the page leaves the reader where they
       are. It used to open the first section, so a stray in-page link (a
       citation in the essay's Overview) threw the reader back to Videos. */
    if (!section || !shell.contains(section)) return current ? { id: current, target: null, stay: true } : fallback;
    return { id: section.id, target: node === section ? null : node };
  }

  /* Opens one section. `scroll` is 'top' to bring the section's head under
     the header when the reader is further down, an element to centre, or
     false to leave the page where it is (Back to reading restores its own
     place). Returns the open section. */
  function show(id, scroll) {
    var sections = sectionList();
    var section = sections.filter(function (node) { return node.id === id; })[0] || sections[0];
    if (!section) return null;
    var moved = section.id !== current;
    current = section.id;
    sections.forEach(function (node) {
      node.hidden = node !== section;
      if (node === section && moved) {
        node.classList.remove('is-entering');
        void node.offsetWidth;
        node.classList.add('is-entering');
      }
    });
    spy(moved);
    if (moved) { document.dispatchEvent(new CustomEvent('gq:topic-section', { detail: { id: current } })); }
    if (scroll === 'top') {
      var layout = shell.querySelector('.tq-layout');
      var header = document.querySelector('.g-header, header');
      var top = layout ? layout.getBoundingClientRect().top + window.scrollY - (header ? header.offsetHeight : 64) - 16 : 0;
      /* On a phone the head is one line, the way back, so it stays in view. */
      if (matchMedia('(max-width: 760px)').matches) top = 0;
      if (window.scrollY > top) window.scrollTo({ top: Math.max(0, top), behavior: 'instant' });
    } else if (scroll && scroll.scrollIntoView) {
      scroll.scrollIntoView({ block: 'center', behavior: reduceMotion.matches ? 'auto' : 'smooth' });
    }
    return section;
  }

  function route(scrollTop) {
    var found = resolve(location.hash || (new URLSearchParams(location.search).has('essay') ? '#essay-' + new URLSearchParams(location.search).get('essay') : ''));
    if (found.stay) return;
    show(found.id, found.target || (scrollTop && !found.reading ? 'top' : false));
  }

  function go(id, focus) {
    if (('#' + id) !== location.hash) history.pushState(null, '', '#' + id);
    var section = show(id, 'top');
    if (focus && section) {
      var heading = section.querySelector('h2');
      if (heading) { heading.setAttribute('tabindex', '-1'); heading.focus({ preventScroll: true }); }
    }
  }

  /* The home page runs this script for its rail and has no Topic shell, so
     the sections, the address and window.GQTopicToc exist only on the page. */
  if (shell) {
    shell.addEventListener('click', function (event) {
      var link = event.target.closest('[data-toc-go]');
      if (!link || event.metaKey || event.ctrlKey || event.shiftKey || event.button) return;
      event.preventDefault();
      go(link.getAttribute('data-toc-go'), true);
    });
    listen(window, 'popstate', function () { route(true); });
    listen(window, 'hashchange', function () { route(true); });
  }

  if (shell) window.GQTopicToc = {
    set: function (id, count, subs) {
      toc.counts[id] = count;
      if (subs) toc.subs[id] = subs;
      drawToc();
    },
    /* For the essay script: open a section, then do what it needs there. */
    show: function (id, scroll) { return show(id, scroll === undefined ? 'top' : scroll); },
    current: function () { return current; },
    progress: function (id, pct, active) {
      var before = toc.progress[id] || {};
      if (before.pct === pct && before.active === active) return;
      toc.progress[id] = { pct: pct, active: active };
      paintProgress(id);
    }
  };

  /* ---- Videos -------------------------------------------------------------
     Since the third pass of 2026-11-12: the list of videos stands beside the
     player at the player's own height, the player names the video it holds
     (Video 2 of 4 · 6:15) and where it lives (YouTube, top right), and under
     both sit the title, what it is about, and the two things to do with it.
     That is the arrangement the design review drew; it reads as one object,
     where the version before it put a short list beside a tall player and
     the facts in a table under it.

     A published video starts as its still and a play button and only loads
     the player when the reader asks for it. YouTube's player is heavy and
     sets nothing until it is pressed, which is the point of the no-cookie
     address it plays from. With no still, the player loads as it is. A video
     that is not public yet shows its still and "Coming soon", never a play
     button that plays nothing.

     The choice is the address (#video-2), so it can be linked and survives a
     reload. */
  var BIGPLAY = '<svg viewBox="0 0 24 24" aria-hidden="true" fill="currentColor"><path d="M8.5 5.6v12.8a.9.9 0 0 0 1.37.77l10.2-6.4a.9.9 0 0 0 0-1.54l-10.2-6.4A.9.9 0 0 0 8.5 5.6z"/></svg>';
  var EXT = '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14 4h6v6M20 4l-9 9M18 14v4.5A1.5 1.5 0 0 1 16.5 20h-11A1.5 1.5 0 0 1 4 18.5v-11A1.5 1.5 0 0 1 5.5 6H10"/></svg>';
  var PLAYI = '<svg class="g-btn__icon" viewBox="0 0 24 24" aria-hidden="true" fill="currentColor"><path d="M8.5 5.6v12.8a.9.9 0 0 0 1.37.77l10.2-6.4a.9.9 0 0 0 0-1.54l-10.2-6.4A.9.9 0 0 0 8.5 5.6z"/></svg>';
  var PAUSEI = '<svg class="g-btn__icon" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M8.5 5.5v13M15.5 5.5v13"/></svg>';
  var TALK = '<svg class="g-btn__icon" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M5 5.5h11a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H10l-4 3.2v-3.2H5a2 2 0 0 1-2-2v-6a2 2 0 0 1 2-2z"/></svg>';

  function playable(video) {
    var id = video.source_type === 'youtube' ? youtubeId(video.youtube_url) : '';
    if (id) return { kind: 'youtube', id: id };
    var file = video.source_type === 'self_hosted' ? safeUrl(video.self_hosted_url) : '';
    return file ? { kind: 'file', src: file } : null;
  }

  function embed(video, source, autoplay, start) {
    if (source.kind === 'youtube') {
      var query = ['playsinline=1'];
      if (autoplay) query.push('autoplay=1');
      if (start) query.push('start=' + Math.floor(start));
      return '<iframe src="https://www.youtube-nocookie.com/embed/' + encodeURIComponent(source.id) + (query.length ? '?' + query.join('&') : '') + '" title="' + esc(video.title) + '" referrerpolicy="strict-origin-when-cross-origin" allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture" allowfullscreen></iframe>';
    }
    var still = safeUrl(video.poster_url);
    return '<video controls playsinline preload="metadata"' + (autoplay ? ' autoplay' : '') + ' src="' + esc(source.src) + (start ? '#t=' + Math.floor(start) : '') + '"' + (still ? ' poster="' + esc(still) + '"' : '') + '></video>';
  }

  /* A moment of a video as the comment route stores it (whole seconds),
     written as a clock (2:14, 1:02:05). */
  function clock(seconds) {
    var s = Math.max(0, Math.floor(seconds || 0));
    var h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60;
    return (h ? h + ':' + pad2(m) : m) + ':' + pad2(r);
  }

  function stage(video, index, total, kind) {
    var source = playable(video);
    var still = safeUrl(video.poster_url);
    var badge = kind || (total > 1 ? 'Video ' + (index + 1) + ' of ' + total : 'Video') + (video.duration ? ' &middot; ' + esc(video.duration) : '');
    if (kind && video.duration) badge += ' &middot; ' + esc(runtimeClock(video.duration));
    var watch = source && source.kind === 'youtube' ? safeUrl(video.youtube_url) : '';
    var where = watch
      ? '<a class="tq-stage__chip tq-stage__where" href="' + esc(watch) + '" target="_blank" rel="noopener">Watch on YouTube' + EXT + '</a>'
      : '<a class="tq-stage__chip tq-stage__where" href="' + CHANNEL + '" target="_blank" rel="noopener">GraviQuest on YouTube' + EXT + '</a>';
    var art = still ? '<img class="tq-stage__img" src="' + esc(still) + '" alt="" decoding="async">' : '<span class="tq-stage__title">' + esc(video.title) + '</span>';
    return '<div class="tq-stage' + (source ? '' : ' is-soon') + '">' + art + '<span class="tq-stage__shade" aria-hidden="true"></span>' +
      '<span class="tq-stage__chip tq-stage__badge">' + badge + '</span>' + where +
      (source
        ? '<button class="tq-stage__play" type="button" data-play aria-label="Play ' + esc(video.title) + '">' + BIGPLAY + '</button>'
        : '<span class="soon-chip tq-stage__planned" role="img" aria-label="' + esc(video.title) + ' is planned">Planned</span>') +
      '</div>';
  }

  var activePlayer = null;

  function stopPlayer() {
    if (!activePlayer) return;
    var player = activePlayer;
    activePlayer = null;
    var media = player.stage.querySelector('video');
    if (media) {
      media.pause();
      media.removeAttribute('src');
      media.load();
    }
    player.stage.replaceWith(player.poster);
    if (player.fallback) player.fallback.remove();
  }

  function playVideo(holder, video, seconds) {
    var source = playable(video);
    if (!source || !holder) return;
    if (activePlayer && activePlayer.stage === holder) {
      var media = holder.querySelector('video');
      if (media && seconds != null) {
        media.currentTime = seconds;
        media.play().catch(function () {});
        return;
      }
    }
    var parent = holder.parentNode;
    stopPlayer();
    holder = parent.querySelector('.tq-stage');
    var poster = holder.cloneNode(true);
    holder.classList.add('is-playing');
    holder.innerHTML = embed(video, source, true, seconds);
    var fallback = null;
    if (source.kind === 'youtube') {
      holder.insertAdjacentHTML('afterend', '<p class="tq-stage__fallback">Trouble playing the video? ' +
        '<a href="' + esc(safeUrl(video.youtube_url)) + '" target="_blank" rel="noopener">Watch on YouTube</a></p>');
      fallback = holder.nextElementSibling;
    }
    activePlayer = { stage: holder, poster: poster, fallback: fallback };
    holder.querySelector('iframe, video').focus({ preventScroll: true });
  }

  if (shell) {
    listen(document, 'gq:topic-section', stopPlayer);
    listen(window, 'pagehide', stopPlayer);
  }

  function namedLink(label, address) {
    var url = safeUrl(address);
    return url ? '<a href="' + esc(url) + '"' + external(url) + '>' + esc(label) + '</a>' : esc(label);
  }

  /* What the record knows about the video, in one quiet line. Where to watch
     it is on the player, so it is not repeated here. */
  function videoFacts(video) {
    var facts = [];
    if (video.duration) facts.push('<div><dt>Runtime</dt><dd>' + esc(video.duration) + '</dd></div>');
    if (video.info) facts.push('<div><dt>Field</dt><dd>' + esc(video.info) + '</dd></div>');
    if (video.companion_label) facts.push('<div><dt>Companion</dt><dd>' + namedLink(video.companion_label, video.companion_url) + '</dd></div>');
    return facts.length ? '<dl class="tq-vfacts">' + facts.join('') + '</dl>' : '';
  }

  /* What a saved video is in the reader's library: its own address on the
     page (#video-2 opens that video), its title and runtime, and the Topic
     it belongs to. */
  function videoItem(video, index) {
    return {
      key: 'topic-' + SLUG + '--video-' + (index + 1), kind: 'video', title: video.title,
      url: '/' + PAGE + '#video-' + (index + 1), summary: video.description,
      detail: runtimeClock(video.duration), topic: topicTitle, poster: safeUrl(video.poster_url)
    };
  }

  function videoBelow(video, index) {
    if (isPlanned(video)) {
      return '<div class="tq-vbelow__text"><h3>' + esc(video.title) + ' <span class="soon-chip tq-inline-chip">Planned</span></h3>' +
        '<p>' + (video.description ? esc(video.description) : 'The next video in this Topic is in the making.') + '</p></div>';
    }
    return '<div class="tq-vbelow__text"><h3>' + esc(video.title) + '</h3>' +
      (video.description ? '<p>' + esc(video.description) + '</p>' : '') + videoFacts(video) + '</div>' +
      '<div class="tq-actions tq-vbelow__act">' + librarySlot('saved', videoItem(video, index)) +
      '<button class="g-btn g-btn--secondary g-btn--sm" type="button" data-share-video="' + (index + 1) + '">' + SHARE + '<span>Share</span></button>' +
      '<a class="g-btn g-btn--primary g-btn--sm" href="#talk" data-room-jump="videos">' + TALK + '<span>Discuss the videos</span></a></div>';
  }

  function videoPicker(list) {
    return '<div class="tq-pick" role="list" aria-label="Videos in this Topic">' + list.map(function (video, index) {
      var thumb = safeUrl(video.poster_url);
      var planned = isPlanned(video);
      /* A planned video is shown but cannot be picked (owner, 2026-11-26):
         there is nothing to open until its content is published, so the card
         is a plain element without href or data-video, and the click handler
         never sees it. It becomes a link again once the video is playable. */
      var open = planned
        ? '<div class="tq-pick__item is-planned" role="listitem" aria-disabled="true">'
        : '<a class="tq-pick__item" role="listitem" href="#video-' + (index + 1) + '" data-video="' + index + '">';
      return open +
        '<span class="tq-pick__thumb">' + (thumb ? '<img src="' + esc(thumb) + '" alt="" loading="lazy" decoding="async">' : '<span class="tq-pick__blank" aria-hidden="true">' + (planned ? '<span class="soon-chip">Planned</span>' : pad2(index + 1)) + '</span>') +
        (video.duration ? '<span class="tq-pick__dur">' + esc(video.duration) + '</span>' : '') + '</span>' +
        '<span class="tq-pick__text"><small>Video ' + (index + 1) + (planned ? ' &middot; Planned for a future release' : '') + '</small><b>' + esc(video.title) + '</b></span>' + (planned ? '</div>' : '</a>');
    }).join('') + '</div>';
  }

  /* ---- Comments under a video ---------------------------------------------
     Asked for with the review of 2026-11-19: each video has its own thread
     (`<slug>-video-<n>`), through the same moderated comment route as the
     essays. A comment can name the moment it is about. On a published video
     the moment is a button that plays from there; on one that is not out
     yet, it says where in the video the comment points, and nothing more. */
  function mountVideoTalk(holder, video, index, seek) {
    if (!window.GQTalk) { holder.hidden = true; return; }
    var canPlay = !!playable(video);
    window.GQTalk.mount(holder, {
      key: SLUG + '-video-' + (index + 1), scope: 'video',
      title: 'Comments on this video', titleTag: 'h4', collapsible: true,
      label: 'Your comment on “' + video.title + '”',
      placeholder: 'What stayed with you, or what would you check first?',
      button: 'Post comment',
      hint: 'Members can comment. A moderator reads every comment first.',
      empty: 'No comments on this video yet. The first one sets the tone.',
      signInWhat: 'comment',
      /* The Moment field left the form on 2026-12-01: it took any text, and
         readers did not use it. Comments already posted with a moment still
         show it, below. */
      renderAnchor: function (c) {
        var t = c.anchor && typeof c.anchor.t === 'number' ? c.anchor.t : null;
        if (t == null) return '';
        return canPlay
          ? '<button class="tq-moment-chip" type="button" data-seek="' + t + '" aria-label="Play from ' + clock(t) + '">' + window.GQTalk.icon.clock + '<span class="g-nums">' + clock(t) + '</span></button>'
          : '<span class="tq-moment-chip is-static" title="The moment this comment points to"><span class="g-nums">' + clock(t) + '</span></span>';
      }
    });
    holder.addEventListener('click', function (event) {
      var chip = event.target.closest('[data-seek]');
      if (chip) seek(Number(chip.getAttribute('data-seek')));
    });
  }

  function renderVideos(list) {
    var several = list.length > 1;
    var host = fill('videos', list.length
      ? '<div class="tq-vlayout' + (several ? '' : ' is-single') + '">' + (several ? videoPicker(list) : '') + '<div class="tq-vmain" data-video-main></div></div>' +
        '<div class="tq-vbelow" data-video-below></div><div class="tq-vtalk" data-video-talk></div>'
      : '<p class="ta-empty">No video is published for this Topic yet.</p>');
    if (!list.length) return;
    var main = host.querySelector('[data-video-main]');
    var below = host.querySelector('[data-video-below]');
    var talkHolder = host.querySelector('[data-video-talk]');
    var at = 0;
    function seek(seconds) {
      if (!playable(list[at])) return;
      playVideo(main.querySelector('.tq-stage'), list[at], seconds);
      main.scrollIntoView({ block: 'center', behavior: reduceMotion.matches ? 'auto' : 'smooth' });
    }
    function show(index) {
      if (activePlayer && main.contains(activePlayer.stage)) stopPlayer();
      at = index;
      main.innerHTML = stage(list[index], index, list.length);
      below.innerHTML = videoBelow(list[index], index);
      var fresh = talkHolder.cloneNode(false);
      talkHolder.replaceWith(fresh);
      talkHolder = fresh;
      if (isPlanned(list[index])) talkHolder.hidden = true;
      else mountVideoTalk(talkHolder, list[index], index, seek);
      if (several && window.GQTopicToc) window.GQTopicToc.set('video', list.length, list.map(function (video, k) {
        return { label: video.title + (isPlanned(video) ? ' · Planned' : ''), href: '#video-' + (k + 1), current: k === index, disabled: isPlanned(video) };
      }));
      host.querySelectorAll('[data-video]').forEach(function (link) {
        if (Number(link.getAttribute('data-video')) === index) link.setAttribute('aria-current', 'true');
        else link.removeAttribute('aria-current');
      });
    }
    host.addEventListener('click', function (event) {
      var pick = event.target.closest('[data-video]');
      if (pick && !event.metaKey && !event.ctrlKey && event.button === 0) {
        event.preventDefault();
        var index = Number(pick.getAttribute('data-video'));
        if (index !== at) show(index);
        if (location.hash !== '#video-' + (index + 1)) history.pushState(null, '', '#video-' + (index + 1));
        return;
      }
      if (event.target.closest('[data-play]')) {
        playVideo(main.querySelector('.tq-stage'), list[at]);
        return;
      }
      var shareButton = event.target.closest('[data-share-video]');
      if (shareButton) share(shareButton, pageUrl('video-' + shareButton.getAttribute('data-share-video')), list[at].title);
    });
    /* A shared or typed #video-2 that points at a planned video opens the
       first one instead: planned videos cannot be opened at all. */
    var firstOpen = Math.max(0, list.findIndex(function (video) { return !isPlanned(video); }));
    function askedIndex(hash) {
      var asked = /^#video-(\d+)$/.exec(hash);
      if (!asked) return -1;
      var index = Math.min(list.length - 1, Math.max(0, Number(asked[1]) - 1));
      return isPlanned(list[index]) ? firstOpen : index;
    }
    var linked = askedIndex(location.hash);
    show(linked >= 0 ? linked : firstOpen);
    /* The rail lists the videos as #video-1, #video-2. */
    function followVideo() {
      var index = location.hash === '#video' ? firstOpen : askedIndex(location.hash);
      if (index >= 0 && index !== at) show(index);
    }
    listen(window, 'hashchange', followVideo);
    listen(window, 'popstate', followVideo);
  }

  /* ---- Overview -----------------------------------------------------------
     Asked for on 2026-11-22: the Topic opens on its teaser, the 41-second
     video that poses the question, beside the description that used to sit
     under the title. A map of the parts under both was tried and taken
     out the next day (2026-11-23): the rail already lists them. */
  function renderOverview(item, data) {
    var teaser = teaserOf(data);
    var lead = data.hero_lead || item.summary || '';
    var section = shell.querySelector('#overview');
    if (!section) return;
    if (!teaser && !lead) { section.setAttribute('data-empty', ''); section.hidden = true; return; }
    section.removeAttribute('data-empty');
    var source = teaser && playable(teaser);
    var host = fill('overview',
      '<div class="tq-ovw' + (teaser ? '' : ' is-text') + '">' +
        (teaser ? '<div class="tq-ovw__media" data-ovw-media>' + stage(teaser, 0, 1, 'Teaser') + '</div>' : '') +
        /* Grid items, not one text column, so the layout can place them:
           the lead on the player's top edge, the buttons on its bottom edge,
           and the longer teaser line beside or under both by width. */
        '<p class="tq-ovw__lead">' + esc(lead) + '</p>' +
        (teaser && teaser.description ? '<p class="tq-ovw__desc">' + esc(teaser.description) + '</p>' : '') +
        '<div class="tq-actions tq-ovw__act">' +
          '<a class="g-btn g-btn--primary g-btn--sm" href="#video" data-toc-go="video">' + PLAYI + '<span>Watch Video</span></a>' +
          '<a class="g-btn g-btn--secondary g-btn--sm" href="#essay" data-toc-go="essay"><span>Read Essays</span>' + ARROW + '</a>' +
        '</div>' +
      '</div>');
    if (source) host.addEventListener('click', function (event) {
      if (!event.target.closest('[data-ovw-media] [data-play]')) return;
      playVideo(host.querySelector('[data-ovw-media] .tq-stage'), teaser);
    });
  }

  /* ---- Timeline -----------------------------------------------------------
     One milestone at a time on a stage, every milestone named on the line
     below it, so the whole span stays readable at a glance. The line is a tab
     list: arrow keys move along it, Home and End jump to its ends.

     From the reviews of 2026-11-19 and 2026-11-20: the stage is a plain
     panel with nothing painted behind it (no picture, no grid, and no figure
     under the line); the year rolls to its new digits instead of being
     swapped, the line fills from the first dot to the current one, and Play
     the story walks the milestones on its own, stopping for any touch.
     A reader who asked for less motion gets the same stage without the roll
     and without Play. The choice is the address (#milestone-3). */
  function renderTimeline(data) {
    var list = rows(data.timeline);
    if (!list.length) { fill('timeline', ''); return 0; }
    var n = list.length;
    var digits = function (date) { return /^\d{3,4}$/.test(String(date || '').trim()) ? String(date).trim() : ''; };
    var width = Math.max.apply(null, list.map(function (row) { return digits(row.date).length; }));
    var host = fill('timeline',
      '<div class="tq-tl2" style="--tl-n:' + n + '">' +
        '<div class="tq-tl2__stage" data-tl-stage>' +
          '<div class="tq-tl2__side">' +
            '<p class="tq-tl2__k" data-tl-kicker></p>' +
            (width ? '<p class="tq-tl2__year" aria-hidden="true">' + Array.from({ length: width }, function (_, k) {
              return '<span class="tq-tl2__dg"><span class="tq-tl2__dgs" data-dg="' + k + '">' + '0123456789'.split('').map(function (d) { return '<i>' + d + '</i>'; }).join('') + '</span></span>';
            }).join('') + '</p>' : '') +
            '<div class="tq-tl2__ctl">' +
              '<button class="tq-icon-btn" type="button" data-tl-step="-1" aria-label="Previous milestone">' + BACK.replace('g-btn__icon', '') + '</button>' +
              '<button class="tq-icon-btn" type="button" data-tl-step="1" aria-label="Next milestone">' + ARROW.replace('g-btn__icon', '') + '</button>' +
              '<button class="tq-tl2__play" type="button" data-tl-play aria-pressed="false"' + (reduceMotion.matches ? ' hidden' : '') + '><span class="tq-tl2__pi">' + PLAYI + '</span><span class="tq-tl2__pl"><span>Play the story</span><span>Pause</span></span></button>' +
            '</div>' +
          '</div>' +
          '<div class="tq-tl2__cards">' + list.map(function (row, index) {
            return '<div class="tq-tl2__card" role="tabpanel" id="tl-stage-' + index +
              '" aria-labelledby="tl-tab-' + index + '" aria-hidden="true" inert>' +
              '<h3>' + esc(row.title) + '</h3><p class="tq-tl2__d">' + inline(row.description) + '</p>' +
              (row.why ? '<div class="tq-tl2__why"><p class="tq-tl2__why-k">Why it matters here</p><p>' + inline(row.why) + '</p></div>' : '') +
              '<a class="tq-tl2__talk" href="' + esc(TOPIC_THREAD) + '" target="_blank" rel="noopener" data-topic-thread>' +
              TALK + '<span>Discuss this milestone</span></a></div>';
          }).join('') + '</div>' +
        '</div>' +
        '<div class="tq-tl2__track">' +
          '<ol class="tq-tl2__marks" role="tablist" aria-label="Milestones. Use the arrow keys to move along the line.">' + list.map(function (row, index) {
            return '<li role="presentation"><button type="button" role="tab" id="tl-tab-' + index + '" aria-controls="tl-stage-' + index + '" data-tl="' + index + '" aria-selected="false" tabindex="-1"' + (row.key ? ' class="is-key"' : '') + '>' +
              '<span class="tq-tl2__dot" aria-hidden="true"></span><span class="tq-tl2__yr g-nums">' + esc(row.date) + '</span><span class="tq-tl2__name">' + esc(row.short || row.title) + '</span></button></li>';
          }).join('') + '</ol></div>' +
      '</div>');
    var cards = host.querySelectorAll('.tq-tl2__card');
    topicThread().then(function (url) {
      host.querySelectorAll('[data-topic-thread]').forEach(function (link) { link.href = url; });
    });
    var tabs = Array.prototype.slice.call(host.querySelectorAll('[data-tl]'));
    var playButton = host.querySelector('[data-tl-play]');
    var timer = 0, at = -1;

    function show(index, focus) {
      index = Math.min(n - 1, Math.max(0, index));
      if (index !== at) {
        if (at >= 0) {
          cards[at].setAttribute('aria-hidden', 'true');
          cards[at].setAttribute('inert', '');
          cards[at].classList.remove('is-swap');
          cards[index].classList.add('is-swap');
        }
        cards[index].removeAttribute('aria-hidden');
        cards[index].removeAttribute('inert');
        at = index;
      }
      var row = list[index];
      var year = digits(row.date);
      host.querySelectorAll('[data-dg]').forEach(function (strip) {
        var k = Number(strip.getAttribute('data-dg'));
        var d = year ? year.padStart(width, ' ').charAt(k) : ' ';
        strip.parentNode.classList.toggle('is-blank', d === ' ');
        strip.style.transform = 'translateY(' + (-(d === ' ' ? 0 : Number(d))) + 'em)';
      });
      host.querySelector('[data-tl-kicker]').innerHTML = 'Milestone ' + (index + 1) + ' of ' + n + (year ? '' : ' &middot; ' + esc(row.date));
      host.querySelector('.tq-tl2__marks').style.setProperty('--tl-p', n > 1 ? index / (n - 1) : 1);
      centre();
      tabs.forEach(function (tab, k) {
        tab.setAttribute('aria-selected', String(k === index));
        tab.tabIndex = k === index ? 0 : -1;
        tab.classList.toggle('is-past', k < index);
      });
      host.querySelectorAll('[data-tl-step]').forEach(function (b) {
        var step = Number(b.getAttribute('data-tl-step'));
        b.disabled = (step < 0 && index === 0) || (step > 0 && index === n - 1);
      });
      if (focus) tabs[index].focus();
      if (window.GQTopicToc) window.GQTopicToc.set('timeline', n, list.map(function (r, k) {
        return { label: r.short || r.title, href: '#milestone-' + (k + 1), current: k === index, mark: r.date };
      }));
    }
    /* On a narrow screen the line scrolls; keep the current year in view
       without moving the page. Run again when the section comes into view,
       since a section not laid out yet has no width to scroll. */
    function centre() {
      var track = host.querySelector('.tq-tl2__track'), li = tabs[at] && tabs[at].parentNode;
      if (li && track.scrollWidth > track.clientWidth) track.scrollLeft = li.offsetLeft - (track.clientWidth - li.offsetWidth) / 2;
    }
    function play(on) {
      clearInterval(timer);
      timer = 0;
      if (on && !reduceMotion.matches) {
        if (at >= n - 1) show(0);
        timer = setInterval(function () { if (at >= n - 1) { play(false); return; } show(at + 1); }, 6500);
      }
      /* Both labels are always in the button, stacked, and the pressed state
         picks one, so the button keeps the width of the longer label and
         nothing beside it moves when it is pressed (it used to rewrap). */
      playButton.setAttribute('aria-pressed', String(!!timer));
      playButton.querySelector('.tq-tl2__pi').innerHTML = timer ? PAUSEI : PLAYI;
    }
    host.addEventListener('click', function (event) {
      var tab = event.target.closest('[data-tl]');
      if (tab) { play(false); show(Number(tab.getAttribute('data-tl'))); history.replaceState(null, '', '#milestone-' + (at + 1)); return; }
      var step = event.target.closest('[data-tl-step]');
      if (step) { play(false); show(at + Number(step.getAttribute('data-tl-step'))); return; }
      if (event.target.closest('[data-tl-play]')) play(!timer);
    });
    host.querySelector('[role="tablist"]').addEventListener('keydown', function (event) {
      var next = { ArrowRight: at + 1, ArrowDown: at + 1, ArrowLeft: at - 1, ArrowUp: at - 1, Home: 0, End: n - 1 }[event.key];
      if (next == null) return;
      event.preventDefault();
      play(false);
      show(next, true);
    });
    /* Leaving the section stops the story; it does not run unseen. */
    listen(document, 'gq:topic-section', function (event) { if (event.detail.id !== 'timeline') play(false); else centre(); });
    function follow() {
      var asked = /^#milestone-(\d+)$/.exec(location.hash);
      if (asked) { play(false); show(Number(asked[1]) - 1); }
    }
    listen(window, 'hashchange', follow);
    var linked = /^#milestone-(\d+)$/.exec(location.hash);
    show(linked ? Number(linked[1]) - 1 : 0);
    requestAnimationFrame(centre);
    listen(window, 'load', centre);
    return n;
  }

  /* ---- Viewpoints ---------------------------------------------------------
     The positions, then the questions. A question's results open after the
     reader answers, or asks to see them, so other people's answers do not
     steer the first one. The counts are the poll route's. A reason is a
     comment on the poll's own key: it goes through the same moderation as
     every comment, and the published ones open with the results.
     Since 2026-11-19 the questions are drawn by topic-viewpoints.js: dots
     for the answers, a column of reasons per side, likes and dislikes. */
  function renderPolls(data) {
    var views = data.viewpoints || {};
    fill('views', rows(views.items).map(function (view, index) {
      return '<article class="tq-view tq-view--' + (index % 2 ? 'b' : 'a') + '"><p class="tq-view__k">' + esc(view.label) + '</p><p class="tq-view__t">' + esc(view.text) + '</p>' + (view.cite ? '<cite>' + esc(view.cite) + '</cite>' : '') + '</article>';
    }).join(''));
    var polls = rows(views.polls).filter(function (poll) { return poll.id && rows(poll.options).length; });
    var host = fill('polls', '');
    if (!polls.length || !window.GQViewpoints || !window.GQTalk) return polls.length;
    return window.GQViewpoints.render(host, { slug: SLUG, polls: polls });
  }

  /* ---- Discussion ---------------------------------------------------------
     One room per part of the Topic, each a Forum discussion linked to a
     content key (ForumDiscussion, Django admin). The record lists the rooms
     and the question each one opens with; the Forum says whether the room is
     open and how busy it is. A room the Forum does not know yet says so and
     carries no link.

     Since the review of 2026-11-19 the main room is a picture with its
     question set large over it, and each room shows its latest reply as a
     quote with who wrote it, as the review drew them. The review's "talking
     now" and avatar rows are not drawn: the Forum route does not say who is
     in a room or when, and a crowd of invented faces is not something this
     page shows. What it does say, replies and likes, is shown. */
  function roomCounts(topic) {
    var bits = [plural(topic.reply_count || 0, 'reply', 'replies')];
    if (topic.like_count) bits.push(plural(topic.like_count, 'like', 'likes'));
    return '<span class="tq-room__count g-nums">' + bits.join(' &middot; ') + '</span>';
  }

  function quoteOf(post, size) {
    var text = post.text.length > size ? post.text.slice(0, size - 3).trimEnd() + '…' : post.text;
    var who = post.username === 'system' ? 'GraviQuest' : post.username;
    return '<blockquote class="tq-room__quote"><p>' + esc(text) + '</p><footer>' + (window.GQTalk ? window.GQTalk.avatar(who, 'sm') : '') + '<cite>' + esc(who) + '</cite></footer></blockquote>';
  }

  function renderRooms(data) {
    var discussion = data.discussion || {};
    var rooms = rows(discussion.rooms).filter(function (room) { return /^[a-z0-9-]{1,180}$/.test(room.key || ''); });
    var question = discussion.question || 'What would make you check an answer?';
    /* The main room is a plain card on the page's own surface (review of
       2026-11-21): no still or poster behind it, the question at reading
       size, and the live part (latest replies, counts, the button) across the
       full width under a hairline, so the button closes the card on its right
       edge instead of floating mid-card at the end of a narrow text column. */
    var host = fill('rooms',
      '<article class="tq-room tq-room--main" data-room="' + SLUG + '">' +
        '<div class="tq-room__body"><p class="tq-room__k">Main conversation</p>' +
        '<h3>“' + esc(question) + '”</h3>' +
        '<p class="tq-room__say">Start here. There are no wrong first answers, and your question might be the one someone else needed.</p></div>' +
        '<div class="tq-room__live" data-room-live><p class="tq-room__quiet">Checking room&hellip;</p></div></article>' +
      (rooms.length ? '<div class="tq-rooms">' + rooms.map(function (room) {
        return '<article class="tq-room" id="room-' + esc(room.section || room.key) + '" data-room="' + esc(room.key) + '" data-room-section="' + esc(room.section || room.key) + '">' +
          '<div class="tq-room__top"><span class="g-tag">' + esc(room.label || room.section || 'Room') + '</span></div>' +
          '<h4>“' + esc(room.question) + '”</h4><div class="tq-room__live" data-room-live><p class="tq-room__quiet">Checking room&hellip;</p></div></article>';
      }).join('') + '</div>' : ''));
    host.querySelectorAll('[data-room]').forEach(function (card) {
      var key = card.getAttribute('data-room');
      var live = card.querySelector('[data-room-live]');
      var main = card.classList.contains('tq-room--main');
      var section = main ? '' : card.getAttribute('data-room-section');
      (main ? topicDiscussion() : getJSON('/api/forum/discussions/' + encodeURIComponent(key) + '/')).then(function (payload) {
        var topic = payload.discussion || {};
        var url = safeUrl(topic.url);
        var latest = (payload.posts || []).filter(function (p) { return p.number > 1 && p.text; }).slice(-(main ? 2 : 1));
        live.innerHTML = (latest.length ? '<div class="tq-room__posts">' + latest.map(function (p) { return quoteOf(p, main ? 200 : 160); }).join('') + '</div>'
          : '<p class="tq-room__quiet">No replies yet. The first one sets the tone.</p>') +
          '<div class="tq-room__foot">' + roomCounts(topic) +
          (url ? '<a class="g-btn ' + (main ? 'g-btn--primary' : 'g-btn--secondary') + ' g-btn--sm" href="' + esc(url) + '" target="_blank" rel="noopener"><span>' + (main ? 'Join the discussion' : 'Join in') + '</span>' + ARROW + '</a>' : '') + '</div>';
      }).catch(function (error) {
        card.classList.add('is-closed');
        live.innerHTML = '<div class="tq-room__foot"><span class="tq-room__quiet">' +
          (error && error.status === 404 ? 'This room isn’t linked to our Forum yet.' : 'Forum couldn’t be reached just now.') + '</span>' +
          (main ? '<a class="g-btn g-btn--secondary g-btn--sm" href="https://forum.graviquest.com/">Open Forum</a>' : '') + '</div>';
      });
    });
    if (window.GQTopicToc && rooms.length) window.GQTopicToc.set('talk', 1 + rooms.length, [{ label: 'Main conversation', href: '#h-talk' }].concat(rooms.map(function (room) {
      return { label: room.label || room.section || 'Room', href: '#room-' + (room.section || room.key) };
    })));
    /* "Discuss the videos" and its kind point at a room by its section. */
    listen(document, 'click', function (event) {
      var jump = event.target.closest('[data-room-jump]');
      if (!jump) return;
      /* The section's own room when the record lists one, else the main
         conversation: the link always lands on a room. */
      var room = document.getElementById('room-' + jump.getAttribute('data-room-jump')) || host.querySelector('.tq-room--main');
      if (!room) return;
      event.preventDefault();
      if (location.hash !== '#talk') history.pushState(null, '', '#talk');
      show('talk', room);
      room.classList.add('is-flash');
      setTimeout(function () { room.classList.remove('is-flash'); }, 1600);
    });
    return 1 + rooms.length;
  }

  /* ---- Where this goes next ----------------------------------------------
     Since the review of 2026-11-19 none of these cards is a link: the Topics
     they name are not open yet, so each card is shown disabled and says so,
     whatever address the record carries. */
  function renderNext(data) {
    var cards = rows(data.next).filter(function (card) { return card.title; });
    fill('next', cards.map(function (card) {
      var proposed = card.status === 'proposed';
      var pic = image(card.image_url, card.image_alt || '', [640, 360]);
      return '<div class="g-card tq-next is-off" aria-disabled="true">' +
        (pic ? '<span class="tq-next__pic">' + pic + '</span>' : '') +
        '<span class="tq-next__body"><span class="g-tag">' + esc(proposed ? 'Proposed Topic' : card.kicker || 'Next') + '</span>' +
        '<strong>' + esc(card.title) + '</strong><span>' + esc(card.text) + '</span>' +
        '<span class="tq-next__go">Coming soon</span></span></div>';
    }).join(''));
    return cards.length;
  }

  function renderPage(item) {
    var data = item.topic_data || {};
    var list = videos(data);

    document.title = item.title + ' · GraviQuest';
    /* The breadcrumb ends on the Topic's title, not its number (review of 2026-11-22). */
    fill('crumb', esc(item.title));
    fill('eyebrow', 'Topic' + ((data.tags || [])[0] ? ' &middot; ' + esc(data.tags[0]) : ''));
    fill('title', esc(item.title));
    topicTitle = item.title;
    /* Follow is for the whole Topic, and only Follow: a video or an essay is
       saved on its own, from its section (2026-11-22). */
    fill('follow', librarySlot('following', {
      key: 'topic-' + SLUG, kind: 'topic', title: item.title, url: '/' + PAGE,
      summary: data.hero_lead || item.summary, detail: (data.tags || [])[0] || ''
    }));
    fill('tags', (data.tags || []).map(function (tag) { return '<a class="g-tag g-tag--hash" href="/topics?tag=' + encodeURIComponent(subject(tag)) + '#all">' + esc(subject(tag)) + '</a>'; }).join(''));
    var published = longDate(item.published_at), updated = longDate(item.updated_at);
    fill('facts', (published ? '<div><dt>Published</dt><dd>' + published + '</dd></div>' : '') +
      (updated && updated !== published ? '<div><dt>Updated</dt><dd>' + updated + '</dd></div>' : ''));
    var shareButton = shell.querySelector('[data-t1-share]');
    if (shareButton) shareButton.addEventListener('click', function () { share(shareButton, pageUrl(), item.title); });

    renderOverview(item, data);
    renderVideos(list);
    toc.counts.video = list.length;

    toc.counts.timeline = renderTimeline(data);
    fill('views-intro', esc(data.viewpoints_intro));
    toc.counts.views = renderPolls(data);
    toc.counts.talk = renderRooms(data);
    fill('sources-intro', esc(data.sources_intro));
    toc.counts.related = renderNext(data);
    /* A record with no "next" cards would open Related on a heading over
       nothing. An empty Related leaves the contents, the pagers and the
       router (data-empty takes it out of sectionList) and stays hidden; the
       day an editor adds a card it comes back by itself. */
    var related = shell.querySelector('#related');
    if (related) {
      if (toc.counts.related) related.removeAttribute('data-empty');
      else { related.setAttribute('data-empty', ''); related.hidden = true; }
    }

    shell.querySelector('[data-t1-status]').hidden = true;
    shell.querySelectorAll('[data-t1-body]').forEach(function (node) { node.hidden = false; });
    shell.removeAttribute('aria-busy');
    drawToc();
    drawPagers();
    route(false);
  }

  /* ---- The rail on the home page -----------------------------------------
     Seven panels since 2026-11-12, in the Topic page's order: Videos, Essays,
     Timeline, Viewpoints, Discussion, Sources, Related. The cast and the
     exchange left the rail; the cast stays on the Topic page. */
  function panel(name) { return rail.querySelector('[data-t1-panel="' + name + '"]'); }

  function side(node, title, say) {
    if (!node) return;
    var heading = node.querySelector('h3');
    var line = node.querySelector('.trail__say');
    if (heading && title != null) heading.textContent = title;
    if (line && say != null) line.textContent = say;
  }

  function railVideos(item, data) {
    var node = panel('video');
    var landing = data.landing || {};
    var list = videos(data);
    var first = list[0] || {};
    /* With one video the panel speaks for the Topic. With several, the panel
       is about the video chosen in its list, so it opens on the first one's
       own title and the home-page wording written for it. */
    var several = list.length > 1;
    var say = landing.video_say || first.description || '';
    side(node, several ? first.title || item.title : item.title, say);
    var card = node.querySelector('.trail__video');
    card.insertAdjacentHTML('afterbegin', poster(first));
    if (safeUrl(first.poster_url)) card.classList.add('has-thumb');
    card.setAttribute('aria-label', (first.title || item.title) + ': full transcript on the Topic page');
    var tag = node.querySelector('[data-set-meta]');
    /* Only the runtime (review of 2026-11-21): the videos are on YouTube now,
       so the "Soon on YouTube" status and the chapter list beside it went.
       Each video's own duration since the review of 2026-11-22: the landing's
       single video_runtime was written for one video and kept showing 5:34 on
       the first of two, which runs 41 s. It is the fallback only. */
    var runtime = runtimeClock(first.duration) || runtimeClock(landing.video_runtime);
    tag.innerHTML = runtime ? '<span class="g-nums">' + esc(runtime) + '</span>' : '';
    tag.hidden = !runtime;
    if (!several) return;
    var set = document.createElement('ol');
    set.className = 'trail__set';
    set.setAttribute('aria-label', 'Videos in this Topic');
    list.forEach(function (video, index) {
      var row = document.createElement('li');
      /* A planned video keeps its row but is not a link (owner, 2026-11-26):
         a span is outside topic-rail.js's `.trail__set a`, so tapping it
         neither previews it in the panel nor opens the Topic page. */
      var link = document.createElement(isPlanned(video) ? 'span' : 'a');
      if (isPlanned(video)) { link.className = 'trail__set-off'; link.setAttribute('aria-disabled', 'true'); }
      else link.href = PAGE + '#video-' + (index + 1);
      /* The first row restores exactly what the panel opened with. A video
         without a runtime shows no tag. */
      link.dataset.title = video.title || item.title;
      link.dataset.say = index ? video.description || '' : say;
      link.dataset.meta = index ? runtimeClock(video.duration) : tag.textContent;
      link.dataset.poster = safeUrl(video.poster_url);
      if (!index) link.setAttribute('aria-current', 'true');
      /* A video not out yet keeps its row, with the brand's PLANNED pill. */
      if (isPlanned(video)) { link.dataset.say = video.description || 'The next video in this Topic is in the making.'; link.dataset.meta = 'Planned'; }
      link.innerHTML = '<span class="trail__set-n">' + pad2(index + 1) + '</span><span class="trail__set-t">' + esc(video.title) + '</span>' +
        (isPlanned(video) ? '<span class="soon-chip trail__set-soon">Planned</span>' : '');
      row.append(link);
      set.append(row);
    });
    node.querySelector('.trail__side').append(set);
    node.setAttribute('data-rail-set', '');
  }

  /* The reel's first panel since 2026-11-22: the teaser and the Topic's
     description, as at the head of the Topic page. Without a teaser the
     panel leaves the reel with its step. */
  function railOverview(item, data) {
    var node = panel('overview');
    if (!node) return;
    var teaser = teaserOf(data);
    if (!teaser) {
      var at = Array.prototype.indexOf.call(node.parentNode.children, node);
      var step = rail.querySelectorAll('.trail__step')[at];
      if (step) step.remove();
      node.remove();
      return;
    }
    side(node, item.title, data.hero_lead || item.summary || '');
    var card = node.querySelector('[data-ovw-card]');
    card.insertAdjacentHTML('afterbegin', poster(teaser));
    if (safeUrl(teaser.poster_url)) card.classList.add('has-thumb');
    card.setAttribute('aria-label', 'Teaser: ' + (teaser.title || item.title));
    var tag = node.querySelector('[data-ovw-meta]');
    var runtime = runtimeClock(teaser.duration);
    tag.innerHTML = runtime ? '<span class="trail__tag-k">Teaser &middot; </span><span class="g-nums">' + esc(runtime) + '</span>' : 'Teaser';
    tag.hidden = false;
  }

  var LEVELS = [
    ['start', 'Start here', 'No background needed'],
    ['further', 'Go further', 'Some method expected'],
    ['primary', 'Primary', 'The papers themselves']
  ];

  function renderRail(item) {
    var data = item.topic_data || {};
    var landing = data.landing || {};
    var views = rows((data.viewpoints || {}).items).slice(0, 2);

    railOverview(item, data);
    railVideos(item, data);

    var intro = panel('essays').querySelector('[data-topic-essay-intro]');
    intro.dataset.topicEssayIntro = landing.essays_intro || '';
    intro.textContent = landing.essays_intro || '';

    side(panel('timeline'), landing.timeline_title, landing.timeline_say);
    panel('timeline').querySelector('.trail__time').innerHTML = rows(data.timeline).map(function (row) {
      /* Every year carries the same weight on the home page (review of
         2026-12-01): the record's key year stood out in the accent and read
         as the one selected, though nothing here is selectable. */
      return '<li><time>' + esc(row.date) + '</time><span>' + esc(row.short || row.title) + '</span></li>';
    }).join('');

    side(panel('views'), landing.viewpoints_title, landing.viewpoints_say);
    panel('views').querySelector('.trail__views').innerHTML = views.map(function (view) {
      return '<div class="trail__view"><p class="trail__view-k">' + esc(view.label) + '</p><p>' + esc(view.short || view.text) + '</p>' + (view.cite ? '<cite>' + esc(view.cite) + '</cite>' : '') + '</div>';
    }).join('');

    side(panel('talk'), landing.discussion_title, landing.discussion_say);
    panel('talk').querySelector('.trail__q p').textContent = (data.discussion || {}).question || '';
    /* The button goes straight into the Forum thread (review of 2026-11-22).
       The address in the HTML is the thread as it stands; the Forum's own
       answer replaces it, so a moved or renamed thread is still found. */
    var forumCta = panel('talk').querySelector('[data-forum-cta]');
    if (forumCta) topicDiscussion().then(function (payload) {
      var url = safeUrl((payload.discussion || {}).url);
      var id = function (href) { var m = /\/t\/(?:[^/]+\/)?(\d+)/.exec(href || ''); return m ? m[1] : ''; };
      if (url && id(url) !== id(forumCta.href)) forumCta.href = url;
    }).catch(function () {});

    side(panel('sources'), landing.sources_title, landing.sources_say);
    var sources = rows(data.sources);
    panel('sources').querySelector('.trail__stairs').innerHTML = LEVELS.map(function (level, at) {
      var names = sources.filter(function (row) { return (row.level || 'start') === level[0]; }).slice(0, 2).map(function (row) {
        return '<li>' + esc(row.short || row.label) + '</li>';
      }).join('');
      /* The level is told by a three-step gauge, not by an accent border on
         the last stair: the border made Primary look like a pressed button
         (review of 2026-12-01). */
      var gauge = '<span class="trail__gauge" aria-hidden="true">' + [0, 1, 2].map(function (i) {
        return '<i' + (i <= at ? ' class="is-on"' : '') + '></i>';
      }).join('') + '</span>';
      return '<li><p class="trail__lvl"><b>' + level[1] + '</b><span>' + level[2] + '</span>' + gauge + '</p><ul>' + names + '</ul></li>';
    }).join('');

    /* A card without an address is drawn as plain text: since 2026-11-21 the
       Topics these cards name are drafts whose pages are off the site, so the
       record names them and links nowhere. Guarded because a page may drop
       the panel. */
    var next = rows(data.next).filter(function (card) { return card.title; });
    var relatedPanel = panel('related');
    if (relatedPanel) {
      /* The side line and each card's line are the record's own words
         (landing.related_say, and each next card's text). Until an editor
         writes related_say, a placeholder holds the space so the panel does
         not read as unfinished (review of 2026-12-01). */
      side(relatedPanel, landing.related_title || 'Where this goes next', landing.related_say || 'Every Topic opens onto the next question, and onto a path for learning the method behind it.');
      relatedPanel.querySelector('.trail__next').innerHTML = next.map(function (card) {
        var url = card.status === 'proposed' ? '' : safeUrl(card.href);
        /* Not open yet: the brand's PLANNED pill, as on Learn and the
           Newsletter (review of 2026-11-22). */
        return '<li>' + (url ? '<a href="' + esc(url) + '">' : '<span class="is-soon" aria-disabled="true"><span class="soon-chip">Planned</span>') + '<small>' + esc(card.status === 'proposed' ? 'Proposed Topic' : card.kicker) + '</small><b>' + esc(card.title) + '</b>' + (card.text ? '<span class="trail__next-say">' + esc(card.text) + '</span>' : '') + (url ? '</a>' : '</span>') + '</li>';
      }).join('');
    }

    window.dispatchEvent(new Event('resize'));
  }

  /* ---- Reading it ------------------------------------------------------- */
  function failed() {
    var host = shell || rail;
    if (!host) return;
    host.querySelectorAll('[data-t1-hide-on-failure]').forEach(function (node) { node.hidden = true; });
    var status = host.querySelector('[data-t1-status]');
    status.hidden = false;
    status.replaceChildren('This Topic could not be loaded just now. ');
    var retry = document.createElement('button');
    retry.type = 'button';
    retry.className = 'g-btn g-btn--ghost g-btn--sm';
    retry.textContent = 'Try again';
    retry.addEventListener('click', function () { location.reload(); });
    status.append(retry);
    if (shell) shell.removeAttribute('aria-busy');
  }

  window.GQTopic01 = !shell && !rail ? Promise.resolve(null) :
    fetch('/api/content/' + SLUG + '/', { credentials: 'same-origin', cache: 'no-store' })
      .then(function (response) {
        if (!response.ok) throw new Error('topic_unavailable');
        return response.json();
      })
      .then(function (payload) {
        if (payload.item.topic_data?.page_url) PAGE = payload.item.topic_data.page_url.slice(1);
        else if (payload.item.public_slug) PAGE = 'topic-' + payload.item.public_slug;
        if (shell) renderPage(payload.item);
        if (rail) renderRail(payload.item);
        return payload.item;
      })
      .catch(function (error) {
        if (window.console) console.error(error);
        failed();
        return null;
      });
})();
});
