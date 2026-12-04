#!/usr/bin/env python3
"""Screenshot every catalogue ending for the gallery (docs/design.md 4.2).

Serves the repo root on a loopback port, loads each meta.endings id with a
seeded ?state= blob and captures it headless at 640x400 into
src/images/endings/<id>.png. CHROME overrides the browser binary.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.parse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
OUT_DIR = SRC / "images" / "endings"
WIDTH, HEIGHT = 640, 400
BUDGET_MS = 15000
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


def state_blob(node_id: str) -> str:
    """A v2 state that lands straight on the ending node (design 2.2)"""
    payload = {
        "v": 2,
        "path": [node_id],
        "variants": [0],
        "vars": {},
        "visits": {},
        "used": [],
        "rng": {"seed": 1, "n": 0},
        "call": [],
        "resume": [],
        "inline": [],
        "anchors": [],
        "povColours": {},
    }
    raw = base64.b64encode(json.dumps(payload).encode()).decode()
    # quote it: a raw "+" in the query string decodes to a space and corrupts
    # the base64 before atob ever sees it
    return urllib.parse.quote(raw, safe="")


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass  # one screenshot run is dozens of requests, none worth printing


def main() -> int:
    story = SRC / "story.json"
    try:
        data = json.loads(story.read_text())
    except (OSError, ValueError) as e:
        print(f"cannot read {story}: {e} - run the generator first")
        return 1
    endings = data.get("meta", {}).get("endings", [])
    if not endings:
        print("story.json has no catalogue endings")
        return 1
    browser = find_browser()
    if not browser:
        print("no browser found - set CHROME=/path/to/chrome")
        return 1

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    # serve the repo root, like the dev server: the page falls back to
    # `../config.yaml`, which only resolves when src/ is not the root
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), partial(_QuietHandler, directory=str(ROOT))
    )
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()

    failed: list[str] = []
    seen: dict[str, str] = {}
    try:
        for entry in endings:
            node_id = entry["id"]
            # absolute: a snap-confined browser resolves relative paths in its
            # own mount namespace and the file never appears here
            out = (OUT_DIR / f"{node_id}.png").resolve()
            url = f"http://127.0.0.1:{port}/src/index.html?state={state_blob(node_id)}"
            cmd = [
                browser,
                "--headless",
                "--disable-gpu",
                "--no-sandbox",
                "--hide-scrollbars",
                "--force-prefers-reduced-motion",
                "--run-all-compositor-stages-before-draw",
                f"--virtual-time-budget={BUDGET_MS}",
                f"--window-size={WIDTH},{HEIGHT}",
                f"--screenshot={out}",
                url,
            ]
            try:
                subprocess.run(
                    cmd,
                    check=True,
                    timeout=120,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except (subprocess.SubprocessError, OSError) as e:
                failed.append(f"{node_id}: {e}")
                continue
            if not out.exists() or out.stat().st_size == 0:
                failed.append(f"{node_id}: no screenshot written")
                continue
            rel = out.relative_to(ROOT)
            print(f"Wrote {rel} ({out.stat().st_size / 1024:.1f} kB)")
            seen[node_id] = hashlib.sha256(out.read_bytes()).hexdigest()
    finally:
        server.shutdown()

    # a run that captures the same error page N times looks like N successes
    if len(endings) > 1 and len(set(seen.values())) == 1 and seen:
        failed.append(
            "every screenshot is byte-identical - likely an error page, not the endings"
        )

    if failed:
        for line in failed:
            print(f"FAILED {line}")
        return 1
    print(f"{len(endings)} thumbnails in {OUT_DIR.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
