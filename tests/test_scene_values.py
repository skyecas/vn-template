"""scene_values: atmosphere/accent moods, colours and bars (design 4.14)."""

from __future__ import annotations

from compiler.checks import scene_values, set_but_never_read, unknown_names


def test_valid_values_pass(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
end: true
atmosphere: midnightblue
atmosphere-mood: dusk * 0.5
accent: "#ffcc00"
accent-mood: 0.5
bars: true
---

/atmosphere black
/accent-mood 0.5
/bars off

End.
""",
            "beta.md": """---
end: true
vars:
    dusk: 0.6
---

/atmosphere-mood dusk

End.
""",
        }
    )
    assert scene_values(parts) == []


def test_clear_words_pass(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
end: true
atmosphere: clear
accent: off
bars: false
---

/atmosphere none
/accent-mood reset

End.
""",
        }
    )
    assert scene_values(parts) == []


def test_bad_marker_mood_reports_its_line(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
end: true
---

/atmosphere-mood a b c d

End.
""",
        }
    )
    problems = scene_values(parts)
    assert len(problems) == 1
    assert problems[0].startswith("story/alpha.md:5:")
    assert "mood must be" in problems[0]


def test_bad_frontmatter_colour_reports_the_key_line(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
end: true
accent: chartreus
---

End.
""",
        }
    )
    problems = scene_values(parts)
    assert len(problems) == 1
    assert problems[0].startswith("story/alpha.md:3:")
    assert "accent must be a named colour" in problems[0]


def test_bad_frontmatter_mood_and_bars_report_together(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
end: true
atmosphere-mood: dusk dusk
bars: maybe
---

End.
""",
        }
    )
    problems = scene_values(parts)
    assert len(problems) == 2
    assert any(p.startswith("story/alpha.md:3:") for p in problems)
    assert any(p.startswith("story/alpha.md:4:") and "bars" in p for p in problems)


def test_mood_reads_join_unknown_names(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
end: true
---

/atmosphere-mood dusk

End.
""",
        }
    )
    assert [part.pathname for part in unknown_names(parts)] == ["alpha"]


def test_mood_reads_join_set_but_never_read(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
end: true
vars:
    dusk: 0.6
---

/atmosphere-mood dusk

End.
""",
        }
    )
    assert set_but_never_read(parts) == []
