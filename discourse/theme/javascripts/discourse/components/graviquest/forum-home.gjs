// The Forum's front page head and each room's head.
//
// 2026-11-18, second pass. The first pass made the front page a list of three
// rooms. Seen live, the owner preferred graviquest.com/forum.html's page,
// which this Forum has now replaced (that URL redirects here): one list of
// every thread, filtered by room with a row of chips, sorted Latest or Top,
// and searchable. So the front page is that page's head, its chips, its
// search and Discourse's own thread list (common.scss draws the list as
// forum.html's table). A room's page keeps its own head, with Open the Topic
// and New thread side by side as in the approved prototype, and the same
// chips with that room lit, so moving between rooms reads as filtering one
// list.
//
// 2026-11-19, third pass. With This Week's Question and House Rules brought
// back from forum.html, the controls around the list were all capsules: the
// room chips, sort chips, a rounded search box and its button. The rooms stay
// chips (they are the Forum's rooms, and read well that way); the rest stops
// being capsules. Search is a plain field with its icon and no button (Enter
// searches), and sort is one segmented control beside it (Latest | Top,
// shaped like the search field, not like a chip, and set apart from the
// table's column names), and the week's question opens its
// thread with a text link.
// House Rules sit under the list (house-rules.gjs, outlet after-topic-list).
//
// 2026-11-19, fourth pass: one page, not two. The front page and a room had
// different heads (the week's question on one, the room's own head on the
// other), so every switch between them moved the row of rooms and the page
// jumped however the scroll was patched. Now every list page (All, Top, each
// room) has the same head and the same week's card, and what belongs to a
// room (its name, its line, Open the Topic and New thread side by side) is a
// band under the row of rooms. Nothing above the row changes, so switching
// is filtering in place: the row stays put without any scroll correction.
// Sort works in a room too (Discourse's /c/<room>/<id>/l/top).
//
// Public rooms and their order are managed in Discourse Category management.
// Native category permissions remain authoritative; no theme release is needed.
import Component from "@glimmer/component";
import { action } from "@ember/object";
import { on } from "@ember/modifier";
import { service } from "@ember/service";
import { modifier } from "ember-modifier";

function publicRoom(category, byId) {
  const seen = new Set();
  while (category) {
    if (category.read_restricted || category.slug === "uncategorized" || seen.has(category.id)) {
      return false;
    }
    seen.add(category.id);
    if (!category.parent_category_id) return true;
    category = byId.get(category.parent_category_id);
  }
  return false;
}

// A Topic's room links back to its published page (forum_rooms.json topic_url),
// as the approved prototype's "Open the Topic" button does.
const TOPIC_PAGES = {
  "ai-in-research": "https://graviquest.com/topic-answer-that-looked-right.html",
};

// This week's question is the current Topic's question (2026-11-19, the
// owner: "the week's question is Topic 01's question"), not a separate room:
// Topic 01's title (backend/core/topic_seed/topic-01.json) and its Discussion
// thread, key "answer-that-looked-right" in the ai-in-research room of
// backend/core/forum_rooms.json. The link goes through the backend's
// /api/forum/open/<key>/, which resolves that key to the thread on Discourse,
// so it follows the backend rather than a thread number written here. When the
// next Topic opens, change these three lines.
const WEEK = {
  topic: "AI in Research",
  question: "Is AI reliable in research?",
  url: "https://graviquest.com/api/forum/open/answer-that-looked-right/",
};

// On a phone the rooms are one line that scrolls sideways; the chosen room is
// brought into that line's view (the line scrolls, never the page). Runs on
// insert and again whenever the chosen room changes.
const revealChosen = modifier((element, [chosen]) => {
  const chip = element.querySelector(".gq-chip.is-active");
  if (!chip || element.scrollWidth <= element.clientWidth) {
    return;
  }
  const pad = parseFloat(getComputedStyle(element).paddingLeft) || 0;
  const left = chip.offsetLeft - element.offsetLeft - pad;
  const right = left + chip.offsetWidth + 2 * pad;
  if (left < element.scrollLeft || right > element.scrollLeft + element.clientWidth) {
    element.scrollLeft = chosen ? left : 0;
  }
});

export default class GraviQuestForumHome extends Component {
  @service site;
  @service currentUser;
  @service composer;
  @service router;

  get category() {
    return this.args.outletArgs?.category;
  }

  get topicPage() {
    return TOPIC_PAGES[this.category?.slug];
  }

  get chips() {
    const categories = this.site.categories || [];
    const byId = new Map(categories.map((c) => [c.id, c]));
    const current = this.category?.id;
    return categories.filter((c) => publicRoom(c, byId))
      .sort((a, b) => (a.position ?? 0) - (b.position ?? 0))
      .map((c) => ({ slug: c.slug, name: c.name, url: c.url, active: c.id === current }));
  }

  // The Explorer directory is backed by Discourse's category collection. It
  // deliberately exposes no fixture content, counts or people from the
  // reference prototype. Native category visibility and permissions remain
  // the source of truth for every room shown here.
  get publicRooms() {
    const categories = this.site.categories || [];
    const byId = new Map(categories.map((c) => [c.id, c]));
    return categories
      .filter((category) => publicRoom(category, byId))
      .sort((a, b) => (a.position ?? 0) - (b.position ?? 0))
      .map((category) => ({
        name: category.name,
        url: category.url,
        description: category.description_text,
        topics: category.topic_count ?? category.topicCount ?? 0,
        posts: category.post_count ?? category.postCount ?? 0,
      }));
  }

  get explorerTabs() {
    return [
      {
        label: "Latest",
        href: this.latestUrl,
        active: this.isLatest,
      },
      {
        label: "Popular",
        href: this.topUrl,
        active: this.isTop,
      },
    ];
  }

  get sort() {
    const name = this.router.currentRouteName || "";
    return name.includes("top") ? "top" : "latest";
  }

  get isLatest() {
    return this.sort === "latest";
  }

  get isTop() {
    return this.sort === "top";
  }

  // Latest and Top for the list in view: the whole Forum, or this room.
  get latestUrl() {
    return this.category ? this.category.url : "/latest";
  }

  get topUrl() {
    return this.category ? `${this.category.url}/l/top?period=all` : "/top?period=all";
  }

  get week() {
    return WEEK;
  }

  // Only admins open rooms and threads (2026-11-22, the owner). Each thread
  // is one opening post by the team; members reply to it, and to each other
  // under it, and like. So Start a Thread and New thread are drawn for an
  // admin only: offered to a member or a visitor, they promised something
  // neither can do.
  get canStartThread() {
    return !!this.currentUser?.admin;
  }

  // An admin's new thread starts in this room.
  @action
  newThread(event) {
    event.preventDefault();
    this.composer.openNewTopic({ category: this.category });
  }

  // Switching room or sort is filtering one list, so the page stays where
  // the reader is. A plain link could reload the whole page, and on every
  // route change Discourse's route-scroll-manager sends a new page to the top
  // with one document.scrollingElement.scrollTo(). So the switch goes through
  // the router and swallows that one scrollTo: an own property that deletes
  // itself when called, or after three seconds if it never is, and only if a
  // later switch has not put its own in place. The head above the row is the
  // same on every list page, so nothing else needs correcting. A modified
  // click (new tab, new window) is left to the browser.
  @action
  switchList(event) {
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
      return;
    }
    event.preventDefault();
    const scroller = document.scrollingElement;
    const release = () => {
      if (scroller.scrollTo === release) {
        delete scroller.scrollTo;
      }
    };
    scroller.scrollTo = release;
    setTimeout(release, 3000);
    // A redirect inside the transition rejects it with TransitionAborted; the
    // redirected transition still lands.
    this.router.transitionTo(event.currentTarget.getAttribute("href")).catch(() => {});
  }

  <template>
    <header class="gq-page-top gq-forum-home">
      <div>
        <span class="gq-eyebrow">Community · Forum</span>
        <h1>Forum</h1>
        <p class="gq-lead">Discuss each Topic’s question, share what you found, and ask about GraviQuest itself. Every thread is open to read.</p>
      </div>
      {{! Admins only. In a room, New thread in the room's band is this
          action; the head keeps the button's place so nothing above the
          rooms moves. }}
      {{#if this.canStartThread}}
        <a class="btn btn-primary gq-page-top__action {{if this.category 'gq-is-held'}}" href="/new-topic" aria-hidden={{if this.category "true"}} tabindex={{if this.category "-1"}}>Start a Thread</a>
      {{/if}}
    </header>
    <section class="gq-week" aria-labelledby="gq-week-title">
      <div class="gq-week__text">
        <h2 class="gq-week__label" id="gq-week-title">This Week’s Question · {{this.week.topic}}</h2>
        <p class="gq-week__question">{{this.week.question}}</p>
        <a class="gq-week__link" href={{this.week.url}}>Join the Thread <span aria-hidden="true">→</span></a>
      </div>
      {{! Topic 01's artwork, "Where they part" (2026-11-29, replacing the
          dipping well line): one line draws a protein, a helix, a loop and a
          beta hairpin as two arrows, and a dotted prediction leaves the loop
          at the brand's dot. The full-size files are
          assets/img/topic-01/art/ in the site repo. Decoration only; colours
          come from the theme's tokens in common.scss (.gq-week__art). }}
      <svg class="gq-week__art" viewBox="590 330 1180 540" aria-hidden="true" focusable="false"><path class="gq-week__art-back" d="M999,462L996,461L994,457L992,452L990,444L990,434L990,424L991,412L993,400L995,388L999,376L1004,366L1010,356L1016,348L1023,343L1031,339L1038,338M1077,462L1074,461L1072,457L1070,452L1068,444L1068,434L1068,424L1069,412L1071,400L1073,388L1077,376L1082,366L1088,356L1094,348L1101,343L1109,339L1116,338M1155,462L1152,461L1150,457L1148,452L1146,444L1146,434L1146,424L1147,412L1149,400L1151,388L1155,376L1160,366L1166,356L1172,348L1179,343L1187,339L1194,338M1233,462L1230,461L1228,457L1226,452L1224,444L1224,434L1224,424L1225,412L1227,400L1229,388L1233,376L1238,366L1244,356L1250,348L1257,343L1265,339L1272,338" /><path d="M600,700C780,700 800,338 960,338M960,338L968,339L975,343L982,348L988,356L994,366L999,376L1003,388L1006,400L1008,412L1008,424L1009,434L1008,444L1006,452L1004,457L1002,461L999,462M1038,338L1046,339L1053,343L1060,348L1066,356L1072,366L1077,376L1081,388L1084,400L1086,412L1086,424L1087,434L1086,444L1084,452L1082,457L1080,461L1077,462M1116,338L1124,339L1131,343L1138,348L1144,356L1150,366L1155,376L1159,388L1162,400L1164,412L1164,424L1165,434L1164,444L1162,452L1160,457L1158,461L1155,462M1194,338L1202,339L1209,343L1216,348L1222,356L1228,366L1233,376L1237,388L1240,400L1242,412L1242,424L1243,434L1242,444L1240,452L1238,457L1236,461L1233,462M1272,338L1280,339L1287,343L1294,348L1300,356L1306,366L1311,376L1315,388L1318,400L1320,412L1320,424L1321,434L1320,444L1318,452L1316,457L1314,461L1311,462M1311,462L1520,462L1528,462L1534,462L1540,463L1545,463L1550,464L1554,465L1559,466L1563,468L1567,469L1570,471L1574,472L1578,474L1581,476L1584,479L1587,481L1590,484L1592,486L1595,489L1597,492L1599,495L1601,499L1603,502L1605,506L1606,510L1608,514L1609,518L1610,522L1611,527L1611,532L1612,537L1612,543L1612,551L1612,559L1612,565L1611,570L1611,575L1610,580L1609,584L1608,588L1606,592L1605,596L1603,600L1601,603L1599,607L1597,610L1595,613L1592,616L1590,618L1587,621L1584,623L1581,626L1578,628L1574,630L1570,632L1567,633L1563,635L1559,636L1554,637L1550,638L1545,639L1540,639L1534,640L1528,640L1520,640L1500,640M1500,631C1500,627 1498,624 1493,624L1135,624C1131,624 1128,622 1128,617L1128,615C1128,611 1126,609 1122,612L1086,636C1082,639 1082,641 1086,644L1122,668C1126,671 1128,670 1128,665L1128,663C1128,659 1131,656 1135,656L1493,656C1498,656 1500,654 1500,649ZM1080,640L1076,640L1072,640L1069,640L1067,641L1064,641L1061,642L1059,642L1057,643L1055,644L1053,644L1051,645L1049,646L1047,647L1045,648L1044,650L1042,651L1041,652L1039,654L1038,655L1037,657L1036,659L1035,660L1034,662L1033,664L1032,666L1032,668L1031,671L1031,673L1030,675L1030,678L1030,681L1030,685L1030,689L1030,692L1030,695L1031,697L1031,700L1032,702L1032,704L1033,706L1034,708L1035,710L1036,711L1037,713L1038,715L1039,716L1041,718L1042,719L1044,720L1045,722L1047,723L1049,724L1051,725L1053,726L1055,727L1057,727L1059,728L1061,728L1064,729L1067,729L1069,730L1072,730L1076,730L1080,730M1080,721C1080,717 1083,714 1087,714L1445,714C1450,714 1452,712 1452,707L1452,705C1452,701 1454,699 1458,702L1494,726C1498,729 1498,731 1494,734L1458,758C1454,761 1452,760 1452,755L1452,753C1452,749 1450,746 1445,746L1087,746C1083,746 1080,744 1080,739ZM1500,730C1650,730 1610,860 1760,860" /><path class="gq-week__art-ghost" d="M1612,551L1618,559L1624,566L1630,572L1635,578L1639,584L1643,590L1646,595L1649,601L1651,606L1651,612L1651,617L1650,622L1649,626L1646,631L1643,635L1638,638L1633,641L1628,644L1621,647L1614,649L1607,650L1600,651L1592,652L1584,652L1576,652L1567,651L1559,650L1552,648L1544,647L1536,645L1529,643L1520,640" /><circle cx="1612" cy="551" r="22" /></svg>
    </section>
    <div class="gq-filters">
      <nav class="gq-chips" aria-label="Rooms" {{revealChosen this.category.slug}}>
        <a class="gq-chip {{unless this.category 'is-active'}}" href="/latest" aria-current={{unless this.category "page"}} {{on "click" this.switchList}}>All</a>
        {{#each this.chips key="slug" as |chip|}}
          <a class="gq-chip {{if chip.active 'is-active'}}" href={{chip.url}} data-room={{chip.slug}} aria-current={{if chip.active "page"}} {{on "click" this.switchList}}>{{chip.name}}</a>
        {{/each}}
      </nav>
      <div class="gq-tools">
        <nav class="gq-sort" aria-label="Sort threads">
          <a class="gq-sort__option {{if this.isLatest 'is-active'}}" href={{this.latestUrl}} aria-current={{if this.isLatest "page"}} {{on "click" this.switchList}}>Latest</a>
          <a class="gq-sort__option {{if this.isTop 'is-active'}}" href={{this.topUrl}} aria-current={{if this.isTop "page"}} {{on "click" this.switchList}}>Top</a>
        </nav>
        <form class="gq-search" action="/search" method="get" role="search">
          <input type="search" name="q" placeholder="Search rooms, threads, tags…" aria-label="Search rooms, threads and tags" />
        </form>
      </div>
    </div>
    {{! Explorer controls use native Discourse routes. Saved is only shown
        for an authenticated member and therefore never promises a guest a
        private list. }}
    <section class="gq-explorer" aria-labelledby="gq-explorer-title">
      <div class="gq-explorer__heading">
        <div>
          <span class="gq-eyebrow">Forum Explorer</span>
          <h2 id="gq-explorer-title">Find a conversation</h2>
          <p>Browse live rooms and open discussions from the GraviQuest community.</p>
        </div>
        <a class="gq-explorer__directory" href="/categories">Browse all rooms <span aria-hidden="true">→</span></a>
      </div>
      <div class="gq-explorer__tabs" role="navigation" aria-label="Forum views">
        {{#each this.explorerTabs as |item|}}
          <a class="gq-explorer__tab {{if item.active 'is-active'}}" href={{item.href}} aria-current={{if item.active "page"}} {{on "click" this.switchList}}>{{item.label}}</a>
        {{/each}}
        {{#if this.currentUser}}
          <a class="gq-explorer__tab" href="/my/activity/bookmarks">Saved</a>
        {{/if}}
      </div>
      {{#unless this.category}}
        <div class="gq-room-directory" aria-label="Explore rooms">
          {{#each this.publicRooms as |room|}}
            <a class="gq-room-card" href={{room.url}}>
              <span class="gq-room-card__name">{{room.name}}</span>
              {{#if room.description}}
                <span class="gq-room-card__description">{{room.description}}</span>
              {{/if}}
              <span class="gq-room-card__meta">{{room.topics}} threads · {{room.posts}} posts <span aria-hidden="true">→</span></span>
            </a>
          {{/each}}
        </div>
      {{/unless}}
    </section>
    {{#if this.category}}
      <section class="gq-room" aria-labelledby="gq-room-title">
        <div class="gq-room__text">
          <h2 class="gq-room__title" id="gq-room-title">{{this.category.name}}</h2>
          {{#if this.category.description_text}}
            <p class="gq-room__lead">{{this.category.description_text}}</p>
          {{/if}}
        </div>
        <div class="gq-room__actions">
          {{#if this.topicPage}}
            <a class="btn btn-default" href={{this.topicPage}}>Open the Topic</a>
          {{/if}}
          {{#if this.canStartThread}}
            <a class="btn btn-primary gq-new-thread" href="/new-topic" {{on "click" this.newThread}}>New thread</a>
          {{/if}}
        </div>
      </section>
    {{/if}}
  </template>
}
