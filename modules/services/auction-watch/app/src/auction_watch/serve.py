"""The vote endpoint (POST /api/vote). In production nginx serves www/ and
proxies /api/ here; `--static` also serves www/ for a quick look without nginx.
Binds loopback only."""

from __future__ import annotations

import json
import logging
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from . import db
from .config import Paths

log = logging.getLogger(__name__)


class Handler(SimpleHTTPRequestHandler):
    paths: Paths
    static: bool

    def _json(self, code: int, body: dict) -> None:
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self) -> None:  # noqa: N802
        if self.path.rstrip("/") not in ("/api/vote",):
            return self._json(404, {"error": "not found"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 4096:
                return self._json(413, {"error": "too large"})
            body = json.loads(self.rfile.read(n))
            site, lot_id, vote = str(body["site"]), str(body["lot_id"]), int(body["vote"])
            if vote not in (-1, 0, 1):
                raise ValueError("vote must be -1, 0 or 1")
        except (KeyError, ValueError, TypeError, json.JSONDecodeError) as e:
            return self._json(400, {"error": str(e)})
        con = db.connect(self.paths.db)
        try:
            ok = db.record_vote(con, site, lot_id, vote)
        finally:
            con.close()
        return self._json(200 if ok else 404, {"ok": ok})

    def do_GET(self) -> None:  # noqa: N802
        if not self.static:
            return self._json(404, {"error": "not found"})
        return super().do_GET()

    def end_headers(self) -> None:
        if self.static and self.path.split("?")[0] in ("/", "/index.html"):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def log_message(self, fmt: str, *args) -> None:
        log.debug(fmt, *args)


def serve(paths: Paths, port: int, static: bool = False, host: str = "127.0.0.1") -> None:
    if host not in ("127.0.0.1", "::1", "localhost"):
        raise SystemExit("serve binds loopback only; put nginx in front of it")
    Handler.paths = paths
    Handler.static = static
    httpd = ThreadingHTTPServer((host, port), partial(Handler, directory=str(paths.www)))
    log.info("listening on http://%s:%d (static=%s)", host, port, static)
    httpd.serve_forever()
