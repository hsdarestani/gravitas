#!/usr/bin/env python3
"""Build a public, synthetic-only branch preview. No backend, secrets or shared services."""
import json
import re
import shutil
import subprocess
from pathlib import Path
from serve import ITEM, POSTER

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / ".isolated-preview"
CSP = ("default-src 'self'; connect-src 'self'; script-src 'self' 'unsafe-inline'; "
       "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; "
       "media-src 'self' blob:; frame-src 'none'; form-action 'none'; object-src 'none'; "
       "base-uri 'self'; frame-ancestors 'none'; worker-src 'none'")
ALLOWED = {".html", ".js", ".mjs", ".css", ".png", ".jpg", ".jpeg", ".webp", ".svg", ".gif",
           ".ico", ".woff", ".woff2", ".ttf", ".json", ".mp4", ".webm", ".avif"}

def write(path, value):
    target = OUT / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(value, encoding="utf-8")

def build():
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir()
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    assets = ROOT / "assets"
    candidates = list(ROOT.glob("*.html")) + list(assets.rglob("*"))
    for source in candidates:
        relative = source.relative_to(ROOT)
        if any(part.startswith(".") for part in relative.parts) or source.is_symlink() or not source.is_file():
            continue
        if source.suffix.lower() not in ALLOWED:
            continue
        if source.stat().st_size > 25 * 1024 * 1024:
            print("Preview omitted oversized asset:", relative)
            continue
        target = OUT / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.suffix.lower() == ".html":
            data = source.read_text(encoding="utf-8")
            banner = '<div role="status" style="position:fixed;bottom:0;left:0;right:0;z-index:2147483647;padding:8px;background:#102840;color:#fff;text-align:center;font:13px system-ui">Isolated synthetic preview · ' + revision[:8] + ' · No live data or sign-in</div>'
            data = re.sub(r"</body\s*>", lambda _: banner + "</body>", data, count=1, flags=re.I)
            target.write_text(data, encoding="utf-8")
        else:
            shutil.copyfile(source, target)
    for endpoint, payload in {"content": {"items": [ITEM]}, "content/preview-topic": {"item": ITEM},
                              "auth/me": {"authenticated": False}, "labs": {"labs": []},
                              "health": {"status": "ok", "preview": True}}.items():
        write("api/" + endpoint + "/index.html", json.dumps(payload))
    write("api/preview/poster.svg", POSTER)
    write("preview-revision.json", json.dumps({"revision": revision, "synthetic": True}))
    write("robots.txt", "User-agent: *\nDisallow: /\n")
    write("_headers", "/*\n  Content-Security-Policy: " + CSP +
          "\n  X-Robots-Tag: noindex, nofollow\n  Referrer-Policy: no-referrer\n  X-Content-Type-Options: nosniff\n/api/content/*\n  Content-Type: application/json\n/api/auth/*\n  Content-Type: application/json\n/api/labs/*\n  Content-Type: application/json\n/api/health/*\n  Content-Type: application/json\n")
    write("_redirects", "/site /index.html 200\n")
    write("404.html", "<!doctype html><meta charset=utf-8><title>Preview: unavailable</title><p>This route is not available in the synthetic preview.</p><a href='/'>Open preview homepage</a>")
    assert (OUT / "index.html").is_file() and (OUT / "topics.html").is_file()
    count = sum(p.is_file() for p in OUT.rglob("*"))
    if count > 20000:
        raise RuntimeError("The preview exceeds Cloudflare Pages Free file limits")
    print(f"Generated {count} synthetic preview files at {revision}")

if __name__ == "__main__":
    build()
