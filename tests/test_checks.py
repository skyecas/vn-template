"""Spot checks over the migrated registry (design 4.1)."""

from __future__ import annotations

from typing import Any

from compiler.checks import duplicate_choices, list_types, unknown_names


def flagged(check: Any, parts: dict[str, Any]) -> list[str]:
    return sorted(part.pathname for part in check(parts))


def test_duplicate_choices(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
choices:
    - label: One
      to: beta
    - label: Two
      to: beta
---

Nothing.
""",
            "beta.md": """---
end: true
---

End.
""",
        }
    )
    assert flagged(duplicate_choices, parts) == ["alpha"]


def test_distinct_targets_pass(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
choices:
    - label: One
      to: beta
    - label: Two
      to: gamma
---

Nothing.
""",
            "beta.md": """---
end: true
---

End.
""",
            "gamma.md": """---
end: true
---

End.
""",
        }
    )
    assert flagged(duplicate_choices, parts) == []


def test_list_mixed_with_scalar(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    pack: [rope]
---

/set pack + 2
Nothing.
"""
        }
    )
    assert flagged(list_types, parts) == ["alpha"]


def test_unknown_names(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    gold: 5
---

/if silver >= 5
Nothing.
/endif
"""
        }
    )
    assert flagged(unknown_names, parts) == ["alpha"]


def test_known_names_pass(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    gold: 5
---

/if gold >= 5
{gold}
/endif
"""
        }
    )
    assert flagged(unknown_names, parts) == []
