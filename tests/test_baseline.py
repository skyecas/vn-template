"""The repo story's accepted warning baseline (design 7).

A fresh clone must warn exactly four times: contrast (colour-test's
deliberate /green), invalid_links (the menu's not-done demo link),
escapable_looping_nodes (the shared-menu hub) and line_effect_divergence
(divergence-test's /set below its /if). A fifth warning means a story
change moved the baseline and the README's Checks section with it.

Two further tests pin design to the same numbers: 4.1's stated registry
size and design 7's own list of the accepted warnings.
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
        [sys.executable, "tools/generate_story.py"],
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


def test_design_records_the_registry_size(build_output: str) -> None:
    # 4.1 states the total once, in prose; the runner's own `index/total`
    # lines are what that sentence describes
    totals = {int(total) for total in re.findall(r"\d+/(\d+) [A-Z]", build_output)}
    design = (ROOT / "docs/design.md").read_text(encoding="utf-8")
    stated = re.search(r"registry holds \*\*(\d+) checks\*\*", design)
    assert stated, "design 4.1 no longer states the registry size"
    assert totals == {int(stated.group(1))}, (
        f"registry reports {sorted(totals)} but design 4.1 says "
        f"{stated.group(1)}; update the 4.1 sentence"
    )


def test_design_section_7_names_the_same_baseline() -> None:
    # design 7 step 3 lists the accepted warnings in backticks, lowercased;
    # it is the same list README's Checks section and BASELINE record
    design = (ROOT / "docs/design.md").read_text(encoding="utf-8")
    section = design.split("## 7. Verification", 1)
    assert len(section) == 2, "design 7 (Verification) is gone"
    step = re.search(r"3\. Generator:(.*?)4\. Render battery", section[1], re.DOTALL)
    assert step, "design 7 no longer has its generator step"
    named = set(re.findall(r"`([a-z][a-z_]*)`", step.group(1)))
    assert named == {name.lower() for name in BASELINE}, (
        f"design 7 names {sorted(named)} but the baseline is {sorted(BASELINE)}; "
        "keep design 7, README and BASELINE on one list"
    )
