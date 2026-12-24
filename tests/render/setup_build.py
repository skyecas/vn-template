#!/usr/bin/env python3
"""Build the render battery's scratch copy (docs/design.md 4.12).

Copies the checkout into tests/render/_build/, layers the driver-only
crash fixtures and generated media on top, injects the error capture and
driver.js into index.html, and runs the generator there - so the
production story/ never carries a fixture.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from fixtures import (
    FIXTURES,
    FLAG_FIXTURES,
    MEDIA_FIXTURES,
    P3B_FIXTURES,
    P3C_FIXTURES,
    P3D_FIXTURES,
    PNG_1PX,
    silent_wav,
)
from harness import BUILD, ROOT

ERROR_CAPTURE = """    <script>
        function showErr(msg) { var d = document.createElement("div"); d.id = "captured-error"; d.textContent = msg; document.body.appendChild(d); }
        window.addEventListener("error", e => showErr("ERR:" + e.message));
        window.addEventListener("unhandledrejection", e => showErr("REJ:" + ((e.reason && e.reason.message) || e.reason)));
    </script>
"""


def main() -> int:
    driver = Path(__file__).with_name("driver.js").read_text(encoding="utf-8")
    if BUILD.exists():
        shutil.rmtree(BUILD)
    shutil.copytree(
        ROOT,
        BUILD,
        ignore=shutil.ignore_patterns(
            "__pycache__", ".ruff_cache", ".pytest_cache", ".git", "_build"
        ),
    )

    for rel, text in FIXTURES.items():
        (BUILD / rel).write_text(text, encoding="utf-8")
    for rel, text in FLAG_FIXTURES.items():
        (BUILD / rel).write_text(text, encoding="utf-8")
    for rel, text in MEDIA_FIXTURES.items():
        (BUILD / rel).write_text(text, encoding="utf-8")
    for rel, text in P3B_FIXTURES.items():
        (BUILD / rel).write_text(text, encoding="utf-8")
    for rel, text in P3C_FIXTURES.items():
        (BUILD / rel).write_text(text, encoding="utf-8")
    for rel, text in P3D_FIXTURES.items():
        (BUILD / rel).write_text(text, encoding="utf-8")

    # media assets the fixtures reference
    images = BUILD / "site/images"
    images.mkdir(exist_ok=True)
    (images / "room.png").write_bytes(PNG_1PX)
    audio = BUILD / "site/audio"
    audio.mkdir(exist_ok=True)
    (audio / "theme.wav").write_bytes(silent_wav())
    (audio / "door.wav").write_bytes(silent_wav())
    # the drivers start from their own fixture (aaa.md) and nothing in the
    # scratch story links to the intro path, so drop those two pages rather
    # than strip a start - otherwise they are unreachable (design 4.20)
    for name in ("intro.md", "intro-about.md"):
        (BUILD / "story" / name).unlink()

    page = BUILD / "site/index.html"
    html = page.read_text(encoding="utf-8")
    html = html.replace(
        "<body>\n",
        "<body>\n" + ERROR_CAPTURE + "    <script>\n" + driver + "</script>\n",
        1,
    )
    page.write_text(html, encoding="utf-8")

    subprocess.run(
        [sys.executable, "tools/generate_story.py", "--graph"], cwd=BUILD, check=True
    )
    print(f"built {BUILD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
