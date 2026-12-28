"""Check published versions and apply explicitly approved, pinned updates."""

import json
import re
import shutil
import subprocess
import sys
import tomllib
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from packaging.version import Version

from . import __version__
from .activity import log

REPO = "sohadutt/scanbook_py"
PROJECT = f"https://github.com/{REPO}"
API = f"https://api.github.com/repos/{REPO}"
ROOT = Path(__file__).resolve().parents[2]


def read_remote(url, accept="application/json"):
    """Request public metadata only, without sending library or session information."""
    request = Request(url, headers={"Accept": accept, "User-Agent": "Scanbook"})
    with urlopen(request, timeout=6) as response:
        return response.read(1_000_000).decode("utf-8")


def latest():
    """Resolve the latest stable release, or main before the first release, to one commit."""
    log.info("Checking GitHub for updates (running v%s)", __version__)
    try:
        release = json.loads(read_remote(f"{API}/releases/latest"))
    except HTTPError as exc:
        if exc.code != 404:
            raise
        release = None
    ref = "main"
    if release is not None:
        ref = release["tag_name"]
        if (
            release.get("draft")
            or release.get("prerelease")
            or not re.fullmatch(r"v?[0-9]+\.[0-9]+(?:\.[0-9]+)?", ref)
        ):
            raise ValueError("Expected a stable release tag")
    sha = read_remote(f"{API}/commits/{ref}", "application/vnd.github.sha").strip()
    if not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError("Invalid update revision")
    data = read_remote(
        f"https://raw.githubusercontent.com/{REPO}/{sha}/pyproject.toml", "text/plain"
    )
    project = tomllib.loads(data)["project"]
    version = Version(project["version"])
    if project["name"] != "scanbook-ocr" or version.is_prerelease or version.local:
        raise ValueError("Release metadata does not match the package")
    link = f"{PROJECT}/releases/tag/{ref}" if release else f"{PROJECT}/commit/{sha}"
    if release is not None and Version(ref) != version:
        message = (
            f"GitHub release {ref} declares package version {version}. "
            "Updates are disabled until a matching release is published."
        )
        log.warning("%s", message)
        return {"link": link, "error": message, "available": False}
    available = version > Version(__version__)
    log.info("GitHub %s: v%s · %s", ref, version, "update available" if available else "up to date")
    return {
        "latest": str(version),
        "revision": sha,
        "link": link,
        "available": available,
    }


def run(*args, cwd=None):
    """Run fixed updater commands without an interactive prompt or a shell."""
    return subprocess.run(
        args,
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=120,
    ).stdout.strip()


def install(revision):
    """Update a clean main checkout or the active uv tool, never a different Python."""
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("Invalid update revision")
    if (ROOT / ".git").exists() and (ROOT / "src/scanbook_ocr").is_dir():
        if run("git", "branch", "--show-current", cwd=ROOT) != "main":
            raise ValueError("Switch to the main branch before updating.")
        if run("git", "status", "--porcelain", "--untracked-files=normal", cwd=ROOT):
            raise ValueError("Local changes detected. Commit or stash them before updating.")
        run("git", "fetch", "--no-tags", PROJECT + ".git", revision, cwd=ROOT)
        try:
            run("git", "merge-base", "--is-ancestor", "HEAD", revision, cwd=ROOT)
        except subprocess.CalledProcessError as exc:
            raise ValueError("This checkout cannot fast-forward to the update.") from exc
        run("git", "merge", "--ff-only", "--no-overwrite-ignore", revision, cwd=ROOT)
        return "uv run scanbook"
    if (
        shutil.which("uv")
        and (Path(run("uv", "tool", "dir")) / "scanbook-ocr").resolve()
        == Path(sys.prefix).resolve()
    ):
        run(
            "uv",
            "tool",
            "install",
            "--reinstall",
            "--python",
            "3.15",
            f"git+{PROJECT}.git@{revision}",
        )
        return "scanbook"
    raise ValueError(
        "Update this installation with its original package manager. See version details."
    )


class Updates:
    """Keep release checks off the OCR server thread and cache them for this session."""

    def __init__(self):
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.check = None
        self.restart = None

    def close(self):
        """Stop accepting checks when the local server exits."""
        self.pool.shutdown(wait=False, cancel_futures=True)

    def status(self, refresh=False):
        """Return the running version immediately, even when GitHub is offline."""
        info = {"current": __version__, "link": PROJECT + "/releases"}
        if self.restart:
            return dict(info, restart=self.restart)
        if self.check is None or (refresh and self.check.done()):
            self.check = self.pool.submit(latest)
        if not self.check.done():
            return dict(info, checking=True)
        try:
            return info | self.check.result()
        except (OSError, HTTPException, ValueError, TypeError, KeyError) as exc:
            log.warning("Update check failed: %s", type(exc).__name__)
            return dict(
                info, error="Could not verify the latest version. Check your connection and retry."
            )

    def apply(self, revision):
        """Accept only the exact newer revision already checked by this server."""
        info = self.status()
        if not info.get("available") or revision != info["revision"]:
            raise ValueError("Update unavailable or changed. Check again.")
        try:
            log.info("Installing Scanbook v%s", info["latest"])
            self.restart = install(info["revision"])
        except (OSError, subprocess.SubprocessError) as exc:
            log.warning("Update failed: %s", type(exc).__name__)
            raise ValueError(
                "Update failed. Check your connection and installation, then retry."
            ) from exc
        log.info("Updated Scanbook to %s; restart required", info["latest"])
        return self.status()
