"""Spot checks over the migrated registry (design 4.1)."""

from __future__ import annotations

from typing import Any

from compiler.checks import (
    duplicate_choices,
    line_effect_divergence,
    list_types,
    unknown_names,
)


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


def test_divergence_later_fx(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    gold: 15
---

/if gold >= 20
The gate swings open.
/else
The guard blocks your way.
/endif

/set gold = 30
"""
        }
    )
    assert flagged(line_effect_divergence, parts) == ["alpha"]


def test_divergence_fx_first_passes(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    gold: 15
---

/set gold = 30

/if gold >= 20
The gate swings open.
/endif
"""
        }
    )
    assert flagged(line_effect_divergence, parts) == []


def test_divergence_lazy_init_passes(build_parts) -> None:
    # the fx-only idiom (1.7): display may pick the other branch, but an
    # empty subtree draws nothing and entry already settled the state
    parts = build_parts(
        {
            "alpha.md": """---
---

/if not coins
/set coins = 0
/endif

Your coin count: {coins}.
"""
        }
    )
    assert flagged(line_effect_divergence, parts) == []


def test_divergence_other_var_passes(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    gold: 15
---

/if gold >= 20
The gate swings open.
/endif

/set toll = 3
"""
        }
    )
    assert flagged(line_effect_divergence, parts) == []


def test_divergence_own_branch_builds(build_parts) -> None:
    # the consuming-branch case: entry runs the fx, display re-reads the
    # var and can hide the very branch that ran it
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    seen: 0
---

/if seen == 0
You see it for the first time.
/set seen = 1
/endif
"""
        }
    )
    assert flagged(line_effect_divergence, parts) == ["alpha"]


def test_divergence_delayed_fx_passes(build_parts) -> None:
    # a queued effect (4.15) never mutates during this node's entry
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    gold: 15
---

/if gold >= 20
The gate swings open.
/endif

/after 2 gold = 30
"""
        }
    )
    assert flagged(line_effect_divergence, parts) == []


def test_divergence_inline_if(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    gold: 15
---

{gold: The purse is heavy.|The purse is light.}

/set gold = 30
"""
        }
    )
    assert flagged(line_effect_divergence, parts) == ["alpha"]


def test_divergence_choice_block_domain(build_parts) -> None:
    # inside one choice's then block the pair counts...
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    warmth: 0
---

Room text.

/choices
- label: Warm up
  then: |
    /if warmth >= 3
    Toasty.
    /endif
    /set warmth = 5
/endchoices
"""
        }
    )
    assert flagged(line_effect_divergence, parts) == ["alpha"]


def test_divergence_domains_stay_separate(build_parts) -> None:
    # ...but a node /if never pairs with an fx a later pick runs (1.7)
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    warmth: 0
---

/if warmth >= 3
Toasty.
/endif

/choices
- label: Warm up
  then: |
    The fire catches.
    /set warmth = 5
/endchoices
"""
        }
    )
    assert flagged(line_effect_divergence, parts) == []
