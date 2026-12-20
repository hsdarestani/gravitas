"""Exercise the Readly rate limits with Nginx and a synthetic upstream."""

import http.client
import http.server
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path


NGINX = os.environ.get("READLY_TEST_NGINX") or shutil.which("nginx")
ASSETS = ["/static/" + filename for filename in (
    "icon.svg", "app.css", "browser.css", "pygments.css", "app.js",
    "reader.js", "icons.js", "browser.js", "browser-storage.js", "doctree.js",
    "mathdefs.js", "mathfit.js", "quote.js", "thread.js", "notefilter.js",
    "progress.js", "review.js", "places.js", "findbar.js", "compare.js",
    "comparemap.js", "comparing.js", "editing.js", "markupedit.js", "panes.js",
    "peek.js", "richtext.js", "slidenav.js", "sourcemarks.js", "sourcehl.js",
    "anchor.js", "findtext.js", "teams.js", "graviquest-login.js",
)] + [
    "/vendor/katex/dist/katex.min.css",
    "/vendor/katex/dist/katex.min.js",
    "/vendor/katex/dist/contrib/mhchem.min.js",
]


class Upstream(http.server.ThreadingHTTPServer):
    request_queue_size = 64


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()

    do_POST = do_GET

    def log_message(self, *_):
        pass


@unittest.skipUnless(NGINX, "Nginx is required for ingress regression coverage")
class IngressTest(unittest.TestCase):
    def test_cold_tabs_use_separate_asset_api_and_login_budgets(self):
        upstream = Upstream(("127.0.0.1", 0), Handler)
        self.addCleanup(upstream.server_close)
        threading.Thread(target=upstream.serve_forever, daemon=True).start()
        self.addCleanup(upstream.shutdown)
        with closing(socket.socket()) as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        with tempfile.TemporaryDirectory() as work:
            config_path = Path(work) / "nginx.conf"
            source = Path(__file__).with_name("activate.sh").read_text()
            template = source.split("<<'NG'\n", 1)[1].split("\nNG\n", 1)[0]
            definitions, servers = template.split("server {\n    listen 80;", 1)
            tls_server = servers[servers.index("server {\n    @READLY_TLS_LISTENERS@"):]
            # Keep the location and rate-limit policy. Bind only loopback without
            # TLS so this test has no dependency on a deployed certificate.
            site = definitions + tls_server.replace(
                "@READLY_TLS_LISTENERS@", f"listen 127.0.0.1:{port};"
            ).replace("@READLY_PORT@", str(upstream.server_port))
            site = "\n".join(line for line in site.splitlines() if not line.lstrip().startswith("ssl_"))
            site = site.replace("/var/log/nginx/readly-pilot-", f"{work}/")
            temp_paths = "\n".join(
                f"{kind}_temp_path {work}/{kind};"
                for kind in ("client_body", "proxy", "fastcgi", "uwsgi", "scgi")
            )
            config_path.write_text(
                f"pid {work}/nginx.pid;\nerror_log {work}/nginx.log;\n"
                "events { worker_connections 128; }\n"
                f"http {{\n{temp_paths}\n{site}\n}}\n"
            )
            args = [NGINX, "-p", work, "-c", str(config_path)]
            subprocess.run([*args, "-t"], check=True, capture_output=True, timeout=5)
            process = subprocess.Popen([*args, "-g", "daemon off;"])
            try:
                self.check_requests(port)
            finally:
                process.terminate()
                process.wait(timeout=5)

    def check_requests(self, port):
        for _ in range(50):
            try:
                with closing(socket.create_connection(("127.0.0.1", port), timeout=.1)):
                    break
            except OSError:
                time.sleep(.02)
        else:
            self.fail("Nginx did not open its loopback listener")

        def request(path, method="GET"):
            with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=5)) as conn:
                conn.request(method, path, headers={"Host": "readly.graviquest.com"})
                response = conn.getresponse()
                response.read()
                return response.status, response.getheader("Retry-After")

        api = ["/api/v1/library", "/api/v1/config"]
        with ThreadPoolExecutor(max_workers=6) as pool:
            self.assertEqual(list(pool.map(request, ASSETS + api)), [(200, None)] * (len(ASSETS) + 2))
        with ThreadPoolExecutor(max_workers=12) as pool:
            paths = ASSETS * 2 + api + ["/editor/editor.js", "/api/v1/doc/test/download"]
            self.assertEqual(list(pool.map(request, paths)), [(200, None)] * len(paths))
        self.assertEqual(request("/api/v1/imports", "POST"), (200, None))
        login = [request("/login/github/start", "POST") for _ in range(7)]
        self.assertEqual(login, [(200, None)] * 6 + [(429, "6")])
        self.assertEqual(request("/api/v1/library"), (200, None))
