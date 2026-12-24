"""Loopback-only preview of checked-in public routes; never calls real APIs."""
import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from urllib.parse import urlsplit

POSTER = '<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720"><rect width="1280" height="720" fill="#003049"/><circle cx="640" cy="360" r="220" stroke="#8bb4d3" stroke-width="4" fill="none"/></svg>'
ITEM = {"kind": "topic", "slug": "preview-topic", "title": "Synthetic preview topic",
        "summary": "Example content for reviewing this branch. No shared Staging or Production data.",
        "topic_data": {"videos": [{"source_type": "youtube", "youtube_url": "https://youtu.be/aaaaaaaaaaa", "title": "Preview video", "poster_url": "/api/preview/poster.svg"}], "essay_source": "publication"}}


class PreviewHandler(SimpleHTTPRequestHandler):
    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/api/preview/poster.svg":
            return self.reply(POSTER.encode(), "image/svg+xml")
        if path.startswith("/api/"):
            payload = ({"items": [ITEM]} if path == "/api/content/" else
                       {"item": ITEM} if path == "/api/content/preview-topic/" else
                       {"authenticated": False} if path == "/api/auth/me/" else
                       {"labs": []} if path == "/api/labs/" else {})
            return self.reply(json.dumps(payload).encode(), "application/json")
        if path == "/site":
            self.path = "/index.html"
        elif not Path(path).suffix and path != "/" and (Path(self.directory) / (path.lstrip("/") + ".html")).is_file():
            self.path = path + ".html"
        return super().do_GET()

    def reply(self, body, mime):
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        self.send_error(405, "This is a read-only synthetic preview")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=str(Path(__file__).parent))
    parser.add_argument("--port", type=int, default=8765)
    options = parser.parse_args()
    ThreadingHTTPServer(("127.0.0.1", options.port), partial(PreviewHandler, directory=options.root)).serve_forever()
