"""Single-threaded loopback interface: MuPDF and Tesseract stay on one thread."""

import json
import secrets
import sys
import webbrowser
from contextlib import closing
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from .activity import log, track
from .convert import convert
from .studio import Studio


def handler(studio, prefix, rebuild):
    """Bind a private URL and edition to the local request handler."""

    class ReviewHandler(BaseHTTPRequestHandler):
        """Serve local review data and validate requests before applying edits."""

        def log_message(self, *args):
            """Suppress the standard access log because it contains the private URL."""

        def log_request(self, code="-", size="-"):
            """Record status without including request paths or bodies."""
            log.debug("Review HTTP %s status=%s", self.command, code)

        def send(self, data, mime="application/json", status=200):
            """Send uncached JSON or binary content for this session."""
            if not isinstance(data, bytes):
                data = json.dumps(data, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(data)

        def allowed(self):
            """Accept only the current loopback host and private URL prefix."""
            host = f"127.0.0.1:{self.server.server_port}"
            return self.headers.get("Host") == host and self.path.startswith(prefix)

        def do_GET(self):
            """Serve review controls, progress, suggestions and highlighted scans."""
            if not self.allowed():
                return self.send_error(404)
            route = self.path[len(prefix) :]
            if not route:
                return self.send(
                    Path(__file__).with_name("review.html").read_bytes(), "text/html; charset=utf-8"
                )
            if route == "items":
                return self.send(
                    [
                        {k: item[k] for k in ("page", "raw", "text", "score", "done")}
                        for item in studio.items
                    ]
                )
            if route == "priority":
                return self.send(studio.priority())
            if route == "progress":
                return self.send(studio.retry_progress)
            action, _, number = route.partition("/")
            if number.isdecimal() and len(number) < 10 and int(number) < len(studio.items):
                item = studio.items[int(number)]
                log.debug("Review item %d page=%d", int(number), item["page"])
                if action == "scan":
                    return self.send(studio.preview(item), "image/png")
                if action == "suggest":
                    reads = studio.retry(item)
                    return self.send(
                        {
                            "words": item["words"],
                            "index": item["index"],
                            "reads": reads,
                            "choices": studio.suggest(item["words"], item["index"], reads),
                        }
                    )
            self.send_error(404)

        def do_POST(self):
            """Save a batch of approvals and rebuild the selected edition."""
            if (
                not self.allowed()
                or self.path != prefix + "save"
                or self.headers.get("X-Review") != "1"
            ):
                return self.send_error(403)
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 4_000_000:
                    raise ValueError("Invalid request size")
                changes = json.loads(self.rfile.read(size))
                if not isinstance(changes, dict) or not changes:
                    raise ValueError("No changes received")
                studio.approve(changes)
                rebuild()
            except (ValueError, RuntimeError, OSError) as exc:
                log.error("Review save failed: %s", type(exc).__name__)
                return self.send({"error": str(exc)}, status=400)
            self.send({"saved": len(changes)})

    return ReviewHandler


def serve(options, dictionary):
    """Open the review server and retry uncached words between requests."""
    with closing(
        Studio(*(options[k] for k in ("source", "language", "dpi", "tessdata")))
    ) as studio:
        convert(**options, _proofreader=studio)
        if not studio.items:
            print("No flagged OCR words in this edition.")
            return
        studio.build(dictionary)
        pending = studio.pending_retries()
        prefix = f"/{secrets.token_urlsafe(20)}/"

        def rebuild():
            """Refresh all exports after explicit approval in the browser."""
            log.info("Rebuilding reviewed edition")
            convert(**{**options, "force": True})

        with HTTPServer(("127.0.0.1", 0), handler(studio, prefix, rebuild)) as server:
            url = f"http://127.0.0.1:{server.server_port}{prefix}"
            log.info("Review server listening on loopback port %d", server.server_port)
            print(f"Review {len(studio.items)} words: {url}", flush=True)
            print("Press Ctrl+C to stop.", flush=True)
            if sys.stdout.isatty():
                webbrowser.open(url)
            server.timeout = 0.005
            try:
                for item in track(pending, "Retrying OCR", len(pending), "word"):
                    server.handle_request()
                    try:
                        if not item["done"]:
                            studio.retry(item)
                    except (RuntimeError, ValueError, OSError) as exc:
                        studio.retry_progress["failed"] += 1
                        log.warning("Retry failed on page %d: %s", item["page"], type(exc).__name__)
                    studio.retry_progress["done"] += 1
                log.info("Retry results: %s", studio.retry_progress)
                server.serve_forever()
            except KeyboardInterrupt:
                log.info("Review server stopped")
