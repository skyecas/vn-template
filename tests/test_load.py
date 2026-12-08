"""Frontmatter desugars into the one effect grammar (design 1.2/1.5)."""

from __future__ import annotations

from pathlib import Path

import pytest

from compiler.load import parse_front_effects

FILE = Path("story/alpha.md")


def test_vars_scalar_sugar() -> None:
    effects = parse_front_effects(
        {"vars": {"gold": 5, "player": "Ash", "pi": 3.5}}, FILE
    )
    assert effects == [
        {"op": "assign", "name": "gold", "val": 5},
        {"op": "assign", "name": "player", "val": "Ash"},
        {"op": "assign", "name": "pi", "val": 3.5},
    ]


def test_vars_rejects_bools() -> None:
    # a flag is authored as `sets:` or `name = true`, never a vars: value
    with pytest.raises((ValueError, TypeError)):
        parse_front_effects({"vars": {"seen": True}}, FILE)


def test_vars_delta_and_fair_sugar() -> None:
    effects = parse_front_effects({"vars": {"gold": "+5", "trust": "%- 10"}}, FILE)
    assert effects == [
        {"op": "add", "name": "gold", "val": 5},
        {"op": "fair", "name": "trust", "val": -10},
    ]


def test_vars_list_becomes_string_atoms() -> None:
    effects = parse_front_effects({"vars": {"pack": ["rope", 2]}}, FILE)
    assert effects == [{"op": "assign", "name": "pack", "val": ["rope", "2"]}]


def test_sets_and_clear_and_threads() -> None:
    effects = parse_front_effects(
        {"sets": "seen", "clear": ["spent"], "threads": ["mystery"]}, FILE
    )
    assert effects == [
        {"op": "set", "name": "seen"},
        {"op": "clear", "name": "spent"},
        {"op": "thread_open", "name": "mystery"},
    ]


def test_bad_frontmatter_raises() -> None:
    with pytest.raises((ValueError, TypeError)):
        parse_front_effects({"vars": {"gold": {"nested": 1}}}, FILE)
    with pytest.raises(ValueError):
        parse_front_effects({"sets": [1]}, FILE)
    with pytest.raises(ValueError):
        parse_front_effects({"threads": ["bad name"]}, FILE)
