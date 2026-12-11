"""delayed_effects: /after counts and frontmatter in: (design 4.15)."""

from __future__ import annotations

import pytest

from compiler.checks import (
    delayed_effects,
    set_but_never_read,
    unknown_markers,
    unknown_names,
)


def test_valid_delays_pass(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
end: true
after:
    - in: 2
      effects:
          - toll_paid
          - gold = 5
---

/after 1 warned
/after 3 roll sneaky 1d20
/after clear

/if warned
Paid later.
/endif

End.
""",
        }
    )
    assert delayed_effects(parts) == []


def test_zero_marker_delay_is_located(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
end: true
---

Some prose.

/after 0 gold = 5

End.
""",
        }
    )
    hits = delayed_effects(parts)
    assert len(hits) == 1
    assert hits[0].startswith("story/alpha.md:7:")
    assert "at least 1 turn" in hits[0]


def test_zero_frontmatter_delay_is_located(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
end: true
after:
    - in: 0
      effects:
          - gold = 5
---

End.
""",
        }
    )
    hits = delayed_effects(parts)
    assert len(hits) == 1
    assert hits[0].startswith("story/alpha.md:3:")
    assert "after:" in hits[0]


def test_non_integer_frontmatter_delay_fails(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
end: true
after:
    - in: true
      effects:
          - gold = 5
---

End.
""",
        }
    )
    hits = delayed_effects(parts)
    assert len(hits) == 1
    assert "at least 1 turn" in hits[0] or "integer" in hits[0]


def test_malformed_after_line_is_unknown(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
end: true
---

/after

End.
""",
        }
    )
    assert delayed_effects(parts) == []
    assert unknown_markers(parts) == ["story/alpha.md:5: unknown marker /after"]


def test_bad_effect_inside_after_fails_at_load(build_parts) -> None:
    with pytest.raises(ValueError, match="cannot parse effect"):
        build_parts(
            {
                "alpha.md": """---
end: true
---

/after 2 gold &5

End.
""",
            }
        )


def test_bad_frontmatter_shape_fails_at_load(build_parts) -> None:
    with pytest.raises(ValueError, match="after must be a list"):
        build_parts(
            {
                "alpha.md": """---
end: true
after: 3
---

End.
""",
            }
        )


def test_queued_write_counts_as_a_write(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
end: true
---

/after 1 later_flag

/if later_flag
Read back.
/endif

End.
""",
        }
    )
    assert unknown_names(parts) == []
    assert set_but_never_read(parts) == []


def test_queued_write_never_read_warns(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
end: true
---

/after 1 ghost_var

End.
""",
        }
    )
    assert [part.pathname for part in set_but_never_read(parts)] == ["alpha"]
