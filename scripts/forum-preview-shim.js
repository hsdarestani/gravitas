/* Preview-only stand-in for the theme's JavaScript changes.

   scripts/forum-preview.mjs serves the theme's CSS from this checkout, but the
   theme's .gjs components are compiled by Discourse on the server, so changes
   to them cannot reach the preview. This file imitates their visible result
   with plain DOM work, so a change can be judged before it is deployed. It is
   never deployed: the real code is in discourse/theme/javascripts/. Keep the
   two in step when either changes.

   Imitated:
   - components/graviquest/forum-home.gjs: the deployed theme already draws
     the front page and room heads; this turns the deployed markup into the
     checkout's (2026-11-19: room chips, sort as a segmented control grouped
     with search on the right, This Week's Question as the current Topic's
     question). Edit forumHome() below when forum-home.gjs changes.
   - components/graviquest/thread-details.gjs: the breadcrumb names the
     room's Topic, and the rail beside the posts is gone.
   - api-initializers/graviquest.js: rows of "About the … category" threads
     get .gq-room-about, rows with no replies .gq-no-replies, and the menu gets
     its GraviQuest section.
   - The house words (thread, room, the profile's figures) are not imitated;
     they are set before Discourse renders, which a script injected into a
     running page cannot do. */
(function () {
  const site = () => window.Discourse?.__container__?.lookup('service:site');

  // forum-home.gjs as it is in this checkout. The deployed component's markup
  // is hidden and this draws the checkout's template beside it from the same
  // data (site categories, the URL), redrawn when the URL changes.
  const ROOMS = ['about-the-forum', 'about-graviquest', 'ai-in-research'];
  const TOPIC_PAGES = { 'ai-in-research': 'https://graviquest.com/topic-answer-that-looked-right.html' };
  const WEEK = {
    topic: 'AI in Research',
    question: 'Is AI reliable in research?',
    url: 'https://graviquest.com/api/forum/open/answer-that-looked-right/',
  };
  const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

  function shimStyle() {
    if (document.getElementById('gq-shim-home-style')) return;
    const style = document.createElement('style');
    style.id = 'gq-shim-home-style';
    style.textContent = '.gq-shim-host > :not(.gq-shim){display:none!important}';
    document.head.append(style);
  }

  function forumHome() {
    const deployed = document.querySelector('.gq-forum-home:not(.gq-shim *), .gq-room-head');
    const host = deployed?.parentElement;
    const s = site();
    if (!host || !s) return;
    shimStyle();
    host.classList.add('gq-shim-host');
    const key = location.pathname + location.search;
    let mine = host.querySelector(':scope > .gq-shim');
    if (mine && mine.dataset.key === key) return;
    const m = location.pathname.match(/^\/c\/(?:.+\/)?(\d+)(?:\/|$)/);
    const category = m ? s.categories.find((c) => c.id === Number(m[1])) : null;
    const top = /\/top(\/|$)|\/l\/top/.test(location.pathname);
    const bySlug = new Map(s.categories.map((c) => [c.slug, c]));
    const chips = ROOMS.map((slug) => bySlug.get(slug)).filter(Boolean);
    const latestUrl = category ? category.url : '/latest';
    const topUrl = category ? `${category.url}/l/top?period=all` : '/top?period=all';
    const topicPage = category && TOPIC_PAGES[category.slug];
    const html =
      '<header class="gq-page-top gq-forum-home"><div><span class="gq-eyebrow">Community · Forum</span><h1>Forum</h1>' +
      '<p class="gq-lead">Discuss each Topic’s question, share what you found, and ask about GraviQuest itself. Every thread is open to read.</p></div>' +
      // Start a Thread and New thread are drawn for admins only (2026-11-22),
      // and this preview is signed out, so neither appears here.
      '</header>' +
      '<section class="gq-week"><div class="gq-week__text">' +
      `<h2 class="gq-week__label">This Week’s Question · ${esc(WEEK.topic)}</h2>` +
      `<p class="gq-week__question">${esc(WEEK.question)}</p>` +
      `<a class="gq-week__link" href="${WEEK.url}">Join the Thread <span aria-hidden="true">→</span></a></div>` +
      '<svg class="gq-week__well" viewBox="0 0 240 96" aria-hidden="true"><path d="M0 40 H62 C92 40 98 78 120 78 C142 78 148 40 178 40 H240" /><circle cx="120" cy="69" r="7" /></svg></section>' +
      '<div class="gq-filters"><nav class="gq-chips" aria-label="Rooms">' +
      `<a class="gq-chip${category ? '' : ' is-active'}" href="/latest">All</a>` +
      chips.map((c) => `<a class="gq-chip${category && c.id === category.id ? ' is-active' : ''}" href="${c.url}" data-room="${c.slug}">${esc(c.name)}</a>`).join('') +
      '</nav><div class="gq-tools"><nav class="gq-sort" aria-label="Sort threads">' +
      `<a class="gq-sort__option${top ? '' : ' is-active'}" href="${latestUrl}">Latest</a>` +
      `<a class="gq-sort__option${top ? ' is-active' : ''}" href="${topUrl}">Top</a></nav>` +
      '<form class="gq-search" action="/search" method="get" role="search"><input type="search" name="q" placeholder="Search threads" aria-label="Search threads"></form></div></div>' +
      (category
        ? '<section class="gq-room"><div class="gq-room__text">' +
          `<h2 class="gq-room__title">${esc(category.name)}</h2>` +
          (category.description_text ? `<p class="gq-room__lead">${esc(category.description_text)}</p>` : '') +
          '</div><div class="gq-room__actions">' +
          (topicPage ? `<a class="btn btn-default" href="${topicPage}">Open the Topic</a>` : '') +
          '</div></section>'
        : '');
    if (!mine) {
      mine = document.createElement('div');
      mine.className = 'gq-shim';
      host.append(mine);
    }
    mine.dataset.key = key;
    mine.innerHTML = html;
    // revealChosen: bring the chosen room into the chips line's view.
    const line = mine.querySelector('.gq-chips');
    const chip = line.querySelector('.gq-chip.is-active');
    if (category && chip && line.scrollWidth > line.clientWidth) {
      const pad = parseFloat(getComputedStyle(line).paddingLeft) || 0;
      line.scrollLeft = chip.offsetLeft - line.offsetLeft - pad;
    }
  }

  // forum-home.gjs switchList(): rooms and sort change the list in place,
  // without a reload and without Discourse sending the page to the top.
  document.addEventListener('click', (event) => {
    const link = event.target.closest?.('.gq-shim .gq-chips a.gq-chip, .gq-shim .gq-sort a.gq-sort__option');
    if (!link || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const router = window.Discourse?.__container__?.lookup('service:router');
    if (!router) return;
    event.preventDefault();
    event.stopPropagation();
    const scroller = document.scrollingElement;
    const release = () => { if (scroller.scrollTo === release) delete scroller.scrollTo; };
    scroller.scrollTo = release;
    setTimeout(release, 3000);
    router.transitionTo(link.getAttribute('href')).catch(() => {});
  }, true);

  // ops/discourse/rooms.rb names the system account GraviQuest (data, so the
  // preview imitates it on the posts it draws).
  function systemName() {
    document.querySelectorAll('article[data-user-id="-1"] .names .first a').forEach((a) => {
      const t = [...a.childNodes].find((n) => n.nodeType === 3 && n.textContent.trim() === 'system');
      if (t) t.textContent = ' GraviQuest ';
    });
  }

  function thread() {
    document.querySelector('.gq-thread-rail')?.remove();
    document.querySelector('.gq-community-sidebar')?.remove();
    document.querySelector('.gq-thread-byline')?.remove();
    const crumb = document.querySelector('.gq-thread-crumb');
    const s = site();
    if (!crumb || crumb.dataset.gqShim || !s) return;
    crumb.querySelectorAll('a[href="https://graviquest.com/forum.html"]').forEach((a) => a.setAttribute('href', '/'));
    const room = crumb.querySelector('a:last-of-type');
    const c = s.categories.find((x) => x.url === room?.getAttribute('href'));
    const parent = c?.parent_category_id && s.categories.find((x) => x.id === c.parent_category_id);
    if (parent) {
      const sep = document.createElement('span'); sep.setAttribute('aria-hidden', 'true'); sep.textContent = '/';
      const name = document.createElement('span'); name.textContent = parent.name;
      room.before(name, sep);
    }
    crumb.dataset.gqShim = '1';
  }

  function rows() {
    const s = site();
    const about = new Set((s?.categories || []).map((c) => c.topic_url && c.topic_url.split('/').pop()).filter(Boolean));
    document.querySelectorAll('.topic-list-item[data-topic-id]').forEach((row) => {
      row.classList.toggle('gq-room-about', about.has(row.dataset.topicId));
      const n = row.querySelector('.badge-posts .number, .posts-map .number');
      if (n) row.classList.toggle('gq-no-replies', n.textContent.trim() === '0');
      row.querySelector('.gq-row-room')?.remove();
    });
  }

  function addSiteSection() {
    const panel = document.querySelector('.menu-panel .sidebar-sections, .sidebar-hamburger-dropdown .sidebar-sections');
    if (!panel || panel.querySelector('[data-section-name="graviquest"]')) return;
    const links = [['Topics', 'https://graviquest.com/topics.html'], ['Lab', 'https://graviquest.com/lab.html'], ['Learn', 'https://graviquest.com/learn.html'], ['Community', 'https://graviquest.com/community']];
    const sec = document.createElement('div');
    sec.className = 'sidebar-section sidebar-section-wrapper sidebar-section--expanded';
    sec.dataset.sectionName = 'graviquest';
    sec.innerHTML = '<div class="sidebar-section-header-wrapper sidebar-row"><span class="sidebar-section-header"><span class="sidebar-section-header-text">GraviQuest</span></span></div><ul class="sidebar-section-content">' +
      links.map(([t, h]) => `<li class="sidebar-section-link-wrapper"><a class="sidebar-section-link sidebar-row" href="${h}"><span class="sidebar-section-link-content-text">${t}</span></a></li>`).join('') + '</ul>';
    panel.append(sec);
  }

  // components/graviquest/navigation.gjs: the site's "Join Us" for a visitor
  // in place of Workspace (the preview is always signed out).
  function joinUs() {
    const a = document.querySelector('.d-header .gq-workspace:not(.gq-join)');
    if (!a) return;
    a.classList.add('gq-join');
    a.href = 'https://graviquest.com/signup';
    a.setAttribute('aria-label', 'Create your free account');
    a.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round"><g transform="translate(0.645 0.673) scale(0.945894)" stroke-width="1.797"><path d="M2.6 20.4v-1.7a4.6 4.6 0 0 1 4.6-4.6h3.4a4.6 4.6 0 0 1 4.6 4.6v1.7"/><path d="M18.8 5.6v4.8"/><path d="M16.4 8h4.8"/><circle cx="8.9" cy="7.4" r="3.5" fill="currentColor" stroke="none"/></g></svg><span>Join Us</span>';
  }

  // components/graviquest/account-tools.gjs: theme, saved, then (for a
  // member) bell and avatar. The preview is signed out, so ?gq-member=1 draws
  // a member's row from made-up values instead ("Member", two notifications),
  // to judge the design only; its links and Log Out do nothing real.
  const MEMBER = new URLSearchParams(location.search).has('gq-member') || sessionStorage.getItem('gq-member') === '1';
  if (MEMBER) sessionStorage.setItem('gq-member', '1');
  const SVG = (d) => `<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`;
  const ICON = {
    saved: '<g transform="translate(-0.201 0.113) scale(1.017045)" stroke-width="1.672"><path d="M6.4 3.2h11.2a1.4 1.4 0 0 1 1.4 1.4v16.2l-7-4.6-7 4.6V4.6a1.4 1.4 0 0 1 1.4-1.4z"/><circle cx="12" cy="9.4" r="1.524" fill="currentColor" stroke="none"/></g>',
    bell: '<g transform="translate(0.24 -0.3) scale(0.98)" stroke-width="1.735"><path d="M12 3.4v2"/><path d="M6.2 16V11.2a5.8 5.8 0 0 1 11.6 0V16l1.9 2.2H4.3z"/><circle cx="12" cy="21" r="1.582" fill="currentColor" stroke="none"/></g>',
    summary: '<g transform="translate(0.883 0.457) scale(0.952128)" stroke-width="1.785"><rect x="2.6" y="4.2" width="18.8" height="15.6" rx="3"/><circle cx="8.6" cy="10.2" r="2.3" fill="currentColor" stroke="none"/><path d="M5.4 16.4a3.2 3.2 0 0 1 6.4 0"/><path d="M14.6 10h3.8"/><path d="M14.6 13.6h2.4"/></g>',
    activity: '<g transform="translate(0.957 -0.750) scale(0.949771)" stroke-width="1.790"><path d="M2.6 14.6h3.8l2.4-7.2 3.4 12 2.8-9.2 1.8 4.4h4.6"/></g>',
    drafts: '<g transform="translate(1.586 0.550) scale(0.889943)" stroke-width="1.910"><path d="M5.6 3.6a1.6 1.6 0 0 1 1.6-1.6h6.2l5 5v13.4a1.6 1.6 0 0 1-1.6 1.6H7.2a1.6 1.6 0 0 1-1.6-1.6z"/><path d="M13.4 2v5h5"/><path d="M9.2 11.2h5.6"/><path d="M9.2 14.4h3.4"/><circle cx="10" cy="18" r="1.742" fill="currentColor" stroke="none"/></g>',
    prefs: '<g transform="translate(0.06 0.85) scale(0.995)" stroke-width="1.709"><path d="M3 8h9.6"/><path d="M17.4 8H21"/><path d="M3 16h3.2"/><path d="M11.8 16H21"/><circle cx="15" cy="8" r="2.4"/><circle cx="9" cy="16" r="1.558" fill="currentColor" stroke="none"/></g>',
    out: '<g transform="matrix(-1 0 0 1 24 0)"><g transform="translate(2.7 2.349) scale(0.967568)" stroke-width="1.757"><path d="M6.55.75h4.75c1.6,0,2.9,1.3,2.9,2.9v12.7c0,1.6-1.3,2.9-2.9,2.9h-4.75"/><path d="M4.35,10h5.4"/><path d="M7.05,7.3l-2.7,2.7 2.7,2.7"/><circle cx="0.77" cy="10" r="1.602" fill="currentColor" stroke="none"/></g></g>',
  };
  function headerTools() {
    const theme = document.querySelector('.d-header .gq-theme-toggle');
    // The deployed theme draws its own tools; the checkout's are drawn in
    // their place (data-shim), so the preview shows this checkout's icons.
    if (!theme || document.querySelector('.d-header .gq-tool[data-shim]')) return;
    document.querySelectorAll('.d-header .gq-tool:not([data-shim])').forEach((el) => el.remove());
    const li = (cls, html) => { const el = document.createElement('li'); el.className = 'header-dropdown-toggle gq-tool ' + cls; el.dataset.shim = '1'; el.innerHTML = html; return el; };
    const saved = MEMBER
      ? li('gq-saved', `<button type="button" class="btn no-text btn-flat icon gq-tool-btn" aria-haspopup="dialog" data-gq-drawer aria-label="Saved items" title="Saved items">${SVG(ICON.saved)}</button>`)
      : li('gq-saved', `<a class="btn no-text btn-flat icon gq-tool-btn" href="https://graviquest.com/#saved" aria-label="Saved items" title="Saved items">${SVG(ICON.saved)}</a>`);
    const items = [saved];
    if (MEMBER) {
      document.querySelector('.d-header .gq-join')?.style.setProperty('display', 'none');
      items.push(li('gq-bell',
        `<button type="button" class="btn no-text btn-flat icon gq-tool-btn" aria-haspopup="true" aria-expanded="false" aria-label="Notifications" title="Notifications">${SVG(ICON.bell)}<b class="gq-tool-count">2</b></button>` +
        '<div class="gq-pop gq-pop--bell" hidden><header class="gq-pop__head"><h2>Notifications</h2></header><ul class="gq-pop__items">' +
        '<li class="is-unread"><a href="#"><b>Sajad</b><span>Is AI reliable in research?</span></a></li>' +
        '<li class="is-unread"><a href="#"><b>Pulsar</b><span>Essay Discussion: Is AI reliable in research?</span></a></li>' +
        '<li><a href="#"><b>GraviQuest</b><span>Welcome to the Forum</span></a></li>' +
        '</ul><footer class="gq-pop__foot"><a href="#">See all in Forum</a></footer></div>'));
      const row = (i, t) => `<li><a href="#">${SVG(ICON[i])}<span>${t}</span></a></li>`;
      items.push(li('gq-account',
        '<button type="button" class="btn no-text btn-flat icon gq-avatar" aria-haspopup="true" aria-expanded="false" aria-label="Your account"><span>M</span></button>' +
        '<div class="gq-pop gq-pop--account" hidden><header class="gq-pop__head gq-pop__who"><b>Member</b><span>@member</span></header><ul class="gq-pop__menu">' +
        row('summary', 'Summary') + row('activity', 'Activity') + row('drafts', 'Drafts') + row('prefs', 'Preferences') +
        `<li class="gq-pop__out"><button type="button">${SVG(ICON.out)}<span>Log Out</span></button></li></ul></div>`));
    }
    theme.after(...items);
  }
  document.addEventListener('click', (event) => {
    const btn = event.target.closest?.('.d-header .gq-tool > button');
    document.querySelectorAll('.d-header .gq-tool > .gq-pop').forEach((pop) => {
      const mine = btn && pop.parentElement === btn.parentElement;
      const open = mine && pop.hidden;
      pop.hidden = !open;
      pop.parentElement.querySelector('button')?.setAttribute('aria-expanded', String(open));
    });
  });

  // account-tools.gjs MobileMenu: below 905px the header is the logo and one
  // menu button, opening the site's sheet. Same markup and classes as the
  // component; ?gq-member=1 draws a member's list from made-up values.
  const NAV = [
    ['Topics', 'https://graviquest.com/topics'], ['Lab', 'https://graviquest.com/lab'],
    ['Learn', 'https://graviquest.com/learn'], ['Community', 'https://graviquest.com/community'],
  ];
  const NAV_ICONS = {"Topics":"<svg class=\"gq-sheet__ic\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-linecap=\"round\" stroke-linejoin=\"round\" shape-rendering=\"geometricPrecision\"><g transform=\"translate(2.282 2.283) scale(1.0407)\" stroke-width=\"1.634\"><rect x=\".75\" y=\".75\" width=\"17.2\" height=\"17.2\" rx=\"3.4\" ry=\"3.4\"/><path d=\"M.85,7.95c3.5,1.5,6,2.3,8.5,2.3s5-.8,8.5-2.3\"/><path d=\"M7.95.85c1.5,3.5,2.3,6,2.3,8.5s-.8,5-2.3,8.5\"/></g></svg>","Lab":"<svg class=\"gq-sheet__ic\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-linecap=\"round\" stroke-linejoin=\"round\" shape-rendering=\"geometricPrecision\"><g transform=\"translate(4.844 0.9) scale(0.972826)\" stroke-width=\"1.747\"><path d=\"M4.7.75h5.2\"/><path d=\"M5.9.75c0,8.29.39,6.94-4.03,13.95l-.79,1.25c-.89,1.41.12,3.2,1.8,3.2h9.04c1.68,0,2.69-1.79,1.8-3.2l-.79-1.25c-4.42-7.01-4.03-5.66-4.03-13.95\"/><circle cx=\"7.3\" cy=\"14.8\" r=\"1.593\" fill=\"currentColor\" stroke=\"none\"/></g></svg>","Learn":"<svg class=\"gq-sheet__ic\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-linecap=\"round\" stroke-linejoin=\"round\" shape-rendering=\"geometricPrecision\"><g transform=\"translate(2.353 2.45) scale(0.962366)\" stroke-width=\"1.766\"><path d=\"M4.45,17.15c3-.8,3.2-5.8,5.6-7.2\"/><path d=\"M10.05,9.95c2.4-1.4,2.6-6.4,5.6-7.2\"/><circle cx=\"2.35\" cy=\"17.55\" r=\"1.6\"/><circle cx=\"17.75\" cy=\"2.35\" r=\"1.6\"/><circle cx=\"10.05\" cy=\"9.95\" r=\"1.611\" fill=\"currentColor\" stroke=\"none\"/></g></svg>","Community":"<svg class=\"gq-sheet__ic\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-linecap=\"round\" stroke-linejoin=\"round\" shape-rendering=\"geometricPrecision\"><g transform=\"translate(2.252 1.167) scale(1.09681)\" stroke-width=\"1.55\"><circle cx=\"8.91\" cy=\"2.5\" r=\"1.75\"/><circle cx=\"15.32\" cy=\"13.6\" r=\"1.75\"/><circle cx=\"2.5\" cy=\"13.6\" r=\"1.75\"/><circle cx=\"8.91\" cy=\"9.9\" r=\"1.413\" fill=\"currentColor\" stroke=\"none\"/></g></svg>"};
  const CHEV = SVG('<g transform="translate(-3.054 -2.465) scale(1.209200)" stroke-width="1.406"><path d="m9 4.6 7.4 7.4L9 19.4"/></g>').replace('<svg', '<svg class="gq-sheet__chev"');
  const BACKI = SVG('<g transform="matrix(-1 0 0 1 24 0)"><g transform="translate(-3.054 -2.465) scale(1.209200)" stroke-width="1.406"><path d="m9 4.6 7.4 7.4L9 19.4"/></g></g>');
  const MOON = SVG('<g transform="translate(1.476 -1.425)"><path d="M20 14.2A8.2 8.2 0 0 1 9.8 4a8.4 8.4 0 1 0 10.2 10.2z"/></g>');
  function sheetHtml() {
    const light = document.documentElement.getAttribute('data-theme') === 'light';
    const nav = NAV.map(([t, h]) => `<a class="gq-sheet__link" href="${h}"${t === 'Community' ? ' aria-current="page"' : ''}>${NAV_ICONS[t]}<span>${t}</span></a>`).join('');
    const themeRow = `<button type="button" class="gq-sheet__row" data-gq-theme aria-pressed="${light}">${MOON}<span>Light Mode</span><i class="gq-sheet__switch" aria-hidden="true"></i></button>`;
    const rows = MEMBER
      ? `<button type="button" class="gq-sheet__row" data-gq-drawer>${SVG(ICON.saved)}<span>Saved</span>${CHEV}</button>` +
        `<a class="gq-sheet__row" href="#">${SVG(ICON.bell)}<span>Notifications</span><b class="gq-sheet__count">2</b></a>` +
        `<button type="button" class="gq-sheet__row gq-sheet__me" data-gq-panel="account"><span class="gq-sheet__face">M</span><span class="gq-sheet__me-name">Member</span>${CHEV}</button>`
      : `<a class="gq-sheet__row" href="https://graviquest.com/#saved">${SVG(ICON.saved)}<span>Saved</span>${CHEV}</a>` +
        '<a class="gq-sheet__join" href="https://graviquest.com/signup"><span>Join Us</span></a>';
    return `<nav class="gq-sheet__nav" aria-label="GraviQuest">${nav}</nav><div class="gq-sheet__list">${themeRow}${rows}</div>`;
  }
  function panelHtml(kind) {
    const back = `<button type="button" class="gq-sheet__back" data-gq-back>${BACKI}<span>Back</span></button>`;
    if (kind === 'account') {
      const r = (i, t) => `<a class="gq-sheet__row" href="#">${SVG(ICON[i])}<span>${t}</span>${CHEV}</a>`;
      return back + '<div class="gq-sheet__who"><span class="gq-sheet__face gq-sheet__face--big">M</span><span class="gq-sheet__names"><b>Member</b><small>@member</small></span></div>' +
        '<div class="gq-sheet__plist">' + r('summary', 'Summary') + r('activity', 'Activity') + r('drafts', 'Drafts') + r('prefs', 'Preferences') +
        `<button type="button" class="gq-sheet__row gq-sheet__out">${SVG(ICON.out)}<span>Log Out</span></button></div>`;
    }
    return back;
  }
  function mobileMenu() {
    const theme = document.querySelector('.d-header .gq-theme-toggle');
    if (!theme || document.querySelector('.d-header .gq-menu[data-shim]')) return;
    document.querySelectorAll('.d-header .gq-menu:not([data-shim])').forEach((el) => el.remove());
    const li = document.createElement('li');
    li.className = 'header-dropdown-toggle gq-menu';
    li.dataset.shim = '1';
    li.innerHTML = `<button type="button" class="btn no-text btn-flat icon gq-menu-btn" aria-expanded="false" aria-label="Menu"${MEMBER ? ' data-unread="true"' : ''}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M4 8h16M4 16h16"/></svg></button>`;
    (document.querySelector('.d-header .hamburger-dropdown') || theme).before(li);
  }
  document.addEventListener('click', (event) => {
    const btn = event.target.closest?.('.d-header .gq-menu-btn');
    let sheet = document.getElementById('gq-sheet');
    if (btn) {
      const open = !sheet;
      if (sheet) sheet.remove();
      if (open) {
        sheet = document.createElement('div');
        sheet.className = 'gq-sheet';
        sheet.id = 'gq-sheet';
        sheet.innerHTML = sheetHtml();
        document.body.append(sheet);
      }
      btn.setAttribute('aria-expanded', String(open));
      btn.innerHTML = open
        ? '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>'
        : '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M4 8h16M4 16h16"/></svg>';
      document.documentElement.classList.toggle('gq-sheet-open', open);
      return;
    }
    if (!sheet) return;
    const panelBtn = event.target.closest('[data-gq-panel]');
    if (panelBtn) {
      const p = document.createElement('section');
      p.className = 'gq-sheet__panel';
      p.innerHTML = panelHtml(panelBtn.dataset.gqPanel);
      sheet.append(p);
      return;
    }
    if (event.target.closest('[data-gq-back]')) {
      const p = sheet.querySelector('.gq-sheet__panel');
      p.classList.add('is-leaving');
      setTimeout(() => p.remove(), 260);
      return;
    }
    const themeRow = event.target.closest('[data-gq-theme]');
    if (themeRow) {
      const light = document.documentElement.getAttribute('data-theme') !== 'light';
      document.documentElement.setAttribute('data-theme', light ? 'light' : 'dark');
      themeRow.setAttribute('aria-pressed', String(light));
    }
  });


  // account-tools.gjs SavedDrawer: graviquest.com's drawer markup (rl-*),
  // with made-up rows, opened from the header mark or the phone menu.
  const RL_ICONS = {"video":"<svg class=\"rl-glyph\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-linecap=\"round\" stroke-linejoin=\"round\" shape-rendering=\"geometricPrecision\"><g stroke-width=\"1.7\"><rect x=\"2.6\" y=\"3\" width=\"18.8\" height=\"13.8\" rx=\"3.2\"/><path d=\"M10.4 7.4v5l4.3-2.5z\"/><path d=\"M2.6 20.6h4.8\"/><path d=\"M11.2 20.6h10.2\"/><circle cx=\"9.3\" cy=\"20.6\" r=\"1.55\" fill=\"currentColor\" stroke=\"none\"/></g></svg>","magazine":"<svg class=\"rl-glyph\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-linecap=\"round\" stroke-linejoin=\"round\" shape-rendering=\"geometricPrecision\"><g transform=\"translate(1.971 3.385) scale(1.17763)\" stroke-width=\"1.444\"><path d=\"M8.35,2.33c2-1.3,4.5-1.8,7.6-1.5l-.11.58c-.73,3.91-.7,7.93.11,11.82h0c-3.1-.3-5.6.2-7.6,1.5\"/><path d=\"M8.35,2.33v9.24\"/><path d=\"M8.35,14.73c-2-1.3-4.5-1.8-7.6-1.5h0c.81-3.9.84-7.91.11-11.82l-.11-.58c1.98-.19,3.72-.06,5.23.41\"/><path d=\"M10.38,5.74h3.1\"/><path d=\"M10.38,8.74h2.2\"/><circle cx=\"4.85\" cy=\"7.24\" r=\"1.316\" fill=\"currentColor\" stroke=\"none\"/></g></svg>","topic":"<svg class=\"rl-glyph\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-linecap=\"round\" stroke-linejoin=\"round\" shape-rendering=\"geometricPrecision\"><g transform=\"translate(2.282 2.283) scale(1.0407)\" stroke-width=\"1.634\"><rect x=\".75\" y=\".75\" width=\"17.2\" height=\"17.2\" rx=\"3.4\" ry=\"3.4\"/><path d=\"M.85,7.95c3.5,1.5,6,2.3,8.5,2.3s5-.8,8.5-2.3\"/><path d=\"M7.95.85c1.5,3.5,2.3,6,2.3,8.5s-.8,5-2.3,8.5\"/></g></svg>","discussion":"<svg class=\"rl-glyph\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-linecap=\"round\" stroke-linejoin=\"round\" shape-rendering=\"geometricPrecision\"><g transform=\"translate(0.446 0.882) scale(0.952128)\" stroke-width=\"1.785\"><path d=\"M4.6 3.2h9.8a2 2 0 0 1 2 2v6.4a2 2 0 0 1-2 2H9.2l-3.8 3.2v-3.2h-.8a2 2 0 0 1-2-2V5.2a2 2 0 0 1 2-2z\"/><path d=\"M19.4 9.2h-.2M19.4 9.2a2 2 0 0 1 2 2v5.6a2 2 0 0 1-2 2h-.6v3l-3.6-3h-3.4a2 2 0 0 1-2-2v-.6\"/><circle cx=\"9.6\" cy=\"8.4\" r=\"1.628\" fill=\"currentColor\" stroke=\"none\"/></g></svg>","library":"<svg class=\"rl-glyph\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-linecap=\"round\" stroke-linejoin=\"round\" shape-rendering=\"geometricPrecision\"><g transform=\"translate(1.926 1.225) scale(0.844738)\" stroke-width=\"2.012\"><rect x=\"2.4\" y=\"3.2\" width=\"6.8\" height=\"17.6\" rx=\"1.8\"/><rect x=\"11\" y=\"6.4\" width=\"4\" height=\"14.4\" rx=\"1.4\"/><path d=\"M16.40 19.82 20.07 20.80 23.59 7.66 19.92 6.68z\"/><circle cx=\"5.8\" cy=\"8.2\" r=\"1.835\" fill=\"currentColor\" stroke=\"none\"/></g></svg>","path":"<svg class=\"rl-glyph\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-linecap=\"round\" stroke-linejoin=\"round\" shape-rendering=\"geometricPrecision\"><g transform=\"translate(2.353 2.45) scale(0.962366)\" stroke-width=\"1.766\"><path d=\"M4.45,17.15c3-.8,3.2-5.8,5.6-7.2\"/><path d=\"M10.05,9.95c2.4-1.4,2.6-6.4,5.6-7.2\"/><circle cx=\"2.35\" cy=\"17.55\" r=\"1.6\"/><circle cx=\"17.75\" cy=\"2.35\" r=\"1.6\"/><circle cx=\"10.05\" cy=\"9.95\" r=\"1.611\" fill=\"currentColor\" stroke=\"none\"/></g></svg>","lab":"<svg class=\"rl-glyph\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-linecap=\"round\" stroke-linejoin=\"round\" shape-rendering=\"geometricPrecision\"><g transform=\"translate(4.844 0.9) scale(0.972826)\" stroke-width=\"1.747\"><path d=\"M4.7.75h5.2\"/><path d=\"M5.9.75c0,8.29.39,6.94-4.03,13.95l-.79,1.25c-.89,1.41.12,3.2,1.8,3.2h9.04c1.68,0,2.69-1.79,1.8-3.2l-.79-1.25c-4.42-7.01-4.03-5.66-4.03-13.95\"/><circle cx=\"7.3\" cy=\"14.8\" r=\"1.593\" fill=\"currentColor\" stroke=\"none\"/></g></svg>"};
  const X = '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"/></svg>';
  const RL_DATA = [
    ['video', 'Saved Videos', 'Videos', [['video', 'Is AI reliable in research?', 'AI in Research · 6:40']]],
    ['essay', 'Saved Essays', 'Essays', [['magazine', 'The answer that looked right', 'AI in Research']]],
    ['topic', 'Followed Topics', 'Topics', [['topic', 'AI in Research', '']]],
    ['thread', 'Saved Threads', 'Threads', [['discussion', 'Essay Discussion: Is AI reliable in research?', 'Forum']]],
  ];
  function drawerHtml(filter) {
    const total = RL_DATA.reduce((n, g) => n + g[3].length, 0);
    const strip = '<div class="rl-filter" role="group" aria-label="Show">' +
      [['all', 'All', total], ...RL_DATA.map((g) => [g[0], g[2], g[3].length])].map(([id, tab, n]) =>
        `<button type="button" class="rl-filter__b" data-rl-filter="${id}" aria-pressed="${id === filter}"><span>${tab}</span><b class="g-nums">${n}</b></button>`).join('') + '</div>';
    const groups = RL_DATA.filter((g) => filter === 'all' || g[0] === filter).map(([id, title, , rows]) =>
      `<section class="rl-group" data-rl-group="${id}"><div class="rl-group__head"><h3>${title}</h3><span class="rl-group__n g-nums">${rows.length}</span></div>` +
      (id === 'topic' ? '<p class="rl-group__hint">Topics you want more of. Once you have an account these decide what the newsletter sends you.</p>' : '') +
      '<div class="rl-group__list">' + rows.map(([icon, t, small]) =>
        `<div class="rl-row rl-row--${id}"><a class="rl-row__link" href="#"><span class="rl-row__art">${RL_ICONS[icon]}</span><span class="rl-row__text"><strong>${t}</strong>${small ? `<small>${small}</small>` : ''}</span></a><button class="rl-row__drop" type="button" aria-label="Remove">${X}</button></div>`).join('') +
      '</div></section>').join('');
    return '<div class="rl-drawer__veil" data-rl-close></div><aside class="rl-drawer__panel" role="dialog" aria-modal="true" aria-label="Saved items">' +
      `<header class="rl-drawer__head"><h2>Saved</h2><button class="rl-drawer__close" type="button" aria-label="Close" data-rl-close>${X}</button></header>` +
      `<div class="rl-drawer__body">${strip}${groups}</div>` +
      '<footer class="rl-drawer__foot"><p class="rl-foot__note">Saved to your account. It follows you to any device you sign in on.</p></footer></aside>';
  }
  document.addEventListener('click', (event) => {
    if (event.target.closest?.('[data-gq-drawer]')) {
      document.getElementById('gq-sheet')?.remove();
      document.documentElement.classList.remove('gq-sheet-open');
      const d = document.createElement('div');
      d.className = 'rl-drawer';
      d.innerHTML = drawerHtml('all');
      document.body.append(d);
      document.documentElement.classList.add('rl-locked');
      d.querySelector('.rl-drawer__close').focus();
      return;
    }
    const drawerEl = document.querySelector('.rl-drawer');
    if (!drawerEl) return;
    if (event.target.closest('[data-rl-close]')) { drawerEl.remove(); document.documentElement.classList.remove('rl-locked'); return; }
    const pick = event.target.closest('[data-rl-filter]');
    if (pick) drawerEl.innerHTML = drawerHtml(pick.dataset.rlFilter);
  });

  let busy = false;
  function run() {
    if (busy) return;
    busy = true;
    try { forumHome(); systemName(); thread(); rows(); addSiteSection(); joinUs(); headerTools(); mobileMenu(); } finally { busy = false; }
  }
  new MutationObserver(run).observe(document.documentElement, { childList: true, subtree: true });
  document.addEventListener('DOMContentLoaded', run);
})();
