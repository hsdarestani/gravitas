"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const { chromium, devices } = require("playwright-core");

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

async function fixtures(context, { failTopicsOnce = false } = {}) {
  const calls = { topics: 0, forum: 0 };
  await context.route("**/*", async route => {
    const url = new URL(route.request().url());
    if (url.hostname === "www.youtube-nocookie.com") {
      return route.fulfill({ contentType: "text/html", body: "<title>Local YouTube fixture</title>" });
    }
    if (url.origin !== origin) return route.abort();
    let filename = url.pathname;
    if (filename === "/") filename = "/index.html";
    if (filename === "/topic-is-ai-reliable-in-research") filename = "/topic-answer-that-looked-right.html";
    if (filename === "/topics") {
      const body = await fs.readFile(path.join(root, "topics.html"), "utf8");
      // Production serves the checked-in script and injects an unversioned copy.
      return route.fulfill({ contentType: "text/html", body: body.replace("</body>", '<script src="/assets/cms-live.js" defer></script></body>') });
    }
    if (filename === "/api/content/answer-that-looked-right/") return route.fulfill({ json: { item } });
    if (filename === "/api/content/") {
      calls.topics += 1;
      if (failTopicsOnce && calls.topics === 1) return route.fulfill({ status: 503, json: { ok: false } });
      return route.fulfill({ json: { items: [item] } });
    }
    if (filename === "/api/topics/answer-that-looked-right/essays/") {
      return route.fulfill({ json: { essays: {
        first: { essay: 1, title: "First Essay", level: "undergrad", html: essayHtml("First") },
        second: { essay: 2, title: "Second Essay", level: "researcher", html: essayHtml("Second") }
      } } });
    }
    if (filename === "/api/forum/discussions/answer-that-looked-right/") {
      calls.forum += 1;
      return route.fulfill({ json: { discussion: { url: "https://forum.graviquest.com/" }, posts: [] } });
    }
    if (filename === "/api/auth/me/") return route.fulfill({ json: { authenticated: false } });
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
  await page.waitForFunction(id => {
    const heading = document.getElementById(id);
    const header = document.querySelector(".g-header, header");
    const rail = document.querySelector(".tq-toc");
    const edge = header.offsetHeight + (matchMedia("(max-width: 1000px)").matches ? rail.offsetHeight : 0);
    return Math.abs(heading.getBoundingClientRect().top - edge - 16) < 20;
  }, id, { timeout: 5000 }).catch(() => {});
  const position = await page.locator("#" + id).evaluate(heading => {
    const header = document.querySelector(".g-header, header");
    const rail = document.querySelector(".tq-toc");
    const top = heading.getBoundingClientRect().top;
    const edge = header.offsetHeight + (matchMedia("(max-width: 1000px)").matches ? rail.offsetHeight : 0);
    return { top, edge };
  });
  assert.ok(position.top >= position.edge + 6 && position.top <= position.edge + 35, JSON.stringify(position));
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
    "https://graviquest.com/topic-is-ai-reliable-in-research#essay-1");
  await page.evaluate(() => { window.shareFailure = true; });
  await page.getByRole("button", { name: "Link shared" }).click();
  assert.equal(await page.evaluate(() => window.clipboardValue),
    "https://graviquest.com/topic-is-ai-reliable-in-research#essay-1");

  await page.goto(topicUrl + "#essay-2-second-section-4");
  await assertAnchor(page, "essay-2-second-section-4");
  assert.equal(await page.locator('#video .tq-pick__item[aria-disabled=true]').count(), 1);
  await page.getByRole("link", { name: /Videos Watch the story/ }).click();
  assert.match(await page.locator('#video .tq-pick__item[aria-disabled=true]').innerText(), /Planned for a future release/i);
  assert.equal(calls.forum, 3, "The Timeline and Forum room share one main thread request per document");
  assert.deepEqual(errors, []);
  await context.close();
}

async function testMobile(browser) {
  const context = await browser.newContext({ ...devices["Pixel 7"], reducedMotion: "reduce" });
  await fixtures(context);
  const page = await context.newPage();
  await page.goto(topicUrl + "#essay-2-second-section-4");
  await assertAnchor(page, "essay-2-second-section-4");
  const menu = page.getByRole("combobox", { name: "Jump to an Essay section" });
  await menu.selectOption("essay-2-second-section-2");
  await assertAnchor(page, "essay-2-second-section-2");
  await page.locator(".tq-toc [data-toc-go=timeline]").click();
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

  await page.goto(origin);
  const hit = page.locator("#lp-orbit-hit");
  await hit.scrollIntoViewIfNeeded();
  const box = await hit.boundingBox();
  const session = await context.newCDPSession(page);
  const x = Math.round(box.x + box.width / 2);
  const y = Math.round(box.y + box.height / 2);
  const before = await page.evaluate(() => scrollY);
  await session.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y }] });
  for (let offset = 16; offset <= 160; offset += 16) {
    await session.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x, y: y - offset }] });
  }
  await session.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
  await page.waitForFunction(before => scrollY > before + 50, before);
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

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROME_PATH || "/usr/bin/google-chrome",
    headless: true,
    args: ["--no-sandbox", "--disable-dev-shm-usage"]
  });
  let failures = 0;
  try {
    for (const test of [testDesktop, testMobile, testTopicsAndReel]) {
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
