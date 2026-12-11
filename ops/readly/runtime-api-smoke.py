"""Use only a disposable synthetic operator against the exact candidate image."""
import http.client
from http.cookies import SimpleCookie
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import uuid
import zipfile
from io import BytesIO

ORIGIN = "https://readly.graviquest.com"
BASE = "/api/v1"
cookie = None
token = None


def request(method, path, expected, payload=None, kind="application/json", *, auth=True, csrf=True):
    global cookie
    headers = {"Host": "readly.graviquest.com", "Origin": ORIGIN}
    if auth and cookie:
        headers["Cookie"] = cookie
    if csrf and token:
        headers["X-Readly-Token"] = token
    if payload is not None:
        headers["Content-Type"] = kind
        if kind == "application/json":
            payload = json.dumps(payload).encode()
    c = http.client.HTTPConnection("127.0.0.1", 18081, timeout=20)
    try:
        c.request(method, path, body=payload, headers=headers)
        r = c.getresponse()
        out = r.read()
        if r.status != expected:
            raise RuntimeError(f"{method} {path.split('?')[0]}: expected {expected}, got {r.status}")
        return out, dict(r.getheaders())
    finally:
        c.close()


def parsed(*args, **kwargs):
    return json.loads(request(*args, **kwargs)[0])


def remember(headers):
    global cookie
    h = headers["Set-Cookie"]
    assert all(a in h for a in ("Secure", "HttpOnly", "SameSite=Strict", "Path=/"))
    parsed = SimpleCookie()
    parsed.load(h)
    cookie = "__Host-readly=" + parsed["__Host-readly"].value


def import_docs():
    boundary = "Readly" + uuid.uuid4().hex
    data = b""
    files = (
        ("pilot.md", b"# Synthetic pilot\n\nAn equation: $y^2$.\n"),
        ("pilot.tex", b"\\documentclass{article}\\begin{document}\\section{Synthetic} $y^2$\\end{document}"),
    )
    for name, value in files:
        data += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"files\"; filename=\"{name}\"\r\n"
                 "Content-Type: application/octet-stream\r\n\r\n").encode() + value + b"\r\n"
    data += f"--{boundary}--\r\n".encode()
    return parsed("POST", BASE+"/imports", 201, data, f"multipart/form-data; boundary={boundary}")["document_ids"]


def main():
    global cookie, token
    password = os.environ["SYNTHETIC_OPERATOR_PASSWORD"]
    container = sys.argv[1]
    raw, hdr = request("GET", "/login", 200, auth=False)
    remember(hdr)
    csrf_token = re.search(rb'name="csrf" value="([^"]+)"', raw)[1].decode()
    form = urllib.parse.urlencode({"csrf": csrf_token, "password": password}).encode()
    _, hdr = request("POST", "/login", 303, form, "application/x-www-form-urlencoded")
    remember(hdr)
    raw, hdr = request("GET", "/", 200)
    token = re.search(rb'name="ra-token" content="([^"]+)"', raw)[1].decode()
    assert hdr["Strict-Transport-Security"].startswith("max-age=")
    assert "Content-Security-Policy" in hdr
    md_id, tex_id = import_docs()
    md, tex = BASE+"/doc/"+md_id, BASE+"/doc/"+tex_id
    assert "Synthetic pilot" in parsed("GET", md, 200)["title"]
    assert "ra-math" in parsed("GET", tex, 200)["html"]
    source = parsed("GET", md+"/source", 200)
    change = {"base": source["digest"], "text": "# Synthetic pilot\n\nEdited content $y$."}
    assert parsed("PUT", md+"/draft", 200, change)["draft"]
    assert parsed("GET", md+"/source", 200)["draft"]["text"] == change["text"]
    parsed("POST", md+"/render", 200, change)
    parsed("PUT", md+"/source", 200, change)
    parsed("PUT", md+"/source", 409, {**change, "text":"stale"})
    previous = parsed("GET", md+"/versions", 200)["backups"][0]["ref"]
    assert "An equation" in parsed("GET", md+"/version?ref="+urllib.parse.quote(previous), 200)["text"]
    parsed("PUT", BASE+"/config", 200, {"author":"Pilot"})
    annotation = parsed("POST", md+"/annotations", 201,
        {"kind":"section", "section":"synthetic-pilot", "exact":"Synthetic pilot", "note":"Synthetic note"})
    assert annotation["author"] == "Pilot"
    parsed("PUT", md+"/slides/review", 200, {"slide":"synthetic-pilot", "on":"2030-01-02"})
    assert parsed("GET", md+"/annotations/export", 200)["annotations"][0]["note"] == "Synthetic note"
    assert request("GET", md+"/download", 200)[0].decode() == change["text"]
    deck = parsed("POST", tex+"/decks", 201, {"sections":["synthetic"]})
    with zipfile.ZipFile(BytesIO(request("GET", deck["download"], 200)[0])) as z:
        assert "index.html" in z.namelist()
    subprocess.run(["docker", "restart", container], check=True, stdout=subprocess.DEVNULL)
    for _ in range(45):
        try:
            request("GET", "/readyz", 200)
            break
        except (ConnectionError, OSError, RuntimeError):
            time.sleep(2)
    else:
        raise RuntimeError("restart readiness failed")
    assert parsed("GET", md+"/source", 200)["text"] == change["text"]
    assert len(parsed("GET", BASE+"/library", 200)["documents"]) == 2
    # Replay the previous cookie after logout: server-side revocation must win.
    request("POST", "/logout", 303, urllib.parse.urlencode({"csrf":token}).encode(),
            "application/x-www-form-urlencoded")
    request("GET", BASE+"/library", 401)
    print("READLY_SYNTHETIC_API_RESTART_SESSION_CHECKS_OK")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        # Test fixture only; no tokens, passwords, response bodies.
        print("READLY_RUNTIME_SMOKE_FAILED:"+type(e).__name__)
        raise
