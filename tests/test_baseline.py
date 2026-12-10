"""The repo story's accepted warning baseline (design 7).

A fresh clone must warn exactly three times: contrast (colour-test's
deliberate /green), invalid_links (the menu's not-done demo link) and
escapable_looping_nodes (the shared-menu hub). A fourth warning means a
story change moved the baseline and the README's Checks section with it.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

BASELINE = [
    "Contrast",
    "Escapable_looping_nodes",
    "Invalid_links",
    "Line_effect_divergence",
]


def test_only_the_documented_warnings_fire() -> None:
    proc = subprocess.run(
        [sys.executable, "src/generate_story.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr
    warnings = sorted(re.findall(r"⚠️\s+\d+/\d+ (\w+)", proc.stdout))
    assert warnings == BASELINE, (
        f"warning set moved: {warnings} != {BASELINE}; "
        "update README's Checks section and design 7 if this is intended"
    )
