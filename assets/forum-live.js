(globalThis.GQPages?.define || ((name, mount) => mount()))('forum-live', function (pageLife) {
  const { fetch, MutationObserver } = pageLife || globalThis;
  const listen = pageLife?.listen || ((target, ...args) => target.addEventListener(...args));
/* Public conversations are anonymous Discourse reads through Django. We never
   copy the redesign's fixtures or make a local vote look persisted. Reading
   private rooms and every write use Discourse's own authenticated application.
   Render only the changing feed: controls, focus and drafts survive refreshes.

   Three things here are presentation, not data, and each answers a fault on
   the first live page. A Discourse title can carry an emoji shortcode
   (":wave:"), which Discourse draws as a picture and a plain feed prints as
   punctuation, so shortcodes are dropped from titles. Official threads are
   posted by Discourse's "system" account, which has no picture and read as a
   member called SY; it is shown as GraviQuest with the site's own mark. And a
   room named "AI in Research" is drawn the way the design's room
   pill was, a mono number before the name, with rooms that hold no public
   thread left out of the row, since choosing one shows an empty list. */
(function () {
  'use strict';
  var configJob;
  function json(url, signal) {
    return fetch(url, {credentials: 'same-origin', cache: 'no-store', signal: signal})
      .then(function (r) { if (!r.ok) throw new Error('unavailable'); return r.json(); });
  }
  function config() {
    if (!configJob) configJob = json('/api/forum/config/');
    return configJob;
  }
  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }
  function link(text, href, cls) {
    var node = el('a', cls, text); node.href = href; return node;
  }
  function forumURL(value) {
    var parsed = new URL(value, location.href);
    if (parsed.protocol !== 'https:' || (location.hostname === 'staging.graviquest.com' && parsed.origin !== 'https://forum-staging.graviquest.com')) throw new Error('unsafe_url');
    return parsed.href;
  }
  function count(value) { return Number.isInteger(value) && value >= 0 ? String(value) : '—'; }
  function title(value) { return String(value || '').replace(/:[a-z0-9_+-]+:/g, '').replace(/\s{2,}/g, ' ').trim(); }
  function official(p) { return p && p.username === 'system'; }
  function nameOf(p) { return official(p) ? 'GraviQuest' : (p.name || p.username); }
  function tableRow(t) {
    var li = el('li'), a = link('', forumURL(t.url), 'fm-row');
    var main = el('span', 'fm-row__main');
    main.append(el('span', 'fm-room', t.category), el('span', 'fm-row__title', title(t.title)));
    if (t.tags && t.tags.length) {
      var tags = el('span', 'fm-row__tags');
      t.tags.forEach(function (tag) { tags.append(el('span', 'g-tag', tag)); }); main.append(tags);
    }
    var who = el('span', 'fm-c-who'), people = el('span', 'fm-who');
    (t.participants || []).forEach(function (p) {
      var avatar;
      if (official(p) || p.avatar_url) {
        avatar = el('img', 'avatar fm-av'); avatar.src = official(p) ? '/assets/favicon.svg' : forumURL(p.avatar_url);
        avatar.alt = ''; avatar.width = 28; avatar.height = 28; avatar.loading = 'lazy';
        avatar.addEventListener('error', function () { avatar.replaceWith(initials(p)); }, {once:true});
      } else avatar = initials(p);
      avatar.title = nameOf(p); people.append(avatar);
    });
    who.append(people);
    if (people.children.length) who.append(el('span', 'g-visually-hidden', (t.participants || []).map(nameOf).join(', ')));
    var replies = el('span', 'fm-c-n', count(t.reply_count)), views = el('span', 'fm-c-n fm-c-views', count(t.view_count));
    replies.append(el('span', 'g-visually-hidden', ' replies')); views.append(el('span', 'g-visually-hidden', ' views'));
    var activity = el('time', 'fm-c-n fm-c-age', '—'), date = new Date(t.last_posted_at || 'invalid');
    if (!Number.isNaN(date.getTime())) {
      var minutes = Math.max(0, Math.floor((Date.now() - date.getTime()) / 60000));
      activity.textContent = minutes < 60 ? minutes + 'm' : minutes < 1440 ? Math.floor(minutes / 60) + 'h' : minutes < 365 * 1440 ? Math.floor(minutes / 1440) + 'd' : Math.floor(minutes / (365 * 1440)) + 'y';
      activity.dateTime = date.toISOString(); activity.title = 'Last activity ' + date.toLocaleString();
      activity.append(el('span', 'g-visually-hidden', ' since last activity'));
    }
    a.append(main, who, replies, views, activity); li.append(a); return li;
  }
  function initials(p) {
    var avatar = el('span', 'avatar fm-av', Array.from(p.name || p.username || '?').slice(0, 2).join('').toUpperCase());
    avatar.title = nameOf(p); return avatar;
  }
  function row(t, layout) {
    if (layout === 'table') return tableRow(t);
    var li = el('li', 'rd-thread');
    var likes = el('div', 'gq-likes');
    likes.append(el('span', '', '♡'), el('span', '', count(t.like_count)));
    likes.setAttribute('aria-label', count(t.like_count) + ' likes');
    var body = el('div', 'rd-thread__main'), tags = el('div', 'rd-thread__top');
    tags.append(el('span', 'rd-tag', t.category));
    (t.tags || []).forEach(function (tag) { tags.append(el('span', 'rd-tag', tag)); });
    var heading = el('h3'); heading.append(link(title(t.title), forumURL(t.url)));
    body.append(tags, heading);
    if (t.excerpt) body.append(el('p', '', t.excerpt));
    var foot = el('div', 'rd-thread__foot', count(t.reply_count) + (t.reply_count === 1 ? ' reply' : ' replies'));
    if (t.last_posted_at) {
      var date = new Date(t.last_posted_at);
      if (!Number.isNaN(date.getTime())) {
        var time = el('time', '', date.toLocaleDateString(undefined, {day:'numeric', month:'short'}));
        time.dateTime = date.toISOString(); foot.append(time);
      }
    }
    body.append(foot); li.append(likes, body); return li;
  }
  function failure(host, retry, message) {
    host.replaceChildren(el('p', 'g-muted', message || 'The Forum is temporarily unavailable. Your work has been kept.'));
    if (retry) {
      var button = el('button', 'g-btn g-btn--secondary g-btn--sm', 'Try again');
      button.type = 'button'; button.addEventListener('click', retry); host.append(button);
    }
  }
  function feed() {
    var host = document.querySelector('[data-forum-feed]'); if (!host) return;
    var rooms = document.getElementById('rd-rooms'), status = document.querySelector('[data-forum-status]');
    var more = document.querySelector('[data-forum-more]'), search = document.querySelector('[data-forum-search]'), counter = document.querySelector('[data-forum-count]');
    var layout = host.dataset.forumLayout;
    var page = 0, category = 0, sort = 'latest', controller, requestId = 0, categories, failedPage = false, roomSignature = '';
    var args = new URLSearchParams(location.search), roomAliases = {open:'open-question', t1:'ai-in-research', t01:'ai-in-research', t3:'discovery', t03:'discovery', fix:'corrections', next:'propose-a-topic', lab:'lab-results', hi:'introductions'};
    var requestedRoom = roomAliases[args.get('room')] || args.get('room');
    function drawRooms() {
      var signature = JSON.stringify(categories);
      if (roomSignature === signature && rooms.querySelector('button')) {
        rooms.querySelectorAll('[data-category-id]').forEach(function (button) {
          button.setAttribute('aria-pressed', String(Number(button.dataset.categoryId) === category));
        });
        return;
      }
      roomSignature = signature;
      rooms.replaceChildren();
      if (layout !== 'table') rooms.append(el('h2', '', 'Rooms'));
      [{id:0, name:layout === 'table' ? 'All' : 'All rooms'}].concat(categories).forEach(function (c) {
        var numbered = layout === 'table' && /^Topic\s+(\d+)\s+\S\s+(.+)$/.exec(c.name);
        var b = el('button', layout === 'table' ? 'chip fm-step' : 'rd-room', numbered ? '' : c.name); b.type = 'button';
        if (numbered) { b.append(el('span', '', numbered[1]), numbered[2]); b.setAttribute('aria-label', c.name); }
        b.dataset.categoryId = c.id;
        b.setAttribute('aria-pressed', String(category === c.id));
        if (c.parent_category_id) b.classList.add('gq-subroom');
        b.addEventListener('click', function () { category = c.id; page = 0; drawRooms(); load(false); });
        rooms.append(b);
      });
    }
    function load(append) {
      failedPage = false;
      if (controller) controller.abort(); controller = new AbortController();
      var id = ++requestId; status.replaceChildren(el('p', 'g-muted', 'Loading discussions…'));
      more.disabled = true; host.setAttribute('aria-busy', 'true');
      json('/api/forum/feed/?' + new URLSearchParams({sort:sort, category:category, page:page}), controller.signal)
        .then(function (data) {
          if (id !== requestId) return;
          categories = data.categories || [];
          var order = ['open-question','ai-in-research','discovery','corrections','propose-a-topic','lab-results','introductions'];
          categories.sort(function (a,b) {
            var ai = order.indexOf(a.slug), bi = order.indexOf(b.slug);
            return (ai < 0 ? order.length : ai) - (bi < 0 ? order.length : bi);
          });
          if (requestedRoom) {
            var match = categories.find(function (c) { return c.slug === requestedRoom; });
            requestedRoom = null;
            if (match) { category = match.id; drawRooms(); load(false); return; }
          }
          drawRooms();
          if (!append) host.replaceChildren();
          (data.topics || []).forEach(function (t) {
            if (!host.querySelector('[data-discussion-id="' + Number(t.id) + '"]')) {
              var node = row(t, layout); node.dataset.discussionId = t.id; host.append(node);
            }
          });
          status.replaceChildren();
          if (!host.children.length) status.append(el('p', 'rd-empty', 'This room is quiet so far. Why not start the first conversation?'));
          more.hidden = !data.has_more;
          if (counter) counter.textContent = host.children.length + (data.has_more ? '+' : '') + (host.children.length === 1 ? ' thread' : ' threads');
          var query = new URL(location.href); query.searchParams.delete('room');
          if (category) query.searchParams.set('category', category); else query.searchParams.delete('category');
          history.replaceState(null, '', query);
        }).catch(function (error) {
          if (error.name === 'AbortError' || id !== requestId) return;
          failedPage = true;
          failure(status, function () { load(append); }, 'Discussions could not be loaded. Try again in a moment.');
          if (!categories) failure(rooms, null, 'Rooms are unavailable.');
        }).finally(function () { if (id === requestId) { more.disabled = false; host.setAttribute('aria-busy', 'false'); } });
    }
    var initialCategory = Number(args.get('category')); if (Number.isInteger(initialCategory) && initialCategory > 0) category = initialCategory;
    document.querySelectorAll('[data-forum-sort]').forEach(function (b) {
      b.addEventListener('click', function () {
        sort = b.dataset.forumSort; page = 0;
        document.querySelectorAll('[data-forum-sort]').forEach(function (x) { x.setAttribute('aria-pressed', String(x === b)); });
        load(false);
      });
    });
    more.addEventListener('click', function () { if (!failedPage) page += 1; load(true); });
    search.addEventListener('submit', function (e) {
      e.preventDefault(); var q = search.elements.q.value.trim(); if (!q) return;
      config().then(function (c) { location.assign(forumURL(c.search_url) + '?q=' + encodeURIComponent(q)); })
        .catch(function () { configJob = null; failure(status, null, 'Search is temporarily unavailable. Your search text is still here.'); });
    });
    config().then(function (c) {
      document.querySelector('[data-forum-new]').href = forumURL(c.new_topic_url);
    }).catch(function () { configJob = null; });
    load(false);
  }
  /* Rows in the shape of the real ones while the feed loads (the Skeletons
     section of the brand book): the table row's grid with bones in its
     cells, or two lines for the plain layout. Only the first row carries
     the status line, so a screen reader hears it once. */
  function bone(cls) { return el('span', 'skel__line' + (cls ? ' skel__line--' + cls : '')); }
  function skeletonRows(layout, n) {
    var rows = [];
    for (var i = 0; i < n; i++) {
      var li = el('li', 'skel');
      if (i === 0) { li.setAttribute('role', 'status'); li.append(el('span', 'g-visually-hidden', 'Loading public discussions')); }
      if (layout === 'table') {
        var r = el('span', 'fm-row'), main = el('span', 'fm-row__main'), who = el('span', 'fm-c-who');
        main.append(bone('meta'), bone(i === 1 ? 'title' : 'mid'));
        who.append(el('span', 'skel__dot'));
        r.append(main, who);
        ['fm-c-n', 'fm-c-n fm-c-views', 'fm-c-n fm-c-age'].forEach(function (c) { var cell = el('span', c); cell.append(bone('short')); r.append(cell); });
        li.append(r);
      } else {
        li.classList.add('rd-thread'); li.append(bone('meta'), bone('title'));
      }
      rows.push(li);
    }
    return rows;
  }
  function peeks() {
    document.querySelectorAll('[data-forum-peek]').forEach(function (host) {
      function load() {
        host.replaceChildren.apply(host, skeletonRows(host.dataset.forumLayout, 3));
        json('/api/forum/feed/').then(function (data) {
          host.replaceChildren();
          (data.topics || []).slice(0, 3).forEach(function (t) { host.append(row(t, host.dataset.forumLayout)); });
          if (!host.children.length) host.append(el('li', 'rd-empty', 'The next conversation can start with you.'));
        }).catch(function () { failure(host, load, 'Recent discussions are temporarily unavailable.'); });
      }
      load();
    });
  }
  function discussions() {
    var auto = document.querySelector('[data-forum-topic-auto]');
    if (auto) {
      var slug = new URLSearchParams(location.search).get('slug') || '';
      if (/^[a-z0-9-]{1,180}$/.test(slug)) auto.dataset.forumDiscussion = slug;
      else auto.textContent = 'Open a published Topic to find its conversation.';
    }
    document.querySelectorAll('[data-forum-discussion]').forEach(function (host) {
      var key = host.dataset.forumDiscussion;
      function load() {
        json('/api/forum/discussions/' + encodeURIComponent(key) + '/').then(function (data) {
          host.replaceChildren(); var topic = data.discussion;
          host.append(link(title(topic.title), forumURL(topic.url), 'gq-discussion-title'));
          if (data.polls && data.polls.length) {
            var poll = data.polls[0], total = poll.voters;
            (poll.options || []).forEach(function (option) {
              var choice = el('p', 'gq-poll-option');
              // Poll labels are cooked HTML. Extract text, then render as text.
              var doc = new DOMParser().parseFromString(option.html || '', 'text/html');
              choice.append(el('span', '', doc.body.textContent || 'Option'));
              if (Number.isInteger(option.votes)) {
                choice.append(el('small', '', count(option.votes) + (option.votes === 1 ? ' vote' : ' votes')));
              }
              host.append(choice);
            });
            if (Number.isInteger(total)) {
              host.append(el('p', 'g-muted', count(total) + (total === 1 ? ' member has voted.' : ' members have voted.')));
            }
            host.append(link(poll.status === 'open' ? 'Vote in the Forum' : 'Open the poll in the Forum',
              forumURL(topic.url), 'g-btn g-btn--secondary g-btn--sm'));
          } else {
            (data.posts || []).filter(function (p) { return p.number > 1; }).slice(0, 3).forEach(function (p) {
              var article = el('article'); article.append(el('b', '', nameOf(p)), el('p', '', p.text.length > 400 ? p.text.slice(0,400) + '…' : p.text)); host.append(article);
            });
            host.append(link('Read and reply in the Forum', forumURL(topic.url), 'g-btn g-btn--secondary g-btn--sm'));
          }
          if (host.closest('[data-forum-topic]')) replaceLegacyWriter(host, key);
        }).catch(function () {
          failure(host, load, 'This conversation is not available here yet.');
          host.append(link('Open the Forum', location.hostname === 'staging.graviquest.com' ? 'https://forum-staging.graviquest.com/' : 'https://forum.graviquest.com/'));
        });
      }
      load();
    });
  }
  function replaceLegacyWriter(host, key) {
    var region = host.closest('[data-forum-topic]'), main = document.getElementById('main');
    if (!region || !main) return;
    var observer;
    function move() {
      var form = Array.from(main.querySelectorAll('[data-comment-form]')).find(function (f) { return f.dataset.commentForm === key; });
      if (!form) return false;
      if (observer) observer.disconnect();
      form.style.display = 'none';
      form.before(host, el('p', 'g-muted', 'Earlier responses remain below. Continue the conversation in the Forum.'));
      region.remove(); return true;
    }
    if (!move()) {
      observer = new MutationObserver(move); observer.observe(main, {childList:true, subtree:true});
      listen(window, 'pagehide', function () { observer.disconnect(); }, {once:true});
    }
  }
  function earlierCommunityResponses() {
    var host = document.querySelector('[data-forum-community] [data-forum-discussion="weekly-thought-experiment"]');
    if (!host) return;
    var history = el('section', 'g-mt-lg');
    history.hidden = true; host.parentNode.append(history);
    json('/api/community/comments/weekly-thought-experiment/').then(function (data) {
      if (!data.comments || !data.comments.length) return;
      history.append(el('h3', '', 'Earlier responses'));
      data.comments.forEach(function (comment) {
        var article = el('article', 'g-mt-sm');
        article.append(el('b', '', comment.author), el('p', '', comment.body)); history.append(article);
      });
      history.hidden = false;
    }).catch(function () {});
  }
  function drafts() {
    var form = document.querySelector('[data-forum-draft]'); if (!form) return;
    var note = form.querySelector('[data-form-note]');
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var stance = form.querySelector('[name="stance"]:checked'), body = form.elements.body.value.trim();
      if (!stance || body.length < 20 || body.length > 1000) { note.textContent = 'Pick a position, then tell us why in 20 to 1,000 characters.'; return; }
      config().then(function (c) {
        var params = new URLSearchParams({title:body.slice(0, 100), category:'open-question',
          body:'Position: ' + stance.value + '\n\n' + body + '\n\n[The Weighty Question](https://graviquest.com/community#this-week)'});
        var target = forumURL(c.new_topic_url) + '?' + params;
        if (target.length > 7500) { note.textContent = 'Please shorten this reply, or open the Forum to write a longer post. Your reasoning is still here.'; return; }
        location.assign(target);
      }).catch(function () { configJob = null; note.textContent = 'The Forum is temporarily unavailable. Your draft is still here; please try again.'; });
    });
  }
  feed(); peeks(); discussions(); drafts(); earlierCommunityResponses();
})();
});
