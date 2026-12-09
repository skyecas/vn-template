"""expression arithmetic: parsing, folding and the expression check (4.16)."""

from __future__ import annotations

import pytest

from compiler.checks import (
    expression,
    set_but_never_read,
    unknown_names,
    var_types,
)
from compiler.conditions import CondError, parse_arith, parse_condition_str
from compiler.effects import EffectError, parse_effect
from simulator import apply_effect, empty_state, eval_cond, eval_math

# ---- parsing and folding ---------------------------------------------------


def test_precedence_and_associativity() -> None:
    ast = parse_condition_str("2 * gold + 1 <= 100")
    assert ast["lhs"]["fn"] == "+"  # + binds looser than *
    assert ast["lhs"]["lhs"]["fn"] == "*"


def test_group_overrides_precedence() -> None:
    ast = parse_condition_str("(gold + 5) * 2 >= 20")
    assert ast["lhs"]["fn"] == "*"
    assert ast["lhs"]["lhs"]["fn"] == "+"


def test_unary_minus_folds_and_negates() -> None:
    assert parse_condition_str("2-3 >= 0")["lhs"] == -1
    ast = parse_condition_str("-gold >= 0")
    assert ast["lhs"] == {"op": "math", "fn": "-", "lhs": 0, "rhs": "gold"}


def test_constants_fold_at_build_time() -> None:
    assert parse_condition_str("gold >= 5 + 5")["rhs"] == 10
    assert parse_effect("gold = 5 + 3")["val"] == 8
    assert parse_effect("gold = 7 / 2")["val"] == 3.5


def test_hyphenated_name_stays_one_operand() -> None:
    # gold-5 is a name, not a subtraction: the spacing gotcha (4.16)
    assert parse_condition_str("gold-5 >= 0")["lhs"] == "gold-5"


def test_compound_assignment_desugars_to_self_reference() -> None:
    effect = parse_effect("gold += toll")
    assert effect == {
        "op": "assign",
        "name": "gold",
        "val": {"op": "math", "fn": "+", "lhs": "gold", "rhs": "toll"},
    }


def test_string_literal_in_arithmetic_fails_the_parse() -> None:
    with pytest.raises(CondError, match="string"):
        parse_condition_str('gold + "x" >= 2')
    with pytest.raises(EffectError, match="cannot parse effect"):
        parse_effect('gold = "x" + 1')


def test_literal_zero_divisor_fails_the_parse() -> None:
    with pytest.raises(CondError, match="division by zero"):
        parse_condition_str("gold / 0 >= 1")
    with pytest.raises(EffectError, match="division by zero"):
        parse_effect("gold = 5 / 0")


def test_bare_arithmetic_still_needs_a_comparison() -> None:
    with pytest.raises(CondError, match="comparison"):
        parse_condition_str("gold + 5")


def test_operator_free_assign_stays_literal() -> None:
    # today's spelling exactly: an unquoted word is a string, not a name
    assert parse_effect("player = Ash")["val"] == "Ash"
    assert parse_effect('player = "Ash"')["val"] == "Ash"
    assert parse_effect("pack = [a, b - c]")["val"] == ["a", "b - c"]


def test_parse_arith_takes_one_expression() -> None:
    assert parse_arith("gold + 5") == {
        "op": "math",
        "fn": "+",
        "lhs": "gold",
        "rhs": 5,
    }
    with pytest.raises(CondError, match="trailing"):
        parse_arith("gold >= 5")


# ---- the expression check --------------------------------------------------


def test_string_name_in_arithmetic_is_caught(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
end: true
vars:
    player: "Ash"
---

/if player + 1 == 2
Hi.
/endif

End.
""",
        }
    )
    hits = expression(parts)
    assert [part.pathname for part in hits] == ["alpha"]


def test_bool_name_in_arithmetic_is_caught(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
end: true
sets: paid_toll
---

/if paid_toll + 1 >= 2
Hi.
/endif

End.
""",
        }
    )
    assert [part.pathname for part in expression(parts)] == ["alpha"]


def test_number_name_in_arithmetic_passes(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
end: true
vars:
    gold: 10
---

/if gold + 5 >= 20
Hi.
/endif

/set score = gold * 2 + 1

End.
""",
        }
    )
    assert expression(parts) == []


def test_effect_expression_reads_are_plumbed(build_parts) -> None:
    # toll is only ever read inside an expression: not unknown, not dead
    parts = build_parts(
        {
            "alpha.md": """---
end: true
vars:
    toll: 5
    gold: 0
---

/set gold = toll * 2

The total is {gold}.

End.
""",
        }
    )
    assert unknown_names(parts) == []
    assert set_but_never_read(parts) == []


def test_math_term_reads_as_number_for_var_types(build_parts) -> None:
    # a string compared against an expression is a type clash (4.16)
    parts = build_parts(
        {
            "alpha.md": """---
end: true
vars:
    player: "Ash"
    gold: 10
---

/if gold + 1 == player
Hi.
/endif

End.
""",
        }
    )
    assert [part.pathname for part in var_types(parts)] == ["alpha"]


# ---- runtime ---------------------------------------------------------------


def _state(**vars: object) -> dict:
    state = empty_state()
    state["vars"].update(vars)
    return state


def test_eval_math_coerces_leaves() -> None:
    state = _state(gold=10, name="5", flag=True, mixed="abc")
    node = {"op": "math", "fn": "+", "lhs": "gold", "rhs": "name"}
    assert eval_math(node, state) == 15  # a numeric string reads its number
    node = {"op": "math", "fn": "+", "lhs": "flag", "rhs": "gold"}
    assert eval_math(node, state) == 11  # a bool reads 1/0
    node = {"op": "math", "fn": "+", "lhs": "mixed", "rhs": 1}
    assert eval_math(node, state) == 1  # a non-numeric string reads 0


def test_eval_math_excludes_unsets_and_lists() -> None:
    state = _state(pack=["rope"])
    node = {"op": "math", "fn": "+", "lhs": "missing", "rhs": "pack"}
    assert eval_math(node, state) == 0  # unset and list both read 0 (4.16)


def test_zero_divisor_reads_zero() -> None:
    state = _state(gold=10)
    node = {"op": "math", "fn": "/", "lhs": "gold", "rhs": "zero"}
    assert eval_math(node, state) == 0
    assert eval_cond({"op": "cmp", "lhs": node, "cmp": ">=", "rhs": 1}, state) is False


def test_true_division_keeps_decimals() -> None:
    state = _state(gold=7)
    node = {"op": "math", "fn": "/", "lhs": "gold", "rhs": 2}
    assert eval_math(node, state) == 3.5


def test_compound_assign_reads_old_value() -> None:
    state = _state(gold=10)
    apply_effect(parse_effect("gold += 5"), state)
    assert state["vars"]["gold"] == 15
    apply_effect(parse_effect("gold -= 3"), state)
    assert state["vars"]["gold"] == 12
    apply_effect(parse_effect("gold *= 2"), state)
    assert state["vars"]["gold"] == 24
    apply_effect(parse_effect("gold /= 2"), state)
    assert state["vars"]["gold"] == 12


def test_expression_assign_evaluates_against_state() -> None:
    state = _state(gold=7)
    apply_effect(parse_effect("score = gold * 2 + 1"), state)
    assert state["vars"]["score"] == 15


def test_integral_results_normalize_to_int() -> None:
    state = _state(gold=8)
    apply_effect(parse_effect("half = gold / 2"), state)
    assert state["vars"]["half"] == 4  # not 4.0: blobs serialize identically
