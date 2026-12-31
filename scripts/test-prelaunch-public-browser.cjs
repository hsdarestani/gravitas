"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const { chromium, firefox, webkit, devices } = require("playwright-core");
const engine = process.env.GQ_TEST_ENGINE || "chromium";

const root = path.resolve(process.env.GQ_WEB_ROOT || path.join(__dirname, ".."));
const origin = "https://graviquest.test";
const topicUrl = origin + "/topic-is-ai-reliable-in-research";
const essayHtml = (label) => '<p>Introduction.</p>' + Array.from({ length: 6 }, (_, index) =>
  '<h4>' + label + ' section ' + (index + 1) + '</h4>' + '<p>' +
  'A paragraph gives the section enough room to scroll. '.repeat(30) + '</p>').join("");
const item = {
  slug: "answer-that-looked-right",
  kind: "topic",
  public_slug: "is-ai-reliable-in-research",
  title: "Test research topic",
  topic_data: {
    videos: [
      { role: "teaser", title: "Teaser", youtube_url: "https://youtu.be/aaaaaaaaaaa", source_type: "youtube" },
      { title: "First video", youtube_url: "https://youtu.be/bbbbbbbbbbb", source_type: "youtube" },
      { title: "Second video", youtube_url: "https://youtu.be/ccccccccccc", source_type: "youtube" },
      { title: "Next video", source_type: "none" }
    ],
    timeline: [
      { date: "2008", title: "First milestone", description: "Short description." },
      { date: "2020", title: "Second milestone", description: "The complete milestone description. ".repeat(30), why: "Why it matters." },
      { date: "2024", title: "Third milestone", description: "Another milestone." }
    ]
  }
};

const mime = { ".html": "text/html", ".js": "application/javascript", ".css": "text/css",
  ".svg": "image/svg+xml", ".woff2": "font/woff2", ".webp": "image/webp", ".png": "image/png", ".jpg": "image/jpeg" };

async function fixtures(context, { failTopicsOnce = false, topicReady = null, host = origin, member = false } = {}) {
  const calls = { topics: 0, essays: 0, forum: 0, labs: 0 };
  await context.route("**/*", async route => {
    const url = new URL(route.request().url());
    if (url.hostname === "www.youtube-nocookie.com") {
      return route.fulfill({ contentType: "text/html", body: "<title>Local YouTube fixture</title>" });
    }
    if (url.origin !== host) return route.abort();
    let filename = url.pathname;
    if (filename === "/") filename = "/index.html";
    if (filename === "/lab") filename = "/lab.html";
    if (filename === "/learn") filename = "/learn.html";
    if (["/about","/newsletter","/privacy","/impressum","/prelaunch-feedback","/topic"].includes(filename)) filename += ".html";
    if (filename === "/community") filename = "/community.html";
    if (filename === "/topic-is-ai-reliable-in-research" || filename === "/topic-answer-that-looked-right") filename = "/topic-answer-that-looked-right.html";
    if (filename === "/topics") {
      const body = await fs.readFile(path.join(root, "topics.html"), "utf8");
      // Production serves the checked-in script and injects an unversioned copy.
      return route.fulfill({ contentType: "text/html", body: body.replace("</body>", '<script src="/assets/cms-live.js" defer></script></body>') });
    }
    if (filename === "/api/content/answer-that-looked-right/") {
      if (topicReady) await topicReady;
      return route.fulfill({ json: { item } });
    }
    if (filename === "/api/content/") {
      calls.topics += 1;
      if (failTopicsOnce && calls.topics === 1) return route.fulfill({ status: 503, json: { ok: false } });
      return route.fulfill({ json: { items: url.searchParams.get("limit") === "100" ? [item, { kind: "article", title: "Excluded item", slug: "workspace-internal" }] : [item] } });
    }
    if (filename === "/api/topics/answer-that-looked-right/essays/") {
      calls.essays += 1;
      return route.fulfill({ json: { essays: {
        first: { essay: 1, title: "First Essay", level: "undergrad", html: essayHtml("First") },
        second: { essay: 2, title: "Second Essay", level: "researcher", html: essayHtml("Second") }
      } } });
    }
    if (filename === "/api/forum/discussions/answer-that-looked-right/") {
      calls.forum += 1;
      return route.fulfill({ json: { discussion: { url: "https://forum.graviquest.com/" }, posts: [] } });
    }
    if (filename === "/api/labs/") {
      calls.labs += 1;
      return route.fulfill({ json: { labs: [{ slug: "science-universe", ready: true, title: "Fixture Lab" }] } });
    }
    if (filename === "/api/auth/me/") return route.fulfill({ json: { authenticated: member, user: member ? { email: "reader@example.test", name: "Reader" } : null } });
    if (filename.startsWith("/api/topics/") && filename.endsWith("/reaction/")) {
      return route.fulfill({ json: { reaction: { useful: 0, not_for_me: 0 } } });
    }
    if (filename.startsWith("/api/")) return route.fulfill({ json: {} });
    try {
      const body = await fs.readFile(path.join(root, filename.slice(1)));
      return route.fulfill({ body, contentType: mime[path.extname(filename)] || "application/octet-stream" });
    } catch (error) {
      if (error.code !== "ENOENT") throw error;
      return route.fulfill({ status: 404, body: "Fixture file absent" });
    }
  });
  return calls;
}

async function assertAnchor(page, id) {
  await page.waitForFunction((id) => {
    const heading = document.getElementById(id);
    return heading && document.activeElement === heading;
  }, id);
  const position = await page.locator("#" + id).evaluate(heading => new Promise(resolve => {
    const header = document.querySelector(".g-header, header");
    const rail = document.querySelector(".tq-toc");
    const started = performance.now();
    let stableSince;
    function frame(now) {
      const top = heading.getBoundingClientRect().top;
      // On a phone the rail is a sheet; the section line and the essay switch stay over the text.
      const over = matchMedia("(max-width: 760px)").matches ? [".tqm-bar", ".tq-modes"].map(s => document.querySelector(s))
        : matchMedia("(max-width: 1000px)").matches ? [rail] : [];
      const edge = header.offsetHeight + over.reduce((sum, el) => sum + (el ? el.offsetHeight : 0), 0);
      if (top >= edge + 6 && top <= edge + 35 && document.fonts.status === "loaded") {
        stableSince ??= now;
      } else {
        stableSince = undefined;
      }
      if ((stableSince !== undefined && now - stableSince >= 160) || now - started >= 5000) {
        resolve({ top, edge, stable: stableSince !== undefined && now - stableSince >= 160 });
      } else {
        requestAnimationFrame(frame);
      }
    }
    requestAnimationFrame(frame);
  }));
  assert.ok(position.stable, JSON.stringify(position));
}

async function testDesktop(browser) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
  const calls = await fixtures(context);
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.addInitScript(() => {
    window.shareCalls = [];
    Object.defineProperty(navigator, "share", { configurable: true, value: data => {
      window.shareCalls.push(data);
      return window.shareFailure ? Promise.reject(new Error("Native share unavailable")) : Promise.resolve();
    } });
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: {
      writeText: value => { window.clipboardValue = value; return Promise.resolve(); }
    } });
  });

  await page.goto(topicUrl + "?utm_source=fixture#video");
  const frame = page.locator("#video iframe");
  await page.getByRole("button", { name: "Play First video" }).click();
  assert.match(await frame.getAttribute("src"), /bbbbbbbbbbb\?playsinline=1&autoplay=1/);
  assert.equal(await frame.getAttribute("referrerpolicy"), "strict-origin-when-cross-origin");
  assert.equal(await page.locator("#video .tq-stage__fallback a").getAttribute("href"), "https://youtu.be/bbbbbbbbbbb");
  await page.locator('#video [data-video="1"]').click();
  assert.equal(await frame.count(), 0, "Switching videos must destroy the earlier frame immediately");
  await page.getByRole("button", { name: "Play Second video" }).click();
  assert.equal(await frame.count(), 1);
  assert.match(await frame.getAttribute("src"), /ccccccccccc/);
  await page.goBack();
  await page.getByRole("button", { name: "Play First video" }).click();
  await page.getByRole("link", { name: /Overview The question/ }).click();
  assert.equal(await frame.count(), 0, "Leaving Videos must destroy the frame");
  await page.getByRole("button", { name: "Play Teaser" }).click();
  await page.getByRole("link", { name: /Essays Read it/ }).click();
  assert.equal(await page.locator("#overview iframe").count(), 0);
  await page.getByRole("tab", { name: "In depth" }).click();
  await page.locator('.tq-toc__kids a[href="#essay-1-first-section-3"]').click();
  await assertAnchor(page, "essay-1-first-section-3");
  assert.match(page.url(), /#essay-1-first-section-3$/);
  await page.reload();
  await assertAnchor(page, "essay-1-first-section-3");
  await page.getByRole("button", { name: "Share this essay" }).click();
  assert.equal(await page.evaluate(() => window.shareCalls[0].url),
    topicUrl + "?essay=1#essay-1");
  await page.evaluate(() => { window.shareFailure = true; });
  await page.getByRole("button", { name: "Link shared" }).click();
  assert.equal(await page.evaluate(() => window.clipboardValue),
    topicUrl + "?essay=1#essay-1");

  const direct = await context.newPage();
  direct.on("pageerror", error => errors.push(error.message));
  await direct.goto(topicUrl + "#essay-2-second-section-4");
  await assertAnchor(direct, "essay-2-second-section-4");
  assert.equal(await direct.locator('#video .tq-pick__item[aria-disabled=true]').count(), 1);
  await direct.getByRole("link", { name: /Videos Watch the story/ }).click();
  assert.match(await direct.locator('#video .tq-pick__item[aria-disabled=true]').innerText(), /Planned for a future release/i);
  assert.equal(calls.forum, 3, "The Timeline and Forum room share one main thread request per document");
  // The fragment is optional for clients: the server-visible selector must
  // open the same Essay even when the link is fetched with no hash.
  await direct.goto(topicUrl + "?essay=2");
  await direct.locator('#essay [data-essay-pick="1"][aria-current="true"]').waitFor({ state: "visible" });
  assert.deepEqual(errors, []);
  await context.close();
}

async function testMobile(browser) {
  const context = await browser.newContext({ ...devices[engine === "webkit" ? "iPhone 13" : "Pixel 7"], ...(engine === "firefox" ? { isMobile: false } : {}), reducedMotion: "reduce" });
  let startLoading;
  const topicReady = new Promise(resolve => { startLoading = resolve; });
  const calls = await fixtures(context, { topicReady });
  const page = await context.newPage();
  await page.goto(topicUrl + "#essay-2-second-section-4");
  try {
    assert.equal(await page.locator("[data-topic-01-shell]").getAttribute("aria-busy"), "true");
    const footer = await page.locator(".g-footer").first().evaluate(element => ({
      top: element.getBoundingClientRect().top, viewport: innerHeight
    }));
    assert.ok(footer.top >= footer.viewport - 2, JSON.stringify(footer));
    assert.equal(calls.essays, 1, "The Essay request starts before the Topic request finishes");
  } finally {
    startLoading();
  }
  await assertAnchor(page, "essay-2-second-section-4");
  const contents = page.getByRole("button", { name: /Open contents/ });
  const sheet = page.getByRole("dialog");
  // The line and Pulsar leave while reading down and return on the way up.
  const launcher = page.locator(".gchat__btn");
  // A first touch ends the opening alignment, as it does for a reader.
  await page.evaluate(() => window.dispatchEvent(new Event("touchstart", { bubbles: true })));
  await page.evaluate(() => scrollBy({ top: 200, behavior: "instant" }));
  await contents.waitFor({ state: "hidden" });
  await launcher.waitFor({ state: "hidden" });
  await page.evaluate(() => scrollBy({ top: -100, behavior: "instant" }));
  await launcher.waitFor({ state: "visible" });
  await contents.click();
  await sheet.locator('a[href="#essay-2-second-section-2"]').click();
  await sheet.waitFor({ state: "detached" });
  await assertAnchor(page, "essay-2-second-section-2");
  await page.evaluate(() => scrollBy({ top: -100, behavior: "instant" }));
  await contents.click();
  await page.keyboard.press("Escape");
  await sheet.waitFor({ state: "detached" });
  await contents.click();
  await sheet.locator("[data-toc-go=timeline]").click();
  const track = page.locator("#timeline [role=tablist]");
  const documentY = () => track.evaluate(el => Math.round(el.getBoundingClientRect().top + scrollY));
  const positions = [];
  for (const tab of await track.getByRole("tab").all()) {
    await tab.click();
    positions.push(await documentY());
    const panel = page.locator("#timeline").getByRole("tabpanel");
    await panel.waitFor({ timeout: 5000 });
    assert.equal(await panel.count(), 1);
  }
  assert.ok(Math.max(...positions) - Math.min(...positions) <= 1, JSON.stringify(positions));
  await track.getByRole("tab", { selected: true }).press("Home");
  assert.match(await track.getByRole("tab", { selected: true }).innerText(), /2008/);
  await page.goBack();
  await assertAnchor(page, "essay-2-second-section-2");

  await context.close();
}

// Touch is driven over CDP, so Chromium only. Motion stays on: under reduced
// motion the figures stand still and the hold is off.
async function testHeroTouch(browser) {
  if (engine !== "chromium") return;
  const context = await browser.newContext({ ...devices["Pixel 7"], reducedMotion: "no-preference" });
  await fixtures(context);
  const page = await context.newPage();
  // Every hero figure: a swipe scrolls the page, a held finger plays instead.
  const session = await context.newCDPSession(page);
  const drag = async (box, holdMs) => {
    const x = Math.round(box.x + box.width / 2);
    const y = Math.round(box.y + box.height / 2);
    await session.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y }] });
    await page.waitForTimeout(holdMs);
    for (let offset = 16; offset <= 160; offset += 16) {
      await session.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x, y: y - offset }] });
    }
    await session.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
  };
  for (const pathname of ["/", "/topics", "/learn", "/lab", "/community"]) {
    await page.goto(origin + pathname);
    const hit = page.locator(".lp-orbit__hit");
    await hit.evaluate(el => el.scrollIntoView({ block: "center", behavior: "instant" }));
    await page.evaluate(() => {
      window.heroTouch = { moves: 0, cancels: 0 };
      const hero = document.getElementById("top");
      hero.addEventListener("pointermove", () => { window.heroTouch.moves += 1; });
      hero.addEventListener("pointercancel", () => { window.heroTouch.cancels += 1; });
    });
    const before = await page.evaluate(() => scrollY);
    await drag(await hit.boundingBox(), 350);
    await page.waitForTimeout(150);
    const held = await page.evaluate(() => ({ y: scrollY, ...window.heroTouch }));
    assert.equal(held.y, before, pathname + ": a held drag must not scroll");
    assert.equal(held.cancels, 0, pathname + ": a held drag must stay with the figure");
    assert.ok(held.moves >= 5, pathname + ": the figure must receive the held drag");
    await drag(await hit.boundingBox(), 0);
    await page.waitForFunction(before => scrollY > before + 50, before, { timeout: 5000 })
      .catch(() => assert.fail(pathname + ": a swipe on the hero figure must scroll the page"));
  }
  await context.close();
}

async function testTopicsAndReel(browser) {
  const context = await browser.newContext({ reducedMotion: "reduce" });
  const calls = await fixtures(context, { failTopicsOnce: true });
  const page = await context.newPage();
  await page.goto(origin + "/topics");
  const retry = page.getByRole("button", { name: "Try again" });
  await retry.waitFor();
  assert.equal(calls.topics, 1, "Duplicate script inclusion must not make a second request");
  await retry.click();
  await page.getByRole("heading", { name: "Test research topic" }).waitFor();
  assert.equal(calls.topics, 2);
  await page.goto(origin + "/#start");
  const count = page.locator("[data-rail-count]");
  const last = await page.locator(".trail__panel").count();
  await page.getByRole("button", { name: "Previous panel" }).click();
  assert.equal((await count.innerText()).trim(), "0" + last + " / 0" + last);
  await page.getByRole("button", { name: "Next panel" }).click();
  assert.equal((await count.innerText()).trim(), "01 / 0" + last);
  await page.locator(".trail__rail").press("ArrowLeft");
  assert.equal((await count.innerText()).trim(), "0" + last + " / 0" + last);
  await context.close();
}

async function testTopicShelf(browser) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
  await fixtures(context);
  const poster = "/api/content/media/test-poster.svg/";
  const still = "/api/content/media/test-still.svg/";
  const missing = "/api/content/media/missing.svg/";
  const media = '<svg xmlns="http://www.w3.org/2000/svg" width="160" height="90"><rect width="160" height="90" fill="#003049"/></svg>';
  await context.route(origin + "/api/content/media/**", route => {
    const pathname = new URL(route.request().url()).pathname;
    return pathname === missing ? route.fulfill({ status: 404 }) : route.fulfill({ contentType: "image/svg+xml", body: media });
  });
  const published = { slug: "test-card", title: "Test research topic", summary: "Test summary", updated_at: "2026-12-17T00:00:00Z",
    topic_data: { page_url: "/topic-answer-that-looked-right", tags: ["AI", "Life sciences"], essay_source: "publication", timeline: [{}], sources: [{}],
      videos: [{ title: "First video", source_type: "youtube", youtube_url: "https://youtu.be/bbbbbbbbbbb", poster_url: poster },
        { title: "Planned video", source_type: "none" }], stills: [{ image_url: still }] } };
  const broken = { ...published, slug: "broken", title: "Fallback topic", topic_data: { videos: [
    { title: "First video", source_type: "youtube", youtube_url: "https://youtu.be/bbbbbbbbbbb", poster_url: missing }], stills: [{ image_url: still }] } };
  const empty = { ...published, slug: "empty", title: "No image topic", topic_data: { videos: [
    { title: "First video", source_type: "youtube", youtube_url: "https://youtu.be/bbbbbbbbbbb", poster_url: missing }], stills: [{ image_url: "//external.invalid/image.png" }] } };
  await context.route(/^https:\/\/graviquest\.test\/api\/content\/\?kind=topic&limit=50$/, route => route.fulfill({ json: { items: [published, broken, empty] } }));
  const page = await context.newPage();
  await page.goto(origin + "/topics#all");
  const cards = page.locator("a.tp-card");
  await cards.first().waitFor();
  assert.equal(await cards.count(), 3);
  assert.equal(await cards.first().getAttribute("href"), "/topic-answer-that-looked-right");
  assert.match(await cards.first().innerText(), /Test summary/);
  assert.match(await cards.first().innerText(), /\+1 video in the works/);
  assert.match(await cards.first().innerText(), /Essay/);
  assert.match(await cards.first().innerText(), /Updated 17 Dec 2026/);
  assert.equal(await page.locator("div.tp-card").count(), 1);
  assert.equal(await page.locator("div.tp-card a").getAttribute("href"), "/community");
  for (const [index, expected] of [[0, poster], [1, still]]) {
    const img = cards.nth(index).locator("img");
    await img.scrollIntoViewIfNeeded();
    await page.waitForFunction(({ index, expected }) => {
      const img = document.querySelectorAll("a.tp-card")[index].querySelector("img");
      return img && img.getAttribute("src") === expected && img.complete && img.naturalWidth > 0;
    }, { index, expected });
  }
  await cards.nth(2).scrollIntoViewIfNeeded();
  await cards.nth(2).locator("img").waitFor({ state: "detached" });
  assert.equal(await cards.nth(2).locator(".g-well").count(), 1);
  assert.equal(await page.locator("[data-topic-shelf-fallback]").isVisible(), false);
  assert.equal(await page.getByRole("link", { name: "Discuss: Test research topic" }).getAttribute("href"), "/topic-answer-that-looked-right#talk");
  assert.equal(await page.locator("[data-topic-progress] a.tp-card, [data-topic-planned] a.tp-card").count(), 0);
  // A hashtag filters by subject alone, and takes narrower subjects with it.
  const visible = page.locator(".tp-shelf > :not(.is-hidden)");
  const box = page.getByRole("searchbox", { name: "Search Topics" });
  await cards.first().locator('[data-tag="AI"]').click();
  assert.equal(await box.inputValue(), "#AI");
  assert.equal(await visible.count(), 4);
  assert.equal(await visible.locator('[data-tag="AI in Biology"]').count(), 1);
  assert.equal(await visible.locator('[data-tag="Physics"]').count(), 0);
  assert.equal(new URL(page.url()).searchParams.get("tag"), "AI");
  await box.fill("");
  assert.equal(new URL(page.url()).search, "");
  await page.goto(origin + "/topics?tag=AI%20in%20biology#all");
  await cards.first().waitFor({ state: "attached" });
  assert.equal(await box.inputValue(), "#AI in Biology");
  assert.equal(await visible.count(), 1);
  assert.equal(await visible.getAttribute("data-topic-planned"), "");
  await box.fill("");
  for (const width of [1440, 390, 320]) {
    await page.setViewportSize({ width, height: 900 });
    // WebKit can acknowledge a resize before the viewport media queries settle.
    await page.waitForFunction(({ width, columns }) => {
      const shelf = document.querySelector(".tp-shelf");
      return Math.abs(innerWidth - width) <= 1 && shelf && getComputedStyle(shelf).gridTemplateColumns.split(" ").length === columns;
    }, { width, columns: width === 1440 ? 3 : 1 });
    const dimensions = await page.locator(".tp-shelf").evaluate(el => ({
      columns: getComputedStyle(el).gridTemplateColumns.split(" ").length,
      overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth
    }));
    assert.equal(dimensions.columns, width === 1440 ? 3 : 1);
    assert.ok(dimensions.overflow <= 1, JSON.stringify(dimensions));
  }
  await context.close();
}

async function testPublicLayout(browser) {
  const context = await browser.newContext({ viewport: { width: 320, height: 720 } });
  const calls = await fixtures(context);
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.goto(origin + "/lab");
  await page.getByRole("heading", { name: "Fixture Lab" }).waitFor();
  assert.equal(calls.labs, 1, "The Lab landing card needs one registry request");
  const hero = page.getByRole("heading", { level: 1 });
  assert.equal(await hero.evaluate(el => getComputedStyle(el).fontWeight), "800");
  await page.evaluate(() => document.documentElement.setAttribute("data-theme", "light"));
  assert.equal(await hero.evaluate(el => getComputedStyle(el).fontWeight), "900");
  await page.evaluate(() => document.documentElement.setAttribute("data-theme", "dark"));
  assert.equal(calls.topics, 0, "Opening Lab must not fetch the Topics catalog");

  for (const width of [320, 390, 768, 905, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    for (const route of ["/", "/topics", "/lab", "/learn", "/community"]) {
      await page.goto(origin + route);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      assert.ok(overflow <= 1, route + " overflow at " + width + "px: " + overflow);
      assert.equal(await page.getByRole("button", { name: "Search GraviQuest" }).count(), 0);
    }
  }
  assert.deepEqual(errors, []);
  await context.close();
}

async function testShellHistory(browser) {
  const context = await browser.newContext({ viewport: {width: 1280, height: 720}, reducedMotion:"reduce" });
  try {
    await fixtures(context);
    const page = await context.newPage();
    const errors = [], documents = [];
    page.on("pageerror", e => errors.push(e.message));
    page.on("request", r => {
      if (r.isNavigationRequest() && r.frame() === page.mainFrame()) documents.push(r.url());
    });
    await page.goto(origin + "/learn");
    await page.evaluate(() => {
      window.initialHeader = document.querySelector(".g-header");
      window.initialTitle = document.title;
      window.initialDescription = document.querySelector('meta[name=description]').content;
      window.visits = [];
      window.addEventListener("gq:navigation", event => visits.push(event.detail.page));
      scrollTo({top:250, behavior:"instant"});
      document.querySelector('.g-nav a[href="/lab"]').click();
    });
    await page.waitForSelector('main[data-gq-page=lab]');
    await page.waitForSelector("html[data-ws-selects]");
    assert.ok(await page.evaluate(() => document.title !== initialTitle &&
      document.querySelector('meta[name=description]').content !== initialDescription));
    await page.evaluate(() => scrollTo({top:document.body.scrollHeight,behavior:"instant"}));
    await page.goBack();
    await page.waitForSelector('main[data-gq-page=learn]');
    await page.waitForFunction(() => Math.abs(scrollY - 250) <= 2);
    await page.locator('a[href="#paths"]').first().click();
    await page.waitForURL(origin + "/learn#paths");
    await page.waitForFunction(() => document.querySelector("#paths").getBoundingClientRect().top < innerHeight);
    assert.deepEqual(await page.evaluate(() => visits), ["lab","learn"]);
    assert.ok(await page.evaluate(() => document.querySelector(".g-header") === initialHeader &&
      document.title === initialTitle && document.querySelector('meta[name=description]').content === initialDescription));
    assert.deepEqual(documents, [origin + "/learn"]);
    await page.goto(origin + "/newsletter");
    await page.evaluate(() => {
      window.initialHeader = document.querySelector(".g-header");
      scrollTo({top:document.body.scrollHeight,behavior:"instant"});
      document.querySelector('.g-nav a[href="/topics"]').click();
    });
    const topicLink = page.locator('#main a[href*="/topic?slug="]').first();
    await topicLink.click();
    await page.locator("main[data-topic-shell] h1").filter({hasText:"Test research topic"}).waitFor();
    await page.evaluate(() => scrollTo({top:document.body.scrollHeight,behavior:"instant"}));
    assert.deepEqual(documents, [origin + "/learn", origin + "/newsletter"]);
    assert.ok(await page.evaluate(() => document.querySelector(".g-header") === initialHeader));
    assert.deepEqual(errors, []);
  } finally { await context.close(); }
}

// The real hostname exercises the published-copy guard. All traffic is intercepted.
async function testPublicNavigation(browser) {
  if (engine !== "chromium") return;
  const host = "https://graviquest.com";
  for (const mobile of [false, true]) for (const member of [false, true]) {
    const theme = mobile !== member ? "light" : "dark";
    const context = await browser.newContext({
      viewport: mobile ? { width: 390, height: 844 } : { width: 1366, height: 800 },
      isMobile: mobile, hasTouch: mobile, reducedMotion: member ? "reduce" : "no-preference", serviceWorkers: "block"
    });
    try {
      await fixtures(context, { host, member });
      await context.addCookies([{ name: "__Host-gq-session-ui", secure: true, url: host + "/",
        value: (member ? "a".repeat(24) : "guest") + "." + (Math.floor(Date.now()/1000)+3600) }]);
      await context.addInitScript(theme => {
        localStorage.setItem("gravitas:theme", theme);
        // The API fixture serves files directly. Model the browser's final response
        // for the featured topic alias, which redirects on the real server.
        const fetchPage = window.fetch.bind(window);
        window.fetch = async (input, options) => {
          if (!(input instanceof URL) || input.pathname !== "/topic-is-ai-reliable-in-research") {
            return fetchPage(input, options);
          }
          const target = new URL(input);
          target.pathname = "/topic-answer-that-looked-right";
          const response = await fetchPage(target, options);
          Object.defineProperties(response, {
            redirected: { value: true },
            url: { value: target.href }
          });
          return response;
        };
      }, theme);
      const page = await context.newPage();
      page.setDefaultTimeout(15000);
      const errors = [], copies = [], documents = [];
      page.on("request", r => {
        if (r.isNavigationRequest() && r.frame() === page.mainFrame()) documents.push(r.url());
      });
      async function markShell() {
        await page.evaluate(() => {
          window.probe = { header:document.querySelector(".g-header"), nav:document.querySelector(".g-nav"),
            footer:document.querySelector(".g-footer"), start:performance.timeOrigin };
        });
        documents.length = 0;
      }
      async function sameShell() {
        assert.deepEqual(documents, [], "unexpected top-level document request");
        assert.ok(await page.evaluate(() => window.probe && probe.header === document.querySelector(".g-header") &&
          probe.nav === document.querySelector(".g-nav") && probe.footer === document.querySelector(".g-footer") &&
          probe.start === performance.timeOrigin), "shell must be the same DOM nodes");
      }
      page.on("pageerror", e => errors.push(e.stack || e.message));
      page.on("console", m => {
        if (m.type() === "error" && /SyntaxError|Cannot use import statement outside a module/.test(m.text())) errors.push(m.text());
      });
      page.on("request", r => {
        if (r.url().includes("/api/release-center/copy/")) copies.push(new URL(r.url()).pathname);
      });
      page.on("response", r => {
        if (r.status() >= 400 && ["script","stylesheet","document"].includes(r.request().resourceType())) errors.push(r.url());
      });
      async function inspect(route) {
        await page.waitForURL(host + route);
        await page.waitForLoadState("load");
        assert.deepEqual(errors, []);
        assert.equal(await page.locator("html").getAttribute("data-theme"), theme);
        assert.equal(await page.locator("html").getAttribute("data-public-session"), member ? "member" : "guest");
        if (route === "/lab") {
          assert.equal(await page.locator("html").getAttribute("data-ws-selects"), "1");
          if (documents.length) assert.equal(await page.locator('script[type=module]').evaluateAll(nodes => nodes.filter(n => n.textContent.includes("installSelects")).length), 1);
        }
        const id = route === "/" ? "home" : route.slice(1);
        await page.waitForSelector('main[data-gq-page="' + (route === "/" ? "index" : id) + '"]', {state:"attached"});
        if (member) {
          // The design system reduces CSS color transitions to 0.01ms.
          // Route motion must be completely absent.
          assert.ok(await page.locator("main").evaluate(el => el.getAnimations().every(animation =>
            animation instanceof CSSTransition && animation.transitionProperty === "color" &&
            animation.effect.getTiming().duration <= 0.01)));
        }
        await page.waitForFunction(id => performance.getEntriesByName(location.origin + "/api/release-center/copy/" + id + "/").length, id);
        assert.equal(copies.at(-1), "/api/release-center/copy/" + id + "/");
        assert.ok(!copies.some(url => /undefined|null/.test(url)));
        const blocks = page.locator("#main .rv");
        assert.ok(await blocks.count(), route);
        for (const block of await blocks.all()) {
          if (!await block.isVisible()) continue;
          await block.evaluate(el => el.scrollIntoView({behavior:"instant", block:"center"}));
          assert.ok(await block.evaluate(el => el.checkVisibility({opacityProperty:true,visibilityProperty:true})), route);
        }
        assert.ok(await blocks.evaluateAll(nodes => nodes.some(el => el.getBoundingClientRect().height > 30 &&
          el.getBoundingClientRect().bottom + scrollY > innerHeight && el.innerText.trim().length > 10)), route);
        await bottom();
      }
      async function bottom() {
        await page.evaluate(() => scrollTo({top:document.documentElement.scrollHeight,behavior:"instant"}));
      }
      async function click(route) {
        const link = route === "/" ? ".g-header .g-logo" : (mobile ? ".g-footer" : ".g-nav") + ' a[href="' + route + '"]';
        await page.locator(link).first().click();
        await inspect(route);
        await sameShell();
      }
      await page.goto(host);
      await markShell();
      const sessionLink = page.locator(".g-header [data-account-link]").first();
      await page.waitForFunction(member => document.querySelector(".g-header [data-account-link]")?.hasAttribute("data-session-member") === member, member);
      const accountTarget = await sessionLink.getAttribute("href");
      await inspect("/");
      await click("/learn");
      await click("/lab");
      assert.equal(await sessionLink.getAttribute("href"), accountTarget);
      await page.goBack(); await inspect("/learn"); await sameShell();
      await page.goForward(); await inspect("/lab"); await sameShell();
      await page.reload(); await inspect("/lab");
      assert.equal(documents.length, 1);
      await markShell();
      await click("/learn"); await click("/");
      await click("/topics");
      await page.locator("[data-visual-field=copy_current_topic]").evaluate(el => {
        const link = el.closest("a");
        link.href = "/topic-is-ai-reliable-in-research";
        link.click();
      });
      await page.waitForURL(host + "/topic-answer-that-looked-right");
      await sameShell();
      await bottom();
      await page.locator('#overview [data-toc-go="essay"]').first().click();
      await page.getByRole("tab", { name: "In depth" }).click();
      await page.locator("#essay-1-first-section-3").waitFor();
      await sameShell();
      assert.ok(await page.locator("#essay-1-first-section-3").evaluate(el => el.checkVisibility({opacityProperty:true})));
      await bottom();
      await click("/");
      if (!mobile && !member) {
        for (const route of ["/community", "/about", "/privacy", "/impressum"]) {
          await page.locator('.g-footer a[href="' + route + '"]').first().click();
          await page.waitForURL(host + route);
          await sameShell();
          await bottom();
          assert.ok(await page.locator("#main").evaluate(el => el.checkVisibility({opacityProperty:true}) && el.innerText.length > 40));
        }
        await click("/");
      }
      const delayed = new Promise(resolve => page.route("**/learn", async r => {
        resolve();
        await new Promise(done => setTimeout(done, 400));
        await r.abort("aborted").catch(error => { if (!error.message.includes("already handled")) throw error; });
      }, {times:1}));
      await page.evaluate(() => document.querySelector('.g-nav a[href="/learn"]').click());
      await delayed;
      await click("/lab");
      await page.waitForTimeout(450);
      assert.equal(page.url(), host + "/lab");
      await sameShell();
      await page.route("**/learn", r => r.abort("failed"), {times:1});
      await page.evaluate(() => document.querySelector('.g-nav a[href="/learn"]').click());
      await inspect("/learn");
      assert.deepEqual(documents, [host + "/learn"], "failed fetch must recover natively");
      for (const route of ["/learn", "/lab", "/topics"]) {
        await page.goto(host + route); await inspect(route);
      }
      await page.goto(host + "/prelaunch-feedback");
      await page.locator("[data-question]").first().waitFor();
      await bottom();
      await markShell();
      await click("/lab");
      await page.goBack();
      await page.locator("[data-question]").first().waitFor();
      await sameShell();
      await bottom();
      await page.addScriptTag({url:host + "/assets/ws/copy-published.js"});
      assert.ok(!copies.some(url => /undefined|null/.test(url)));
      assert.deepEqual(errors, []);
    } finally { await context.close(); }
  }
}

(async () => {
  const browser = await { chromium, firefox, webkit }[engine].launch(engine === "chromium" ? {
    executablePath: process.env.CHROME_PATH || "/usr/bin/google-chrome",
    headless: true,
    args: ["--no-sandbox", "--disable-dev-shm-usage"]
  } : { headless: true });
  let failures = 0;
  try {
    for (const test of [testShellHistory, testPublicNavigation, testDesktop, testMobile, testHeroTouch, testTopicsAndReel, testTopicShelf, testPublicLayout]) {
      try {
        await test(browser);
        console.log("PASS " + test.name);
      } catch (error) {
        failures += 1;
        console.error("FAIL " + test.name, error);
      }
    }
  } finally {
    await browser.close();
  }
  if (failures) process.exitCode = 1;
})().catch(error => { console.error(error); process.exitCode = 1; });
