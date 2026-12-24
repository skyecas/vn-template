"""Shared browser and server plumbing for the render battery (design 4.12).

One browser convention across the tooling: CHROME overrides the binary,
then the usual names, then the snap (same order as shots.py).
"""

from __future__ import annotations

import os
import shutil
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILD = Path(__file__).resolve().parent / "_build"
BROWSERS = ("google-chrome-stable", "google-chrome", "chromium-browser", "chromium")


def find_browser() -> str | None:
    override = os.environ.get("CHROME")
    if override:
        return override if shutil.which(override) or Path(override).exists() else None
    for name in BROWSERS:
        if found := shutil.which(name):
            return found
    snap = Path("/snap/bin/chromium")
    return str(snap) if snap.exists() else None


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass  # a battery run is dozens of requests, none worth printing


@contextmanager
def served(directory: Path) -> Iterator[str]:
    """serve `directory` on a loopback ephemeral port; yields the base URL"""
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), partial(_QuietHandler, directory=str(directory))
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()


def require_build() -> None:
    if not (BUILD / "site" / "index.html").exists():
        raise SystemExit(
            f"{BUILD} is not built - run python3 tests/render/setup_build.py"
        )
