"use strict";
// This stable entry-point contract is root-enrolled as part of .github.
// Product-specific selectors and copy remain in the ordinary contributor suite.
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const { chromium } = require("playwright-core");
const root = path.resolve(__dirname, "../..");
const origin = "https://graviquest.test";
const pages = { "/": "index.html", "/learn": "learn.html", "/topics": "topics.html",
  "/community": "community.html", "/workspace/dashboard": "workspace.html" };
const types = { ".html": "text/html", ".js": "application/javascript", ".css": "text/css",
  ".svg": "image/svg+xml", ".json": "application/json" };
(async () => {
  const browser = await chromium.launch({ executablePath: "/usr/bin/google-chrome", headless: true });
  try {
    const context = await browser.newContext({ serviceWorkers: "block" });
    await context.route("**/*", async r => {
      const url = new URL(r.request().url());
      if (url.origin !== origin || r.request().method() !== "GET") return r.abort();
      if (url.pathname.startsWith("/api/")) return r.fulfill({ status: 401, json: { ok: false } });
      const relative = pages[url.pathname] || url.pathname.replace(/^\//, "");
      if (!pages[url.pathname] && !relative.startsWith("assets/")) return r.fulfill({ status: 404 });
      const file = path.resolve(root, relative);
      if (!file.startsWith(root + path.sep)) return r.abort();
      try {
        const body = await fs.readFile(file);
        return r.fulfill({ body, contentType: types[path.extname(file)] || "application/octet-stream" });
      } catch { return r.fulfill({ status: 404 }); }
    });
    const page = await context.newPage();
    for (const route of Object.keys(pages)) {
      const response = await page.goto(origin + route, { waitUntil: "domcontentloaded" });
      assert.equal(response.status(), 200, route);
      assert.equal(new URL(page.url()).origin, origin, route);
      assert.ok((await page.title()).trim(), route + " has no title");
      assert.equal(await page.locator("body").count(), 1, route);
    }
    await context.close();
  } finally { await browser.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
