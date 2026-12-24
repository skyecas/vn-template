"""prose lint and `// lint: ignore` suppressions (design 4.1, 4.12).

An error check cannot ship a firing demo in `story/`, so prose_lint's
demo lives in a `build_parts` fixture; the suppression contract runs
against real check values, then once end to end in a sandbox - the hit
has to vanish from `--diagnostics`, the listing and the report alike.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from test_cli import make_sandbox, run

from compiler.checks import invalid_links, prose_lint
from compiler.load import SUPPRESSIONS
from compiler.report import apply_suppressions


def test_prose_lint_flags_repeated_words_and_double_spaces(build_parts) -> None:
    parts = build_parts(
        {
            "lint.md": (
                "---\nstart: true\n---\n\nWell now, the the end.\nTwo  spaces here.\n"
            )
        }
    )
    hits = prose_lint(parts)
    assert "story/lint.md:5: repeated word 'the'" in hits
    assert "story/lint.md:6: double space in prose" in hits
    assert len(hits) == 2, hits


def test_prose_lint_skips_marker_lines(build_parts) -> None:
    parts = build_parts(
        {
            "markers.md": (
                "---\nstart: true\n---\n\n"
                "/message You You can send two\n"
                "\\bounce bounce\n"
                "Clean prose only.\n"
            )
        }
    )
    assert prose_lint(parts) == []


def test_suppression_on_the_first_body_line_drops_a_node_hit(build_parts) -> None:
    parts = build_parts(
        {
            "broken.md": (
                "---\nstart: true\n"
                "choices:\n  - label: Go\n    to: nowhere\n"
                "---\n// lint: ignore invalid_links: demo exit\n"
                "Some prose.\n"
            )
        }
    )
    hits = invalid_links(parts)
    assert hits, "the missing target has to fire first"
    kept, fired = apply_suppressions("invalid_links", hits, parts, SUPPRESSIONS)
    assert kept == []
    assert fired == {0}


def test_a_suppression_covers_only_its_check_and_two_lines(build_parts) -> None:
    parts = build_parts(
        {
            "gap.md": (
                "---\nstart: true\n---\n"
                "// lint: ignore prose_lint: above the hit\n"
                "First line with a  gap.\n"
                "// lint: ignore invalid_links: wrong check\n"
                "Second line with a  gap.\n"
                "Clean line.\n"
                "// lint: ignore prose_lint: too far below\n"
            )
        }
    )
    hits = prose_lint(parts)
    assert len(hits) == 2, hits

    # line 4's comment covers line 5; line 6 names the wrong check, so the
    # line 7 hit stays; line 9 sits too far below anything to silence
    kept, fired = apply_suppressions("prose_lint", hits, parts, SUPPRESSIONS)
    assert kept == [hits[1]]
    assert fired == {0}
    assert len(SUPPRESSIONS) == 3


def test_unknown_check_name_fails_the_build_naming_the_comment(
    tmp_path: Path,
) -> None:
    box = make_sandbox(tmp_path / "box")
    target = box / "story" / "colour-test.md"
    original = target.read_text(encoding="utf-8")
    line = len(original.splitlines()) + 1
    target.write_text(
        original + "// lint: ignore not_a_check: typo\n", encoding="utf-8"
    )

    proc = run(box)
    assert proc.returncode != 0
    assert (
        f"story/colour-test.md:{line}: unknown check 'not_a_check' in lint: ignore"
        in proc.stdout
    )

    diag = json.loads(run(box, "--diagnostics").stdout)
    assert len(diag) == 1
    assert diag[0]["check"] == "build"
    assert diag[0]["file"] == "story/colour-test.md"
    assert diag[0]["line"] == line
    assert "unknown check" in diag[0]["message"]


def test_suppression_clears_the_hit_from_build_diagnostics_and_report(
    tmp_path: Path,
) -> None:
    box = make_sandbox(tmp_path / "box")
    before = json.loads(run(box, "--diagnostics").stdout)
    hit = next(r for r in before if r["check"] == "line_effect_divergence")
    assert hit["file"] == "story/divergence-test.md"
    assert hit["line"]

    # a comment directly above the /set: it lands on line N and the hit
    # moves to N+1, the pair the rule covers
    target = box / "story" / "divergence-test.md"
    lines = target.read_text(encoding="utf-8").splitlines()
    lines.insert(hit["line"] - 1, "// lint: ignore line_effect_divergence: demo flip")
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")

    after = json.loads(run(box, "--diagnostics").stdout)
    assert not any(r["check"] == "line_effect_divergence" for r in after)

    listing = run(box)
    assert listing.returncode == 0, listing.stdout[-2000:]
    assert listing.stdout.count("⚠️") == 3  # the other baseline warnings stay
    assert re.search(r"✅\s+\d+/\d+ Line_effect_divergence", listing.stdout)

    # an unfired suppression rides along so the report can flag it
    other = box / "story" / "include-test.md"
    with other.open("a", encoding="utf-8") as fh:
        fh.write("\n// lint: ignore contrast: nothing here to fail\n")
    report = run(box, "--report")
    assert report.returncode == 0, report.stdout[-2000:]
    page = (box / "site" / "report.html").read_text(encoding="utf-8")
    assert "<h2>Suppressions</h2>" in page
    assert "demo flip" in page
    assert "nothing here to fail" in page
    assert "<td>yes</td>" in page
    assert "<td>no</td>" in page
