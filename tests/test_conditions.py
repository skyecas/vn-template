"""The condition grammar: four levels, one parser (design 1.4)."""

from __future__ import annotations

import pytest

from compiler.conditions import (
    CondError,
    cond_names,
    parse_condition,
    parse_condition_map,
    parse_condition_str,
    walk_cond,
)

GOLD5 = {"op": "cmp", "lhs": "gold", "cmp": ">=", "rhs": 5}


def test_level4_or() -> None:
    ast = parse_condition_str("gold >= 5 or bluffed >= 2")
    assert ast == {
        "op": "or",
        "args": [
            GOLD5,
            {"op": "cmp", "lhs": "bluffed", "cmp": ">=", "rhs": 2},
        ],
    }


def test_level4_and_not() -> None:
    ast = parse_condition_str("met_guard and not in_hurry")
    assert ast == {
        "op": "and",
        "args": [
            {"op": "truth", "name": "met_guard"},
            {"op": "not", "arg": {"op": "truth", "name": "in_hurry"}},
        ],
    }


def test_parens_group() -> None:
    ast = parse_condition_str("(gold >= 5 or bluffed >= 2) and met_guard")
    assert ast["op"] == "and"
    assert ast["args"][0]["op"] == "or"
    assert ast["args"][1] == {"op": "truth", "name": "met_guard"}


def test_level1_list_is_and() -> None:
    ast = parse_condition(["met_guard", "not in_hurry"])
    assert ast == {
        "op": "and",
        "args": [
            {"op": "truth", "name": "met_guard"},
            {"op": "not", "arg": {"op": "truth", "name": "in_hurry"}},
        ],
    }


def test_level3_count_group() -> None:
    ast = parse_condition_map({"at_least 2": ["sneaky >= 10", "fast >= 8"]})
    assert ast == {
        "op": "count",
        "min": 2,
        "max": None,
        "args": [
            {"op": "cmp", "lhs": "sneaky", "cmp": ">=", "rhs": 10},
            {"op": "cmp", "lhs": "fast", "cmp": ">=", "rhs": 8},
        ],
    }


def test_visited_desugars_to_comparison() -> None:
    ast = parse_condition_str("visited(gate)")
    assert ast == {
        "op": "cmp",
        "lhs": {"op": "visits", "id": "gate"},
        "cmp": ">=",
        "rhs": 1,
    }


def test_visits_is_a_number_term() -> None:
    ast = parse_condition_str("visits(gate) >= 2")
    assert ast == {
        "op": "cmp",
        "lhs": {"op": "visits", "id": "gate"},
        "cmp": ">=",
        "rhs": 2,
    }


def test_thread_presence_and_done() -> None:
    assert parse_condition_str("thread(mystery)") == {
        "op": "thread_open",
        "id": "mystery",
    }
    assert parse_condition_str("thread_done(mystery)") == {
        "op": "thread_done",
        "id": "mystery",
    }
    assert parse_condition_str("thread(mystery) >= 2") == {
        "op": "cmp",
        "lhs": {"op": "thread", "id": "mystery"},
        "cmp": ">=",
        "rhs": 2,
    }


def test_bare_thread_is_a_var_read() -> None:
    assert parse_condition_str("thread") == {"op": "truth", "name": "thread"}


def test_has_hasnt_and_count() -> None:
    assert parse_condition_str("pack has sword") == {
        "op": "cmp",
        "lhs": "pack",
        "cmp": "has",
        "rhs": "sword",
    }
    assert parse_condition_str("count(pack) >= 2") == {
        "op": "cmp",
        "lhs": {"op": "size", "name": "pack"},
        "cmp": ">=",
        "rhs": 2,
    }


def test_string_and_number_literals() -> None:
    ast = parse_condition_str('player == "Ash" and gold >= 5')
    assert ast["args"][0] == {
        "op": "cmp",
        "lhs": "player",
        "cmp": "==",
        "rhs": {"str": "Ash"},
    }


def test_bad_syntax_raises() -> None:
    for text in ("gold >=", "gold >= or met", "", "and met_guard"):
        with pytest.raises(CondError):
            parse_condition_str(text)


def test_parse_condition_wraps_errors_as_bad() -> None:
    ast = parse_condition("gold >=")
    assert ast is not None and ast["op"] == "bad"


def test_empty_condition_is_none() -> None:
    assert parse_condition(None) is None
    assert parse_condition("") is None
    assert parse_condition([]) is None


def test_unknown_level3_key_is_bad() -> None:
    ast = parse_condition({"sometimes": ["met_guard"]})
    assert ast is not None and ast["op"] == "bad"


def test_nested_level3_is_bad() -> None:
    ast = parse_condition({"all": [{"any": ["a"]}]})
    assert ast is not None and ast["op"] == "bad"


def test_walk_cond_reaches_sides() -> None:
    ast = parse_condition_str('count(pack) >= 2 and player == "Ash"')
    ops = [node.get("op") for node in walk_cond(ast)]
    assert "size" in ops and "cmp" in ops


def test_cond_names() -> None:
    ast = parse_condition_str('gold >= 5 and player == "Ash" and seen')
    assert cond_names(ast) == {"gold", "player", "seen"}


def test_unlocked_is_a_standalone_gate() -> None:
    assert parse_condition_str("unlocked(secret-door)") == {
        "op": "unlocked",
        "id": "secret-door",
    }


def test_unlocked_bare_name_stays_a_var() -> None:
    # the call form only: a name that happens to be `unlocked` is a var read
    assert parse_condition_str("unlocked") == {"op": "truth", "name": "unlocked"}
