(function () {
  'use strict';

  /* Production-only behaviour. Kiarash's repository is the visual/content
     source of truth; this file deliberately does not patch markup, styles,
     icons, wording or thumbnails. It only turns prototype forms/account state
     into real Django API calls. */

  function cookie(name) {
    var prefix = name + '=';
    var parts = document.cookie ? document.cookie.split(';') : [];
    for (var i = 0; i < parts.length; i++) {
      var value = parts[i].trim();
      if (value.indexOf(prefix) === 0) return decodeURIComponent(value.slice(prefix.length));
    }
    return '';
  }

  function csrfToken() {
    return fetch('/api/auth/csrf/', {
      method: 'GET',
      credentials: 'same-origin',
      headers: { 'Accept': 'application/json' }
    }).then(function (res) {
      if (!res.ok) throw new Error('csrf');
      return cookie('csrftoken') || cookie('gravitas_staging_csrftoken');
    });
  }

  function apiPost(url, payload) {
    return csrfToken().then(function (token) {
      return fetch(url, {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Accept': 'application/json',
          'Content-Type': 'application/json',
          'X-CSRFToken': token
        },
        body: JSON.stringify(payload || {})
      });
    }).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (data) {
        if (!res.ok) throw data;
        return data;
      });
    });
  }

  function noteFor(form) {
    if (!form) return null;
    if (form.id === 'p-up' || form.id === 'p-in' || form.id === 'p-reset') {
      return document.querySelector('.auth__note[data-form-note]');
    }
    return (form.parentElement && form.parentElement.querySelector('[data-form-note]')) ||
      form.querySelector('[data-form-note]');
  }

  function setNote(form, text) {
    var note = noteFor(form);
    if (note) note.textContent = text;
  }

  function setBusy(form, busy) {
    var button = form && form.querySelector('button[type="submit"]');
    if (button) button.disabled = !!busy;
  }

  function errorText(err) {
    if (!err) return 'Something went wrong. Please try again.';
    if (err.error === 'invalid_email') return 'Please enter a valid email address.';
    if (err.error === 'account_exists') return 'An account with this email already exists.';
    if (err.error === 'invalid_credentials') return 'Email or password is incorrect.';
    if (err.error === 'email_not_verified') return 'Confirm your email before signing in. We can resend the confirmation below.';
    if (err.error === 'invalid_or_expired_link') return 'This reset link is invalid or has expired.';
    if (err.error === 'password_invalid' && Array.isArray(err.messages) && err.messages.length) {
      return err.messages.join(' ');
    }
    if (err.error === 'email_delivery_failed') {
      return 'Email delivery is temporarily unavailable. Please try again shortly.';
    }
    return 'Something went wrong. Please try again.';
  }

  /* The header has one account control, Workspace, in the row and again as
     the last row of the phone menu. It used to be a pair, Sign in and Join Us,
     and signing in rewrote one into the other: Sign in became Workspace and
     Join Us was hidden, which took a label swap, a hide, and a helper that
     had to find the label in three different markup shapes after an earlier
     version printed "Sign inWorkspace". Now only the destination changes.
     Signed out it is the create-account tab, which offers Sign in beside it
     for a member whose session has ended; signed in it is the workspace. The
     static href is the signed-out one, so a page whose session answer never
     arrives still sends the click somewhere that works, and a member who
     clicks before it arrives is moved on by the account page below. */
  /* Since 2026-11-17 the control is Join Us, and a member's destination is
     the Forum. The workspace left the public site that day while it is
     rebuilt: nothing links to it, and it opens only by its address, the way
     the brand book does. Signed in, the label becomes Forum and the link
     starts the Forum's sign-in through our own server, so the member lands
     there already signed in. */
  var staging = location.hostname === 'staging.graviquest.com';
  var FORUM_HOME = '/api/forum/resume/';

  /* The Forum's mark (2026-11-19). A member's account control used to keep
     Join Us's figure-and-plus beside the word Forum, which put a sign-up
     drawing on a button for someone who has an account. The Forum had no
     mark of its own (Discourse ships only stock glyphs), so this one is drawn
     to the product set's geometry: two speech bubbles, the one in front
     overlapping the one behind, tails opposite, and the set's solid dot in
     the front bubble for the member's own post. A place, so it carries the
     dot; Join Us, an action, does not. Documented in /brand section 11.
     Swapped in for the icon a button already has, so the button keeps its
     g-btn--lead padding, which assumes an icon: setting textContent on such a
     button dropped the icon and left the text pushed off centre. */
  var FORUM_ICON = '<svg class="g-btn__icon" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(0 0.4)" stroke-width="1.75"><path d="M8.6 17.6h4a3 3 0 0 0 3-3v-3.2a3 3 0 0 0-3-3H5.4a3 3 0 0 0-3 3v3.2a3 3 0 0 0 2.4 2.94v3.06z"/><path d="M8.4 8.4V5.8a3 3 0 0 1 3-3h7.2a3 3 0 0 1 3 3V9a3 3 0 0 1-2.4 2.94V15l-3.6-3"/><circle cx="9" cy="13" r="1.56" fill="currentColor" stroke="none"/></g></svg>';
  var JOIN_ICONS = new WeakMap();

  /* Rewrites a button's label and icon without touching the rest of it. A
     button with no icon gets the label only; a button with one keeps its
     slot and takes the given mark, and the original is kept so a sign-out
     answer can put Join Us back. */
  function setButton(button, label, href, icon) {
    if (!button) return;
    if (href) button.href = href;
    var svg = button.querySelector('svg');
    if (svg && icon) {
      if (!JOIN_ICONS.has(button)) JOIN_ICONS.set(button, svg.outerHTML);
      svg.insertAdjacentHTML('beforebegin', icon === 'join' ? JOIN_ICONS.get(button) : icon);
      svg.remove();
    }
    var span = button.querySelector('span');
    if (span) { span.textContent = label; return; }
    // A label written as a bare text node beside the icon (/community's
    // hero): wrap it so the next swap finds it.
    [].slice.call(button.childNodes).forEach(function (n) { if (n.nodeType === 3) n.remove(); });
    span = document.createElement('span');
    span.textContent = label;
    button.appendChild(span);
  }

  function setAccountLink(signedIn) {
    [].forEach.call(document.querySelectorAll('[data-account-link]'), function (link) {
      link.toggleAttribute('data-session-member', signedIn);
      link.setAttribute('aria-label', signedIn ? 'Enter Forum' : 'Create your account');
      setButton(link, signedIn ? 'Forum' : 'Join Us', signedIn ? FORUM_HOME : '/signup',
        signedIn ? FORUM_ICON : (JOIN_ICONS.has(link) ? 'join' : null));
    });
  }

  /* A hero's Join Us ([data-member-forum]) means nothing to a member, who has
     joined. It becomes Enter Forum, with the Forum's mark, entered already
     signed in. A hero's second button marked [data-member-start] (the
     Community hero's Open Forum, which would now repeat the first) becomes
     Explore Topics. It was Start a Thread until 2026-11-22, but only admins
     open rooms and threads on the Forum; a member replies and likes, so the
     button promised something a member cannot do. */
  function markHeroes() {
    [].forEach.call(document.querySelectorAll('[data-member-forum]'), function (a) {
      setButton(a, 'Enter Forum', FORUM_HOME, FORUM_ICON);
    });
    [].forEach.call(document.querySelectorAll('[data-member-start]'), function (a) {
      setButton(a, 'Explore Topics', '/topics');
    });
  }

  function markAccount(email, user) {
    setAccountLink(true);
    var note = document.querySelector('.auth__note[data-form-note]');
    if (note && email) note.textContent = 'Signed in as ' + email + '.';
    showSignOut(note);
    mountAccountControls(user || { email: email });
    markHeroes();
    markJoinCard();
  }

  /* The Community page's account card ("Join the discussion.") offers Create
     an Account and Sign in. A member has done both, so for them the card's
     two actions become the Forum, entered already signed in, and the Topics
     its threads are about (not Start a Thread: only admins open threads,
     2026-11-22). The heading and
     the line under it still hold. Found by class, not rewritten in the page,
     so the page's own copy can change without this following it. */
  function markJoinCard() {
    [].forEach.call(document.querySelectorAll('.join__act'), function (act) {
      if (act.dataset.member) return;
      act.dataset.member = '1';
      var primary = act.querySelector('.g-btn--primary');
      var secondary = act.querySelector('.g-btn--secondary');
      setButton(primary, 'Enter Forum', FORUM_HOME, FORUM_ICON);
      setButton(secondary, 'Explore Topics', '/topics');
      var fine = act.parentNode && act.parentNode.querySelector('.join__fine');
      if (fine) fine.textContent = 'You’re signed in. Read, reply and like in any thread.';
    });
  }

  /* Signing out (2026-11-18). The workspace's Settings were the only place to
     sign out, and the workspace left the public site on 2026-11-17, so a
     member had no way out at all. A member now finds Sign out on every page:
     a circle in the desktop header beside saved and theme, and the phone
     menu's last row (site.js makes both, hidden), plus the sign-in page,
     under "Signed in as …", made here. All of them POST the same logout the
     workspace used; Django's logout also ends the Forum session
     (core/forum.py, _on_logout), so one sign-out covers both. The page then
     reloads signed out, which also empties the saved-items mirror
     (readerSignedOut below). */
  function showSignOut(note) {
    [].forEach.call(document.querySelectorAll('[data-sign-out]'), function (el) { el.hidden = false; });
    if (note && !document.querySelector('.auth__signout')) {
      var button = document.createElement('button');
      button.type = 'button';
      button.className = 'g-btn g-btn--secondary g-btn--sm auth__signout';
      button.setAttribute('data-sign-out', '');
      button.textContent = 'Sign out';
      note.insertAdjacentElement('afterend', button);
    }
  }

  document.addEventListener('click', function (event) {
    var button = event.target.closest && event.target.closest('[data-sign-out]');
    if (!button || button.disabled) return;
    button.disabled = true;
    // The header's circle has no label to change; it says busy instead.
    var label = button.querySelector('span') || (button.children.length ? null : button);
    var original = label ? label.textContent : '';
    if (label) label.textContent = 'Signing out…';
    button.setAttribute('aria-busy', 'true');
    apiPost('/api/auth/logout/', {})
      .then(function () {
        // The same page, signed out; on the account page, its sign-in tab.
        if (window.GQPublicSession) window.GQPublicSession.changed();
        if (document.getElementById('p-in')) location.hash = 'in';
        location.reload();
      })
      .catch(function () { button.disabled = false; button.removeAttribute('aria-busy'); if (label) label.textContent = original; });
  });

  /* ==========================================================================
     ONE HEADER FOR THE SITE AND THE FORUM (2026-11-26)
     A member used to meet two headers: here, saved + theme + a sign-out
     circle; on the Forum, Discourse's bell, bookmarks and avatar menu. The
     owner asked for one. So a member's header here now carries what the
     Forum's does: a bell beside saved and theme, and their avatar at the end,
     which opens the same menu the Forum's profile tab shows (Summary,
     Activity, Drafts, Preferences, Log Out). The Forum theme mirrors this
     row from its side (discourse/theme, navigation.gjs).

     The menu's first four rows are the Forum's own pages. They are reached
     through Discourse's /my/ routes, which resolve to whoever is signed in,
     so this page never needs, sends or guesses a Forum username. A member
     whose Forum session has lapsed is sent through the usual sign-in, which
     DiscourseConnect completes without asking for anything.

     The bell reads the member's Forum notifications from the Forum itself,
     with the Forum's own session cookie (the two hosts are one site, so a
     Lax cookie travels). That needs the Forum to allow this origin (CORS on
     Discourse). Until it does, or whenever the request fails, the bell
     shows no count and its panel says where the notifications are, with a
     link: never an invented number, never an empty list that reads as
     "nothing new". The sign-out circle stays in the DOM for the phone sheet,
     which proxies it; on desktop the menu's Log Out replaces it. */
  var FORUM_ORIGIN = staging ? 'https://forum-staging.graviquest.com' : 'https://forum.graviquest.com';
  function forumLink(path) { return FORUM_ORIGIN + path; }
  var ACCOUNT_ICONS = {
    // Brand marks (brand.html, section 11), the same ones the Forum draws:
    // My Learning for Saved, People, Activity, Notes, a Sign out cut from
    // Sign in, and a bell and Preferences drawn to the book's procedure.
    bell: '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(0.24 -0.3) scale(0.98)" stroke-width="1.735"><path d="M12 3.4v2"/><path d="M6.2 16V11.2a5.8 5.8 0 0 1 11.6 0V16l1.9 2.2H4.3z"/><circle cx="12" cy="21" r="1.582" fill="currentColor" stroke="none"/></g></svg>',
    saved: '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(-0.201 0.113) scale(1.017045)" stroke-width="1.672"><path d="M6.4 3.2h11.2a1.4 1.4 0 0 1 1.4 1.4v16.2l-7-4.6-7 4.6V4.6a1.4 1.4 0 0 1 1.4-1.4z"/><circle cx="12" cy="9.4" r="1.524" fill="currentColor" stroke="none"/></g></svg>',
    summary: '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(0.883 0.457) scale(0.952128)" stroke-width="1.785"><rect x="2.6" y="4.2" width="18.8" height="15.6" rx="3"/><circle cx="8.6" cy="10.2" r="2.3" fill="currentColor" stroke="none"/><path d="M5.4 16.4a3.2 3.2 0 0 1 6.4 0"/><path d="M14.6 10h3.8"/><path d="M14.6 13.6h2.4"/></g></svg>',
    activity: '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(0.957 -0.750) scale(0.949771)" stroke-width="1.790"><path d="M2.6 14.6h3.8l2.4-7.2 3.4 12 2.8-9.2 1.8 4.4h4.6"/></g></svg>',
    drafts: '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(1.586 0.550) scale(0.889943)" stroke-width="1.910"><path d="M5.6 3.6a1.6 1.6 0 0 1 1.6-1.6h6.2l5 5v13.4a1.6 1.6 0 0 1-1.6 1.6H7.2a1.6 1.6 0 0 1-1.6-1.6z"/><path d="M13.4 2v5h5"/><path d="M9.2 11.2h5.6"/><path d="M9.2 14.4h3.4"/><circle cx="10" cy="18" r="1.742" fill="currentColor" stroke="none"/></g></svg>',
    preferences: '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(0.06 0.85) scale(0.995)" stroke-width="1.709"><path d="M3 8h9.6"/><path d="M17.4 8H21"/><path d="M3 16h3.2"/><path d="M11.8 16H21"/><circle cx="15" cy="8" r="2.4"/><circle cx="9" cy="16" r="1.558" fill="currentColor" stroke="none"/></g></svg>',
    logout: '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="matrix(-1 0 0 1 24 0)"><g transform="translate(2.7 2.349) scale(0.967568)" stroke-width="1.757"><path d="M6.55.75h4.75c1.6,0,2.9,1.3,2.9,2.9v12.7c0,1.6-1.3,2.9-2.9,2.9h-4.75"/><path d="M4.35,10h5.4"/><path d="M7.05,7.3l-2.7,2.7 2.7,2.7"/><circle cx="0.77" cy="10" r="1.602" fill="currentColor" stroke="none"/></g></g></svg>'
  };
  var accountOpen = null;

  function accountClose() {
    if (!accountOpen) return;
    var open = accountOpen;
    accountOpen = null;
    open.panel.hidden = true;
    open.button.setAttribute('aria-expanded', 'false');
  }

  function accountToggle(button, panel, onOpen) {
    var wasOpen = accountOpen && accountOpen.panel === panel;
    accountClose();
    if (wasOpen) return;
    panel.hidden = false;
    button.setAttribute('aria-expanded', 'true');
    accountOpen = { button: button, panel: panel };
    if (onOpen) onOpen();
  }

  document.addEventListener('click', function (event) {
    if (!accountOpen) return;
    if (accountOpen.panel.contains(event.target) || accountOpen.button.contains(event.target)) return;
    accountClose();
  });
  document.addEventListener('keydown', function (event) {
    if (event.key !== 'Escape' || !accountOpen) return;
    var button = accountOpen.button;
    accountClose();
    button.focus();
  });

  function accountWrap(cls) {
    var wrap = document.createElement('div');
    wrap.className = 'gh-pop ' + cls;
    return wrap;
  }

  function identityLabel(user) {
    return user ? [user.name, user.email, user.username].map(function (value) {
      return String(value || '').trim();
    }).find(Boolean) || '' : '';
  }

  var picturePending = true;
  var firstForumSession;

  function firstIdentityCharacter(value) {
    var text = String(value || '');
    if (window.Intl && Intl.Segmenter) {
      for (var entry of new Intl.Segmenter(undefined, { granularity: 'grapheme' }).segment(text)) {
        if (/\p{L}/u.test(entry.segment)) return entry.segment;
      }
    }
    var letter = text.match(/\p{L}\p{M}*/u);
    return letter ? letter[0] : '';
  }

  function identityInitial(user) {
    if (!user || picturePending) return '';
    var values = [user.name, user.email, user.username];
    for (var index = 0; index < values.length; index++) {
      var letter = firstIdentityCharacter(values[index]);
      if (letter) return letter.toLocaleUpperCase();
    }
    return '';
  }

  function mountAccountControls(user) {
    window.__gqUser = user || {};
    var actions = document.querySelector('.gh-actions');
    if (!actions) return;
    var existing = actions.querySelector('.gh-account');
    if (existing) {
      var name = identityLabel(user);
      if (!name) return;
      var avatar = existing.querySelector('.gh-avatar');
      avatar.title = name;
      var initial = avatar.querySelector('span');
      if (initial) initial.textContent = identityInitial(user);
      existing.querySelector('.gh-account__head b').textContent = user.name || '';
      existing.querySelector('.gh-account__head span').textContent = user.email || '';
      var sheetName = document.querySelector('.g-nav__me-name');
      if (sheetName) sheetName.textContent = name;
      var sheetNames = document.querySelector('.g-nav__names');
      if (sheetNames) {
        sheetNames.querySelector('b').textContent = user.name || '';
        sheetNames.querySelector('small').textContent = user.email || '';
      }
      document.querySelectorAll('.g-nav__face:not(.has-picture)').forEach(function (face) {
        face.textContent = identityInitial(user);
      });
      return;
    }
    actions.classList.add('is-member');

    /* The bell. */
    var bellWrap = accountWrap('gh-bell');
    var bell = document.createElement('button');
    bell.type = 'button';
    bell.className = 'gh-tool';
    bell.setAttribute('aria-haspopup', 'true');
    bell.setAttribute('aria-expanded', 'false');
    bell.setAttribute('aria-label', 'Notifications');
    bell.title = 'Notifications';
    bell.innerHTML = ACCOUNT_ICONS.bell + '<b hidden></b>';
    var bellPanel = document.createElement('div');
    bellPanel.className = 'gh-pop__panel gh-bell__panel';
    bellPanel.hidden = true;
    bellPanel.innerHTML =
      '<header class="gh-pop__head"><h2>Notifications</h2></header>' +
      // Three notifications in outline until the Forum answers (brand book,
      // Skeletons): a name line over a shorter one, as the real items are.
      '<div class="gh-bell__list"><div class="gh-pop__note skel" role="status"><span class="g-visually-hidden">Loading notifications</span>' +
        '<span class="skel__stack"><span class="skel__line skel__line--mid"></span><span class="skel__line skel__line--short"></span></span>'.repeat(3) + '</div></div>' +
      '<footer class="gh-pop__foot"><a href="' + forumLink('/my/notifications') + '">See all in Forum</a></footer>';
    bellWrap.append(bell, bellPanel);
    bell.addEventListener('click', function (e) {
      e.stopPropagation();
      accountToggle(bell, bellPanel, function () { loadNotifications(bell, bellPanel); });
    });

    /* The avatar and its menu. */
    var name = identityLabel(user);
    var accWrap = accountWrap('gh-account');
    var avatar = document.createElement('button');
    avatar.type = 'button';
    avatar.className = 'gh-avatar';
    avatar.setAttribute('aria-haspopup', 'true');
    avatar.setAttribute('aria-expanded', 'false');
    avatar.setAttribute('aria-label', 'Your account');
    avatar.title = name || 'Your account';
    var initial = document.createElement('span');
    initial.textContent = identityInitial(user);
    avatar.append(initial);

    var menu = document.createElement('div');
    menu.className = 'gh-pop__panel gh-account__panel';
    menu.hidden = true;
    var head = document.createElement('header');
    head.className = 'gh-pop__head gh-account__head';
    var who = document.createElement('b');
    who.textContent = (user && user.name) || '';
    var mail = document.createElement('span');
    mail.textContent = (user && user.email) || '';
    head.append(who, mail);
    menu.append(head);
    var list = document.createElement('ul');
    list.className = 'gh-account__list';
    [
      ['summary', 'Summary', '/my/summary'],
      ['activity', 'Activity', '/my/activity'],
      ['drafts', 'Drafts', '/my/activity/drafts'],
      ['preferences', 'Preferences', '/my/preferences']
    ].forEach(function (row) {
      var li = document.createElement('li');
      var a = document.createElement('a');
      a.href = forumLink(row[2]);
      a.innerHTML = ACCOUNT_ICONS[row[0]] + '<span></span>';
      a.querySelector('span').textContent = row[1];
      li.append(a);
      list.append(li);
    });
    var outLi = document.createElement('li');
    outLi.className = 'gh-account__out';
    var out = document.createElement('button');
    out.type = 'button';
    out.setAttribute('data-sign-out', '');
    out.innerHTML = ACCOUNT_ICONS.logout + '<span>Log Out</span>';
    outLi.append(out);
    list.append(outLi);
    menu.append(list);
    accWrap.append(avatar, menu);
    avatar.addEventListener('click', function (e) { e.stopPropagation(); accountToggle(avatar, menu); });

    var toggle = actions.querySelector('.theme-toggle');
    if (toggle) actions.insertBefore(bellWrap, toggle); else actions.append(bellWrap);
    actions.append(accWrap);

    mountAccountSheet(user);
    loadBellCount(bell);
  }

  /* The bell's count on page load (review, 2026-11-26). It used to come from
     /notifications.json?recent=true, which Discourse treats as opening the
     notification menu: it marks everything seen, so merely loading a page
     here cleared the badge on the Forum's own bell. The count now comes from
     the Forum's current user, which reads without side effects, and it is
     Discourse's all_unread_notifications_count - the number the Forum's bell
     shows, with the same 99+ cap. Opening this panel still marks them seen,
     exactly as opening the Forum's does. */
  function setBellCount(bell, unread) {
    var badge = bell.querySelector('b');
    var text = unread > 99 ? '99+' : String(unread);
    badge.hidden = !unread;
    badge.textContent = text;
    var sheetBadge = document.querySelector('.g-nav__bell b');
    if (sheetBadge) sheetBadge.textContent = unread ? text : '';
    bell.setAttribute('aria-label', unread ? 'Notifications (' + unread + ' unread)' : 'Notifications');
    var menuButton = document.querySelector('.lp-menu-btn');
    if (menuButton) menuButton.toggleAttribute('data-saved-new', !!unread);
  }

  /* Discourse's letter avatars are generated (a coloured letter); only an
     uploaded picture replaces the brand's initial, on this header and the
     Forum's alike (account-tools.gjs, avatarFor). */
  // Resolve the photo before showing a fallback, even when /me wins the race.
  function showAccountInitial() {
    picturePending = false;
    var letter = identityInitial(window.__gqUser);
    document.querySelectorAll('.gh-avatar:not(.has-picture) span, .g-nav__face:not(.has-picture)').forEach(function (el) {
      el.textContent = letter;
    });
  }

  function setAccountPicture(template) {
    if (!template || /letter_avatar/.test(template)) return showAccountInitial();
    var src = template.replace('{size}', '96');
    if (src.charAt(0) === '/') src = FORUM_ORIGIN + src;
    var img = new Image();
    img.alt = '';
    img.onload = function () {
      document.querySelectorAll('.gh-avatar, .g-nav__face').forEach(function (el) {
        if (el.querySelector('img')) return;
        el.replaceChildren(img.cloneNode());
        el.classList.add('has-picture');
      });
    };
    img.onerror = showAccountInitial;
    img.src = src;
  }

  function loadBellCount(bell) {
    // Share only the first read. Reopening Saved still refreshes the session.
    firstForumSession = fetch(FORUM_ORIGIN + '/session/current.json', {
      credentials: 'include', cache: 'no-store', headers: { Accept: 'application/json' }
    }).then(function (res) {
      if (!res.ok) {
        var error = new Error('forum ' + res.status);
        error.status = res.status;
        throw error;
      }
      return res.json();
    });
    firstForumSession.then(function (data) {
      var user = data && data.current_user;
      setBellCount(bell, (user && user.all_unread_notifications_count) || 0);
      setAccountPicture(user && user.avatar_template);
    }).catch(function () {
      showAccountInitial();
      setBellCount(bell, 0);
    });
  }

  /* The phone sheet (site.js builds it), for a member (redesigned 2026-11-26
     after the owner rejected two tile layouts). One list in the sheet's own
     row language, under the four sections: Theme with a switch, Saved and
     Notifications with their counts, then one account row - avatar, name and
     a chevron. The account menu is one level deeper: the row opens a panel
     that slides in from the right over the sheet, with Back at its top and
     Summary, Activity, Drafts, Preferences and Log Out, and slides back out
     the way it came. A phone shows the common path first and keeps the rest
     a tap away, rather than stacking every control at once. The account pill
     leaves the sheet for a member, as it leaves the desktop row. */
  var CHEVRON = '<svg class="g-nav__chev" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(-3.054 -2.465) scale(1.209200)" stroke-width="1.406"><path d="m9 4.6 7.4 7.4L9 19.4"/></g></svg>';
  var BACK = '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="matrix(-1 0 0 1 24 0)"><g transform="translate(-3.054 -2.465) scale(1.209200)" stroke-width="1.406"><path d="m9 4.6 7.4 7.4L9 19.4"/></g></g></svg>';

  function mountAccountSheet(user) {
    var foot = document.querySelector('.g-nav__foot');
    var nav = foot && foot.closest('.g-nav');
    if (!foot || !nav || foot.classList.contains('is-member')) return;
    foot.classList.add('is-member');

    var bellRow = document.createElement('a');
    bellRow.className = 'g-nav__tool g-nav__bell';
    bellRow.href = forumLink('/my/notifications');
    bellRow.innerHTML = ACCOUNT_ICONS.bell + '<span>Notifications</span><b></b>';
    foot.appendChild(bellRow);

    var name = identityLabel(user);
    var letter = identityInitial(user);
    var accountRow = document.createElement('button');
    accountRow.type = 'button';
    accountRow.className = 'g-nav__tool g-nav__me';
    accountRow.setAttribute('aria-expanded', 'false');
    var face = document.createElement('span');
    face.className = 'g-nav__face';
    face.textContent = letter;
    var meName = document.createElement('span');
    meName.className = 'g-nav__me-name';
    meName.textContent = name || 'Your account';
    accountRow.append(face, meName);
    accountRow.insertAdjacentHTML('beforeend', CHEVRON);
    foot.appendChild(accountRow);

    var panel = document.createElement('section');
    panel.className = 'g-nav__account';
    panel.setAttribute('aria-label', 'Your account');
    panel.hidden = true;
    var back = document.createElement('button');
    back.type = 'button';
    back.className = 'g-nav__back';
    back.innerHTML = BACK + '<span>Back</span>';
    var who = document.createElement('div');
    who.className = 'g-nav__who';
    var bigFace = document.createElement('span');
    bigFace.className = 'g-nav__face';
    bigFace.textContent = letter;
    var names = document.createElement('span');
    names.className = 'g-nav__names';
    var nameEl = document.createElement('b');
    nameEl.textContent = (user && user.name) || '';
    var mail = document.createElement('small');
    mail.textContent = (user && user.email) || '';
    names.append(nameEl, mail);
    who.append(bigFace, names);
    var list = document.createElement('div');
    list.className = 'g-nav__account-list';
    [
      ['summary', 'Summary', '/my/summary'],
      ['activity', 'Activity', '/my/activity'],
      ['drafts', 'Drafts', '/my/activity/drafts'],
      ['preferences', 'Preferences', '/my/preferences']
    ].forEach(function (row) {
      var a = document.createElement('a');
      a.href = forumLink(row[2]);
      a.innerHTML = ACCOUNT_ICONS[row[0]] + '<span></span>' + CHEVRON;
      a.querySelector('span').textContent = row[1];
      list.append(a);
    });
    // Log Out is site.js's sign-out row, moved, so [data-sign-out] owns it.
    var signOut = foot.querySelector('.g-nav__signout');
    if (signOut) {
      var outLabel = signOut.querySelector('span');
      if (outLabel) outLabel.textContent = 'Log Out';
      list.append(signOut);
    }
    panel.append(back, who, list);
    nav.appendChild(panel);

    function showPanel(open) {
      accountRow.setAttribute('aria-expanded', String(open));
      if (open) {
        panel.hidden = false;
        // A frame later, so the slide starts from off-screen.
        requestAnimationFrame(function () { panel.classList.add('is-open'); });
        back.focus({ preventScroll: true });
      } else {
        panel.classList.remove('is-open');
        var done = function () { if (!panel.classList.contains('is-open')) panel.hidden = true; };
        if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) done();
        else setTimeout(done, 280);
      }
    }
    accountRow.addEventListener('click', function (e) { e.stopPropagation(); showPanel(true); });
    back.addEventListener('click', function (e) { e.stopPropagation(); showPanel(false); accountRow.focus({ preventScroll: true }); });
    // Closing the sheet resets it, so it reopens on the list, not the panel.
    if (window.MutationObserver) {
      new MutationObserver(function () {
        if (!nav.classList.contains('is-open') && !panel.hidden) { panel.classList.remove('is-open'); panel.hidden = true; accountRow.setAttribute('aria-expanded', 'false'); }
      }).observe(nav, { attributes: true, attributeFilter: ['class'] });
    }
  }

  /* Discourse escapes fancy_title as HTML; decoded through a detached
     textarea so it is set as text, never as markup. */
  function decodeEntities(value) {
    var t = document.createElement('textarea');
    t.innerHTML = String(value || '');
    return t.value;
  }

  function loadNotifications(bell, panel) {
    var badge = bell.querySelector('b');
    var target = panel && panel.querySelector('.gh-bell__list');
    if (!FORUM_ORIGIN) {
      if (target) target.innerHTML = '<p class="gh-pop__note">Forum notifications are unavailable on staging.</p>';
      return;
    }
    fetch(FORUM_ORIGIN + '/notifications.json?recent=true&limit=8', {
      credentials: 'include',
      headers: { 'Accept': 'application/json' }
    }).then(function (res) {
      if (!res.ok) throw new Error('forum ' + res.status);
      return res.json();
    }).then(function (data) {
      var items = (data && data.notifications) || [];
      // Opening the list is what marks them seen, on the Forum as here.
      setBellCount(bell, 0);
      if (!target) return;
      target.innerHTML = '';
      if (!items.length) {
        target.innerHTML = '<p class="gh-pop__note">Nothing yet. Replies, likes and mentions from the Forum land here.</p>';
        return;
      }
      var ul = document.createElement('ul');
      ul.className = 'gh-bell__items';
      items.forEach(function (n) {
        var d = n.data || {};
        var li = document.createElement('li');
        if (!n.read) li.className = 'is-unread';
        var a = document.createElement('a');
        a.href = n.topic_id
          ? FORUM_ORIGIN + '/t/' + encodeURIComponent(n.slug || 'topic') + '/' + encodeURIComponent(n.topic_id) + (n.post_number ? '/' + encodeURIComponent(n.post_number) : '')
          : forumLink('/my/notifications');
        var whoEl = document.createElement('b');
        whoEl.textContent = d.display_username || d.username || '';
        var what = document.createElement('span');
        what.textContent = decodeEntities(n.fancy_title || d.topic_title || d.badge_name || '');
        a.append(whoEl, what);
        li.append(a);
        ul.append(li);
      });
      target.append(ul);
    }).catch(function () {
      // The count stays as loadBellCount set it, on the bell and in the sheet.
      if (target) {
        target.innerHTML = '<p class="gh-pop__note">Your notifications are kept in the Forum.</p>';
      }
    });
  }

  var params = new URLSearchParams(location.search);
  var resetUid = params.get('reset_uid') || '';
  var resetToken = params.get('reset_token') || '';
  var resetForm = document.getElementById('p-reset');

  if (resetForm && resetUid && resetToken) {
    resetForm.innerHTML =
      '<button class="auth__back" type="button" data-tab="in">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 18l-6-6 6-6"/></svg>' +
        'Back to sign in</button>' +
      '<h1 class="auth__h">Choose a new password.</h1>' +
      '<p class="auth__lede">Use at least ten characters.</p>' +
      '<label class="g-field"><span class="g-label">New password</span>' +
        '<input class="g-input" name="new_password" type="password" autocomplete="new-password" minlength="10" required></label>' +
      '<button class="g-btn g-btn--primary g-btn--lg g-full" type="submit">Set new password</button>';
    resetForm.hidden = false;
  }

  document.addEventListener('click', function (e) {
    var resend = e.target && e.target.closest && e.target.closest('[data-resend-verification]');
    if (!resend) return;
    e.preventDefault();
    var email = resend.getAttribute('data-email') || '';
    resend.disabled = true;
    var original = resend.textContent;
    resend.textContent = 'Sending…';
    apiPost('/api/auth/email-confirm/resend/', { email: email })
      .then(function (data) {
        resend.textContent = data.sent ? 'Sent — check your inbox' :
          data.already_verified ? 'Already confirmed — open the Forum' :
          'If an eligible account exists, check your inbox';
      })
      .catch(function () { resend.textContent = 'Could not send — try again'; resend.disabled = false; })
      .finally(function () {
        if (!resend.disabled) window.setTimeout(function () { resend.textContent = original; }, 1800);
      });
  });

  /* Signing up does not open a session: the account waits for its email to be
     confirmed, and the confirmation link lands on the sign-in tab. Usually in
     another tab, from a mail client, so the address typed at sign-up is kept
     in this browser until that sign-in, and the form arrives filled with it.
     Sign-in then goes to the Forum, which closes the loop the header's
     Join Us button opened. */
  var PENDING_EMAIL = 'gq-pending-signup-email';

  var authStatus = document.getElementById('auth-status');
  if (authStatus) {
    if (params.get('email_verified') === '1') {
      authStatus.hidden = false;
      authStatus.innerHTML = '<h3 style="margin-top:0">Email confirmed</h3>' +
        '<p>Your email is verified. Sign in if needed, then join the conversation.</p>' +
        '<a class="g-btn g-btn--primary" href="/api/forum/resume/">Open the Forum</a>';
      if (history.replaceState) history.replaceState({}, '', '/login');
      window.setTimeout(function () { location.hash = 'in'; }, 0);
      var pending = '';
      try { pending = localStorage.getItem(PENDING_EMAIL) || ''; } catch (err) {}
      var signInForm = document.getElementById('p-in');
      var emailField = signInForm && signInForm.elements.email;
      if (pending && emailField && !emailField.value) {
        emailField.value = pending;
        // The tab switch focuses the first field, which is now the one already
        // filled; move on to the password once it has run.
        window.setTimeout(function () {
          if (signInForm.elements.password) signInForm.elements.password.focus();
        }, 60);
      }
    } else if (params.get('email_verified') === '0') {
      authStatus.hidden = false;
      authStatus.innerHTML = '<h3 style="margin-top:0">Confirmation link expired</h3><p>Sign in with Google or resend the verification email from your pending account screen.</p>';
    } else if (params.get('forum_email_verification') === 'required') {
      // The Forum redirects only an already authenticated account here.
      // Resend goes to that signed-in account; no address or SSO payload
      // is carried in the URL, and approval still requires the email link.
      authStatus.hidden = false;
      authStatus.innerHTML = '<h3 style="margin-top:0">Confirm your email to join the Forum</h3>' +
        '<p>Your GraviQuest account is signed in, but its email has not been confirmed yet. ' +
        'Send a confirmation link to your account email, then open the Forum.</p>' +
        '<button class="g-btn g-btn--primary" type="button" data-resend-verification>Send confirmation email</button>';
      window.setTimeout(function () { location.hash = 'in'; }, 0);
    } else if (params.get('google_error')) {
      authStatus.hidden = false;
      authStatus.innerHTML = '<h3 style="margin-top:0">Google sign-in did not finish</h3><p>Please try again or use email and password.</p>';
    }
  }

  document.addEventListener('submit', function (e) {
    var form = e.target;
    if (!form || form.nodeType !== 1) return;

    var isSignup = form.id === 'p-up';
    var isLogin = form.id === 'p-in';
    var isReset = form.id === 'p-reset';
    // The prototype tagged every form `data-demo-form` and let site.js fake a
    // success note. That string is now banned from the public HTML, so the
    // hooks here are the real ones: auth forms by id, the newsletter by its
    // only class, and discussion forms by the content key they post against.
    var isNewsletter = form.matches && form.matches('.g-inline-form');
    var commentKey = form.getAttribute && form.getAttribute('data-comment-form');
    if (!isSignup && !isLogin && !isReset && !isNewsletter && !commentKey) return;

    // Capture phase wins before the prototype's demo-form listener.
    e.preventDefault();
    e.stopImmediatePropagation();
    setBusy(form, true);

    var job;
    if (isSignup) {
      setNote(form, 'Creating your account…');
      job = apiPost('/api/auth/signup/', {
        name: (form.elements.name && form.elements.name.value || '').trim(),
        email: (form.elements.email && form.elements.email.value || '').trim(),
        phone: (form.elements.phone && form.elements.phone.value || '').trim(),
        password: form.elements.password && form.elements.password.value || '',
        newsletter: !!(form.elements.news && form.elements.news.checked)
      }).then(function (data) {
        var email = data.user && data.user.email || (form.elements.email && form.elements.email.value || '').trim();
        try { localStorage.setItem(PENDING_EMAIL, email); } catch (err) {}
        form.innerHTML =
          '<div class="callout auth__verification">' +
            '<h2 style="margin-top:0">Check your inbox</h2>' +
            '<p>We sent a confirmation link to <strong>' + email.replace(/[&<>"']/g, '') + '</strong>. Confirm it before signing in.</p>' +
            '<div class="g-cluster g-mt-sm">' +
              '<button class="g-btn g-btn--secondary" type="button" data-resend-verification data-email="' + email.replace(/["&<>]/g, '') + '">Resend email</button>' +
              '<a class="g-btn g-btn--primary" href="/login">Go to sign in</a>' +
            '</div>' +
          '</div>';
        setNote(form, data.newsletter_saved
          ? 'Your newsletter email has been saved. Confirm your account email to sign in.'
          : 'Almost there. Confirm your email and your account is ready.');
      });
    } else if (isLogin) {
      setNote(form, 'Signing in…');
      job = apiPost('/api/auth/login/', {
        email: (form.elements.email && form.elements.email.value || '').trim(),
        password: form.elements.password && form.elements.password.value || '',
        keep: !!(form.elements.keep && form.elements.keep.checked)
      }).then(function (data) {
        try { localStorage.removeItem(PENDING_EMAIL); } catch (err) {}
        if (window.GQPublicSession) window.GQPublicSession.changed();
        markAccount(data.user && data.user.email, data.user);
        setNote(form, 'Welcome back. Opening the Forum…');
        return adoptReaderLibrary().then(function (adopted) {
          if (adopted) setNote(form, 'Signed in. Your saved items came with you. Opening the Forum…');
          window.setTimeout(function () {
            location.href = FORUM_HOME;
          }, 250);
        });
      });
    } else if (isReset && resetUid && resetToken) {
      setNote(form, 'Updating your password…');
      job = apiPost('/api/auth/password-reset/confirm/', {
        uid: resetUid,
        token: resetToken,
        password: form.elements.new_password && form.elements.new_password.value || ''
      }).then(function () {
        setNote(form, 'Password updated. You can sign in now.');
        history.replaceState({}, '', '/login');
        window.setTimeout(function () { location.hash = 'in'; }, 100);
      });
    } else if (isReset) {
      setNote(form, 'Sending the reset link…');
      var resetEmail = (form.elements.email && form.elements.email.value || '').trim();
      job = apiPost('/api/auth/password-reset/request/', { email: resetEmail }).then(function () {
        setNote(form, 'If that address has an account, a reset link has been sent.');
        form.reset();
      });
    } else if (commentKey) {
      // Posting requires an account and everything lands in moderation, so the
      // note has to say both: a comment that silently waits for a moderator
      // reads as a comment that was dropped.
      var field = form.querySelector('textarea');
      var body = field && field.value.trim();
      if (!body) {
        setNote(form, 'Add a few words first.');
        if (field) field.focus();
        setBusy(form, false);
        return;
      }
      setNote(form, 'Posting…');
      // A form can offer positions (the community's open question); the one
      // chosen travels at the head of the reasoning it belongs to.
      var stance = form.querySelector('input[name="stance"]:checked');
      if (stance) body = 'Position: ' + stance.value + '.\n\n' + body;
      job = apiPost('/api/community/comments/' + encodeURIComponent(commentKey) + '/', {
        body: body
      }).then(function () {
        setNote(form, 'Thanks for adding your voice. A moderator reads it before it appears.');
        form.reset();
      }).catch(function (err) {
        if (err && err.error === 'authentication_required') {
          setNote(form, 'Sign in to post. Everyone can read without an account.');
          return;
        }
        throw err;
      });
    } else {
      var input = form.querySelector('input[type="email"]');
      var email = input && input.value.trim();
      if (!email) {
        setNote(form, 'Add your email address.');
        if (input) input.focus();
        setBusy(form, false);
        return;
      }
      setNote(form, 'Saving your email…');
      job = fetch('/api/newsletter/subscribe/', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
        body: JSON.stringify({ email: email, source: 'website' })
      }).then(function (res) {
        return res.json().catch(function () { return {}; }).then(function (data) {
          if (!res.ok) throw data;
          return data;
        });
      }).then(function (data) {
        setNote(form, data.already_confirmed
          ? 'This email is already confirmed and subscribed.'
          : (data.saved ? 'Thank you. Your email has been saved.' : 'Check your inbox and click the confirmation link to finish subscribing.'));
        if (!data.already_confirmed) form.reset();
      });
    }

    Promise.resolve(job).catch(function (err) {
      setNote(form, errorText(err));
      if (isLogin && err && err.error === 'email_not_verified' &&
          !form.querySelector('[data-login-verification-help]')) {
        // Pending public signup accounts cannot sign in yet. The resend
        // endpoint handles them without exposing whether an email exists.
        var help = document.createElement('div');
        help.className = 'g-mt-sm';
        help.setAttribute('data-login-verification-help', '');
        var resendButton = document.createElement('button');
        resendButton.type = 'button';
        resendButton.className = 'g-btn g-btn--secondary';
        resendButton.textContent = 'Resend confirmation email';
        resendButton.setAttribute('data-resend-verification', '');
        resendButton.setAttribute('data-email', (form.elements.email && form.elements.email.value || '').trim());
        help.appendChild(resendButton);
        form.appendChild(help);
      }
    }).finally(function () {
      setBusy(form, false);
    });
  }, true);

  // A fast submit must wait for this real handler. The HTML also uses POST
  // so credentials cannot fall back to a query string if the script fails.
  document.querySelectorAll('[data-auth-submit]').forEach(function (button) {
    button.disabled = false;
    if (button.form) button.form.dataset.authReady = 'true';
  });

  var publicSession = window.GQPublicSession;
  var sessionState;
  var sessionProfileLoaded = false;
  var sessionKey;

  function applyPublicSession(state) {
    if (sessionState === 'member' && state === 'guest') {
      // A shared session changed in another tab. Rebuild the account controls
      // and the library together so a different user's data cannot remain.
      location.reload();
      return;
    }
    if (state !== 'pending' || !sessionState) sessionState = state;
    if (state === 'guest') readerSignedOut();
    if (state === 'member' && !libAuthed) {
      markAccount();
      adoptReaderLibrary().then(function () {
        libMemberReady = true;
        forumSavedLoad();
        libPaint();
      });
    }
  }

  function validatePublicAccount() {
    var read = publicSession ? publicSession.get() : fetch('/api/auth/me/', {
      credentials: 'same-origin', cache: 'no-store', headers: { Accept: 'application/json' }
    }).then(function (response) { return response.ok ? response.json() : null; });
    return read.then(function (data) {
      if (!data) return;
      if (!data.authenticated && data.core_login && location.pathname === '/login' && !params.has('local') && !resetUid && !params.has('email_verified')) {
        location.replace('/api/auth/core/start/');
        return;
      }
      if (!data.authenticated) return applyPublicSession('guest');
      if (sessionState !== 'member') applyPublicSession('member');
      sessionProfileLoaded = true;
      markAccount(data.user && data.user.email, data.user);
      var signupPanel = document.getElementById('p-up');
      var onSignup = signupPanel && !signupPanel.hidden && !resetUid && !params.get('email_verified');
      if (onSignup) location.replace(FORUM_HOME);
    }).catch(function () {});
  }

  function initPublicSession() {
    var state = document.documentElement.dataset.publicSession || 'pending';
    var hint = publicSession && publicSession.hint();
    if (hint && sessionKey && sessionKey !== hint.key && state === 'member' && sessionState === 'member') {
      location.reload();
      return;
    }
    if (hint) sessionKey = hint.key;
    if (sessionState !== state) applyPublicSession(state);
    if (state === 'pending' || (state === 'member' && !sessionProfileLoaded) || document.getElementById('p-in')) validatePublicAccount();
  }

  window.addEventListener('gq-public-session', initPublicSession);
  window.addEventListener('gq:navigation', function () {
    if (sessionState === 'member' || sessionProfileLoaded) markHeroes();
  });
  window.addEventListener('storage', function (event) {
    if (event.key === 'gq-session-change') location.reload();
  });
  document.addEventListener('click', function (event) {
    if (event.target.closest('.gh-avatar, .g-nav__me') && !sessionProfileLoaded) validatePublicAccount();
  }, true);
  // Library state is declared later in this script.
  queueMicrotask(initPublicSession);

  if (params.get('email_verified') === '1') {
    var ev1 = document.querySelector('[data-form-note]');
    if (ev1) ev1.textContent = 'Email confirmed, and welcome in. Sign in to join the conversation.';
  } else if (params.get('email_verified') === '0') {
    var ev0 = document.querySelector('[data-form-note]');
    if (ev0) ev0.textContent = 'That account confirmation link is invalid or has expired.';
  } else if (params.get('confirmed') === '1') {
    var n1 = document.querySelector('[data-form-note]');
    if (n1) n1.textContent = 'Subscription confirmed. Welcome to the newsletter.';
  } else if (params.get('confirmed') === '0') {
    var n0 = document.querySelector('[data-form-note]');
    if (n0) n0.textContent = 'That confirmation link is invalid or has expired.';
  }

  /* ==========================================================================
     THE READER'S LIBRARY
     Browse first, sign up at the till.

     An online shop lets you fill a basket before it asks who you are. The
     public archive works the same way here: a visitor can keep an article,
     follow a topic and tick off the steps of a learning path with no account
     at all, and the account is what turns that pile into something that
     survives the browser, moves between devices, and shows up in the
     Knowledge workspace. Asking for an email address before the visitor has
     decided the site is worth anything is the fastest way to lose them.

     WHERE THE PILE LIVES

     Guest: one localStorage object, `gravitas.reader.v1`. It is the real
     store, not a queue of pending writes — a visitor who never signs up still
     gets a working library, on that device, for as long as they keep the
     browser. Signed in: the same shape, held by /api/reader/library/, with
     the local copy kept as a mirror so the header count and every save
     button paint from the first frame rather than after a round trip.

     The handover is one POST of the whole local pile on the first
     authenticated moment (sign-in, sign-up, or arriving already signed in).
     The endpoint merges idempotently, so it does not matter how many times
     that runs, in how many tabs, or whether the previous attempt failed
     halfway.

     WHY THIS IS INJECTED RATHER THAN WRITTEN INTO THE PAGES

     A save control belongs on every card on every index, plus the headline of
     every item page. Hand-written that is the same markup copied into a dozen
     files, each of which then has to be kept in step with the store, the
     signed-in state and the count in the header — and the public HTML is
     hand-authored, so there is no template to change once.

     So it is all injected from here, from selectors the design already uses:
     `.entry`, `.path-card` and `.game-card` are the card shapes, and `.step`
     is a learning-path step. If one of those is renamed the controls
     disappear, which is the correct failure: no button is much better than a
     button in the wrong place. When a shape is renamed, the selector list
     above `libMountCards` is the one place to change.

     WHAT IS SAVABLE

     Only the five real item families, recognised by page-slug prefix. This
     matters more than it looks: the home page uses `.entry` for cards that
     point at section indexes — Essays, Lab, Learn — and a "save" on those
     would mean saving a list, which is not a thing a reader ever wants back.
     ========================================================================== */

  /* Two keys, and the distinction is load-bearing. LIB_KEY is the guest's
     pile: rows that exist nowhere else and have not reached an account yet.
     LIB_MIRROR is a signed-in reader's cache of what the server already
     holds, kept only so the header count and every save button paint on the
     first frame instead of a round trip later.

     Writing both to one key would make the two indistinguishable, and the
     Library screen in the workspace reads the guest key to warn a reader that
     something of theirs has not made it across — a warning that would then
     fire for every signed-in reader about items already safely stored. So
     adoption removes the guest key, and only the guest key is ever a claim
     that something is at risk. */
  var LIB_KEY = 'gravitas.reader.v1';
  var LIB_MIRROR = 'gravitas.reader.mirror.v1';
  var LIB_API = '/api/reader/library/';

  /* Slug prefix → what kind of thing it is. Also the whitelist: a link whose
     slug starts with none of these gets no save control. */
  var LIB_KINDS = [
    ['topic-', 'topic'],
    ['dossier-', 'dossier'],
    ['article-', 'article'],
    ['path-', 'path'],
    ['game-', 'lab'],
  ];

  var LIB_KIND_LABEL = {
    topic: 'Topic', dossier: 'Dossier', article: 'Article',
    path: 'Learning path', lab: 'Interactive', page: 'Page',
    video: 'Video', essay: 'Essay',
  };

  /* True when the pile on screen came from the signed-in mirror rather than a
     guest pile. The session answer lands a fetch after first paint, and until
     then this is the only hint that the rows carry a `seen` flag worth
     honouring — without it the header would flash the full total and then
     drop to the unseen count, which is the very number readers asked to stop
     seeing. Declared before `lib` because `libRead` sets it. */
  var libFromMirror = false;
  var lib = libRead();
  var libAuthed = false;
  /* Tri-state, because `libAuthed` alone cannot tell "signed out" from "we
     have not asked yet". The session answer arrives a fetch later than first
     paint, so anything that names where the pile lives — the page note, the
     drawer's footer, the sign-up note — has to say nothing until this is true.
     Claiming "kept on this device" and then correcting it to "kept in your
     Knowledge workspace" a moment later is a lie the reader watches happen. */
  var libAuthKnown = false;
  var libMemberReady = false;
  /* Set when the server refused a write we had already applied locally. The
     drawer says so rather than pretending: a library that silently stops
     saving is worse than one that admits it is offline. */
  var libOffline = false;

  function libBlank() { return { saved: {}, following: {}, paths: {} }; }

  /* The guest pile wins when both exist, which is the case immediately after
     somebody signs out and keeps browsing: those rows are the ones nobody
     else has a copy of. */
  function libRead() {
    var guest = libReadKey(LIB_KEY);
    libFromMirror = !guest;
    return guest || libReadKey(LIB_MIRROR) || libBlank();
  }

  function libReadKey(key) {
    try {
      var raw = localStorage.getItem(key);
      if (!raw) return null;
      var parsed = JSON.parse(raw);
      if (!parsed || typeof parsed !== 'object') return null;
      var out = libBlank();
      var any = false;
      ['saved', 'following', 'paths'].forEach(function (bucket) {
        if (parsed[bucket] && typeof parsed[bucket] === 'object') {
          out[bucket] = parsed[bucket];
          if (Object.keys(parsed[bucket]).length) any = true;
        }
      });
      return any ? out : null;
    } catch (err) {
      // Private mode, blocked storage, or a shape from a future version.
      return null;
    }
  }

  function libWrite() {
    try {
      localStorage.setItem(libAuthed ? LIB_MIRROR : LIB_KEY, JSON.stringify(lib));
    } catch (err) {}
  }

  function libCount() {
    return Object.keys(lib.saved).length + Object.keys(lib.following).length;
  }

  /* What the header badge shows. For a signed-in reader it is only what they
     have not yet had in front of them on the workspace Library screen, which
     stamps rows as seen on the server. Research with readers was blunt about
     the alternative: a total that never goes down is a notification nobody
     can clear, and it stops meaning anything within a week.

     A row saved on this page has no `seen` yet and counts as new until the
     server says otherwise. A guest has no Library screen to visit, so for a
     guest the badge stays the size of the pile. */
  function libTracksSeen() {
    return libAuthKnown ? libAuthed : libFromMirror;
  }

  function libUnseenCount() {
    if (!libTracksSeen()) return libCount();
    var count = 0;
    ['saved', 'following'].forEach(function (bucket) {
      Object.keys(lib[bucket]).forEach(function (key) {
        if (lib[bucket][key].seen !== true) count++;
      });
    });
    return count;
  }

  /* ---- Identifying a thing ------------------------------------------------
     The page slug, which is the one identifier the static site and the
     database can both agree on. Hashes are dropped: the depth switch and the
     section anchors are ways of reading one item, not different items.

     Query strings are dropped too, with one exception that matters. A topic is
     now served two ways - the standalone topic-machine-hypothesis.html, and
     the shell /topic?slug=machine-hypothesis, which is what cms-live.js
     links to once the CMS holds rows. Reading only the last path segment gives
     every CMS topic the key "topic", which matches no recognised prefix, so
     the save control silently stopped appearing on exactly the pages the CMS
     had taken over.

     So a shell resolves through its query parameter, and it resolves to the
     same key the standalone page produces. That equality is the point: a
     reader who saved a topic from the old URL and meets it again under the new
     one sees it already saved, and the account holds one row rather than two.

     The address is carried separately from the key, because the key is an
     identity and the address is the route that is known to work in this
     build. */
  var LIB_SHELLS = { topic: 'topic-' };
  var LIB_KEY_RE = /^[-a-zA-Z0-9_]{1,190}$/;

  function libIdentify(href) {
    if (!href) return null;
    var url;
    try { url = new URL(href, location.href); } catch (err) { return null; }
    if (url.origin !== location.origin) return null;

    var last = (url.pathname.replace(/\/+$/, '').split('/').pop() || '')
      .replace(/\.html$/, '');

    var prefix = LIB_SHELLS[last];
    if (prefix) {
      var param = (url.searchParams.get('slug') || '').trim();
      if (!param) return null;
      // The API slug carries no prefix of its own, but tolerate one anyway so
      // a future payload that includes it cannot end up doubling it.
      var key = param.indexOf(prefix) === 0 ? param : prefix + param;
      return LIB_KEY_RE.test(key) ? { key: key, url: url.pathname + url.search } : null;
    }

    return LIB_KEY_RE.test(last) ? { key: last, url: url.pathname } : null;
  }

  function libKind(slug) {
    for (var i = 0; i < LIB_KINDS.length; i++) {
      if (slug.indexOf(LIB_KINDS[i][0]) === 0) return LIB_KINDS[i][1];
    }
    return '';
  }

  function libText(node) {
    return node ? node.textContent.replace(/\s+/g, ' ').trim() : '';
  }

  /* ---- Reading a card ----------------------------------------------------
     A saved row is a snapshot of the card as the reader saw it, because most
     of what is savable here is hand-authored HTML with no database row behind
     it. So the title, the summary and the small meta bag are lifted out of
     the card itself rather than fetched. */
  function libItemFromCard(card) {
    var id = libIdentify(card.getAttribute('href'));
    var kind = id && libKind(id.key);
    if (!kind) return null;

    var heading = card.querySelector('h2, h3, h4');
    var title = libText(heading);
    if (!title) return null;

    var summary = '';
    var paragraphs = card.querySelectorAll('p');
    for (var i = 0; i < paragraphs.length; i++) {
      var p = paragraphs[i];
      if (p.closest('.entry__meta') || p.classList.contains('g-eyebrow')) continue;
      summary = libText(p);
      if (summary) break;
    }

    var meta = {};
    var eyebrow = libText(card.querySelector('.entry__type, .g-eyebrow, .game-card__meta'));
    if (eyebrow) meta.eyebrow = eyebrow;
    var detail = libText(card.querySelector('.entry__meta span, .game-card__meta span'));
    if (detail && detail !== eyebrow) meta.detail = detail;

    return {
      item_key: id.key, kind: kind, title: title,
      url: id.url, summary: summary, meta: meta,
    };
  }

  /* The page you are on, read the same way. Used by the control under the
     headline on an article, topic, dossier, path or lab page. */
  function libItemFromPage() {
    // pathname + search, not pathname alone: on a shell page the subject lives
    // in the query string, and dropping it identifies the shell, not the topic.
    var id = libIdentify(location.pathname + location.search);
    var kind = id && libKind(id.key);
    if (!kind) return null;

    var heading = document.querySelector('#main h1, main h1');
    var title = libText(heading) || document.title.split('·')[0].trim();
    if (!title) return null;

    var lede = document.querySelector('#main .g-lead, #main .art__standfirst, main .g-lead');
    var description = document.querySelector('meta[name="description"]');
    var summary = libText(lede) || (description ? description.getAttribute('content') || '' : '');

    var meta = {};
    var eyebrow = libText(document.querySelector('#main .entry__type, #main .g-eyebrow'));
    if (eyebrow) meta.eyebrow = eyebrow;

    return {
      item_key: id.key, kind: kind, title: title,
      url: id.url, summary: summary.slice(0, 400), meta: meta,
    };
  }

  /* ---- Writing -----------------------------------------------------------
     Local first, always, then the server when there is an account. The local
     write is what makes the button feel like a button; the server write is
     what makes it true tomorrow. When the second one fails the first one
     stands and the drawer says the library is offline, because dropping the
     reader's save to stay consistent with a server that is not answering
     serves nobody. */
  function libToggle(item, relation) {
    var bucket = lib[relation];
    var had = !!bucket[item.item_key];
    if (had) delete bucket[item.item_key];
    else bucket[item.item_key] = Object.assign({ saved_at: new Date().toISOString() }, item);
    libWrite();
    libPaint();

    if (!libAuthed) return Promise.resolve(!had);
    var job = had
      ? libSend('DELETE', { relation: relation, item_key: item.item_key })
      : libSend('POST', libEnvelope(relation, [bucket[item.item_key]]));
    return job.then(function () { return !had; });
  }

  function libEnvelope(relation, items) {
    var body = {};
    body[relation] = items.map(function (item) {
      return {
        item_key: item.item_key, kind: item.kind, title: item.title,
        url: item.url, summary: item.summary, meta: item.meta,
      };
    });
    return body;
  }

  function libSend(method, body) {
    return csrfToken().then(function (token) {
      return fetch(LIB_API, {
        method: method,
        credentials: 'same-origin',
        headers: {
          'Accept': 'application/json',
          'Content-Type': 'application/json',
          'X-CSRFToken': token,
        },
        body: JSON.stringify(body || {}),
      });
    }).then(function (res) {
      if (!res.ok) throw new Error('library_' + res.status);
      return res.json();
    }).then(function (data) {
      libOffline = false;
      libPendingSet(false);
      libAdopt(data);
      return data;
    }).catch(function (err) {
      libOffline = true;
      libPendingSet(true);
      libPaint();
      throw err;
    });
  }

  // Set while a change made on this device has not reached the server.
  var LIB_PENDING = 'gravitas.reader.pending.v1';
  function libPendingGet() {
    try { return localStorage.getItem(LIB_PENDING) === '1'; } catch (err) { return false; }
  }
  function libPendingSet(on) {
    try { if (on) localStorage.setItem(LIB_PENDING, '1'); else localStorage.removeItem(LIB_PENDING); } catch (err) {}
  }

  /* The server's answer is the truth once there is an account, so replace the
     mirror wholesale rather than merging field by field — a removal on
     another device has to be able to reach this one. */
  function libAdopt(data) {
    if (!data) return;
    var next = libBlank();
    (data.saved || []).forEach(function (item) { next.saved[item.item_key] = item; });
    (data.following || []).forEach(function (item) { next.following[item.item_key] = item; });
    (data.paths || []).forEach(function (path) {
      next.paths[path.item_key] = {
        done: path.done || [], total: path.total || 0,
        title: path.title || '', url: path.url || '',
      };
    });
    lib = next;
    libWrite();
    /* The server has the pile now, so the guest key is no longer a claim on
       anything. Dropping it is what stops the workspace warning about items
       that are already stored, and it is safe precisely because this runs only
       on a successful response. */
    try { localStorage.removeItem(LIB_KEY); } catch (err) {}
    libPaint();
  }

  /* ---- Learning-path progress -------------------------------------------
     Steps are ticked, not measured. The design's path page numbers its steps
     `01`…`08` in `.step__n`, so that number is the step id: stable across a
     reworded step, and readable in the stored JSON, which matters when the
     only way to inspect a reader's progress is a JSON column.

     `replace` goes to the server on every write. The endpoint unions by
     default so two devices cannot undo each other, but a reader unticking a
     step is an explicit correction and has to win. */
  function libPath(key) {
    if (!lib.paths[key]) lib.paths[key] = { done: [], total: 0, title: '', url: '' };
    return lib.paths[key];
  }

  function libToggleStep(key, step, total, title) {
    var path = libPath(key);
    path.total = total || path.total;
    path.title = title || path.title;
    path.url = '/' + key + '.html';
    var at = path.done.indexOf(step);
    if (at === -1) path.done.push(step);
    else path.done.splice(at, 1);
    path.done.sort();
    libWrite();
    libPaint();

    if (!libAuthed) return;
    libSend('POST', { paths: [{
      item_key: key, done: path.done, total: path.total,
      title: path.title, url: path.url, replace: true,
    }] }).catch(function () {});
  }

  function libPathPercent(key) {
    var path = lib.paths[key];
    if (!path || !path.total) return 0;
    return Math.round((path.done.length / path.total) * 100);
  }

  /* ==========================================================================
     CONTROLS
     ========================================================================== */

  var LIB_ICON_SAVE = '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M6 3.75h12a1.25 1.25 0 0 1 1.25 1.25v15.25L12 15.9l-7.25 4.35V5A1.25 1.25 0 0 1 6 3.75Z"/></svg>';
  /* Follow is the brand set's plus, and its check once the Topic is followed.
     It was a clock face until 2026-12-28, which said "later" and nothing about
     following. The fill stays off in the pressed state: these are strokes, and
     a filled check is a wedge. */
  var LIB_ICON_FOLLOW = '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" style="fill:none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round"><g transform="translate(-2.099 -2.094) scale(1.174958)" stroke-width="1.75"><path d="M12 4.4v15.2"/><path d="M4.4 12h15.2"/></g></svg>';
  var LIB_ICON_FOLLOWING = '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" style="fill:none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round"><g transform="translate(-0.793 -1.901) scale(1.060362)" stroke-width="1.95"><path d="m3.6 12.6 5.6 5.6L20.4 6.4"/></g></svg>';
  var LIB_ICON_CLOSE = '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"/></svg>';

  function libButton(className, html, label) {
    var button = document.createElement('button');
    button.type = 'button';
    button.className = className;
    button.innerHTML = html;
    button.setAttribute('aria-label', label);
    button.title = label;
    return button;
  }

  /* One toggle, wherever it appears. `sync` repaints it from the store rather
     than from what it did last, so a save made in the drawer, on another
     card for the same item, or on another device all reach this button. */
  function libToggleButton(item, relation, size) {
    var saved = relation === 'following' ? 'Following' : 'Saved';
    var idle = relation === 'following' ? 'Follow this topic' : 'Save for later';
    var icon = relation === 'following' ? LIB_ICON_FOLLOW : LIB_ICON_SAVE;
    /* A slot in a page's own action row (the Topic page's videos, essays and
       head) is one of that row's buttons: the brand's small secondary
       button with a short label, Save / Saved, Follow / Following, and the
       aria-label naming what it keeps. */
    var slot = size === 'slot';
    var short = relation === 'following' ? ['Follow', 'Following'] : ['Save', 'Saved'];
    var what = LIB_KIND_LABEL[item.kind] ? LIB_KIND_LABEL[item.kind].toLowerCase() : 'item';
    var spoken = relation === 'following' ? ['Follow this ' + what, 'Following this ' + what + '. Stop following']
      : ['Save this ' + what, 'Saved. Remove this ' + what + ' from saved'];

    var button = libButton(slot ? 'g-btn g-btn--secondary g-btn--sm rl-save' : 'rl-toggle' + (size === 'card' ? ' rl-toggle--card' : ''), icon, idle);
    if (slot) button.querySelector('svg').setAttribute('class', 'g-btn__icon');
    button.dataset.rlRelation = relation;
    button.dataset.rlKey = item.item_key;
    if (size !== 'card') button.append(document.createElement('span'));

    button.sync = function () {
      var on = !!lib[relation][item.item_key];
      button.setAttribute('aria-pressed', String(on));
      // Only when it changes: the page's observer sees every node swapped here.
      if (relation === 'following' && button.dataset.rlMark !== String(on)) {
        button.dataset.rlMark = String(on);
        button.querySelector('svg').outerHTML = on ? LIB_ICON_FOLLOWING : LIB_ICON_FOLLOW;
        if (slot) button.querySelector('svg').setAttribute('class', 'g-btn__icon');
      }
      var label = slot ? spoken[on ? 1 : 0] : on ? saved : idle;
      button.setAttribute('aria-label', label);
      button.title = label;
      var text = button.querySelector('span');
      if (text) text.textContent = slot ? short[on ? 1 : 0] : label;
    };

    button.addEventListener('click', function (event) {
      // Card buttons sit inside the card's own anchor.
      event.preventDefault();
      event.stopPropagation();
      libToggle(item, relation).catch(function () {});
    });

    libButtons.push(button);
    button.sync();
    return button;
  }

  var libButtons = [];

  function libPaint() {
    for (var i = libButtons.length - 1; i >= 0; i--) {
      if (!libButtons[i].isConnected) { libButtons.splice(i, 1); continue; }
      libButtons[i].sync();
    }
    libPaintTrigger();
    libPaintDrawer();
    libPaintPathProgress();
  }

  /* ---- Cards -------------------------------------------------------------
     `.is-soon` cards describe something that does not exist yet and carry no
     href, so there is nothing to come back to and they get no control. */
  function libMountCards() {
    var cards = document.querySelectorAll('a.entry[href], a.path-card[href], a.game-card[href]');
    [].forEach.call(cards, function (card) {
      if (card.dataset.rlMounted) return;
      var item = libItemFromCard(card);
      if (!item) return;
      card.dataset.rlMounted = '1';

      var tray = document.createElement('div');
      tray.className = 'rl-card-tray';
      /* A Topic is followed, not saved (2026-11-22): its videos and essays
         are what a reader saves, each from its own section. */
      tray.append(libToggleButton(item, item.kind === 'topic' ? 'following' : 'saved', 'card'));
      card.append(tray);
      card.classList.add('rl-has-tray');
    });
  }

  /* ---- Slots a page leaves for its own controls ------------------------
     Since 2026-11-22 the Topic page saves its parts one by one: each video
     and each essay carries a Save, the Topic itself a Follow. The page draws
     an empty <span data-rl-slot> where the button belongs and describes what
     it keeps in data-rl-* (key, kind, title, url with the part's own #anchor,
     summary, and detail, topic and poster for the Saved list); this mounts
     the button. A part's url keeps its hash, unlike a page's: reopening a
     saved essay has to land on that essay. */
  var LIB_SLOT_KINDS = { topic: 1, video: 1, essay: 1, article: 1, dossier: 1, path: 1, lab: 1, page: 1 };

  function libMountSlots() {
    [].forEach.call(document.querySelectorAll('[data-rl-slot]:not([data-rl-mounted])'), function (slot) {
      var d = slot.dataset;
      var relation = d.rlRelation === 'following' ? 'following' : 'saved';
      if (!LIB_KEY_RE.test(d.rlKey || '') || !LIB_SLOT_KINDS[d.rlKind] || !d.rlTitle) return;
      var url = '';
      try {
        var parsed = new URL(d.rlUrl || '', location.href);
        if (parsed.origin === location.origin) url = parsed.pathname + parsed.search + parsed.hash;
      } catch (err) { url = ''; }
      var meta = {};
      if (d.rlDetail) meta.detail = d.rlDetail;
      if (d.rlTopic) meta.topic = d.rlTopic;
      if (d.rlPoster && /^\/(?!\/)/.test(d.rlPoster)) meta.poster = d.rlPoster;
      var item = {
        item_key: d.rlKey, kind: d.rlKind, title: d.rlTitle.slice(0, 240),
        url: url, summary: (d.rlSummary || '').slice(0, 400), meta: meta,
      };
      slot.dataset.rlMounted = '1';
      slot.append(libToggleButton(item, relation, 'slot'));
    });
  }

  /* A page that has not finished loading. The topic pages are live shells:
     their checked-in markup is a "Loading Topic…" heading and topic-live.js
     replaces the whole section once the API answers. Mounting against that
     would put the placeholder title into somebody's library, so the bar waits
     for the real headline — the observer below brings it back afterwards. */
  var LIB_PLACEHOLDER = /^(loading|topic not found|topic unavailable)/i;

  /* ---- The page itself ---------------------------------------------------
     Placed after the last element of the heading block rather than after the
     <h1>, so it reads as part of the page's own furniture and does not
     interrupt the headline and its standfirst. */
  function libMountPage() {
    var item = libItemFromPage();
    if (!item || LIB_PLACEHOLDER.test(item.title)) return;
    var existing = document.querySelector('.rl-page-bar');
    if (existing) return;
    /* A page that places its own controls (the Topic page puts Follow beside
       Share, and Save on each video and essay) gets no bar. */
    if (document.querySelector('[data-rl-own-page]')) return;

    var heading = document.querySelector('#main h1, main h1');
    if (!heading) return;
    var head = heading.parentElement;
    var tail = heading;
    ['.pill-row', '.art__meta', '.g-lead', '.art__standfirst'].forEach(function (selector) {
      var found = head.querySelector(':scope > ' + selector);
      if (found && (tail.compareDocumentPosition(found) & Node.DOCUMENT_POSITION_FOLLOWING)) tail = found;
    });

    var bar = document.createElement('div');
    bar.className = 'rl-page-bar';
    bar.append(libToggleButton(item, item.kind === 'topic' ? 'following' : 'saved'));

    var note = document.createElement('p');
    note.className = 'rl-page-bar__note';
    bar.append(note);
    libNotes.push(note);
    libPaintNote(note);

    tail.after(bar);
  }

  var libNotes = [];

  function libPaintNote(note) {
    if (!libAuthKnown) {
      note.textContent = '';
      return;
    }
    if (libAuthed) {
      note.textContent = 'Kept with your account.';
      return;
    }
    var count = libCount();
    note.textContent = count
      ? 'Kept on this device. ' + count + ' ' + (count === 1 ? 'item' : 'items') +
        ' move to your account when you make one.'
      : 'No account needed. It moves with you if you make one later.';
  }

  /* ---- Learning-path steps ---------------------------------------------- */
  function libMountSteps() {
    // Not `id`: the per-step loop below binds its own `id` for the step, and
    // two different identities under one name in one function is how the wrong
    // one eventually gets read.
    var pathId = libIdentify(location.pathname + location.search);
    if (!pathId || libKind(pathId.key) !== 'path') return;
    var slug = pathId.key;
    var steps = document.querySelectorAll('#main .step, main .step');
    if (!steps.length) return;

    var title = libText(document.querySelector('#main h1, main h1'));
    var path = libPath(slug);
    path.total = steps.length;
    path.title = path.title || title;
    path.url = '/' + slug + '.html';
    libWrite();

    [].forEach.call(steps, function (step, index) {
      if (step.dataset.rlMounted) return;
      step.dataset.rlMounted = '1';
      /* Bracketed deliberately: "a" + b || c parses as ("a" + b) || c, which
         is always truthy, so an unbracketed fallback here is dead code and a
         step with no printed number would take the id "step-" — shared with
         every other such step on the page, ticking them all at once. */
      var numbered = libText(step.querySelector('.step__n')).replace(/[^0-9a-z]/gi, '');
      var id = 'step-' + (numbered || (index + 1));

      var button = libButton('rl-step', '', 'Mark this step done');
      button.append(document.createElement('i'));
      button.append(document.createElement('span'));
      button.sync = function () {
        var done = lib.paths[slug] && lib.paths[slug].done.indexOf(id) !== -1;
        button.setAttribute('aria-pressed', String(!!done));
        button.querySelector('span').textContent = done ? 'Done' : 'Mark done';
        var label = done ? 'Step done. Undo' : 'Mark this step done';
        button.setAttribute('aria-label', label);
        button.title = label;
      };
      button.addEventListener('click', function () {
        libToggleStep(slug, id, steps.length, title);
      });
      libButtons.push(button);
      button.sync();

      var holder = step.querySelector('.step__links') || step.lastElementChild || step;
      holder.append(button);
    });

    /* Appended once. A detached node means the page was redrawn underneath
       us, so the record is dropped and a fresh paragraph takes its place;
       without this check every re-mount would append another one, and since
       appending is itself a mutation the observer would wake to do it again. */
    if (libPathSummary && !libPathSummary.node.isConnected) libPathSummary = null;
    if (!libPathSummary) {
      var summary = document.createElement('p');
      summary.className = 'rl-path-summary';
      steps[steps.length - 1].after(summary);
      libPathSummary = { node: summary, key: slug, total: steps.length };
    }
  }

  var libPathSummary = null;

  /* Learn's path cards ship a hardcoded percentage from the prototype — 42%
     on a path nobody has opened. Once real progress exists it is the only
     honest number to draw there, and a reader with none should be told
     "Not started" rather than a figure they did not earn. */
  function libPaintPathProgress() {
    [].forEach.call(document.querySelectorAll('a.path-card[href]'), function (card) {
      var id = libIdentify(card.getAttribute('href'));
      if (!id || libKind(id.key) !== 'path') return;
      var percent = libPathPercent(id.key);
      var fill = card.querySelector('.progress > i');
      if (fill) fill.style.width = percent + '%';
      var caption = card.querySelector('.progress ~ p');
      if (caption) {
        caption.textContent = percent === 0 ? 'Not started'
          : percent === 100 ? 'Finished' : 'In progress: ' + percent + '%';
      }
    });

    if (libPathSummary) {
      var path = lib.paths[libPathSummary.key];
      var done = path ? path.done.length : 0;
      libPathSummary.node.textContent = done
        ? done + ' of ' + libPathSummary.total + ' steps done · ' +
          libPathPercent(libPathSummary.key) + '%' +
          (libAuthed ? '' : ' · kept on this device until you have an account')
        : 'Tick a step as you finish it. No account needed — progress follows you to one.';
    }

    /* Pruned the same way the buttons are. A live re-render detaches the old
       bar, and without this the list grows by one note per redraw, each one
       repainted for ever into a node nobody can see. */
    for (var n = libNotes.length - 1; n >= 0; n--) {
      if (!libNotes[n].isConnected) libNotes.splice(n, 1);
      else libPaintNote(libNotes[n]);
    }
  }

  /* ==========================================================================
     THE DRAWER
     The basket, and the only screen a guest has. It exists on every public
     page because the decision to sign up is made from it: the reader has to
     be able to see the pile they are about to lose.
     ========================================================================== */

  var libTrigger = null;
  var libDrawer = null;
  var libLastFocus = null;

  function libMountTrigger() {
    var actions = document.querySelector('.gh-actions');
    if (!actions || libTrigger) return;

    libTrigger = libButton('rl-trigger', ACCOUNT_ICONS.saved, 'Saved items');
    libTrigger.append(document.createElement('b'));
    libTrigger.addEventListener('click', libOpen);

    var toggle = actions.querySelector('.theme-toggle');
    if (toggle) actions.insertBefore(libTrigger, toggle);
    else actions.append(libTrigger);
    libPaintTrigger();
  }

  /* The badge is the number of things in the drawer (owner, 2026-11-28):
     videos, essays, followed Topics and, for a member, the threads they
     bookmarked in the Forum - the same number the Forum's saved mark shows.
     It used to count only rows not yet seen on the workspace Library screen,
     which left the Forum's threads out and, since the workspace left the
     public site, could never go down. */
  function libSavedTotal() {
    if (!libAuthKnown) return null;
    if (!libAuthed) return libCount();
    if (libOffline || !libMemberReady || !forumSaved || !forumSaved.verified || forumSaved.state === 'failed') return null;
    return libCount() + forumSaved.items.length;
  }

  function libPaintTrigger() {
    if (!libTrigger) return;
    var total = libSavedTotal();
    var badge = libTrigger.querySelector('b');
    if (total == null) {
      var failed = libAuthed && libMemberReady && (libOffline || forumSaved.state === 'failed');
      var status = failed ? 'Saved total unavailable' : 'Saved items loading';
      badge.textContent = '';
      libTrigger.dataset.rlEmpty = failed ? 'true' : 'loading';
      if (failed) libTrigger.removeAttribute('aria-busy');
      else libTrigger.setAttribute('aria-busy', 'true');
      libTrigger.setAttribute('aria-label', status);
      libTrigger.title = status;
      return;
    }
    libTrigger.removeAttribute('aria-busy');
    badge.textContent = total > 99 ? '99+' : String(total);
    libTrigger.dataset.rlEmpty = total ? 'false' : 'true';
    var label = total ? 'Saved items (' + total + ')' : 'Saved items — nothing kept yet';
    libTrigger.setAttribute('aria-label', label);
    libTrigger.title = label;
  }

  function libOpen() {
    if (libDrawer) return;
    libLastFocus = document.activeElement;

    libDrawer = document.createElement('div');
    libDrawer.className = 'rl-drawer';
    libDrawer.innerHTML =
      '<div class="rl-drawer__veil" data-rl-close></div>' +
      '<aside class="rl-drawer__panel" role="dialog" aria-modal="true" aria-label="Saved items">' +
        '<header class="rl-drawer__head">' +
          '<h2>Saved</h2>' +
          '<button class="rl-drawer__close" type="button" data-rl-close aria-label="Close">' + LIB_ICON_CLOSE + '</button>' +
        '</header>' +
        '<div class="rl-drawer__body"></div>' +
        '<footer class="rl-drawer__foot"></footer>' +
      '</aside>';
    document.body.append(libDrawer);
    document.documentElement.classList.add('rl-locked');

    libDrawer.addEventListener('click', function (event) {
      if (event.target.closest('[data-rl-close]')) libClose();
    });
    document.addEventListener('keydown', libEscape);
    libPaintDrawer();
    libDrawer.querySelector('.rl-drawer__close').focus();

    // Signed in, the server is the truth and another device may have changed
    // it. Refresh in the background; the mirror is already on screen.
    if (libAuthed) libLoad();
    if (libAuthed) forumSavedLoad();
  }

  /* Threads the member bookmarked in the Forum (2026-11-26): one Saved list
     for the whole site, so the drawer shows them beside videos, essays and
     Topics. Read from the Forum with the member's Forum session (Discourse
     allows this origin, ops/discourse/bootstrap.rb); its username comes from
     the Forum's own session, never from this page. A thread's bookmark can be
     removed here too (forumUnbookmark), with the Forum's session and its CSRF
     token; Discourse turns off Rails' origin check, so the token is what
     counts. Saving a thread happens only on the Forum. Reloaded on each
     open; a failure says so in the group's place instead of leaving it out,
     so "no threads" is never shown for "could not ask". */
  var forumSaved = { state: 'idle', items: [], verified: false };
  function forumSavedLoad() {
    if (!FORUM_ORIGIN) return;
    if (forumSaved.state === 'loading') return;
    forumSaved.state = 'loading';
    // Discourse answers 404 both for "not signed in here" and for "no
    // bookmarks yet"; neither is a failure to report.
    var NONE = { user_bookmark_list: { bookmarks: [] } };
    var notFound = function (err) { if (err && err.status === 404) return null; throw err; };
    var getJson = function (path) {
      return fetch(FORUM_ORIGIN + path, { credentials: 'include', headers: { 'Accept': 'application/json' } })
        .then(function (res) {
          if (!res.ok) { var e = new Error('forum ' + res.status); e.status = res.status; throw e; }
          return res.json();
        });
    };
    var session = firstForumSession || getJson('/session/current.json');
    firstForumSession = null;
    session.catch(notFound).then(function (data) {
      var name = data && data.current_user && data.current_user.username;
      if (!name) { forumSaved.signedOut = true; return NONE; }
      forumSaved.signedOut = false;
      return getJson('/u/' + encodeURIComponent(name) + '/bookmarks.json').catch(notFound).then(function (d) { return d || NONE; });
    }).then(function (data) {
      var list = (data && data.user_bookmark_list && data.user_bookmark_list.bookmarks) || [];
      forumSaved.items = list.map(function (b) {
        var url = b.bookmarkable_url || '';
        return {
          kind: 'thread',
          item_key: 'forum-' + b.id,
          bookmark_id: b.id,
          title: decodeEntities(b.fancy_title || b.title || 'Forum thread'),
          // Post bookmarks carry a path, topic bookmarks a full URL.
          url: url.charAt(0) === '/' ? FORUM_ORIGIN + url
            : url.indexOf(FORUM_ORIGIN + '/') === 0 ? url
            : forumLink('/my/activity/bookmarks'),
          saved_at: b.created_at || '',
          meta: { detail: 'Forum' }
        };
      });
      forumSaved.state = 'ready';
      forumSaved.verified = true;
    }).catch(function () {
      forumSaved.state = 'failed';
    }).then(function () { libPaintTrigger(); libPaintDrawer(); });
  }

  // Set when a remove fails, shown once at the top of the drawer and cleared
  // by the next paint after it is shown; the same line the Forum's copy uses.
  var libRemoveFailed = false;

  function forumUnbookmark(id) {
    if (!FORUM_ORIGIN) return Promise.reject(new Error('forum unavailable'));
    var opts = { credentials: 'include', headers: { 'Accept': 'application/json' } };
    return fetch(FORUM_ORIGIN + '/session/csrf.json', opts).then(function (res) {
      if (!res.ok) throw new Error('forum csrf ' + res.status);
      return res.json();
    }).then(function (data) {
      return fetch(FORUM_ORIGIN + '/bookmarks/' + encodeURIComponent(id) + '.json', {
        method: 'DELETE',
        credentials: 'include',
        headers: { 'Accept': 'application/json', 'X-CSRF-Token': data.csrf, 'X-Requested-With': 'XMLHttpRequest' }
      });
    }).then(function (res) {
      if (!res.ok) throw new Error('forum unbookmark ' + res.status);
    });
  }

  function libEscape(event) {
    if (event.key === 'Escape') libClose();
  }

  function libClose() {
    if (!libDrawer) return;
    document.removeEventListener('keydown', libEscape);
    libDrawer.remove();
    libDrawer = null;
    document.documentElement.classList.remove('rl-locked');
    if (libLastFocus && libLastFocus.isConnected) libLastFocus.focus();
  }

  /* ---- What the drawer lists, in groups -----------------------------------
     Redesigned on 2026-11-22, when a Topic's videos and essays became things
     a reader saves one by one: the drawer is a small library, not one long
     list. Saved Videos, Saved Essays and Followed Topics each have a group
     (then anything else saved, then paths in progress), a strip at the top
     filters to one of them, and each row carries what makes it findable at a
     glance: a video's still and runtime, an essay's reading time, the Topic
     it came from. A row links to the part itself (#video-2, #essay-1), so
     reopening it lands on that video or essay. */
  var libFilter = 'all';

  var LIB_GROUPS = [
    // Topics first, then Videos, Essays and Threads (owner, 2026-11-28).
    { id: 'topic', title: 'Followed Topics', tab: 'Topics', icon: 'topic', test: function (item, relation) { return relation === 'following'; },
      hint: 'Topics you want more of. Once you have an account these decide what the newsletter sends you.' },
    { id: 'video', title: 'Saved Videos', tab: 'Videos', icon: 'video', test: function (item, relation) { return relation === 'saved' && item.kind === 'video'; } },
    { id: 'essay', title: 'Saved Essays', tab: 'Essays', icon: 'magazine', test: function (item, relation) { return relation === 'saved' && item.kind === 'essay'; } },
    { id: 'thread', title: 'Saved Threads', tab: 'Threads', icon: 'discussion', test: function (item, relation) { return relation === 'forum'; } },
    { id: 'other', title: 'Also Saved', tab: 'Other', icon: 'library', test: function (item, relation) { return relation === 'saved' && item.kind !== 'video' && item.kind !== 'essay'; } },
  ];
  var LIB_OTHER_ICON = { topic: 'topic', article: 'magazine', dossier: 'magazine', path: 'path', lab: 'lab' };

  /* The drawer's marks, carried here too (2026-11-26): most public pages do
     not load gravitas-icons.js, which left every row with the bookmark
     fallback, and the Forum's copy of this drawer has to show the same marks
     (discourse/theme/.../account-tools.gjs, RL_ICONS). Same source, copied. */
  var LIB_GLYPHS = {"video":"<svg class=\"rl-glyph\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-linecap=\"round\" stroke-linejoin=\"round\" shape-rendering=\"geometricPrecision\"><g stroke-width=\"1.7\"><rect x=\"2.6\" y=\"3\" width=\"18.8\" height=\"13.8\" rx=\"3.2\"/><path d=\"M10.4 7.4v5l4.3-2.5z\"/><path d=\"M2.6 20.6h4.8\"/><path d=\"M11.2 20.6h10.2\"/><circle cx=\"9.3\" cy=\"20.6\" r=\"1.55\" fill=\"currentColor\" stroke=\"none\"/></g></svg>","magazine":"<svg class=\"rl-glyph\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-linecap=\"round\" stroke-linejoin=\"round\" shape-rendering=\"geometricPrecision\"><g transform=\"translate(1.971 3.385) scale(1.17763)\" stroke-width=\"1.444\"><path d=\"M8.35,2.33c2-1.3,4.5-1.8,7.6-1.5l-.11.58c-.73,3.91-.7,7.93.11,11.82h0c-3.1-.3-5.6.2-7.6,1.5\"/><path d=\"M8.35,2.33v9.24\"/><path d=\"M8.35,14.73c-2-1.3-4.5-1.8-7.6-1.5h0c.81-3.9.84-7.91.11-11.82l-.11-.58c1.98-.19,3.72-.06,5.23.41\"/><path d=\"M10.38,5.74h3.1\"/><path d=\"M10.38,8.74h2.2\"/><circle cx=\"4.85\" cy=\"7.24\" r=\"1.316\" fill=\"currentColor\" stroke=\"none\"/></g></svg>","topic":"<svg class=\"rl-glyph\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-linecap=\"round\" stroke-linejoin=\"round\" shape-rendering=\"geometricPrecision\"><g transform=\"translate(2.282 2.283) scale(1.0407)\" stroke-width=\"1.634\"><rect x=\".75\" y=\".75\" width=\"17.2\" height=\"17.2\" rx=\"3.4\" ry=\"3.4\"/><path d=\"M.85,7.95c3.5,1.5,6,2.3,8.5,2.3s5-.8,8.5-2.3\"/><path d=\"M7.95.85c1.5,3.5,2.3,6,2.3,8.5s-.8,5-2.3,8.5\"/></g></svg>","discussion":"<svg class=\"rl-glyph\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-linecap=\"round\" stroke-linejoin=\"round\" shape-rendering=\"geometricPrecision\"><g transform=\"translate(0.446 0.882) scale(0.952128)\" stroke-width=\"1.785\"><path d=\"M4.6 3.2h9.8a2 2 0 0 1 2 2v6.4a2 2 0 0 1-2 2H9.2l-3.8 3.2v-3.2h-.8a2 2 0 0 1-2-2V5.2a2 2 0 0 1 2-2z\"/><path d=\"M19.4 9.2h-.2M19.4 9.2a2 2 0 0 1 2 2v5.6a2 2 0 0 1-2 2h-.6v3l-3.6-3h-3.4a2 2 0 0 1-2-2v-.6\"/><circle cx=\"9.6\" cy=\"8.4\" r=\"1.628\" fill=\"currentColor\" stroke=\"none\"/></g></svg>","library":"<svg class=\"rl-glyph\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-linecap=\"round\" stroke-linejoin=\"round\" shape-rendering=\"geometricPrecision\"><g transform=\"translate(1.926 1.225) scale(0.844738)\" stroke-width=\"2.012\"><rect x=\"2.4\" y=\"3.2\" width=\"6.8\" height=\"17.6\" rx=\"1.8\"/><rect x=\"11\" y=\"6.4\" width=\"4\" height=\"14.4\" rx=\"1.4\"/><path d=\"M16.40 19.82 20.07 20.80 23.59 7.66 19.92 6.68z\"/><circle cx=\"5.8\" cy=\"8.2\" r=\"1.835\" fill=\"currentColor\" stroke=\"none\"/></g></svg>","path":"<svg class=\"rl-glyph\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-linecap=\"round\" stroke-linejoin=\"round\" shape-rendering=\"geometricPrecision\"><g transform=\"translate(2.353 2.45) scale(0.962366)\" stroke-width=\"1.766\"><path d=\"M4.45,17.15c3-.8,3.2-5.8,5.6-7.2\"/><path d=\"M10.05,9.95c2.4-1.4,2.6-6.4,5.6-7.2\"/><circle cx=\"2.35\" cy=\"17.55\" r=\"1.6\"/><circle cx=\"17.75\" cy=\"2.35\" r=\"1.6\"/><circle cx=\"10.05\" cy=\"9.95\" r=\"1.611\" fill=\"currentColor\" stroke=\"none\"/></g></svg>","lab":"<svg class=\"rl-glyph\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-linecap=\"round\" stroke-linejoin=\"round\" shape-rendering=\"geometricPrecision\"><g transform=\"translate(4.844 0.9) scale(0.972826)\" stroke-width=\"1.747\"><path d=\"M4.7.75h5.2\"/><path d=\"M5.9.75c0,8.29.39,6.94-4.03,13.95l-.79,1.25c-.89,1.41.12,3.2,1.8,3.2h9.04c1.68,0,2.69-1.79,1.8-3.2l-.79-1.25c-4.42-7.01-4.03-5.66-4.03-13.95\"/><circle cx=\"7.3\" cy=\"14.8\" r=\"1.593\" fill=\"currentColor\" stroke=\"none\"/></g></svg>"};
  function libGlyph(name) {
    var icons = window.GravitasIcons;
    var drawn = icons && icons.icon ? icons.icon(name, 'rl-glyph') : '';
    return drawn || LIB_GLYPHS[name] || LIB_ICON_SAVE;
  }

  function libGroup(group, count) {
    var section = document.createElement('section');
    section.className = 'rl-group';
    section.dataset.rlGroup = group.id;
    var head = document.createElement('div');
    head.className = 'rl-group__head';
    var heading = document.createElement('h3');
    heading.textContent = group.title;
    var n = document.createElement('span');
    n.className = 'rl-group__n g-nums';
    n.textContent = String(count);
    head.append(heading, n);
    section.append(head);
    if (group.hint) {
      var note = document.createElement('p');
      note.className = 'rl-group__hint';
      note.textContent = group.hint;
      section.append(note);
    }
    return section;
  }

  function libRow(item, relation, group) {
    var row = document.createElement('div');
    row.className = 'rl-row rl-row--' + group.id;

    var link = document.createElement('a');
    link.className = 'rl-row__link';
    link.href = item.url || '/' + item.item_key + '.html';
    /* Opening a saved part on the page it is already on: the page follows
       the address, so only the drawer has to get out of the way. */
    link.addEventListener('click', function () { libClose(); });

    var meta = item.meta || {};
    var art = document.createElement('span');
    art.className = 'rl-row__art';
    if (group.id === 'video' && meta.poster) {
      var img = new Image();
      img.src = meta.poster;
      img.alt = '';
      img.loading = 'lazy';
      art.classList.add('has-still');
      art.append(img);
      if (meta.detail) art.append(Object.assign(document.createElement('small'), { className: 'g-nums', textContent: meta.detail }));
    } else {
      art.innerHTML = libGlyph(group.id === 'other' ? LIB_OTHER_ICON[item.kind] || 'library' : group.icon);
    }
    link.append(art);

    var text = document.createElement('span');
    text.className = 'rl-row__text';
    text.append(Object.assign(document.createElement('strong'), { textContent: item.title }));
    var bits = [];
    if (group.id === 'other') bits.push(LIB_KIND_LABEL[item.kind] || item.kind);
    if (meta.topic && meta.topic !== item.title) bits.push(meta.topic);
    if (meta.detail && !(group.id === 'video' && meta.poster)) bits.push(meta.detail);
    if (bits.length) text.append(Object.assign(document.createElement('small'), { textContent: bits.join(' · ') }));
    link.append(text);
    row.append(link);

    if (relation === 'forum') {
      // A thread's bookmark lives on the Forum: removed there, with the
      // Forum's own session and CSRF token (Discourse allows this origin).
      var unbookmark = libButton('rl-row__drop', LIB_ICON_CLOSE, 'Remove ' + item.title + ' from saved');
      unbookmark.addEventListener('click', function () {
        unbookmark.disabled = true;
        forumUnbookmark(item.bookmark_id).then(function () {
          forumSaved.items = forumSaved.items.filter(function (x) { return x !== item; });
          libPaintDrawer();
        }).catch(function () {
          unbookmark.disabled = false;
          libRemoveFailed = true;
          libPaintDrawer();
        });
      });
      row.append(unbookmark);
      return row;
    }
    var drop = libButton('rl-row__drop', LIB_ICON_CLOSE,
      relation === 'following' ? 'Stop following ' + item.title : 'Remove ' + item.title + ' from saved');
    drop.addEventListener('click', function () {
      libToggle(item, relation).catch(function () {});
    });
    row.append(drop);
    return row;
  }

  function libPathRow(key, path) {
    var row = document.createElement('div');
    row.className = 'rl-row rl-row--path';

    var link = document.createElement('a');
    link.className = 'rl-row__link';
    link.href = path.url || '/' + key + '.html';
    var art = document.createElement('span');
    art.className = 'rl-row__art';
    art.innerHTML = libGlyph('path');
    link.append(art);
    var text = document.createElement('span');
    text.className = 'rl-row__text';
    text.append(Object.assign(document.createElement('strong'), { textContent: path.title || key }));
    text.append(Object.assign(document.createElement('small'),
      { textContent: path.done.length + ' of ' + (path.total || '?') + ' steps · ' + libPathPercent(key) + '%' }));
    var meter = document.createElement('div');
    meter.className = 'rl-meter';
    var fill = document.createElement('i');
    fill.style.width = Math.max(2, libPathPercent(key)) + '%';
    meter.append(fill);
    text.append(meter);
    link.append(text);
    row.append(link);
    return row;
  }

  function libPaintDrawer() {
    if (!libDrawer) return;
    var body = libDrawer.querySelector('.rl-drawer__body');
    var foot = libDrawer.querySelector('.rl-drawer__foot');
    body.innerHTML = '';
    foot.innerHTML = '';

    var entries = [];
    ['saved', 'following'].forEach(function (relation) {
      Object.keys(lib[relation]).forEach(function (key) { entries.push({ item: lib[relation][key], relation: relation }); });
    });
    // The drawer can open before the session answer lands (/#saved from the
    // Forum); the threads are asked for once it does.
    if (libAuthed && FORUM_ORIGIN && forumSaved.state === 'idle') forumSavedLoad();
    if (libAuthed && (forumSaved.state === 'ready' || forumSaved.state === 'loading')) {
      // During a reload the last answer stays on screen; on the first load
      // there is none yet and the empty state below waits for it.
      forumSaved.items.forEach(function (item) { entries.push({ item: item, relation: 'forum' }); });
    }
    var paths = Object.keys(lib.paths).filter(function (key) {
      return lib.paths[key].done.length;
    });
    if (libRemoveFailed) {
      libRemoveFailed = false;
      var removeNote = document.createElement('p');
      removeNote.className = 'rl-alert';
      removeNote.textContent = 'That item could not be removed. Try again in a moment.';
      body.append(removeNote);
    }
    if (libAuthed && FORUM_ORIGIN && forumSaved.state === 'ready' && forumSaved.signedOut) {
      // Signed in here but not on the Forum: its threads cannot be read
      // until it is, which one click through our own sign-in does.
      var signInNote = document.createElement('p');
      signInNote.className = 'rl-group__hint';
      signInNote.innerHTML = 'Threads you bookmark in the Forum show here once you are signed in there. <a href="/api/forum/resume/">Enter Forum</a>.';
      body.append(signInNote);
    }
    if (libAuthed && FORUM_ORIGIN && forumSaved.state === 'failed') {
      var forumNote = document.createElement('p');
      forumNote.className = 'rl-group__hint';
      forumNote.innerHTML = 'Threads you bookmarked in the Forum could not be loaded here. <a href="' + forumLink('/my/activity/bookmarks') + '">Open in Forum</a>.';
      body.append(forumNote);
    }

    if (libOffline) {
      var warning = document.createElement('p');
      warning.className = 'rl-alert';
      warning.textContent = 'Your last change is kept on this device — the server did not answer. ' +
        'It will be sent again next time you open a page.';
      body.append(warning);
    }

    if (!entries.length && !paths.length && libAuthed && FORUM_ORIGIN && forumSaved.state === 'loading') {
      var waiting = document.createElement('p');
      waiting.className = 'rl-group__hint';
      waiting.textContent = 'Loading…';
      body.append(waiting);
      return;
    }

    if (!entries.length && !paths.length) {
      libFilter = 'all';
      var blank = document.createElement('div');
      blank.className = 'rl-blank';
      blank.innerHTML =
        '<span class="rl-blank__art">' + ACCOUNT_ICONS.saved + '</span>' +
        '<p><b>Nothing saved yet.</b></p>' +
        (libAuthed
          // A member has an account; the guest line about not needing one
          // read as if they were signed out (2026-11-26).
          ? '<p>Save a video or an essay from any Topic, follow a Topic, or bookmark a thread in the Forum, and it lands here with a link straight back to it.</p>'
          : '<p>Save a video or an essay from any Topic, or follow a Topic, and it lands here with a link straight back to it. ' +
            'No account needed to start. One only matters when you want them on another device.</p>');
      body.append(blank);
      return;
    }

    var filled = LIB_GROUPS.map(function (group) {
      var items = entries.filter(function (e) { return group.test(e.item, e.relation); });
      items.sort(function (a, b) { return libNewestFirst(a.item, b.item); });
      return { group: group, items: items };
    }).filter(function (g) { return g.items.length; });
    if (paths.length) filled.push({ group: { id: 'path', title: 'Paths in Progress', tab: 'Paths', icon: 'path' }, items: paths });
    if (!filled.some(function (g) { return g.group.id === libFilter; })) libFilter = 'all';

    /* The strip, only when there is more than one kind of thing to choose. */
    if (filled.length > 1) {
      var strip = document.createElement('div');
      strip.className = 'rl-filter';
      strip.setAttribute('role', 'group');
      strip.setAttribute('aria-label', 'Show');
      [{ id: 'all', tab: 'All', n: entries.length + paths.length }].concat(filled.map(function (g) {
        return { id: g.group.id, tab: g.group.tab, n: g.items.length };
      })).forEach(function (tab) {
        var b = document.createElement('button');
        b.type = 'button';
        b.className = 'rl-filter__b';
        b.setAttribute('aria-pressed', String(libFilter === tab.id));
        b.innerHTML = '<span></span><b class="g-nums"></b>';
        b.querySelector('span').textContent = tab.tab;
        b.querySelector('b').textContent = String(tab.n);
        b.addEventListener('click', function () {
          libFilter = tab.id;
          libPaintDrawer();
          var again = libDrawer && libDrawer.querySelector('.rl-filter__b[aria-pressed="true"]');
          if (again) again.focus();
        });
        strip.append(b);
      });
      body.append(strip);
    }

    filled.forEach(function (g) {
      if (libFilter !== 'all' && libFilter !== g.group.id) return;
      var section = libGroup(g.group, g.items.length);
      var list = document.createElement('div');
      list.className = 'rl-group__list';
      g.items.forEach(function (entry) {
        list.append(g.group.id === 'path' ? libPathRow(entry, lib.paths[entry]) : libRow(entry.item, entry.relation, g.group));
      });
      section.append(list);
      body.append(section);
    });

    if (!libAuthKnown) return;

    if (libAuthed) {
      // No way into the workspace from here while it is off the public site
      // (2026-11-17); the saved list is the whole of the drawer.
      var kept = document.createElement('p');
      kept.className = 'rl-foot__note';
      kept.textContent = 'Saved to your account. It follows you to any device you sign in on.';
      foot.append(kept);
      return;
    }

    var join = document.createElement('a');
    join.className = 'g-btn g-btn--primary g-btn--sm rl-cta';
    join.href = '/signup';
    join.textContent = 'Create an account to keep these';
    foot.append(join);

    var signIn = document.createElement('p');
    signIn.className = 'rl-foot__note';
    signIn.innerHTML = 'Everything above is stored in this browser only. Clearing site data loses it. ' +
      'Making an account moves the lot across as it is. ' +
      '<a href="/login">Already have one?</a>';
    foot.append(signIn);
  }

  function libNewestFirst(a, b) {
    return String(b.saved_at || '').localeCompare(String(a.saved_at || ''));
  }

  /* ==========================================================================
     THE HANDOVER
     Called from the sign-up and sign-in handlers above, and again on any page
     load that finds an existing session. Resolves to true when there was a
     guest pile to move, which is what decides whether a fresh account opens
     on its library or on the workspace it would normally land in.
     ========================================================================== */
  function adoptReaderLibrary() {
    libAuthed = true;
    libAuthKnown = true;
    /* Only a guest's pile is handed over (fixed 2026-11-28). A signed-in
       reader's local copy is a cache of the server, and sending it back on
       every page load re-saved anything removed elsewhere since - on another
       device, or in the Forum's copy of the drawer - so a removal never stuck.
       The cache is sent again only when a change made here failed to reach
       the server (LIB_PENDING), which is the one case it holds news. */
    if (libFromMirror && !libPendingGet()) {
      return libLoad().then(function () { return false; });
    }
    var saved = Object.keys(lib.saved).map(function (key) { return lib.saved[key]; });
    var following = Object.keys(lib.following).map(function (key) { return lib.following[key]; });
    var paths = Object.keys(lib.paths).filter(function (key) { return lib.paths[key].done.length; });

    if (!saved.length && !following.length && !paths.length) {
      return libLoad().then(function () { return false; });
    }

    var body = Object.assign(
      libEnvelope('saved', saved),
      libEnvelope('following', following),
    );
    body.paths = paths.map(function (key) {
      var path = lib.paths[key];
      return {
        item_key: key, done: path.done, total: path.total,
        title: path.title, url: path.url,
      };
    });

    return libSend('POST', body).then(function () { return true; })
      .catch(function () {
        // The pile stays local and the next page load tries again. Nothing is
        // lost, and the reader is not told about a failure they cannot act on
        // in the middle of signing in.
        return false;
      });
  }

  /* Signing out has to empty the drawer.

     The mirror is a signed-in reader's cache, so on a shared machine it would
     otherwise keep showing the previous account's saved titles to whoever
     browses next — and their first save would fold those titles into a fresh
     guest pile, which the next sign-in would hand to the wrong account. So an
     authenticated-as-nobody answer drops the mirror and falls back to whatever
     guest pile this browser has of its own. */
  function readerSignedOut() {
    setAccountLink(false);
    libAuthed = false;
    libAuthKnown = true;
    libMemberReady = false;
    var mirror = false;
    try { mirror = !!localStorage.getItem(LIB_MIRROR); } catch (err) {}
    if (mirror) {
      try { localStorage.removeItem(LIB_MIRROR); } catch (err) {}
      lib = libRead();
    }
    // Always repaint: even with no mirror to drop, this is the moment the
    // guest wording is allowed on screen for the first time.
    libPaint();
    libMountAuthNote();
  }

  /* The workspace Library screen rewrites the mirror after it stamps rows as
     seen. A public page still open in another tab hears that here and drops
     its badge without waiting for its next load. Only the mirror, and only
     for a signed-in reader: a guest pile is this tab's own business. */
  window.addEventListener('storage', function (event) {
    if (event.key !== LIB_MIRROR || !libAuthed) return;
    lib = libRead();
    libPaint();
  });

  function libLoad() {
    return fetch(LIB_API, {
      cache: 'no-store',
      credentials: 'same-origin',
      headers: { 'Accept': 'application/json' },
    }).then(function (res) {
      if (!res.ok) throw new Error('library_' + res.status);
      return res.json();
    }).then(function (data) {
      libOffline = false;
      libAdopt(data);
    }).catch(function () {
      libOffline = true;
      libPaint();
    });
  }

  /* The account page, arrived at from the drawer's call to action. A reader
     who came here to keep six things should be told that those six things are
     what they are about to keep — the sidebar sells a research workspace,
     which is the right pitch for everyone except the person already holding a
     basket. Only the note is rewritten, never the form or the copy around it,
     and only while there is something in the basket to name. */
  function libMountAuthNote() {
    var note = document.querySelector('.auth__note[data-form-note]');
    if (!note || !libAuthKnown || libAuthed) return;
    var count = libCount();
    var paths = Object.keys(lib.paths).filter(function (key) { return lib.paths[key].done.length; }).length;
    if (!count && !paths) return;

    var parts = [];
    if (count) parts.push(count + ' saved ' + (count === 1 ? 'item' : 'items'));
    if (paths) parts.push(paths + ' learning ' + (paths === 1 ? 'path' : 'paths'));
    note.textContent = parts.join(' and ') +
      ' kept in this browser will move into your account the moment it exists.';
  }

  function libMount() {
    libMountTrigger();
    libMountCards();
    libMountPage();
    libMountSlots();
    libMountSteps();
    libMountAuthNote();
    libPaint();
  }

  libMount();

  /* /#saved opens the drawer (2026-11-26). The Forum's saved mark sends a
     visitor here: a visitor's pile lives in this origin's storage, which the
     Forum cannot read. The hash is cleared so a reload does not reopen it. */
  if (location.hash === '#saved') {
    history.replaceState(null, '', location.pathname + location.search);
    libOpen();
  }

  /* Half this site draws itself after the first paint, so mounting once is
     not enough. cms-live.js swaps the card lists on the index pages, and
     topic-live.js replaces the entire topic page — heading, tags and all —
     with what the API returned, which takes the save bar with it. Nothing is
     wrong with that; it just means the controls have to be re-mounted rather
     than mounted, and every mount function below is written to be idempotent
     so re-running them costs a few selector lookups and changes nothing when
     there is nothing to do. */
  if (window.MutationObserver) {
    /* Guarded and deferred on purpose. Mounting a control is itself a DOM
       change, so an observer that reacted to its own work would never
       settle; the flag collapses a burst into one pass, and because every
       mount here is idempotent the pass after that one finds nothing to do
       and the cascade stops. The drawer is deliberately not repainted from
       here — that would put an unbounded loop back. */
    var libScanning = false;
    var libWatcher = new MutationObserver(function () {
      if (libScanning) return;
      libScanning = true;
      requestAnimationFrame(function () {
        libScanning = false;
        libMountCards();
        libMountPage();
        libMountSlots();
        libMountSteps();
      });
    });
    libWatcher.observe(document.body, { childList: true, subtree: true });
  }

})();
