"""The HTTP handler (static files, decks, /api/<name>) and serve()."""
from __future__ import annotations

import json
import mimetypes
import sys
import threading
import traceback
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .api_app import AppApi
from .api_run import RunApi
from .api_views import ViewApi
from .decks import deck_catalog, DECK_THUMBS, deck_url_remote, GITHUB_REPO
from .jobs import JOB
from .paths import REPO, WEB


class Handler(AppApi, RunApi, ViewApi, BaseHTTPRequestHandler):
    """The HTTP handler: static files from web/, decks, and /api/<name>,
    answered by the api_<name> method of a mixin (AppApi, RunApi, ViewApi)."""
    server_version = "kitherm"

    def log_message(self, fmt, *args):   # quiet
        pass

    def _send(self, code, body, ctype="application/json"):
        if isinstance(body, bytes):
            data = body
        else:
            try:
                data = json.dumps(body, allow_nan=False).encode()
            except ValueError:          # inf / NaN (an older results.json): JSON.parse rejects them
                from ..airbox import finite
                data = json.dumps(finite(body)).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        if u.path.startswith("/api/"):
            return self._api("GET", u.path[5:], q, {})
        if u.path.startswith("/decks/") and u.path.endswith(".jpg"):   # a deck's preview picture
            did = u.path[len("/decks/"):].removesuffix(".jpg")
            d = next((x for x in deck_catalog() if x["id"] == did and x.get("thumb")), None)
            if d is None:
                return self._send(404, {"error": "not found"})
            if d.get("remote"):
                self.send_response(302)
                self.send_header("Location", f"https://raw.githubusercontent.com/{GITHUB_REPO}/main/docs/deck_thumbs/{did}.jpg")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            return self._send(200, (DECK_THUMBS / f"{did}.jpg").read_bytes(), "image/jpeg")
        if u.path.startswith("/decks/"):           # only files listed in docs/decks.json
            did = u.path[len("/decks/"):].removesuffix(".pdf")
            d = next((x for x in deck_catalog() if x["id"] == did and x["present"]), None)
            if d is None:
                return self._send(404, {"error": "not found"})
            if d.get("remote"):                    # an installed copy: the PDF on GitHub
                self.send_response(302)
                self.send_header("Location", deck_url_remote(d))
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            return self._send(200, (REPO / d["file"]).read_bytes(), "application/pdf")
        rel = u.path.lstrip("/") or "index.html"
        f = (WEB / rel).resolve()
        if WEB not in f.parents or not f.is_file():
            return self._send(404, {"error": "not found"})
        self._send(200, f.read_bytes(), mimetypes.guess_type(str(f))[0] or "application/octet-stream")

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        if not u.path.startswith("/api/"):
            return self._send(404, {"error": "not found"})
        if self.headers.get("Origin") not in (None, f"http://{self.headers.get('Host')}"):
            return self._send(403, {"error": "cross-origin request refused"})
        try:
            body = self._body()
        except ValueError:
            return self._send(400, {"error": "bad JSON"})
        self._api("POST", u.path[5:], {}, body)

    def _api(self, method, name, q, body):
        try:
            fn = getattr(self, f"api_{name}", None)
            if fn is None:
                return self._send(404, {"error": f"unknown API {name}"})
            res = fn(q, body)
            if isinstance(res, tuple) and len(res) == 2 and isinstance(res[1], (bytes, bytearray)):
                self._send(200, bytes(res[1]), res[0])           # (content type, bytes)
            else:
                self._send(200, res)
        except (FileNotFoundError, ValueError, KeyError, RuntimeError) as e:
            self._send(400, {"error": str(e)})
        except Exception as e:          # noqa: BLE001
            traceback.print_exc()
            self._send(500, {"error": f"{type(e).__name__}: {e}"})


def serve(path=None, port=8765, open_browser=True):
    start = Path(path).expanduser().resolve() if path else Path.cwd()
    srv = None
    for p in range(port, port + 20):
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", p), Handler)
            break
        except OSError:
            continue
    if srv is None:
        sys.exit(f"no free port in {port}..{port + 19}")
    srv.start_dir = str(start.parent if start.is_file() else start)
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    if path and start.is_file():
        url += "?open=" + urllib.parse.quote(str(start))
    print(f"KiTherm UI at {url}  (Ctrl+C to stop)", flush=True)
    try:                         # SPARTA comes with KiTherm: fetched now if it's not on this computer
        from .. import fetch
        fetch.ensure_in_background("sparta")
    except Exception as e:          # noqa: BLE001  (the solver falls back to SciPy)
        print(f"SPARTA: {e}", flush=True)
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        JOB.stop()
        srv.server_close()
