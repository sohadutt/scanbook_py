"""Single-threaded loopback interface: MuPDF and Tesseract stay on one thread."""

import json
import secrets
import shutil
import sys
import webbrowser
from contextlib import closing
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from time import monotonic
from urllib.parse import quote, unquote, urlsplit

from . import __version__
from .activity import listen, log, server_activity
from .library import Library, book_id
from .settings import generate
from .updates import Updates


def route_label(path, prefix):
    """Name known operations without exposing session tokens, IDs or query strings."""
    if not path.startswith(prefix):
        return "unknown"
    route = path[len(prefix) :].partition("?")[0]
    action, _, tail = route.partition("/")
    if action == "review":
        action = tail.partition("/")[2].partition("/")[0]
        if action in {"book", "items", "priority", "progress", "scan", "suggest", "save"}:
            return f"review/{action}"
        return "review"
    if action in {
        "version.js",
        "version",
        "books",
        "config",
        "detect",
        "cover",
        "download",
        "check-update",
        "update",
        "import",
        "open",
        "rebuild",
    }:
        return action
    return "unknown" if route else "library"


def handler(library, prefix, updates):
    """Bind a private URL and edition to the local request handler."""

    class ReviewHandler(BaseHTTPRequestHandler):
        """Serve local review data and validate requests before applying edits."""

        def log_message(self, *args):
            """Suppress the standard access log because it contains the private URL."""

        def handle_one_request(self):
            """Time the whole response, including streamed downloads and book preparation."""
            self.status_code = None
            self.started = monotonic()
            self.operation = "unknown"
            try:
                super().handle_one_request()
            except ConnectionError:
                log.warning("Client disconnected during %s", self.operation)
            finally:
                if self.status_code is not None:
                    log.info(
                        "%s → %s (%.0f ms)",
                        self.operation,
                        self.status_code,
                        (monotonic() - self.started) * 1000,
                    )

        def parse_request(self):
            """Announce requests before reading uploads or starting long-running jobs."""
            self.started = monotonic()
            if not super().parse_request():
                return False
            method = (
                self.command
                if self.command in {"GET", "POST", "HEAD", "PUT", "DELETE", "OPTIONS", "PATCH"}
                else "OTHER"
            )
            self.operation = f"{method} {route_label(self.path, prefix)}"
            log.info("→ %s", self.operation)
            return True

        def log_request(self, code="-", size="-"):
            """Remember the response status until the last byte has been sent."""
            self.status_code = code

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
            """Route trusted browser requests through the current book session."""
            if not self.allowed():
                return self.send_error(404)
            route = urlsplit(self.path).path[len(prefix) :]
            try:
                if not route:
                    return self.page("library.html")
                if route == "version.js":
                    return self.send(
                        Path(__file__).with_name("version.js").read_bytes(),
                        "text/javascript; charset=utf-8",
                    )
                if route == "version":
                    return self.send(updates.status())
                if route == "books":
                    return self.send(library.catalog())
                action, _, key = route.partition("/")
                if action == "config" and key in library.books:
                    return self.send(library.configuration(key))
                if action == "detect" and key in library.books:
                    return self.send(generate(library.books[key], library.settings(key)))
                if action == "cover" and key in library.books:
                    return self.send(library.cover(key), "image/jpeg")
                if action == "download":
                    key, _, fmt = key.partition("/")
                    if key in library.books:
                        path = library.exports(key, library.settings(key)).get(fmt)
                        if path:
                            return self.download(path)
                session = f"review/{library.token}/"
                if not library.studio or not route.startswith(session):
                    return self.send(
                        {"error": "Session changed. Open the book again from the library."},
                        status=409,
                    )
                return self.review(route[len(session) :], library.studio)
            except (ValueError, RuntimeError, OSError, TypeError, ArithmeticError) as exc:
                log.warning("Browser request failed: %s", type(exc).__name__)
                return self.send({"error": str(exc)}, status=400)

        def page(self, name):
            """Load a packaged interface page."""
            return self.send(
                Path(__file__).with_name(name).read_bytes(), "text/html; charset=utf-8"
            )

        def download(self, path):
            """Stream an edition without loading the entire PDF into memory."""
            with path.open("rb") as stream:
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(path.stat().st_size))
                self.send_header(
                    "Content-Disposition", f"attachment; filename*=UTF-8''{quote(path.name)}"
                )
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                shutil.copyfileobj(stream, self.wfile)

        def review(self, route, studio):
            """Serve review controls, progress, suggestions and highlighted scans."""
            if not route:
                return self.page("review.html")
            if route == "book":
                return self.send(
                    {
                        "id": library.active,
                        "title": (library.current["config"] or {}).get("title")
                        or library.current["source"].stem,
                    }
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

        def open_book(self, key, rebuild=False):
            """Stream actual preparation counts before returning the review address."""
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()

            def emit(**fields):
                self.wfile.write((json.dumps(fields) + "\n").encode())

            try:
                with listen(lambda stage, done, total: emit(stage=stage, done=done, total=total)):
                    token = library.open(key, rebuild=rebuild)
                emit(url=f"review/{token}/")
            except ConnectionError:
                log.info("Browser disconnected during preparation")
            except (ValueError, RuntimeError, OSError, TypeError, KeyError) as exc:
                log.error("Book preparation failed: %s", type(exc).__name__)
                emit(error=str(exc))

        def do_POST(self):
            """Save a batch of approvals and rebuild the selected edition."""
            if not self.allowed() or self.headers.get("X-Review") != "1":
                return self.send_error(403)
            route = self.path[len(prefix) :]
            try:
                if route == "check-update":
                    return self.send(updates.status(refresh=True))
                if route == "update":
                    return self.send(updates.apply(self.headers.get("X-Revision")))
                if route == "import":
                    name = unquote(self.headers.get("X-Filename", ""))
                    size = int(self.headers.get("Content-Length", 0))
                    return self.send({"id": library.add(name, self.rfile, size)})
                if route.startswith("config/") and route[7:] in library.books:
                    size = int(self.headers.get("Content-Length", 0))
                    if not 0 < size <= 4_000_000:
                        raise ValueError("Expected settings up to 4 MB")
                    return self.send(
                        library.update_config(route[7:], json.loads(self.rfile.read(size)))
                    )
                if route.startswith(("open/", "rebuild/")):
                    key = route.split("/", 1)[1]
                    if key not in library.books:
                        return self.send(
                            {"error": "Book unavailable. Refresh your library."}, status=404
                        )
                    return self.open_book(key, rebuild=route.startswith("rebuild/"))
                if not library.studio or route != f"review/{library.token}/save":
                    return self.send(
                        {"error": "Another book was opened. Reopen this one before saving."},
                        status=409,
                    )
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 4_000_000:
                    raise ValueError("Invalid request size")
                changes = json.loads(self.rfile.read(size))
                if not isinstance(changes, dict) or not changes:
                    raise ValueError("No changes received")
                library.studio.approve(changes)
                library.rebuild()
            except (ValueError, RuntimeError, OSError, TypeError, KeyError) as exc:
                log.error("Book action failed: %s", type(exc).__name__)
                return self.send({"error": str(exc)}, status=400)
            self.send({"saved": len(changes)})

    return ReviewHandler


def serve(options, dictionary, *, root, browser=True):
    """Start a library with one active review and a private session URL."""
    prefix = f"/{secrets.token_urlsafe(20)}/"
    with (
        server_activity(),
        closing(Library(root, options, dictionary)) as library,
        closing(Updates()) as updates,
        HTTPServer(("127.0.0.1", 0), handler(library, prefix, updates)) as server,
    ):
        url = f"http://127.0.0.1:{server.server_port}{prefix}"
        if library.initial:
            url += f"?open={book_id(library.initial)}"
        log.info("Review server listening on loopback port %d", server.server_port)
        count = len(library.books)
        print(
            f"Scanbook v{__version__} · {count} {'book' if count == 1 else 'books'}\n{url}",
            flush=True,
        )
        print("Press Ctrl+C to stop.", flush=True)
        if browser and sys.stdout.isatty():
            webbrowser.open(url)
        try:
            while True:
                server.timeout = 0.01 if library.retries is not None else 1
                server.handle_request()
                library.retry_next()
        except KeyboardInterrupt:
            log.info("Review server stopped")
