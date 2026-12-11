"""The repo story's accepted warning baseline (design 7).

A fresh clone must warn exactly four times: contrast (colour-test's
deliberate /green), invalid_links (the menu's not-done demo link),
escapable_looping_nodes (the shared-menu hub) and line_effect_divergence
(divergence-test's /set below its /if). A fifth warning means a story
change moved the baseline and the README's Checks section with it.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

BASELINE = [
    "Contrast",
    "Escapable_looping_nodes",
    "Invalid_links",
    "Line_effect_divergence",
]


@pytest.fixture(scope="module")
def build_output() -> str:
    proc = subprocess.run(
        [sys.executable, "src/generate_story.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr
    return proc.stdout


def test_only_the_documented_warnings_fire(build_output: str) -> None:
    warnings = sorted(re.findall(r"⚠️\s+\d+/\d+ (\w+)", build_output))
    assert warnings == BASELINE, (
        f"warning set moved: {warnings} != {BASELINE}; "
        "update README's Checks section and design 7 if this is intended"
    )


def test_readme_records_the_registry_size(build_output: str) -> None:
    # every check prints `index/total`, so the README's own count has to
    # match the list the runner walked (4.1)
    totals = {int(total) for total in re.findall(r"\d+/(\d+) [A-Z]", build_output)}
    readme = re.search(
        r"runs (\d+) checks", (ROOT / "README.md").read_text(encoding="utf-8")
    )
    assert readme, "README's Checks section no longer states a check count"
    assert totals == {int(readme.group(1))}, (
        f"registry reports {sorted(totals)} but README says {readme.group(1)}; "
        "update README's Checks section"
    )
