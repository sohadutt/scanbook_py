"""CLI logging and progress reporting shared by conversion and proofreading."""

import logging
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from logging.handlers import RotatingFileHandler
from pathlib import Path
from time import monotonic
from traceback import extract_tb

from tqdm import tqdm

log = logging.getLogger("scanbook_ocr")
log.addHandler(logging.NullHandler())
_interactive = ContextVar("scanbook_progress", default=None)
_listener = ContextVar("scanbook_listener", default=None)


class TerminalHandler(logging.StreamHandler):
    """Keep server messages above live progress bars and escape control characters."""

    def emit(self, record):
        try:
            line = self.format(record)
            safe = "".join(c if c.isprintable() else ascii(c)[1:-1] for c in line)
            tqdm.write(safe, file=self.stream)
            self.flush()
        except OSError, ValueError, TypeError:
            self.handleError(record)


@contextmanager
def server_activity():
    """Mirror server activity to stderr for the lifetime of the web interface."""
    handler = TerminalHandler()
    handler.setLevel(logging.INFO)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S"))
    handler.addFilter(lambda record: not getattr(record, "progress", False))
    previous = log.level
    if not log.isEnabledFor(logging.INFO):
        log.setLevel(logging.INFO)
    log.addHandler(handler)
    try:
        yield
    finally:
        log.removeHandler(handler)
        handler.close()
        log.setLevel(previous)


@contextmanager
def listen(callback):
    """Forward stage updates only to the browser opening the current book."""
    token = _listener.set(callback)
    try:
        yield
    finally:
        _listener.reset(token)


@contextmanager
def session(path=None, *, progress=True):
    """Keep a bounded activity log without changing the application's root logger."""
    path = path or Path.home() / ".cache/scanbook/scanbook.log"
    previous = log.level, log.propagate
    handler = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        handler = RotatingFileHandler(path, maxBytes=5_000_000, backupCount=3, encoding="utf8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(process)d %(levelname)s %(message)s"))
        log.addHandler(handler)
        log.setLevel(logging.DEBUG)
        log.propagate = False
        print(f"Log: {path}", file=sys.stderr)
    except OSError as exc:
        print(f"Cannot open log: {exc}", file=sys.stderr)
    token = _interactive.set(sys.stderr.isatty() if progress else None)
    start = monotonic()
    try:
        log.info("Session started in %s", Path.cwd())
        yield
    except KeyboardInterrupt:
        log.info("Interrupted by user")
        raise
    except Exception as exc:
        frames = extract_tb(exc.__traceback__)
        location = " > ".join(f"{Path(f.filename).name}:{f.lineno} {f.name}" for f in frames)
        log.error("Session failed: %s at %s", type(exc).__name__, location)
        raise
    finally:
        log.info("Session ended after %.2fs", monotonic() - start)
        _interactive.reset(token)
        if handler:
            log.removeHandler(handler)
            handler.close()
            log.setLevel(previous[0])
            log.propagate = previous[1]


def track(items, stage, total, unit="page"):
    """Show live rates and ETA on terminals and sparse progress in redirected output."""
    if not total:
        return
    mode = _interactive.get()
    start = monotonic()
    listener = _listener.get()
    last = start
    if listener:
        listener(stage, 0, total)
    log.info("%s started: %d %s(s)", stage, total, unit)
    step = max(1, (total + 3) // 4)
    with tqdm(
        total=total, desc=stage, unit=unit, dynamic_ncols=True, disable=mode is not True
    ) as bar:
        for done, item in enumerate(items, 1):
            yield item
            bar.update()
            if listener and (done == total or monotonic() - last >= 0.15):
                listener(stage, done, total)
                last = monotonic()
            if done % step == 0 or done == total:
                log.info(
                    "%s: %d/%d (%.2fs)",
                    stage,
                    done,
                    total,
                    monotonic() - start,
                    extra={"progress": True},
                )
                if mode is False:
                    print(f"{stage}: {done}/{total} ({done / total:.0%})", file=sys.stderr)
