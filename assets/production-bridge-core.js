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

  function markAccount(email) {
    setAccountLink(true);
    var note = document.querySelector('.auth__note[data-form-note]');
    if (note && email) note.textContent = 'Signed in as ' + email + '.';
    showSignOut(note);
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
        if (document.getElementById('p-in')) location.hash = 'in';
        location.reload();
      })
      .catch(function () { button.disabled = false; button.removeAttribute('aria-busy'); if (label) label.textContent = original; });
  });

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
        markAccount(data.user && data.user.email);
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

  fetch('/api/auth/me/', {
    credentials: 'same-origin',
    headers: { 'Accept': 'application/json' }
  }).then(function (res) {
    return res.ok ? res.json() : null;
  }).then(function (data) {
    if (data && data.authenticated) {
      markAccount(data.user && data.user.email);
      // A member on the create-account tab has nothing to do there, and is
      // usually one who pressed Workspace before this answer re-pointed it.
      // Sent on to the Forum, as a sign-in would be. The reset and
      // sign-in tabs are left alone: those are reached on purpose.
      var signupPanel = document.getElementById('p-up');
      var onSignup = signupPanel && !signupPanel.hidden && !resetUid && !params.get('email_verified');
      // Any page load is a chance to finish a handover that failed earlier, and
      // for a reader who signed in on another tab it is the only chance.
      adoptReaderLibrary().then(function (adopted) {
        if (onSignup) location.replace(FORUM_HOME);
        else libPaint();
      }).catch(function () {
        if (onSignup) location.replace(FORUM_HOME);
      });
    } else {
      if (data && data.core_login && location.pathname === "/login" && !params.has("local") && !resetUid && !params.has("email_verified")) {
        location.replace("/api/auth/core/start/");
        return;
      }
      readerSignedOut();
    }
    // A failed request is left alone deliberately: it cannot tell a signed-out
    // reader from a dropped connection, and discarding the cache on a flaky
    // network would be the worse of the two mistakes.
  }).catch(function () {
    /* The wording is still owed an answer. A browser that has never held a
       signed-in mirror has never had an account on it, so the guest note is
       safe to show; one that has could belong to a signed-in reader on a bad
       connection, and there the note stays blank rather than guess wrong.
       `libAuthed` is untouched either way — nothing is written to a session
       we have not confirmed. */
    var mirror = false;
    try { mirror = !!localStorage.getItem(LIB_MIRROR); } catch (err) {}
    if (mirror) return;
    libAuthKnown = true;
    libPaint();
    libMountAuthNote();
  });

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
      libAdopt(data);
      return data;
    }).catch(function (err) {
      libOffline = true;
      libPaint();
      throw err;
    });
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
  var LIB_ICON_FOLLOW = '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="8.25"/><path d="M12 7.75v4.35l3 1.8"/></svg>';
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

    libTrigger = libButton('rl-trigger', LIB_ICON_SAVE, 'Saved items');
    libTrigger.append(document.createElement('b'));
    libTrigger.addEventListener('click', libOpen);

    var toggle = actions.querySelector('.theme-toggle');
    if (toggle) actions.insertBefore(libTrigger, toggle);
    else actions.append(libTrigger);
    libPaintTrigger();
  }

  function libPaintTrigger() {
    if (!libTrigger) return;
    var total = libCount();
    var count = libUnseenCount();
    var badge = libTrigger.querySelector('b');
    badge.textContent = count > 99 ? '99+' : String(count);
    libTrigger.dataset.rlEmpty = count ? 'false' : 'true';
    var label = !total ? 'Saved items — nothing kept yet'
      : !libTracksSeen() ? 'Saved items (' + total + ')'
      : count ? 'Saved items (' + count + ' new of ' + total + ')'
      : 'Saved items (' + total + ')';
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
    { id: 'video', title: 'Saved Videos', tab: 'Videos', icon: 'video', test: function (item, relation) { return relation === 'saved' && item.kind === 'video'; } },
    { id: 'essay', title: 'Saved Essays', tab: 'Essays', icon: 'magazine', test: function (item, relation) { return relation === 'saved' && item.kind === 'essay'; } },
    { id: 'topic', title: 'Followed Topics', tab: 'Topics', icon: 'topic', test: function (item, relation) { return relation === 'following'; },
      hint: 'Topics you want more of. Once you have an account these decide what the newsletter sends you.' },
    { id: 'other', title: 'Also Saved', tab: 'Other', icon: 'library', test: function (item, relation) { return relation === 'saved' && item.kind !== 'video' && item.kind !== 'essay'; } },
  ];
  var LIB_OTHER_ICON = { topic: 'topic', article: 'magazine', dossier: 'magazine', path: 'path', lab: 'lab' };

  function libGlyph(name) {
    var icons = window.GravitasIcons;
    return icons && icons.icon ? icons.icon(name, 'rl-glyph') : LIB_ICON_SAVE;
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
    var paths = Object.keys(lib.paths).filter(function (key) {
      return lib.paths[key].done.length;
    });

    if (libOffline) {
      var warning = document.createElement('p');
      warning.className = 'rl-alert';
      warning.textContent = 'Your last change is kept on this device — the server did not answer. ' +
        'It will be sent again next time you open a page.';
      body.append(warning);
    }

    if (!entries.length && !paths.length) {
      libFilter = 'all';
      var blank = document.createElement('div');
      blank.className = 'rl-blank';
      blank.innerHTML =
        '<span class="rl-blank__art">' + LIB_ICON_SAVE + '</span>' +
        '<p><b>Nothing saved yet.</b></p>' +
        '<p>Save a video or an essay from any Topic, or follow a Topic, and it lands here with a link straight back to it. ' +
        'No account needed to start. One only matters when you want them on another device.</p>';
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
