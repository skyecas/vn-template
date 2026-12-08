"""The effect grammar: one parser, three spellings (design 1.5)."""

from __future__ import annotations

import pytest

from compiler.effects import EffectError, parse_effect

GOOD = [
    ("paid_toll", {"op": "set", "name": "paid_toll"}),
    ("clear paid_toll", {"op": "clear", "name": "paid_toll"}),
    ("gold = 10", {"op": "assign", "name": "gold", "val": 10}),
    ("gold = 5.5", {"op": "assign", "name": "gold", "val": 5.5}),
    ('player = "Ash"', {"op": "assign", "name": "player", "val": "Ash"}),
    ("seen = true", {"op": "assign", "name": "seen", "val": True}),
    ("seen = false", {"op": "assign", "name": "seen", "val": False}),
    ("gold -5", {"op": "add", "name": "gold", "val": -5}),
    ("gold + 1", {"op": "add", "name": "gold", "val": 1}),
    ("trust %+ 10", {"op": "fair", "name": "trust", "val": 10}),
    ("trust %- 5", {"op": "fair", "name": "trust", "val": -5}),
    ("roll sneaky 1d20", {"op": "roll", "var": "sneaky", "dice": [1, 20, 0]}),
    ("roll sneaky 2d6+3", {"op": "roll", "var": "sneaky", "dice": [2, 6, 3]}),
    ("pack + rope", {"op": "append", "name": "pack", "item": "rope"}),
    ("pack - rope", {"op": "remove", "name": "pack", "item": "rope"}),
    (
        'pack + "long sword"',
        {"op": "append", "name": "pack", "item": "long sword"},
    ),
    (
        "pack = [rope, lantern]",
        {"op": "assign", "name": "pack", "val": ["rope", "lantern"]},
    ),
    ("unlock gallery_gate", {"op": "unlock", "id": "gallery_gate"}),
    ("thread mystery", {"op": "thread_open", "name": "mystery"}),
    ("thread mystery +2", {"op": "thread_beat", "name": "mystery", "val": 2}),
    ("thread mystery done", {"op": "thread_done", "name": "mystery"}),
    # a sign before an atom is a list op, before a number a delta (1.5)
    ("flags-demo-seen", {"op": "set", "name": "flags-demo-seen"}),
]


@pytest.mark.parametrize("text,expected", GOOD)
def test_parse_effect(text: str, expected: dict) -> None:
    assert parse_effect(text) == expected


BAD = [
    "",
    "gold % 5",
    "roll sneaky 1d",
    "pack + ",
    "thread mystery done now",
    "+5",
    'pack = [rope, "unterminated]',
]


@pytest.mark.parametrize("text", BAD)
def test_parse_effect_rejects(text: str) -> None:
    with pytest.raises(EffectError):
        parse_effect(text)
