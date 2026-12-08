"""juice_config: flip and shakeScale must be sane (design 4.13)."""

from __future__ import annotations

from pathlib import Path

from compiler.checks import juice_config


def write_config(text: str) -> None:
    Path("config.yaml").write_text(text, encoding="utf-8")


def test_absent_config_passes(build_parts) -> None:
    parts = build_parts({"alpha.md": "---\nend: true\n---\n\nEnd.\n"})
    assert juice_config(parts) == []


def test_valid_values_pass(build_parts) -> None:
    parts = build_parts({"alpha.md": "---\nend: true\n---\n\nEnd.\n"})
    write_config("flip: scale\nshakeScale: 0\n")
    assert juice_config(parts) == []


def test_bad_flip_is_flagged_with_its_line(build_parts) -> None:
    parts = build_parts({"alpha.md": "---\nend: true\n---\n\nEnd.\n"})
    write_config("# juice\nflip: miror\nshakeScale: 9\n")
    problems = juice_config(parts)
    assert len(problems) == 1
    assert problems[0].startswith("config.yaml:2:")
    assert "flip must be mirror, scale or none" in problems[0]


def test_bad_shake_scale_is_flagged(build_parts) -> None:
    parts = build_parts({"alpha.md": "---\nend: true\n---\n\nEnd.\n"})
    write_config("flip: mirror\nshakeScale: big\n")
    problems = juice_config(parts)
    assert len(problems) == 1
    assert problems[0].startswith("config.yaml:2:")
    assert "shakeScale must be a number >= 0" in problems[0]


def test_negative_shake_scale_is_flagged(build_parts) -> None:
    parts = build_parts({"alpha.md": "---\nend: true\n---\n\nEnd.\n"})
    write_config("flip: none\nshakeScale: -3\n")
    problems = juice_config(parts)
    assert len(problems) == 1
    assert "shakeScale" in problems[0]


def test_both_problems_report_together(build_parts) -> None:
    parts = build_parts({"alpha.md": "---\nend: true\n---\n\nEnd.\n"})
    write_config("flip: zoom\nshakeScale: true\n")
    problems = juice_config(parts)
    assert len(problems) == 2
    assert any("flip" in p for p in problems)
    assert any("shakeScale" in p for p in problems)
