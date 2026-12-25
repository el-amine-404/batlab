"""/api/health and /api/status on the home_server network only (no Caddy site
yet: the dashboard, with sign-in, comes in its own step)."""

import json
import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import db, stats

log = logging.getLogger("photoindex")


def handler_for(settings):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/api/health":
                return self._json({"ok": True})
            if self.path == "/api/status":
                connection = db.connect(settings.database)
                try:
                    body = {"library": stats.library(connection), "runs": stats.last_runs(connection),
                            "events": stats.recent_events(connection)}
                finally:
                    connection.close()
                return self._json(body)
            self._json({"error": "not found"}, 404)

        def _json(self, body, status=200):
            data = json.dumps(body, default=str, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    return Handler


def serve(settings, stop):
    httpd = ThreadingHTTPServer(("0.0.0.0", settings.port), handler_for(settings))
    httpd.timeout = 1
    while not stop.is_set():
        httpd.handle_request()
    httpd.server_close()
