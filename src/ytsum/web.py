"""Local demo web UI: python -m ytsum.web  →  http://127.0.0.1:8000

Standard library only. Binds to localhost; the browser calls POST /api/summarize, which runs the same
pipeline as the CLI (same cache, same fallbacks). Requests are processed one at a time (demo use).
"""

from __future__ import annotations

import argparse
import json
import logging
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .pipeline import process
from .schema import PipelineError

STATIC = (Path(__file__).parent / "static").resolve()
STATIC_TYPES = {".css": "text/css; charset=utf-8", ".woff2": "font/woff2", ".svg": "image/svg+xml", ".js": "text/javascript"}
_lock = threading.Lock()
# "auto" = normal fallback chain; the others force ONE source (no fallback) — for demos and testing a method directly.
METHODS = {"auto": None, "captions": ["captions"], "gemini_video": ["gemini_video"], "audio_asr": ["audio_asr"]}
log = logging.getLogger("ytsum.web")


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj: dict) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def do_GET(self):  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            return self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
        if path.startswith("/static/"):
            f = (STATIC / path[len("/static/"):]).resolve()
            # only files inside static/, only whitelisted types (no path traversal)
            if f.is_file() and f.is_relative_to(STATIC) and f.suffix in STATIC_TYPES:
                return self._send(200, f.read_bytes(), STATIC_TYPES[f.suffix])
        self._send(404, b"not found", "text/plain")

    def do_POST(self):  # noqa: N802
        if self.path != "/api/summarize":
            return self._send(404, b"not found", "text/plain")
        try:
            n = int(self.headers.get("Content-Length", 0))
            if n > 10_000:
                return self._json(413, {"error": {"code": "BAD_REQUEST", "message": "Request too large."}})
            req = json.loads(self.rfile.read(n) or b"{}")
            url, lang, force = str(req.get("url", "")).strip(), str(req.get("lang", "en")), bool(req.get("force"))
            method = str(req.get("method", "auto"))
            if method not in METHODS:
                raise ValueError(method)
        except (ValueError, TypeError):
            return self._json(400, {"error": {"code": "BAD_REQUEST", "message": "Invalid request body."}})
        with _lock:
            try:
                self._json(200, {"result": process(url, lang, force=force, order=METHODS[method])})
            except PipelineError as e:
                self._json(422, {"error": e.to_dict()})
            except Exception as e:  # never leak a stack trace to the page; log it locally
                log.exception("unexpected error")
                self._json(500, {"error": {"code": "INTERNAL_ERROR", "message": f"{type(e).__name__}: {e}"}})

    def log_message(self, fmt, *args):  # quieter console
        log.info("%s %s", self.address_string(), fmt % args)


def main() -> None:
    ap = argparse.ArgumentParser(description="ytsum local demo UI")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    url = f"http://127.0.0.1:{a.port}"
    print(f"ytsum demo running at {url}  (Ctrl+C to stop)")
    if not a.no_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
