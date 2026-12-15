// The site's header tools, in the Forum's icon row (2026-11-26).
//
// The owner asked for one header across graviquest.com and the Forum. The
// site's row (assets/production-bridge-core.js, "One header for the site and
// the Forum") is: theme, saved and Join Us for a visitor; theme, saved, a bell
// and the member's avatar for a member. These three components draw the same
// row here, with the same panels, beside ThemeToggle:
//
//   SavedButton   - opens SavedDrawer, graviquest.com's own Saved drawer (the
//                   same markup, groups, rows and remove buttons; see the
//                   drawer's header below). A visitor's pile lives in
//                   graviquest.com's storage, which this origin cannot read,
//                   so a visitor's mark opens that drawer there (/#saved).
//   Notifications - the member's own notifications, read with the Forum's
//                   session (same origin here). The count is Discourse's own
//                   all_unread_notifications_count, kept live by MessageBus,
//                   so it falls when the member reads something elsewhere.
//   AccountMenu   - the avatar, opening the rows of Discourse's profile tab:
//                   Summary, Activity, Drafts, Preferences, Log Out.
//
// Discourse's own avatar button and its Log In button are hidden in
// common.scss rather than removed, so a Discourse upgrade that renames our
// hooks leaves a working header behind instead of an empty one. Log Out is
// Discourse's own (currentUser.destroySession), which ends the Forum session
// and goes on to the GraviQuest sign-out form exactly as before; nothing about
// the two-step sign-out (docs/discourse-community.md) changes here.
import Component from "@glimmer/component";
import { tracked } from "@glimmer/tracking";
import { fn } from "@ember/helper";
import { on } from "@ember/modifier";
import { action } from "@ember/object";
import { service } from "@ember/service";
import { htmlSafe } from "@ember/template";
import { schedule } from "@ember/runloop";
import { ajax } from "discourse/lib/ajax";
import logout from "discourse/lib/logout";

const SITE = "https://graviquest.com";

// One panel open at a time across the three, closed by a click elsewhere or
// Escape, as the site's are.
let openPanel = null;
function closeOpen() {
  if (openPanel) {
    const p = openPanel;
    openPanel = null;
    p.close();
  }
}
document.addEventListener("click", (event) => {
  if (openPanel && !openPanel.element?.contains(event.target)) {
    closeOpen();
  }
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && openPanel) {
    const button = openPanel.element?.querySelector("button");
    closeOpen();
    button?.focus();
  }
});

class Popover extends Component {
  @tracked open = false;
  element = null;

  @action
  toggle(event) {
    this.element = event.currentTarget.closest("li");
    const was = this.open;
    closeOpen();
    if (!was) {
      this.open = true;
      openPanel = this;
      this.opened?.();
    }
  }

  close() {
    this.open = false;
  }

  @action
  closeAfterChoice() {
    closeOpen();
  }
}

// The Saved drawer (2026-11-26): graviquest.com's drawer, not a Forum
// version of it. The owner asked for one Saved panel across the site, so this
// is the same side drawer with the same markup and classes (the rl-* rules in
// assets/production-overrides.css, copied into common.scss), the same groups
// in the same order, the same filter strip, the same rows with their marks,
// stills and remove buttons, and the same footer line. graviquest.com's
// drawer reads the threads from here; this one reads the videos, essays,
// Topics and paths from there (core/reader_library.py lets this origin read
// and remove, with a CSRF token it returns). Keep the two in step:
// production-bridge-core.js, libPaintDrawer and libRow.
const RL_GROUPS = [
  // Topics first, then Videos, Essays and Threads (owner, 2026-11-28).
  { id: "topic", title: "Followed Topics", tab: "Topics", icon: "topic", test: (i) => i.relation === "following",
    hint: "Topics you want more of. Once you have an account these decide what the newsletter sends you." },
  { id: "video", title: "Saved Videos", tab: "Videos", icon: "video", test: (i) => i.relation === "saved" && i.kind === "video" },
  { id: "essay", title: "Saved Essays", tab: "Essays", icon: "magazine", test: (i) => i.relation === "saved" && i.kind === "essay" },
  { id: "thread", title: "Saved Threads", tab: "Threads", icon: "discussion", test: (i) => i.relation === "forum" },
  { id: "other", title: "Also Saved", tab: "Other", icon: "library", test: (i) => i.relation === "saved" && i.kind !== "video" && i.kind !== "essay" },
];
const RL_OTHER_ICON = { topic: "topic", article: "magazine", dossier: "magazine", path: "path", lab: "lab" };
const RL_KIND_LABEL = { topic: "Topic", dossier: "Dossier", article: "Article", path: "Learning path", lab: "Interactive", page: "Page", video: "Video", essay: "Essay" };
const RL_ICONS = {
  "video": "<svg class=\"rl-glyph\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-linecap=\"round\" stroke-linejoin=\"round\" shape-rendering=\"geometricPrecision\"><g stroke-width=\"1.7\"><rect x=\"2.6\" y=\"3\" width=\"18.8\" height=\"13.8\" rx=\"3.2\"/><path d=\"M10.4 7.4v5l4.3-2.5z\"/><path d=\"M2.6 20.6h4.8\"/><path d=\"M11.2 20.6h10.2\"/><circle cx=\"9.3\" cy=\"20.6\" r=\"1.55\" fill=\"currentColor\" stroke=\"none\"/></g></svg>",
  "magazine": "<svg class=\"rl-glyph\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-linecap=\"round\" stroke-linejoin=\"round\" shape-rendering=\"geometricPrecision\"><g transform=\"translate(1.971 3.385) scale(1.17763)\" stroke-width=\"1.444\"><path d=\"M8.35,2.33c2-1.3,4.5-1.8,7.6-1.5l-.11.58c-.73,3.91-.7,7.93.11,11.82h0c-3.1-.3-5.6.2-7.6,1.5\"/><path d=\"M8.35,2.33v9.24\"/><path d=\"M8.35,14.73c-2-1.3-4.5-1.8-7.6-1.5h0c.81-3.9.84-7.91.11-11.82l-.11-.58c1.98-.19,3.72-.06,5.23.41\"/><path d=\"M10.38,5.74h3.1\"/><path d=\"M10.38,8.74h2.2\"/><circle cx=\"4.85\" cy=\"7.24\" r=\"1.316\" fill=\"currentColor\" stroke=\"none\"/></g></svg>",
  "topic": "<svg class=\"rl-glyph\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-linecap=\"round\" stroke-linejoin=\"round\" shape-rendering=\"geometricPrecision\"><g transform=\"translate(2.282 2.283) scale(1.0407)\" stroke-width=\"1.634\"><rect x=\".75\" y=\".75\" width=\"17.2\" height=\"17.2\" rx=\"3.4\" ry=\"3.4\"/><path d=\"M.85,7.95c3.5,1.5,6,2.3,8.5,2.3s5-.8,8.5-2.3\"/><path d=\"M7.95.85c1.5,3.5,2.3,6,2.3,8.5s-.8,5-2.3,8.5\"/></g></svg>",
  "discussion": "<svg class=\"rl-glyph\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-linecap=\"round\" stroke-linejoin=\"round\" shape-rendering=\"geometricPrecision\"><g transform=\"translate(0.446 0.882) scale(0.952128)\" stroke-width=\"1.785\"><path d=\"M4.6 3.2h9.8a2 2 0 0 1 2 2v6.4a2 2 0 0 1-2 2H9.2l-3.8 3.2v-3.2h-.8a2 2 0 0 1-2-2V5.2a2 2 0 0 1 2-2z\"/><path d=\"M19.4 9.2h-.2M19.4 9.2a2 2 0 0 1 2 2v5.6a2 2 0 0 1-2 2h-.6v3l-3.6-3h-3.4a2 2 0 0 1-2-2v-.6\"/><circle cx=\"9.6\" cy=\"8.4\" r=\"1.628\" fill=\"currentColor\" stroke=\"none\"/></g></svg>",
  "library": "<svg class=\"rl-glyph\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-linecap=\"round\" stroke-linejoin=\"round\" shape-rendering=\"geometricPrecision\"><g transform=\"translate(1.926 1.225) scale(0.844738)\" stroke-width=\"2.012\"><rect x=\"2.4\" y=\"3.2\" width=\"6.8\" height=\"17.6\" rx=\"1.8\"/><rect x=\"11\" y=\"6.4\" width=\"4\" height=\"14.4\" rx=\"1.4\"/><path d=\"M16.40 19.82 20.07 20.80 23.59 7.66 19.92 6.68z\"/><circle cx=\"5.8\" cy=\"8.2\" r=\"1.835\" fill=\"currentColor\" stroke=\"none\"/></g></svg>",
  "path": "<svg class=\"rl-glyph\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-linecap=\"round\" stroke-linejoin=\"round\" shape-rendering=\"geometricPrecision\"><g transform=\"translate(2.353 2.45) scale(0.962366)\" stroke-width=\"1.766\"><path d=\"M4.45,17.15c3-.8,3.2-5.8,5.6-7.2\"/><path d=\"M10.05,9.95c2.4-1.4,2.6-6.4,5.6-7.2\"/><circle cx=\"2.35\" cy=\"17.55\" r=\"1.6\"/><circle cx=\"17.75\" cy=\"2.35\" r=\"1.6\"/><circle cx=\"10.05\" cy=\"9.95\" r=\"1.611\" fill=\"currentColor\" stroke=\"none\"/></g></svg>",
  "lab": "<svg class=\"rl-glyph\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-linecap=\"round\" stroke-linejoin=\"round\" shape-rendering=\"geometricPrecision\"><g transform=\"translate(4.844 0.9) scale(0.972826)\" stroke-width=\"1.747\"><path d=\"M4.7.75h5.2\"/><path d=\"M5.9.75c0,8.29.39,6.94-4.03,13.95l-.79,1.25c-.89,1.41.12,3.2,1.8,3.2h9.04c1.68,0,2.69-1.79,1.8-3.2l-.79-1.25c-4.42-7.01-4.03-5.66-4.03-13.95\"/><circle cx=\"7.3\" cy=\"14.8\" r=\"1.593\" fill=\"currentColor\" stroke=\"none\"/></g></svg>"
};
const RL_SAVE = '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(-0.201 0.113) scale(1.017045)" stroke-width="1.672"><path d="M6.4 3.2h11.2a1.4 1.4 0 0 1 1.4 1.4v16.2l-7-4.6-7 4.6V4.6a1.4 1.4 0 0 1 1.4-1.4z" /><circle cx="12" cy="9.4" r="1.524" fill="currentColor" stroke="none" /></g></svg>';

const newest = (a, b) => String(b.saved_at || "").localeCompare(String(a.saved_at || ""));
const siteUrl = (url) => ((url || "").startsWith("/") ? SITE + url : url || `${SITE}/#saved`);

// What the drawer shows, shared by the header's saved mark and the phone
// menu's Saved row: one drawer, opened from either.
class SavedStore {
  @tracked open = false;
  @tracked items = null;
  @tracked paths = [];
  @tracked siteFailed = false;
  @tracked forumFailed = false;
  @tracked siteSignedOut = false;
  @tracked filter = "all";
  @tracked removeFailed = false;
  csrf = null;
  username = null;
  loadSeq = 0;

  // What the badge shows: everything in the drawer (site items and threads).
  get total() {
    return (this.items || []).length;
  }

  get totalText() {
    return this.total > 99 ? "99+" : String(this.total);
  }

  // Read once per page so the badge has a number before the drawer opens.
  preload(username) {
    if (this.preloaded || !username) {
      return;
    }
    this.preloaded = true;
    this.username = username;
    this.load();
  }

  show(username) {
    this.username = username;
    this.open = true;
    document.documentElement.classList.add("rl-locked");
    // Focus to the close button, as graviquest.com's drawer does on open.
    schedule("afterRender", () => document.querySelector(".rl-drawer__close")?.focus());
    this.load();
  }

  hide() {
    this.open = false;
    document.documentElement.classList.remove("rl-locked");
  }

  // Both halves are asked at once and each fails on its own: a half that
  // could not be read says so, rather than reading as "nothing saved".
  async load() {
    // Each open starts a load; only the latest one is allowed to land, so a
    // slow earlier answer cannot bring back a row removed since.
    const seq = ++this.loadSeq;
    const site = fetch(`${SITE}/api/reader/library/`, { credentials: "include", headers: { Accept: "application/json" } })
      .then((res) => {
        // Signed in here but not on graviquest.com: nothing failed, the
        // member just has to sign in there (the drawer says so).
        if (res.status === 401) {
          return { signedOut: true };
        }
        if (!res.ok) {
          throw new Error(`site ${res.status}`);
        }
        return res.json();
      })
      .then((data) => {
        this.siteFailed = false;
        this.siteSignedOut = !!data.signedOut;
        this.csrf = data.csrf || null;
        this.paths = (data.paths || []).filter((p) => (p.done || []).length).map((p) => ({
          title: p.title || p.item_key,
          url: siteUrl(p.url || `/${p.item_key}.html`),
          done: p.done.length,
          total: p.total || 0,
        }));
        return [...(data.saved || []), ...(data.following || [])].map((i) => ({ ...i, url: siteUrl(i.url) }));
      })
      .catch(() => {
        this.siteFailed = true;
        return [];
      });
    const forum = ajax(`/u/${encodeURIComponent(this.username)}/bookmarks.json`)
      .then((data) => {
        this.forumFailed = false;
        return (data?.user_bookmark_list?.bookmarks || []).map((b) => ({
          relation: "forum",
          kind: "thread",
          item_key: `forum-${b.id}`,
          bookmark_id: b.id,
          title: decode(b.fancy_title || b.title || "Forum thread"),
          url: b.bookmarkable_url || "/my/activity/bookmarks",
          saved_at: b.created_at,
          meta: { detail: "Forum" },
        }));
      })
      .catch((e) => {
        // A member with no bookmarks gets an empty list, not an error.
        if (e?.jqXHR?.status === 404) {
          this.forumFailed = false;
          return [];
        }
        this.forumFailed = true;
        return [];
      });
    const items = [...(await site), ...(await forum)];
    if (seq === this.loadSeq) {
      this.items = items;
    }
  }

  async remove(item) {
    if (item.relation === "forum") {
      await ajax(`/bookmarks/${item.bookmark_id}`, { type: "DELETE" });
    } else {
      const res = await fetch(`${SITE}/api/reader/library/`, {
        method: "DELETE",
        credentials: "include",
        headers: { Accept: "application/json", "Content-Type": "application/json", "X-CSRFToken": this.csrf || "" },
        body: JSON.stringify({ relation: item.relation, item_key: item.item_key }),
      });
      if (!res.ok) {
        throw new Error(`site ${res.status}`);
      }
    }
    this.items = this.items.filter((x) => x !== item);
  }
}
const savedStore = new SavedStore();
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && savedStore.open) {
    savedStore.hide();
  }
});

// The drawer's contents: the notices, the filter strip and the groups of
// rows. Drawn by the drawer and, unchanged, by the profile's Bookmarks tab
// (SavedPage below), so the two can never list different things. @onNavigate
// runs when a row is followed (the drawer closes itself then).
class SavedList extends Component {
  get store() {
    return savedStore;
  }

  get loading() {
    return this.store.items === null;
  }

  get groups() {
    const items = this.store.items || [];
    const filled = RL_GROUPS.map((g) => ({
      id: g.id,
      title: g.title,
      tab: g.tab,
      hint: g.hint,
      rows: items.filter(g.test).sort(newest).map((item) => this.row(item, g)),
    })).filter((g) => g.rows.length);
    if (this.store.paths.length) {
      filled.push({
        id: "path",
        title: "Paths in Progress",
        tab: "Paths",
        rows: this.store.paths.map((p) => {
          const pct = p.total ? Math.round((p.done / p.total) * 100) : 0;
          return {
            id: "path",
            title: p.title,
            url: p.url,
            art: htmlSafe(RL_ICONS.path || RL_SAVE),
            small: `${p.done} of ${p.total || "?"} steps · ${pct}%`,
            meter: htmlSafe(`width:${Math.max(2, pct)}%`),
          };
        }),
      });
    }
    return filled;
  }

  row(item, g) {
    const meta = item.meta || {};
    const still = g.id === "video" && meta.poster;
    const bits = [];
    if (g.id === "other") {
      bits.push(RL_KIND_LABEL[item.kind] || item.kind);
    }
    if (meta.topic && meta.topic !== item.title) {
      bits.push(meta.topic);
    }
    if (meta.detail && !still) {
      bits.push(meta.detail);
    }
    const icon = g.id === "other" ? RL_OTHER_ICON[item.kind] || "library" : RL_GROUPS.find((x) => x.id === g.id).icon;
    return {
      id: g.id,
      item,
      title: item.title,
      url: item.url,
      // Posters are stored site-relative, so they are fetched from the site.
      still: still ? siteUrl(meta.poster) : null,
      stillDetail: still ? meta.detail : null,
      art: htmlSafe(RL_ICONS[icon] || RL_SAVE),
      small: bits.join(" · "),
      removable: true,
      dropLabel: item.relation === "following" ? `Stop following ${item.title}` : `Remove ${item.title} from saved`,
    };
  }

  get total() {
    return this.groups.reduce((n, g) => n + g.rows.length, 0);
  }

  get strip() {
    const groups = this.groups;
    if (groups.length < 2) {
      return null;
    }
    const filter = groups.some((g) => g.id === this.store.filter) ? this.store.filter : "all";
    return [{ id: "all", tab: "All", n: this.total }, ...groups.map((g) => ({ id: g.id, tab: g.tab, n: g.rows.length }))].map((t) => ({
      ...t,
      pressed: t.id === filter ? "true" : "false",
    }));
  }

  get shown() {
    const groups = this.groups;
    const filter = groups.some((g) => g.id === this.store.filter) ? this.store.filter : "all";
    return filter === "all" ? groups : groups.filter((g) => g.id === filter);
  }

  get blank() {
    return !this.loading && !this.groups.length;
  }

  get blankArt() {
    return htmlSafe(RL_SAVE);
  }

  @action
  followed() {
    this.args.onNavigate?.();
  }

  @action
  pick(id) {
    this.store.filter = id;
  }

  @action
  async drop(row, event) {
    const button = event.currentTarget;
    button.disabled = true;
    this.store.removeFailed = false;
    try {
      await this.store.remove(row.item);
    } catch {
      button.disabled = false;
      this.store.removeFailed = true;
    }
  }

  <template>
              {{#if this.store.siteFailed}}
                <p class="rl-group__hint">Videos, essays and Topics you saved on GraviQuest could not be loaded here.</p>
              {{/if}}
              {{#if this.store.removeFailed}}
                <p class="rl-alert">That item could not be removed. Try again in a moment.</p>
              {{/if}}
              {{#if this.store.siteSignedOut}}
                <p class="rl-group__hint">Videos, essays and Topics you save on GraviQuest show here once you are signed in there. <a href="https://graviquest.com/login">Sign In</a>.</p>
              {{/if}}
              {{#if this.store.forumFailed}}
                <p class="rl-group__hint">Threads you bookmarked in the Forum could not be loaded here.</p>
              {{/if}}
              {{#if this.loading}}
                <p class="rl-group__hint">Loading…</p>
              {{else if this.blank}}
                <div class="rl-blank">
                  <span class="rl-blank__art">{{this.blankArt}}</span>
                  <p><b>Nothing saved yet.</b></p>
                  <p>Save a video or an essay from any Topic, follow a Topic, or bookmark a thread in the Forum, and it lands here with a link straight back to it.</p>
                </div>
              {{else}}
                {{#if this.strip}}
                  <div class="rl-filter" role="group" aria-label="Show">
                    {{#each this.strip as |t|}}
                      <button type="button" class="rl-filter__b" aria-pressed={{t.pressed}} {{on "click" (fn this.pick t.id)}}><span>{{t.tab}}</span><b class="g-nums">{{t.n}}</b></button>
                    {{/each}}
                  </div>
                {{/if}}
                {{#each this.shown as |g|}}
                  <section class="rl-group" data-rl-group={{g.id}}>
                    <div class="rl-group__head"><h3>{{g.title}}</h3><span class="rl-group__n g-nums">{{g.rows.length}}</span></div>
                    {{#if g.hint}}<p class="rl-group__hint">{{g.hint}}</p>{{/if}}
                    <div class="rl-group__list">
                      {{#each g.rows as |r|}}
                        <div class="rl-row rl-row--{{r.id}}">
                          <a class="rl-row__link" href={{r.url}} {{on "click" this.followed}}>
                            {{#if r.still}}
                              <span class="rl-row__art has-still"><img src={{r.still}} alt="" loading="lazy" />{{#if r.stillDetail}}<small class="g-nums">{{r.stillDetail}}</small>{{/if}}</span>
                            {{else}}
                              <span class="rl-row__art">{{r.art}}</span>
                            {{/if}}
                            <span class="rl-row__text">
                              <strong>{{r.title}}</strong>
                              {{#if r.small}}<small>{{r.small}}</small>{{/if}}
                              {{#if r.meter}}<div class="rl-meter"><i style={{r.meter}}></i></div>{{/if}}
                            </span>
                          </a>
                          {{#if r.removable}}
                            <button class="rl-row__drop" type="button" aria-label={{r.dropLabel}} title={{r.dropLabel}} {{on "click" (fn this.drop r)}}><svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18" /></svg></button>
                          {{/if}}
                        </div>
                      {{/each}}
                    </div>
                  </section>
                {{/each}}
              {{/if}}
  </template>
}

export class SavedDrawer extends Component {
  get store() {
    return savedStore;
  }

  get portal() {
    return document.body;
  }

  @action
  close() {
    this.store.hide();
  }

  <template>
    {{#if this.store.open}}
      {{#in-element this.portal insertBefore=null}}
        <div class="rl-drawer">
          <div class="rl-drawer__veil" {{on "click" this.close}}></div>
          <aside class="rl-drawer__panel" role="dialog" aria-modal="true" aria-label="Saved items">
            <header class="rl-drawer__head">
              <h2>Saved</h2>
              <button class="rl-drawer__close" type="button" aria-label="Close" {{on "click" this.close}}><svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18" /></svg></button>
            </header>
            <div class="rl-drawer__body">
              <SavedList @onNavigate={{this.close}} />
            </div>
            <footer class="rl-drawer__foot"><p class="rl-foot__note">Saved to your account. It follows you to any device you sign in on.</p></footer>
          </aside>
        </div>
      {{/in-element}}
    {{/if}}
  </template>
}

// The profile's Activity > Bookmarks tab (2026-12-15). A member reported that
// what they saved did not show there: the tab was Discourse's own list, which
// holds Forum bookmarks only, while a video, an essay or a followed Topic is
// saved on graviquest.com and was listed only in the drawer. The owner asked
// for the tab to list everything saved, so it draws the drawer's list, read
// from the same store (a row removed here is gone from the drawer and its
// count too). Forum bookmarks are part of that list as Saved Threads, so
// common.scss hides Discourse's own list beside it. Only on the member's own
// profile: Discourse lets nobody else open the tab, and its own refusal stays.
// Rendered into the page's above-user-bookmarks outlet (graviquest.js).
export class SavedPage extends Component {
  @service currentUser;
  @service router;

  constructor() {
    super(...arguments);
    if (this.own) {
      savedStore.username = this.currentUser.username;
      savedStore.preloaded = true;
      savedStore.load();
    }
  }

  // The profile's username is a param of the user route, above this one.
  get own() {
    let route = this.router.currentRoute;
    while (route && !route.params?.username) {
      route = route.parent;
    }
    const name = route?.params?.username;
    const me = this.currentUser?.username;
    return !!(name && me && name.toLowerCase() === me.toLowerCase());
  }

  <template>
    {{#if this.own}}
      <div class="gq-saved-page">
        <SavedList />
        <p class="rl-foot__note">Saved to your account. It follows you to any device you sign in on.</p>
      </div>
    {{/if}}
  </template>
}

export class SavedButton extends Component {
  @service currentUser;

  constructor() {
    super(...arguments);
    savedStore.preload(this.currentUser?.username);
  }

  get store() {
    return savedStore;
  }

  get visitorHref() {
    return `${SITE}/#saved`;
  }

  @action
  openDrawer() {
    closeOpen();
    savedStore.show(this.currentUser.username);
  }

  <template>
    <li class="header-dropdown-toggle gq-tool gq-saved">
      {{#if this.currentUser}}
        <button type="button" class="btn no-text btn-flat icon gq-tool-btn" aria-haspopup="dialog" aria-label="Saved items" title="Saved items" {{on "click" this.openDrawer}}>
          <svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(-0.201 0.113) scale(1.017045)" stroke-width="1.672"><path d="M6.4 3.2h11.2a1.4 1.4 0 0 1 1.4 1.4v16.2l-7-4.6-7 4.6V4.6a1.4 1.4 0 0 1 1.4-1.4z" /><circle cx="12" cy="9.4" r="1.524" fill="currentColor" stroke="none" /></g></svg>
          {{#if this.store.total}}<b class="gq-tool-count">{{this.store.totalText}}</b>{{/if}}
        </button>
        <SavedDrawer />
      {{else}}
        <a class="btn no-text btn-flat icon gq-tool-btn" href={{this.visitorHref}} aria-label="Saved items" title="Saved items">
          <svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(-0.201 0.113) scale(1.017045)" stroke-width="1.672"><path d="M6.4 3.2h11.2a1.4 1.4 0 0 1 1.4 1.4v16.2l-7-4.6-7 4.6V4.6a1.4 1.4 0 0 1 1.4-1.4z" /><circle cx="12" cy="9.4" r="1.524" fill="currentColor" stroke="none" /></g></svg>
        </a>
      {{/if}}
    </li>
  </template>
}

// The account's picture, or null for Discourse's generated letter avatar, in
// which case the brand's initial is drawn - the same rule graviquest.com's
// header follows (production-bridge-core.js, setAccountPicture).
function avatarFor(user) {
  const t = user?.avatar_template;
  if (!t || /letter_avatar/.test(t)) {
    return null;
  }
  return t.replace("{size}", "96");
}

// The member's email, shown under their name as on graviquest.com. Discourse
// does not put it in the current user, so it is read once from the member's
// own emails endpoint when a menu first opens.
class AccountEmail {
  @tracked value = null;
  asked = false;

  load(username) {
    if (this.asked || !username) {
      return;
    }
    this.asked = true;
    ajax(`/u/${encodeURIComponent(username)}/emails.json`)
      .then((data) => {
        this.value = data?.email || null;
      })
      .catch(() => {});
  }
}
const accountEmail = new AccountEmail();

// Discourse escapes fancy_title as HTML; decoded through a detached textarea
// so the template sets it as text, never as markup.
function decode(value) {
  const t = document.createElement("textarea");
  t.innerHTML = String(value || "");
  return t.value;
}

export class Notifications extends Popover {
  @service currentUser;
  @tracked items = null;
  @tracked loaded = false;
  @tracked failed = false;

  get count() {
    return this.currentUser?.all_unread_notifications_count || 0;
  }

  get badge() {
    return this.count > 99 ? "99+" : String(this.count);
  }

  get label() {
    return this.count ? `Notifications (${this.count} unread)` : "Notifications";
  }

  async opened() {
    this.failed = false;
    this.loaded = false;
    try {
      const data = await ajax("/notifications", { data: { recent: true, limit: 8 } });
      this.items = (data?.notifications || []).map((n) => {
        const d = n.data || {};
        return {
          id: n.id,
          unread: !n.read,
          who: d.display_username || d.username || "",
          what: decode(n.fancy_title || d.topic_title || d.badge_name || ""),
          href: n.topic_id
            ? `/t/${encodeURIComponent(n.slug || "topic")}/${n.topic_id}${n.post_number ? "/" + n.post_number : ""}`
            : "/my/notifications",
        };
      });
      this.loaded = true;
    } catch {
      this.items = null;
      this.failed = true;
    }
  }

  <template>
    {{#if this.currentUser}}
      <li class="header-dropdown-toggle gq-tool gq-bell">
        <button
          type="button"
          class="btn no-text btn-flat icon gq-tool-btn"
          aria-haspopup="true"
          aria-expanded={{if this.open "true" "false"}}
          aria-label={{this.label}}
          title="Notifications"
          {{on "click" this.toggle}}
        >
          <svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(0.24 -0.3) scale(0.98)" stroke-width="1.735"><path d="M12 3.4v2" /><path d="M6.2 16V11.2a5.8 5.8 0 0 1 11.6 0V16l1.9 2.2H4.3z" /><circle cx="12" cy="21" r="1.582" fill="currentColor" stroke="none" /></g></svg>
          {{#if this.count}}<b class="gq-tool-count">{{this.badge}}</b>{{/if}}
        </button>
        {{#if this.open}}
          <div class="gq-pop gq-pop--bell">
            <header class="gq-pop__head"><h2>Notifications</h2></header>
            {{#if this.failed}}
              <p class="gq-pop__note">Notifications could not be loaded. Open the full list below.</p>
            {{else if this.loaded}}
              {{#if this.items.length}}
                <ul class="gq-pop__items">
                  {{#each this.items as |n|}}
                    <li class={{if n.unread "is-unread"}}>
                      <a href={{n.href}} {{on "click" this.closeAfterChoice}}>
                        <b>{{n.who}}</b>
                        <span>{{n.what}}</span>
                      </a>
                    </li>
                  {{/each}}
                </ul>
              {{else}}
                <p class="gq-pop__note">Nothing yet. Replies, likes and mentions land here.</p>
              {{/if}}
            {{else}}
              <p class="gq-pop__note">Loading…</p>
            {{/if}}
            <footer class="gq-pop__foot"><a href="/my/notifications" {{on "click" this.closeAfterChoice}}>All Notifications</a></footer>
          </div>
        {{/if}}
      </li>
    {{/if}}
  </template>
}

export class AccountMenu extends Popover {
  @service currentUser;

  opened() {
    accountEmail.load(this.currentUser?.username);
  }

  get initial() {
    const name = this.currentUser?.name || this.currentUser?.username || "";
    return (name.trim().charAt(0) || "·").toUpperCase();
  }

  get avatar() {
    return avatarFor(this.currentUser);
  }

  get email() {
    return accountEmail.value;
  }

  get base() {
    return `/u/${encodeURIComponent(this.currentUser?.username || "")}`;
  }

  get summary() {
    return `${this.base}/summary`;
  }

  get activity() {
    return `${this.base}/activity`;
  }

  get drafts() {
    return `${this.base}/activity/drafts`;
  }

  get preferences() {
    return `${this.base}/preferences`;
  }

  // Discourse's own logout (routes/application.js): end the Forum session,
  // then go to logout_redirect, which is graviquest.com's sign-out page; coming
  // from here it ends the GraviQuest session too and returns to the Forum.
  // destroySession alone only ended the session and left the page as it was,
  // until Discourse's "you were logged out" notice appeared on the next click.
  @action
  async logOut() {
    closeOpen();
    try {
      const response = await this.currentUser.destroySession();
      logout({ redirect: response?.redirect_url });
    } catch {
      // As Discourse's menu does: a failed logout leaves the page signed in.
    }
  }

  <template>
    {{#if this.currentUser}}
      <li class="header-dropdown-toggle gq-tool gq-account">
        <button
          type="button"
          class="btn no-text btn-flat icon gq-avatar"
          aria-haspopup="true"
          aria-expanded={{if this.open "true" "false"}}
          aria-label="Your account"
          title={{this.currentUser.username}}
          {{on "click" this.toggle}}
        >
          {{#if this.avatar}}
            <img src={{this.avatar}} alt="" width="40" height="40" />
          {{else}}
            <span>{{this.initial}}</span>
          {{/if}}
        </button>
        {{#if this.open}}
          <div class="gq-pop gq-pop--account">
            <header class="gq-pop__head gq-pop__who">
              {{#if this.currentUser.name}}<b>{{this.currentUser.name}}</b>{{/if}}
              <span>{{#if this.email}}{{this.email}}{{else}}@{{this.currentUser.username}}{{/if}}</span>
            </header>
            <ul class="gq-pop__menu">
              <li><a href={{this.summary}} {{on "click" this.closeAfterChoice}}><svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(0.883 0.457) scale(0.952128)" stroke-width="1.785"><rect x="2.6" y="4.2" width="18.8" height="15.6" rx="3" /><circle cx="8.6" cy="10.2" r="2.3" fill="currentColor" stroke="none" /><path d="M5.4 16.4a3.2 3.2 0 0 1 6.4 0" /><path d="M14.6 10h3.8" /><path d="M14.6 13.6h2.4" /></g></svg><span>Summary</span></a></li>
              <li><a href={{this.activity}} {{on "click" this.closeAfterChoice}}><svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(0.957 -0.750) scale(0.949771)" stroke-width="1.790"><path d="M2.6 14.6h3.8l2.4-7.2 3.4 12 2.8-9.2 1.8 4.4h4.6" /></g></svg><span>Activity</span></a></li>
              <li><a href={{this.drafts}} {{on "click" this.closeAfterChoice}}><svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(1.586 0.550) scale(0.889943)" stroke-width="1.910"><path d="M5.6 3.6a1.6 1.6 0 0 1 1.6-1.6h6.2l5 5v13.4a1.6 1.6 0 0 1-1.6 1.6H7.2a1.6 1.6 0 0 1-1.6-1.6z" /><path d="M13.4 2v5h5" /><path d="M9.2 11.2h5.6" /><path d="M9.2 14.4h3.4" /><circle cx="10" cy="18" r="1.742" fill="currentColor" stroke="none" /></g></svg><span>Drafts</span></a></li>
              <li><a href={{this.preferences}} {{on "click" this.closeAfterChoice}}><svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(0.06 0.85) scale(0.995)" stroke-width="1.709"><path d="M3 8h9.6" /><path d="M17.4 8H21" /><path d="M3 16h3.2" /><path d="M11.8 16H21" /><circle cx="15" cy="8" r="2.4" /><circle cx="9" cy="16" r="1.558" fill="currentColor" stroke="none" /></g></svg><span>Preferences</span></a></li>
              <li class="gq-pop__out"><button type="button" {{on "click" this.logOut}}><svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="matrix(-1 0 0 1 24 0)"><g transform="translate(2.7 2.349) scale(0.967568)" stroke-width="1.757"><path d="M6.55.75h4.75c1.6,0,2.9,1.3,2.9,2.9v12.7c0,1.6-1.3,2.9-2.9,2.9h-4.75" /><path d="M4.35,10h5.4" /><path d="M7.05,7.3l-2.7,2.7 2.7,2.7" /><circle cx="0.77" cy="10" r="1.602" fill="currentColor" stroke="none" /></g></g></svg><span>Log Out</span></button></li>
            </ul>
          </div>
        {{/if}}
      </li>
    {{/if}}
  </template>
}

// The phone header and menu (2026-11-26). Below 905px graviquest.com's header
// is the logo and one menu button, and the menu is a full-screen sheet: the
// four sections as large rows, then one list - Light Mode with a switch,
// Saved, Notifications, and the account row - with the account menu and the
// saved list one level deeper, each sliding in from the right with Back at
// its top (assets/site.js; production-bridge-core.js, mountAccountSheet).
// The Forum's phone header was the four header tools plus Discourse's own
// sidebar menu, which pushed the logo off the screen and looked like nothing
// else on the site. This is the site's sheet, drawn as a component; the
// header tools and Discourse's menu button are hidden at this width in
// common.scss. The sheet is rendered into <body> (in-element), because the
// header's backdrop-filter would otherwise confine a fixed sheet to it.
export class MobileMenu extends Component {
  @service currentUser;
  @service router;
  @tracked open = false;
  @tracked view = "list";
  @tracked leaving = false;
  @tracked light = document.documentElement.getAttribute("data-theme") === "light";
  constructor() {
    super(...arguments);
    this.router.on("routeDidChange", this, this.close);
    this.onKey = (event) => {
      if (event.key === "Escape" && this.open) {
        this.close();
      }
    };
    document.addEventListener("keydown", this.onKey);
    this.syncTheme = () => {
      this.light = document.documentElement.getAttribute("data-theme") === "light";
    };
    document.addEventListener("gq-theme", this.syncTheme);
  }

  willDestroy() {
    super.willDestroy(...arguments);
    this.router.off("routeDidChange", this, this.close);
    document.removeEventListener("keydown", this.onKey);
    document.removeEventListener("gq-theme", this.syncTheme);
    document.documentElement.classList.remove("gq-sheet-open");
  }

  get portal() {
    return document.body;
  }

  get savedStore() {
    return savedStore;
  }

  get isAccount() {
    return this.view === "account";
  }

  get panelClass() {
    return this.leaving ? "gq-sheet__panel is-leaving" : "gq-sheet__panel";
  }

  get count() {
    return this.currentUser?.all_unread_notifications_count || 0;
  }

  get badge() {
    return this.count > 99 ? "99+" : String(this.count);
  }

  get name() {
    return this.currentUser?.name || this.currentUser?.username || "";
  }

  get initial() {
    return (this.name.trim().charAt(0) || "·").toUpperCase();
  }

  get avatar() {
    return avatarFor(this.currentUser);
  }

  get email() {
    return accountEmail.value;
  }

  get base() {
    return `/u/${encodeURIComponent(this.currentUser?.username || "")}`;
  }

  get summary() {
    return `${this.base}/summary`;
  }

  get activity() {
    return `${this.base}/activity`;
  }

  get drafts() {
    return `${this.base}/activity/drafts`;
  }

  get preferences() {
    return `${this.base}/preferences`;
  }

  focusBack() {
    schedule("afterRender", () => document.querySelector(".gq-sheet__back")?.focus({ preventScroll: true }));
  }

  @action
  toggle() {
    if (this.open) {
      this.close();
    } else {
      this.open = true;
      this.view = "list";
      document.documentElement.classList.add("gq-sheet-open");
    }
  }

  @action
  close() {
    if (!this.open) {
      return;
    }
    this.open = false;
    this.view = "list";
    this.leaving = false;
    document.documentElement.classList.remove("gq-sheet-open");
  }

  // The same switch as the header's ThemeToggle: one attribute, one key.
  @action
  toggleTheme() {
    const theme = document.documentElement.getAttribute("data-theme") === "light" ? "dark" : "light";
    document.documentElement.setAttribute("data-theme", theme);
    try {
      localStorage.setItem("gravitas:theme", theme);
    } catch {
      // Private windows can refuse storage; the switch still holds for this visit.
    }
    // ThemeToggle listens, and so does this component (syncTheme).
    document.dispatchEvent(new CustomEvent("gq-theme"));
  }

  @action
  showAccount() {
    accountEmail.load(this.currentUser?.username);
    this.leaving = false;
    this.view = "account";
    this.focusBack();
  }

  // Saved opens the same drawer as the header's saved mark, over the page,
  // as graviquest.com's Saved row does; the sheet closes behind it.
  @action
  showSaved() {
    this.close();
    savedStore.show(this.currentUser.username);
  }

  // Back slides the panel out the way it came in, then shows the list.
  @action
  back() {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      this.view = "list";
      return;
    }
    this.leaving = true;
    setTimeout(() => {
      if (this.leaving) {
        this.view = "list";
        this.leaving = false;
      }
    }, 260);
  }

  @action
  async logOut() {
    this.close();
    try {
      const response = await this.currentUser.destroySession();
      logout({ redirect: response?.redirect_url });
    } catch {
      // As in AccountMenu: a failed logout leaves the member signed in to retry.
    }
  }

  <template>
    <li class="header-dropdown-toggle gq-menu">
      <button
        type="button"
        class="btn no-text btn-flat icon gq-menu-btn"
        aria-expanded={{if this.open "true" "false"}}
        aria-controls="gq-sheet"
        aria-label="Menu"
        data-unread={{if this.count "true"}}
        {{on "click" this.toggle}}
      >
        {{#if this.open}}
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" /></svg>
        {{else}}
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M4 8h16M4 16h16" /></svg>
        {{/if}}
      </button>
      {{#if this.open}}
        {{#in-element this.portal insertBefore=null}}
          <div class="gq-sheet" id="gq-sheet">
            <nav class="gq-sheet__nav" aria-label="GraviQuest">
              <a class="gq-sheet__link" href="https://graviquest.com/topics"><svg class="gq-sheet__ic" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(2.282 2.283) scale(1.0407)" stroke-width="1.634"><rect x=".75" y=".75" width="17.2" height="17.2" rx="3.4" ry="3.4"/><path d="M.85,7.95c3.5,1.5,6,2.3,8.5,2.3s5-.8,8.5-2.3"/><path d="M7.95.85c1.5,3.5,2.3,6,2.3,8.5s-.8,5-2.3,8.5"/></g></svg><span>Topics</span></a>
              <a class="gq-sheet__link" href="https://graviquest.com/lab"><svg class="gq-sheet__ic" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(4.844 0.9) scale(0.972826)" stroke-width="1.747"><path d="M4.7.75h5.2"/><path d="M5.9.75c0,8.29.39,6.94-4.03,13.95l-.79,1.25c-.89,1.41.12,3.2,1.8,3.2h9.04c1.68,0,2.69-1.79,1.8-3.2l-.79-1.25c-4.42-7.01-4.03-5.66-4.03-13.95"/><circle cx="7.3" cy="14.8" r="1.593" fill="currentColor" stroke="none"/></g></svg><span>Lab</span></a>
              <a class="gq-sheet__link" href="https://graviquest.com/learn"><svg class="gq-sheet__ic" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(2.353 2.45) scale(0.962366)" stroke-width="1.766"><path d="M4.45,17.15c3-.8,3.2-5.8,5.6-7.2"/><path d="M10.05,9.95c2.4-1.4,2.6-6.4,5.6-7.2"/><circle cx="2.35" cy="17.55" r="1.6"/><circle cx="17.75" cy="2.35" r="1.6"/><circle cx="10.05" cy="9.95" r="1.611" fill="currentColor" stroke="none"/></g></svg><span>Learn</span></a>
              <a class="gq-sheet__link" href="https://graviquest.com/community" aria-current="page"><svg class="gq-sheet__ic" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(2.252 1.167) scale(1.09681)" stroke-width="1.55"><circle cx="8.91" cy="2.5" r="1.75"/><circle cx="15.32" cy="13.6" r="1.75"/><circle cx="2.5" cy="13.6" r="1.75"/><circle cx="8.91" cy="9.9" r="1.413" fill="currentColor" stroke="none"/></g></svg><span>Community</span></a>
            </nav>
            <div class="gq-sheet__list">
              <button type="button" class="gq-sheet__row" aria-pressed={{if this.light "true" "false"}} {{on "click" this.toggleTheme}}>
                {{#if this.light}}<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4.1" /><path d="M12 2.6v2.2M12 19.2v2.2M2.6 12h2.2M19.2 12h2.2M5.4 5.4l1.6 1.6M17 17l1.6 1.6M18.6 5.4 17 7M7 17l-1.6 1.6" /></svg>{{else}}<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><g transform="translate(1.476 -1.425)"><path d="M20 14.2A8.2 8.2 0 0 1 9.8 4a8.4 8.4 0 1 0 10.2 10.2z" /></g></svg>{{/if}}
                <span>Light Mode</span>
                <i class="gq-sheet__switch" aria-hidden="true"></i>
              </button>
              {{#if this.currentUser}}
                <button type="button" class="gq-sheet__row" {{on "click" this.showSaved}}><svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(-0.201 0.113) scale(1.017045)" stroke-width="1.672"><path d="M6.4 3.2h11.2a1.4 1.4 0 0 1 1.4 1.4v16.2l-7-4.6-7 4.6V4.6a1.4 1.4 0 0 1 1.4-1.4z" /><circle cx="12" cy="9.4" r="1.524" fill="currentColor" stroke="none" /></g></svg><span>Saved</span>{{#if this.savedStore.total}}<b class="gq-sheet__count">{{this.savedStore.totalText}}</b>{{/if}}<svg class="gq-sheet__chev" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(-3.054 -2.465) scale(1.209200)" stroke-width="1.406"><path d="m9 4.6 7.4 7.4L9 19.4" /></g></svg></button>
                <a class="gq-sheet__row" href="/my/notifications"><svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(0.24 -0.3) scale(0.98)" stroke-width="1.735"><path d="M12 3.4v2" /><path d="M6.2 16V11.2a5.8 5.8 0 0 1 11.6 0V16l1.9 2.2H4.3z" /><circle cx="12" cy="21" r="1.582" fill="currentColor" stroke="none" /></g></svg><span>Notifications</span>{{#if this.count}}<b class="gq-sheet__count">{{this.badge}}</b>{{/if}}</a>
                <button type="button" class="gq-sheet__row gq-sheet__me" aria-expanded={{if this.isAccount "true" "false"}} {{on "click" this.showAccount}}>
                  <span class="gq-sheet__face">{{#if this.avatar}}<img src={{this.avatar}} alt="" />{{else}}{{this.initial}}{{/if}}</span>
                  <span class="gq-sheet__me-name">{{this.name}}</span>
                  <svg class="gq-sheet__chev" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(-3.054 -2.465) scale(1.209200)" stroke-width="1.406"><path d="m9 4.6 7.4 7.4L9 19.4" /></g></svg>
                </button>
              {{else}}
                <a class="gq-sheet__row" href="https://graviquest.com/#saved"><svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(-0.201 0.113) scale(1.017045)" stroke-width="1.672"><path d="M6.4 3.2h11.2a1.4 1.4 0 0 1 1.4 1.4v16.2l-7-4.6-7 4.6V4.6a1.4 1.4 0 0 1 1.4-1.4z" /><circle cx="12" cy="9.4" r="1.524" fill="currentColor" stroke="none" /></g></svg><span>Saved</span><svg class="gq-sheet__chev" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(-3.054 -2.465) scale(1.209200)" stroke-width="1.406"><path d="m9 4.6 7.4 7.4L9 19.4" /></g></svg></a>
                <a class="gq-sheet__join" href="https://graviquest.com/signup"><svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><g transform="translate(0.645 0.673) scale(0.945894)" stroke-width="1.797"><path d="M2.6 20.4v-1.7a4.6 4.6 0 0 1 4.6-4.6h3.4a4.6 4.6 0 0 1 4.6 4.6v1.7" /><path d="M18.8 5.6v4.8" /><path d="M16.4 8h4.8" /><circle cx="8.9" cy="7.4" r="3.5" fill="currentColor" stroke="none" /></g></svg><span>Join Us</span></a>
              {{/if}}
            </div>

            {{#if this.isAccount}}
              <section class={{this.panelClass}} aria-label="Your account">
                <button type="button" class="gq-sheet__back" {{on "click" this.back}}><svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="matrix(-1 0 0 1 24 0)"><g transform="translate(-3.054 -2.465) scale(1.209200)" stroke-width="1.406"><path d="m9 4.6 7.4 7.4L9 19.4" /></g></g></svg><span>Back</span></button>
                <div class="gq-sheet__who">
                  <span class="gq-sheet__face gq-sheet__face--big">{{#if this.avatar}}<img src={{this.avatar}} alt="" />{{else}}{{this.initial}}{{/if}}</span>
                  <span class="gq-sheet__names">
                    {{#if this.currentUser.name}}<b>{{this.currentUser.name}}</b>{{/if}}
                    <small>{{#if this.email}}{{this.email}}{{else}}@{{this.currentUser.username}}{{/if}}</small>
                  </span>
                </div>
                <div class="gq-sheet__plist">
                  <a class="gq-sheet__row" href={{this.summary}}><svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(0.883 0.457) scale(0.952128)" stroke-width="1.785"><rect x="2.6" y="4.2" width="18.8" height="15.6" rx="3" /><circle cx="8.6" cy="10.2" r="2.3" fill="currentColor" stroke="none" /><path d="M5.4 16.4a3.2 3.2 0 0 1 6.4 0" /><path d="M14.6 10h3.8" /><path d="M14.6 13.6h2.4" /></g></svg><span>Summary</span><svg class="gq-sheet__chev" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(-3.054 -2.465) scale(1.209200)" stroke-width="1.406"><path d="m9 4.6 7.4 7.4L9 19.4" /></g></svg></a>
                  <a class="gq-sheet__row" href={{this.activity}}><svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(0.957 -0.750) scale(0.949771)" stroke-width="1.790"><path d="M2.6 14.6h3.8l2.4-7.2 3.4 12 2.8-9.2 1.8 4.4h4.6" /></g></svg><span>Activity</span><svg class="gq-sheet__chev" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(-3.054 -2.465) scale(1.209200)" stroke-width="1.406"><path d="m9 4.6 7.4 7.4L9 19.4" /></g></svg></a>
                  <a class="gq-sheet__row" href={{this.drafts}}><svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(1.586 0.550) scale(0.889943)" stroke-width="1.910"><path d="M5.6 3.6a1.6 1.6 0 0 1 1.6-1.6h6.2l5 5v13.4a1.6 1.6 0 0 1-1.6 1.6H7.2a1.6 1.6 0 0 1-1.6-1.6z" /><path d="M13.4 2v5h5" /><path d="M9.2 11.2h5.6" /><path d="M9.2 14.4h3.4" /><circle cx="10" cy="18" r="1.742" fill="currentColor" stroke="none" /></g></svg><span>Drafts</span><svg class="gq-sheet__chev" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(-3.054 -2.465) scale(1.209200)" stroke-width="1.406"><path d="m9 4.6 7.4 7.4L9 19.4" /></g></svg></a>
                  <a class="gq-sheet__row" href={{this.preferences}}><svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(0.06 0.85) scale(0.995)" stroke-width="1.709"><path d="M3 8h9.6" /><path d="M17.4 8H21" /><path d="M3 16h3.2" /><path d="M11.8 16H21" /><circle cx="15" cy="8" r="2.4" /><circle cx="9" cy="16" r="1.558" fill="currentColor" stroke="none" /></g></svg><span>Preferences</span><svg class="gq-sheet__chev" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="translate(-3.054 -2.465) scale(1.209200)" stroke-width="1.406"><path d="m9 4.6 7.4 7.4L9 19.4" /></g></svg></a>
                  <button type="button" class="gq-sheet__row gq-sheet__out" {{on "click" this.logOut}}><svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" shape-rendering="geometricPrecision"><g transform="matrix(-1 0 0 1 24 0)"><g transform="translate(2.7 2.349) scale(0.967568)" stroke-width="1.757"><path d="M6.55.75h4.75c1.6,0,2.9,1.3,2.9,2.9v12.7c0,1.6-1.3,2.9-2.9,2.9h-4.75" /><path d="M4.35,10h5.4" /><path d="M7.05,7.3l-2.7,2.7 2.7,2.7" /><circle cx="0.77" cy="10" r="1.602" fill="currentColor" stroke="none" /></g></g></svg><span>Log Out</span></button>
                </div>
              </section>
            {{/if}}

          </div>
        {{/in-element}}
      {{/if}}
    </li>
  </template>
}
