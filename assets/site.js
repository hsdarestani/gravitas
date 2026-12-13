/* Shared behaviour for every page. Kept small and defensive, nothing here
   should ever be the reason a page fails to render. */
(function () {
  'use strict';
  var reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  /* ---- theme -----------------------------------------------------------
     The attribute is already set by the inline snippet in <head>; setting it
     there rather than here is the whole point, because a theme applied after
     first paint means every light-mode visitor gets a flash of the dark site.
     This module only owns the *toggle* and the broadcast.

     Two states, and dark is the default outright. Following the OS sounded
     considerate and behaved badly: the same visitor got a dark site on their
     phone and a light one on a laptop set to auto, from a setting they made
     for their mail client. The site has a look; you get it until you say
     otherwise, and saying otherwise is one button. */
  var THEME_KEY = 'gravitas:theme';

  function resolved() {
    return document.documentElement.getAttribute('data-theme') || 'dark';
  }
  function apply(theme) {
    document.documentElement.setAttribute('data-theme', theme);
    // Every copy: the phone menu carries a second toggle (see mobile menu).
    [].forEach.call(document.querySelectorAll('.theme-toggle'), function (btn) {
      btn.setAttribute('aria-pressed', String(theme === 'light'));
      btn.setAttribute('title', theme === 'light' ? 'Switch to dark' : 'Switch to light');
    });
    // Canvases can't inherit a CSS colour, so the simulations listen for this
    // and re-read their palette. Without it the hero keeps painting white
    // lines on a cream page.
    window.dispatchEvent(new CustomEvent('gravitas:theme', { detail: { theme: theme } }));
  }

  apply(resolved());

  document.addEventListener('click', function (e) {
    var btn = e.target.closest && e.target.closest('.theme-toggle');
    if (!btn) return;
    var next = resolved() === 'light' ? 'dark' : 'light';
    try { localStorage.setItem(THEME_KEY, next); } catch (err) {}
    apply(next);
  });


  /* Read a themed colour channel for canvas work. Returns "r, g, b" so
     callers can build rgba() at whatever alpha they need. */
  window.gravitasInk = function (name, fallback) {
    var v = getComputedStyle(document.documentElement)
              .getPropertyValue('--g-canvas-' + name).trim();
    return v ? v.replace(/\s+/g, ',') : (fallback || '241,239,236');
  };

  /* ---- depth switch ----------------------------------------------------
     One control, two readings of the same page. The alternative, a separate
     "for researchers" section, splits the audience at the door and halves the
     value of every piece. This keeps one canonical page and lets the reader
     decide how much of it they want. */
  var DEPTH_KEY = 'gravitas:depth';
  /* Only buttons carrying data-depth belong to this switch. The live Topic
     page draws its own per-essay switch (data-topic-depth, topic-live.js) in
     the same .depth pill; matching on the class alone caught those clicks,
     compared undefined with undefined, and pressed both buttons at once. A
     stored value is normalised for the same reason: that bug wrote the string
     "undefined" into localStorage for anyone who clicked it. */
  function readDepth() {
    try { return localStorage.getItem(DEPTH_KEY) === 'deep' ? 'deep' : 'overview'; }
    catch (e) { return 'overview'; }
  }
  function writeDepth(v) { try { localStorage.setItem(DEPTH_KEY, v); } catch (e) {} }

  function applyDepth(v) {
    document.body.classList.toggle('is-deep', v === 'deep');
    document.body.classList.toggle('is-overview', v !== 'deep');
    [].forEach.call(document.querySelectorAll('.depth button[data-depth]'), function (b) {
      b.setAttribute('aria-pressed', String(b.dataset.depth === v));
    });
  }
  applyDepth(readDepth());
  document.addEventListener('click', function (e) {
    var b = e.target.closest && e.target.closest('.depth button[data-depth]');
    if (!b) return;
    writeDepth(b.dataset.depth);
    applyDepth(b.dataset.depth);
  });

  /* ---- mobile menu -----------------------------------------------------
     A full-screen sheet under the header, not a card floating off the
     hamburger. The card had to share a phone header with four circled
     controls (saved, theme, join, menu) and still read as an afterthought;
     now the header row is the logo and one button, and everything else -
     the five sections, theme, saved items, sign in, join - lives in the sheet.

     The account controls are moved, not copied: production-bridge relabels
     Sign in as Workspace and hides Join for members by finding them by class,
     so there must stay exactly one of each. Theme and Saved are thin proxies
     onto the real header controls, which keep owning their state. */
  /* Sign out in the header row, beside saved and theme (2026-11-18). Hidden
     until production-bridge learns there is a session, and it owns the click
     ([data-sign-out]). A phone gets the same control as the menu's last row
     below; site.css hides this one there. Made here rather than written into
     every page's header, which carries exactly one account control. */
  var headerActions = document.querySelector('.gh-actions');
  if (headerActions && !headerActions.querySelector('.gh-signout')) {
    var headerSignOut = document.createElement('button');
    headerSignOut.type = 'button';
    headerSignOut.className = 'gh-signout';
    headerSignOut.hidden = true;
    headerSignOut.setAttribute('data-sign-out', '');
    headerSignOut.setAttribute('aria-label', 'Sign out');
    headerSignOut.title = 'Sign out';
    headerSignOut.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="matrix(-1 0 0 1 24 0)"><g transform="translate(2.7 2.349) scale(0.967568)" stroke-width="1.757"><path d="M6.55.75h4.75c1.6,0,2.9,1.3,2.9,2.9v12.7c0,1.6-1.3,2.9-2.9,2.9h-4.75"/><path d="M4.35,10h5.4"/><path d="M7.05,7.3l-2.7,2.7 2.7,2.7"/><circle cx="0.77" cy="10" r="1.602" fill="currentColor" stroke="none"/></g></g></svg>';
    var themeButton = headerActions.querySelector('.theme-toggle');
    if (themeButton) themeButton.insertAdjacentElement('afterend', headerSignOut);
    else headerActions.appendChild(headerSignOut);
  }

  /* Public search loads its published catalogs only after a search is submitted. */
  if (headerActions && /^\/(?:index|topics|topic(?:-[a-z0-9-]+)?|lab(?:-[a-z0-9-]+)?|learn|community|about|education(?:-de)?)?(?:\.html)?$/.test(location.pathname)) {
    var searchButton = document.createElement('button');
    searchButton.type = 'button';
    searchButton.className = 'g-btn g-btn--ghost g-public-search-trigger';
    searchButton.setAttribute('aria-label', 'Search GraviQuest');
    searchButton.setAttribute('aria-haspopup', 'dialog');
    searchButton.title = 'Search GraviQuest';
    searchButton.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><circle cx="10.5" cy="10.5" r="5.5"/><path d="m15 15 5 5"/></svg>';
    headerActions.prepend(searchButton);

    var searchDialog;
    searchButton.addEventListener('click', function () {
      if (searchDialog) { searchDialog.showModal(); return; }
      searchButton.disabled = true;
      import('/assets/public-search.js?v=20261213').then(function (module) {
        searchDialog = document.createElement('dialog');
        searchDialog.className = 'g-public-search';
        searchDialog.setAttribute('aria-labelledby', 'g-public-search-title');
        searchDialog.innerHTML = '<button class="g-btn g-btn--ghost g-public-search__close" type="button" aria-label="Close search">×</button>' +
          '<h2 id="g-public-search-title">Search GraviQuest</h2>' +
          '<form><label class="g-visually-hidden" for="g-public-search-query">Search public content</label>' +
          '<input id="g-public-search-query" type="search" maxlength="100" placeholder="Topics, essays and more" autofocus required>' +
          '<button class="g-btn g-btn--primary" type="submit">Search</button></form>' +
          '<p role="status" data-search-status></p><div data-search-results></div>';
        searchDialog.querySelector('.g-public-search__close').addEventListener('click', function () { searchDialog.close(); });
        searchDialog.addEventListener('keydown', function (event) {
          if (event.key === 'Escape' && !event.isComposing) {
            event.preventDefault();
            searchDialog.close();
          }
        });
        searchDialog.addEventListener('close', function () { searchButton.focus(); });
        document.body.append(searchDialog);
        module.mountSearch(searchDialog);
        searchDialog.showModal();
      }).catch(function () {
        location.assign('/topics');
      }).finally(function () { searchButton.disabled = false; });
    });
  }

  var mb = document.querySelector('.lp-menu-btn');
  var nav = document.querySelector('.g-nav');
  if (mb && nav) {
    var header = nav.closest('.g-header');
    var actions = document.querySelector('.gh-actions');

    mb.innerHTML =
      '<svg class="gh-ic-burger" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M4 8h16M4 16h16"/></svg>' +
      '<svg class="gh-ic-close" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>';
    mb.setAttribute('aria-controls', nav.id || (nav.id = 'g-nav'));

    var foot = document.createElement('div');
    foot.className = 'g-nav__foot';
    var themeTool = null;
    if (actions && actions.querySelector('.theme-toggle')) {
      // A real .theme-toggle, so the delegated handler above flips it and
      // apply() keeps its aria-pressed in step with the header's.
      themeTool = document.createElement('button');
      themeTool.type = 'button';
      themeTool.className = 'theme-toggle g-nav__tool';
      themeTool.setAttribute('aria-pressed', String(resolved() === 'light'));
      // A row with a switch (2026-11-26): on is light, the site's default
      // dark, so the label names what on means.
      themeTool.innerHTML = actions.querySelector('.theme-toggle').innerHTML + '<span>Light Mode</span><i class="g-nav__switch" aria-hidden="true"></i>';
    }
    var savedTool = document.createElement('button');
    savedTool.type = 'button';
    savedTool.className = 'g-nav__tool g-nav__saved';
    savedTool.hidden = true;  // until production-bridge mounts the drawer trigger
    // The brand's library mark, as on the header's Saved button (2026-11-26).
    savedTool.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(-0.201 0.113) scale(1.017045)" stroke-width="1.672"><path d="M6.4 3.2h11.2a1.4 1.4 0 0 1 1.4 1.4v16.2l-7-4.6-7 4.6V4.6a1.4 1.4 0 0 1 1.4-1.4z"/><circle cx="12" cy="9.4" r="1.524" fill="currentColor" stroke="none"/></g></svg><span>Saved</span><b></b><svg class="g-nav__chev" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(-3.054 -2.465) scale(1.209200)" stroke-width="1.406"><path d="m9 4.6 7.4 7.4L9 19.4"/></g></svg>';
    // Saved goes in before Theme so that, while it is absent, Theme can widen
    // with a sibling selector; CSS restores the reading order. Workspace, the
    // one account control, takes the last row.
    foot.appendChild(savedTool);
    if (themeTool) foot.appendChild(themeTool);
    var workspace = nav.querySelector('.gh-nav-join');
    if (workspace) foot.appendChild(workspace);
    // Sign out, the last row. Hidden until production-bridge learns there is
    // a session, and it owns the click ([data-sign-out]). Since the workspace
    // left the public site on 2026-11-17 its Settings were the only place to
    // sign out, and nothing linked there any more.
    var signOutTool = document.createElement('button');
    signOutTool.type = 'button';
    signOutTool.className = 'g-nav__tool g-nav__signout';
    signOutTool.hidden = true;
    signOutTool.setAttribute('data-sign-out', '');
    signOutTool.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="matrix(-1 0 0 1 24 0)"><g transform="translate(2.7 2.349) scale(0.967568)" stroke-width="1.757"><path d="M6.55.75h4.75c1.6,0,2.9,1.3,2.9,2.9v12.7c0,1.6-1.3,2.9-2.9,2.9h-4.75"/><path d="M4.35,10h5.4"/><path d="M7.05,7.3l-2.7,2.7 2.7,2.7"/><circle cx="0.77" cy="10" r="1.602" fill="currentColor" stroke="none"/></g></g></svg><span>Sign out</span>';
    foot.appendChild(signOutTool);
    var sep = nav.querySelector('.g-nav__sep');
    if (sep) sep.remove();
    nav.appendChild(foot);

    // The saved-items count used to sit on the header's bookmark button. That
    // button is gone from a phone header, so a dot on the menu button carries
    // "something new" and the number moves into the sheet.
    var syncSaved = function () {
      var trigger = actions && actions.querySelector('.rl-trigger');
      savedTool.hidden = !trigger;
      if (!trigger) return;
      var fresh = trigger.dataset.rlEmpty === 'false';
      var badge = trigger.querySelector('b');
      savedTool.querySelector('b').textContent = fresh && badge ? badge.textContent : '';
      savedTool.setAttribute('aria-label', trigger.getAttribute('aria-label') || 'Saved items');
      // The dot on the menu button follows unread notifications now
      // (production-bridge-core.js, setBellCount), as on the Forum.
    };
    if (actions && window.MutationObserver) {
      new MutationObserver(syncSaved).observe(actions, { childList: true, subtree: true, attributes: true, attributeFilter: ['data-rl-empty'] });
    }
    syncSaved();

    var setMenu = function (open) {
      var was = nav.classList.contains('is-open');
      nav.classList.toggle('is-open', open);
      mb.setAttribute('aria-expanded', String(open));
      mb.setAttribute('aria-label', open ? 'Close menu' : 'Menu');
      // The sheet lives inside the header's stacking context, which sits
      // below the Pulsar widget; the header is lifted while open so the sheet
      // is never drawn underneath an open chat panel (site.css).
      if (header) header.classList.toggle('is-menu-open', open);
      document.documentElement.classList.toggle('gh-menu-locked', open);
      if (was && !open && nav.contains(document.activeElement)) mb.focus();
    };
    mb.addEventListener('click', function (e) { e.stopPropagation(); setMenu(!nav.classList.contains('is-open')); });
    nav.addEventListener('click', function (e) { if (e.target.closest('a')) setMenu(false); });
    savedTool.addEventListener('click', function () {
      var trigger = actions && actions.querySelector('.rl-trigger');
      setMenu(false);
      if (trigger) trigger.click();
    });
    document.addEventListener('click', function (e) {
      if (nav.classList.contains('is-open') && !nav.contains(e.target) && !mb.contains(e.target)) setMenu(false);
    });
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && nav.classList.contains('is-open')) setMenu(false); });
    var mq = window.matchMedia('(min-width: 905px)');
    var onWide = function () { if (mq.matches) setMenu(false); };
    if (mq.addEventListener) mq.addEventListener('change', onWide);
    window.addEventListener('resize', onWide);
    onWide();
  }

  /* ---- reveal on scroll ------------------------------------------------- */
  var rv = document.querySelectorAll('.rv');
  if (rv.length) {
    if (!('IntersectionObserver' in window) || reduce) {
      [].forEach.call(rv, function (e) { e.classList.add('in'); });
    } else {
      var io = new IntersectionObserver(function (es) {
        es.forEach(function (e) { if (e.isIntersecting) { e.target.classList.add('in'); io.unobserve(e.target); } });
      }, { threshold: 0.08, rootMargin: '0px 0px -5% 0px' });
      [].forEach.call(rv, function (e) { io.observe(e); });
    }
  }

  /* ---- join band: rotating verb -----------------------------------------
     "Come and research with us", then read, explore, question... The HTML
     carries the first verb as plain text, so no script and reduced motion both
     leave a complete sentence. Whatever text stands before the verb opens the
     spoken label too, so a screen reader hears the same sentence the eye
     reads. The rotation pauses while
     the band is off screen or the tab is hidden: nobody is reading it then.
     The landing hero carries the same line, so every rotating verb on the
     page runs on its own, each with its own timer and observer. */
  if (!reduce && 'IntersectionObserver' in window)
  [].forEach.call(document.querySelectorAll('.join__verb[data-verbs]'), function (verb) {
    var verbs = verb.getAttribute('data-verbs').split('|');
    var heading = verb.closest('h1, h2');
    var lead = verb.previousSibling ? verb.previousSibling.textContent : '';
    if (heading) heading.setAttribute('aria-label', lead +
      verbs.slice(0, -1).map(function (v, i) { return i || lead ? v.toLowerCase() : v; }).join(', ') +
      ' or ' + verbs[verbs.length - 1].toLowerCase() + ' with us');

    var sizer = document.createElement('span');
    sizer.className = 'join__sizer';
    var spell = function (text) {
      var w = document.createElement('span');
      w.className = 'join__word';
      text.split('').forEach(function (c, i) {
        var ch = document.createElement('span');
        ch.className = 'join__ch'; ch.textContent = c; ch.style.setProperty('--i', i);
        w.appendChild(ch);
      });
      return w;
    };
    var at = 0, current = spell(verbs[0]), timer = 0, visible = false;
    sizer.textContent = verbs[0];
    verb.textContent = '';
    verb.setAttribute('aria-hidden', 'true');
    verb.appendChild(sizer); verb.appendChild(current);
    var fit = function () { verb.style.width = sizer.getBoundingClientRect().width + 'px'; };
    fit();
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(fit);
    window.addEventListener('resize', fit);
    requestAnimationFrame(function () { verb.classList.add('is-live'); });

    var next = function () {
      at = (at + 1) % verbs.length;
      var old = current;
      old.classList.add('is-leave');
      setTimeout(function () { old.remove(); }, 900);
      current = spell(verbs[at]);
      current.classList.add('is-enter');
      verb.appendChild(current);
      sizer.textContent = verbs[at];
      fit();
      current.getBoundingClientRect();
      // Let the outgoing word clear a little before the new one rises.
      var incoming = current;
      setTimeout(function () { incoming.classList.remove('is-enter'); }, 140);
    };
    var run = function () {
      clearInterval(timer); timer = 0;
      if (visible && !document.hidden) timer = setInterval(next, 2600);
    };
    new IntersectionObserver(function (es) {
      visible = es[0].isIntersecting; run();
    }).observe(verb);
    document.addEventListener('visibilitychange', run);
  });

  /* ---- archive filtering ------------------------------------------------
     Type chips plus free text, combined. The count is announced so the result
     of a filter is never ambiguous. */
  var grid = document.querySelector('[data-filterable]');
  if (grid) {
    var chips = document.querySelectorAll('.chip[data-filter]');
    var box = document.querySelector('.search');
    var count = document.querySelector('.result-count');
    var empty = document.querySelector('.empty');
    var active = 'all';

    function run() {
      var q = (box && box.value || '').trim().toLowerCase();
      var shown = 0;
      [].forEach.call(grid.children, function (el) {
        if (!el.dataset) return;
        var okType = active === 'all' || (el.dataset.type || '').split(' ').indexOf(active) > -1;
        var hay = (el.textContent + ' ' + (el.dataset.tags || '')).toLowerCase();
        var okText = !q || hay.indexOf(q) > -1;
        var ok = okType && okText;
        el.classList.toggle('is-hidden', !ok);
        if (ok) shown++;
      });
      if (count) count.textContent = shown + (shown === 1 ? ' entry' : ' entries');
      if (empty) empty.classList.toggle('is-hidden', shown > 0);
    }
    [].forEach.call(chips, function (c) {
      c.addEventListener('click', function () {
        active = c.dataset.filter;
        [].forEach.call(chips, function (o) { o.setAttribute('aria-pressed', String(o === c)); });
        run();
      });
    });
    if (box) box.addEventListener('input', run);
    run();
  }

  /* ---- in-page section nav --------------------------------------------- */
  var secNav = document.querySelector('.topic-nav');
  if (secNav && 'IntersectionObserver' in window) {
    var links = [].slice.call(secNav.querySelectorAll('a'));
    var map = {};
    links.forEach(function (l) {
      var t = document.querySelector(l.getAttribute('href'));
      if (t) map[l.getAttribute('href')] = t;
    });
    var spy = new IntersectionObserver(function (es) {
      es.forEach(function (e) {
        if (!e.isIntersecting) return;
        links.forEach(function (l) { l.classList.toggle('is-active', map[l.getAttribute('href')] === e.target); });
      });
    }, { rootMargin: '-30% 0px -60% 0px' });
    Object.keys(map).forEach(function (k) { spy.observe(map[k]); });
  }

  /* ---- polls -------------------------------------------------------------
     Removed. This seeded each option from a hard-coded share attribute and
     rendered it as a percentage, which looked like a tally of real votes and
     was not one — there is no poll model in the backend to tally. The three
     positions are still worth reading, so they stayed as a static .stance
     list; what went is the button that pretended to count. Bring this back
     only alongside a real endpoint. */

  /* ---- reading progress --------------------------------------------------
     Only on pages that are actually long, an article body or a topic's
     layers. Putting it on every page would make it chrome, and chrome that
     says nothing is just another thing to ignore. It measures the article,
     not the document, so the footer doesn't count as unread text. */
  // div.art, not .art: the prose column, never the lab's card canvases.
  var longform = document.querySelector('div.art') || document.querySelector('.layer');
  if (longform) {
    var bar = document.createElement('div');
    bar.className = 'readbar';
    bar.setAttribute('aria-hidden', 'true');   // the scrollbar already says this to AT
    bar.innerHTML = '<i></i>';
    document.body.appendChild(bar);
    var fill = bar.firstChild;

    // The tracked region runs from the top of the first long block to the
    // bottom of the last, so 100% lands when the reading ends rather than when
    // the page does.
    var blocks = document.querySelectorAll('div.art, .layer');
    var last = blocks[blocks.length - 1];
    var ticking = false;

    function update() {
      ticking = false;
      var startY = longform.getBoundingClientRect().top + window.scrollY;
      var endY = last.getBoundingClientRect().bottom + window.scrollY - window.innerHeight;
      var span = endY - startY;
      if (span <= 0) { fill.style.width = '0'; return; }
      var p = (window.scrollY - startY) / span;
      fill.style.width = Math.max(0, Math.min(1, p)) * 100 + '%';
    }
    window.addEventListener('scroll', function () {
      if (!ticking) { ticking = true; requestAnimationFrame(update); }
    }, { passive: true });
    window.addEventListener('resize', update);
    update();
  }

  /* ---- video thumbnails --------------------------------------------------
     A .video card is a poster frame with a play button on it, and the frame
     was an empty gradient. Rather than paste a path into every card, the file
     is looked up from the page the card points at: the card linking to
     /topic-answer-that-looked-right asks for
     assets/thumbnails/topic-answer-that-looked-right.webp, and a .video with no
     href — the one on a topic page, which is already on the page it means —
     asks for its own filename. Export a still under the page's name, drop it
     in the folder, and it appears in every card that links there. No markup
     to edit, and no list in the code that has to be kept in step with the
     folder, which is the thing that always drifts.

     A browser cannot read a directory listing, so "the folder has one" can
     only mean "the file loaded". Each extension is tried in turn and the
     first that decodes wins; webp is first because that is what we export, so
     the usual case costs one request. Nothing found is not an error — the
     card keeps the gradient it has always had, which is why a topic without
     artwork yet needs no special casing. */
  var THUMB_DIR = 'assets/thumbnails/';
  var THUMB_EXT = ['webp', 'jpg', 'png'];

  // data-thumb overrides the lookup, for a card whose art is not named after
  // its destination: data-thumb="video-04-alt" reads video-04-alt.webp.
  function thumbName(card) {
    if (card.getAttribute('data-thumb')) return card.getAttribute('data-thumb');
    var href = card.getAttribute('href') || location.pathname;
    var file = href.split(/[?#]/)[0].split('/').pop();
    return file.replace(/\.html?$/i, '') || 'index';
  }

  // Sequential, not parallel: three simultaneous requests to find one file is
  // two wasted every time, and the misses are the common case early on.
  function firstThatLoads(urls, done) {
    if (!urls.length) { done(null); return; }
    var url = urls.shift();
    var probe = new Image();
    probe.onload = function () { done(url); };
    probe.onerror = function () { firstThatLoads(urls, done); };
    probe.src = url;
  }

  // data-set-poster: the card's poster comes from the Topic's record instead.
  [].forEach.call(document.querySelectorAll('.video:not([data-set-poster])'), function (card) {
    var name = thumbName(card);
    var urls = THUMB_EXT.map(function (ext) { return THUMB_DIR + name + '.' + ext; });

    firstThatLoads(urls, function (url) {
      if (!url) return;
      var img = new Image();
      img.className = 'video__img';
      // Decorative: the card already carries its own aria-label, and naming
      // the video twice is noise to a screen reader, not information.
      img.alt = '';
      img.decoding = 'async';
      img.loading = 'lazy';
      img.src = url;
      card.insertBefore(img, card.firstChild);
      // Next frame, so the element is in the document before the class flips
      // and the fade actually has two states to run between.
      requestAnimationFrame(function () { card.classList.add('has-thumb'); });
    });
  });

  /* ---- auth completion safety -------------------------------------------
     production-bridge owns the real signup/login request and reader-library
     adoption. Authentication itself must not depend on that auxiliary work,
     and the bridge deliberately stops propagation at document level while it
     owns the form. A document-level fallback can therefore be starved by
     listener ordering even after the backend has created a valid session.

     Capture the submit one level earlier on window. Once an auth form starts,
     poll only the authoritative session endpoint for a short bounded window.
     As soon as Django confirms the session, navigation is guaranteed. The
     production bridge can still finish library adoption first in the normal
     fast path; if it stalls, the workspace loads and retries adoption there. */
  if (document.getElementById('p-up') || document.getElementById('p-in')) {
    var authWatchTimer = null;
    var authWatchDeadline = 0;
    var authWatchBusy = false;

    function onAuthRoute() {
      return location.pathname === '/signup' || location.pathname === '/login';
    }

    function checkAuthenticatedSession() {
      if (!onAuthRoute() || Date.now() > authWatchDeadline) return;
      if (authWatchBusy) {
        authWatchTimer = window.setTimeout(checkAuthenticatedSession, 250);
        return;
      }

      authWatchBusy = true;
      fetch('/api/auth/me/', {
        credentials: 'same-origin',
        cache: 'no-store',
        keepalive: true,
        headers: { 'Accept': 'application/json' }
      }).then(function (response) {
        return response.ok ? response.json() : null;
      }).then(function (data) {
        if (data && data.authenticated) {
          // The Forum, not the workspace, since 2026-11-17: see setAccountLink
          // in production-bridge-core.js.
          location.replace('/api/forum/resume/');
          return true;
        }
        return false;
      }).catch(function () {
        return false;
      }).then(function (done) {
        authWatchBusy = false;
        if (!done && onAuthRoute() && Date.now() <= authWatchDeadline) {
          authWatchTimer = window.setTimeout(checkAuthenticatedSession, 500);
        }
      });
    }

    function armAuthWatchdog() {
      authWatchDeadline = Date.now() + 30000;
      if (authWatchTimer) window.clearTimeout(authWatchTimer);
      authWatchTimer = window.setTimeout(checkAuthenticatedSession, 100);
    }

    // Window capture always runs before the bridge's document capture handler,
    // so stopImmediatePropagation() there cannot suppress this safety path.
    window.addEventListener('submit', function (event) {
      var form = event.target;
      // Email signup now requires confirmation and intentionally does not
      // create a session. Only a real sign-in should arm the session watchdog.
      if (!form || form.id !== 'p-in') return;
      armAuthWatchdog();
    }, true);
  }

  /* ---- signup destinations ----------------------------------------------
     Public pages were authored over time with account.html, community#join
     and /signup mixed together. A link whose visible action is creating an
     account should always open the create-account tab. */
  [].forEach.call(document.querySelectorAll('a'), function (link) {
    var label = (link.textContent || '').replace(/\s+/g, ' ').trim().toLowerCase();
    if (label === 'create account' || label === 'create an account' ||
        label.indexOf('create a free account') === 0 || label.indexOf('create an account to') === 0 || label === 'sign up') {
      link.href = '/signup';
    }
  });

  /* ---- newsletter / forms ------------------------------------------------
     Removed with the polls, for the same reason. This caught every form the
     prototype had flagged as a demo and answered "this is a front-end demo",
     which on a live site reads as a submission that quietly went nowhere.
     Every form it used to cover is now handled for real in
     assets/production-bridge.js: the auth forms by id, the newsletter by
     .g-inline-form, and the discussion forms by the [data-comment-form]
     content key they post against. The demo flag is gone from the public HTML
     and the demo-data gate now bans the attribute outright. */
})();
