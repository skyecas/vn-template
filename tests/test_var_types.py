"""var_types: one scalar type per name (design "Var type checking", P14)."""

from __future__ import annotations

from typing import Any

from compiler.checks import var_types


def flagged(parts: dict[str, Any]) -> list[str]:
    return sorted(part.pathname for part in var_types(parts))


def test_clean_story_passes(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
sets:
    - seen
vars:
    gold: 5
    player: "Ash"
---

Gold is {gold}; {player} has seen it.
"""
        }
    )
    assert flagged(parts) == []


def test_number_writes_agree(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    gold: 0
---

/set gold +5
Gold is {gold}.
"""
        }
    )
    assert flagged(parts) == []


def test_set_and_bool_assign_agree(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
sets:
    - seen
---

/set other = true
/if seen and other
Fine.
/endif
"""
        }
    )
    assert flagged(parts) == []


def test_write_conflict_fails_the_writing_part(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    gold: 5
---

/set gold
"""
        }
    )
    assert flagged(parts) == ["alpha"]


def test_write_conflict_spans_parts(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    gold: 5
---

Nothing.
""",
            "beta.md": """---
vars:
    gold: "plenty"
---

Nothing.
""",
        }
    )
    assert flagged(parts) == ["alpha", "beta"]


def test_strict_equality_against_a_literal(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    gold: 5
---

/if gold == "five"
Never.
/endif
"""
        }
    )
    assert flagged(parts) == ["alpha"]


def test_strict_equality_var_against_var(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    gold: 5
    player: "Ash"
---

/if gold == player
Never.
/endif
"""
        }
    )
    assert flagged(parts) == ["alpha"]


def test_relational_string_against_number(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    player: "Ash"
---

/if player >= 5
NaN.
/endif
"""
        }
    )
    assert flagged(parts) == ["alpha"]


def test_choice_gate_reads_are_checked(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    gold: 5
choices:
    - label: Spend
      to: alpha
      if: gold != "five"
---

Nothing.
"""
        }
    )
    assert flagged(parts) == ["alpha"]


def test_truth_reads_are_unconstrained(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
sets:
    - seen
vars:
    player: "Ash"
---

/if player and seen
Fine.
/endif
"""
        }
    )
    assert flagged(parts) == []


def test_bool_against_number_relational_coerces(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
sets:
    - seen
---

/if seen > 0
Coerces fine.
/endif
"""
        }
    )
    assert flagged(parts) == []


def test_unset_names_are_unknown_names_job(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    gold: 5
---

/if silver >= 5
Unknown.
/endif
"""
        }
    )
    assert flagged(parts) == []


def test_list_writes_stay_with_list_types(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    pack: [rope]
    gold: 5
---

/if count(pack) >= 1 and gold >= 1
Fine.
/endif
"""
        }
    )
    assert flagged(parts) == []


def test_clear_is_neutral(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    gold: 5
clear:
    - gold
---

Gold is {gold}.
"""
        }
    )
    assert flagged(parts) == []


def test_input_writes_string(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    name: "Ash"
---

/input name
What is your name?
"""
        }
    )
    assert flagged(parts) == []


def test_input_against_number_is_a_conflict(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    name: 5
---

/input name
Say a number.
"""
        }
    )
    assert flagged(parts) == ["alpha"]
