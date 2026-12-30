"""Effect grammar: one parser, three spellings (design 1.5)."""

from __future__ import annotations

import re
from typing import Any

from .conditions import CondError, math_term, parse_arith, parse_condition_str

# ---------------------------------------------------------------------------
# effect grammar (design 1.5): one parser, three spellings
# ---------------------------------------------------------------------------

_EFFECT_CLEAR = re.compile(r"^clear\s+([\w-]+)$")
_EFFECT_ROLL = re.compile(r"^roll\s+([\w-]+)\s+(\d+)d(\d+)([+-]\d+)?$")
_EFFECT_FLAGTEMP = re.compile(r"^flagtemp\s+([\w-]+)\s+(\d+)$")
_EFFECT_DECAYMODVAR = re.compile(
    r"^decaymodvar\s+([\w-]+)\s+(clear|\d+(?:\.\d+)?)(?:\s+(\d+))?$"
)
_EFFECT_META_ADD = re.compile(r"^meta\s+add\s+([\w-]+)\s+([+-]?\d+)$")
# full decay reset: `decay reset` / `decayreset` clears every mod and
# re-references the day clock (next marked day sets reference, no tick)
_EFFECT_DECAY_RESET = re.compile(r"^decay\s*reset$")
_EFFECT_UNLOCK = re.compile(r"^unlock\s+([\w-]+)$")
# plot threads (1.11): `thread x`, `thread x +n`, `thread x done`; a bare
# `thread` stays a var set, only `thread <name>...` is the call form
_EFFECT_THREAD_DONE = re.compile(r"^thread\s+([\w-]+)\s+done$")
_EFFECT_THREAD_BEAT = re.compile(r"^thread\s+([\w-]+)\s*\+\s*([1-9]\d*)$")
_EFFECT_THREAD_OPEN = re.compile(r"^thread\s+([\w-]+)$")
_EFFECT_ASSIGN = re.compile(r"^([\w-]+)\s*=\s*(.+)$")
# compound assignments (4.16): sugar for a self-referencing assign
_EFFECT_COMPOUND = re.compile(r"^([\w-]+)\s*(\+=|-=|\*=|/=)\s*(.+)$")
_COMPOUND_FN = {"+=": "+", "-=": "-", "*=": "*", "/=": "/"}
_EFFECT_ADD = re.compile(r"^([\w-]+)\s*([+-]\s*\d+(?:\.\d+)?)$")
_EFFECT_FAIR = re.compile(r"^([\w-]+)\s*%\s*([+-])\s*(\d+(?:\.\d+)?)$")
# a sign before an atom is a list op, a sign before a number stays a delta;
# the minus needs whitespace on its left or a bare hyphenated name like
# `flags-demo-seen` would parse as `remove flags-demo seen` instead of a set
_ATOM = r"(?:\"[^\"]*\"|'[^']*'|[\w-]+)"
_EFFECT_APPEND = re.compile(rf"^([\w-]+)\s*\+\s*({_ATOM})$")
_EFFECT_REMOVE = re.compile(rf"^([\w-]+)\s+-\s*({_ATOM})$")
_EFFECT_SET = re.compile(r"^([\w-]+)$")
_EFFECT_PUSH = re.compile(r"^push\s+(.+)$")
_EFFECT_POP = re.compile(r"^pop\s+(.+)$")
# mood/rel effects: /mood skye happy, /mood skye +happy, /mood skye valence 5
# /rel skye nev close, /rel skye nev +close, /rel skye nev power -2
_EFFECT_MOOD_SET = re.compile(r"^mood\s+(\w+)\s+(\w+)$")
_EFFECT_MOOD_DELTA = re.compile(r"^mood\s+(\w+)\s+\+(\w+)$")
_EFFECT_MOOD_AXIS = re.compile(r"^mood\s+(\w+)\s+(\w+)\s+([+-]\s*\d+(?:\.\d+)?)$")
_EFFECT_REL_SET = re.compile(r"^rel\s+(\w+)\s+(\w+)\s+(\w+)$")
_EFFECT_REL_DELTA = re.compile(r"^rel\s+(\w+)\s+(\w+)\s+\+(\w+)$")
_EFFECT_REL_AXIS = re.compile(r"^rel\s+(\w+)\s+(\w+)\s+(\w+)\s+([+-]\s*\d+(?:\.\d+)?)$")
# temporary decay modulation: `decaymod skye arousal 0.1 10` slows
# that axis's decay to 10% for 10 day-ticks; trailing `clear` removes it
_EFFECT_DECAYMOD = re.compile(
    r"^decaymod\s+(\w+)\s+(\w+)\s+(clear|\d+(?:\.\d+)?)(?:\s+(\d+))?$"
)
_EFFECT_DECAYMOD_REL = re.compile(
    r"^decaymodrel\s+(\w+)\s+(\w+)\s+(\w+)\s+(clear|\d+(?:\.\d+)?)(?:\s+(\d+))?$"
)
# dot notation effects: mood.skye +calm, mood.skye.valence %+ 2, relationship.skye.nev.power -2
_EFFECT_MOOD_DOT_DELTA = re.compile(r"^mood\.(\w+)\s+\+(\w+)$")
_EFFECT_MOOD_DOT_AXIS = re.compile(r"^mood\.(\w+)\.(\w+)\s+([+-]\s*\d+(?:\.\d+)?)$")
_EFFECT_MOOD_DOT_FAIR = re.compile(
    r"^mood\.(\w+)\.(\w+)\s*%\s*([+-])\s*(\d+(?:\.\d+)?)$"
)
_EFFECT_REL_DOT_DELTA = re.compile(r"^relationship\.(\w+)\.(\w+)\s+\+(\w+)$")
_EFFECT_REL_DOT_AXIS = re.compile(
    r"^relationship\.(\w+)\.(\w+)\.(\w+)\s+([+-]\s*\d+(?:\.\d+)?)$"
)
_EFFECT_REL_DOT_FAIR = re.compile(
    r"^relationship\.(\w+)\.(\w+)\.(\w+)\s*%\s*([+-])\s*(\d+(?:\.\d+)?)$"
)


class EffectError(ValueError):
    """an effect string that does not parse"""


def parse_effect(text: str) -> dict:
    raw = text.strip()
    # conditional effects: `if(<cond>) <effect>` applies only when
    # the condition holds at application time; composes with after:
    if match := re.match(r"^if\((.+)\)\s+(\S.*)$", raw):
        try:
            cond = parse_condition_str(match.group(1))
        except CondError as e:
            raise EffectError(
                f"cannot parse effect condition in {text!r}: {e}"
            ) from e
        return {**parse_effect(match.group(2)), "if": cond}
    if match := _EFFECT_CLEAR.match(raw):
        return {"op": "clear", "name": match.group(1)}
    if _EFFECT_DECAY_RESET.match(raw):
        return {"op": "decay_reset"}
    if match := _EFFECT_ROLL.match(raw):
        dice = [int(match.group(2)), int(match.group(3)), int(match.group(4) or 0)]
        return {"op": "roll", "var": match.group(1), "dice": dice}
    if match := _EFFECT_UNLOCK.match(raw):
        return {"op": "unlock", "id": match.group(1)}
    if match := _EFFECT_THREAD_DONE.match(raw):
        return {"op": "thread_done", "name": match.group(1)}
    if match := _EFFECT_THREAD_BEAT.match(raw):
        return {"op": "thread_beat", "name": match.group(1), "val": int(match.group(2))}
    if match := _EFFECT_THREAD_OPEN.match(raw):
        return {"op": "thread_open", "name": match.group(1)}
    if match := _EFFECT_COMPOUND.match(raw):
        # name += expr desugars to name = name + expr (4.16): the target
        # reads its old value, then the assign lands
        fn = _COMPOUND_FN[match.group(2)]
        try:
            rhs = parse_arith(match.group(3).strip())
            val = math_term(fn, match.group(1), rhs, raw)
        except CondError as e:
            raise EffectError(f"cannot parse effect {raw!r}: {e}") from e
        return {"op": "assign", "name": match.group(1), "val": val}
    if match := _EFFECT_ASSIGN.match(raw):
        return {
            "op": "assign",
            "name": match.group(1),
            "val": _assign_value(match.group(2), raw),
        }
    if match := _EFFECT_ADD.match(raw):
        val = float(match.group(2).replace(" ", ""))
        return {
            "op": "add",
            "name": match.group(1),
            "val": int(val) if val.is_integer() else val,
        }
    if match := _EFFECT_FAIR.match(raw):
        amount = float(match.group(3))
        val = int(amount) if amount.is_integer() else amount
        return {
            "op": "fair",
            "name": match.group(1),
            "val": val if match.group(2) == "+" else -val,
        }
    if match := _EFFECT_APPEND.match(raw):
        return {"op": "append", "name": match.group(1), "item": _atom(match.group(2))}
    if match := _EFFECT_REMOVE.match(raw):
        return {"op": "remove", "name": match.group(1), "item": _atom(match.group(2))}
    if match := _EFFECT_PUSH.match(raw):
        return {"op": "push_choice", "id": match.group(1)}
    if match := _EFFECT_POP.match(raw):
        return {"op": "pop_choice", "id": match.group(1)}
    if match := _EFFECT_FLAGTEMP.match(raw):
        return {"op": "flag_temp", "name": match.group(1), "days": int(match.group(2))}
    if match := _EFFECT_DECAYMODVAR.match(raw):
        return {
            "op": "decay_mod_var",
            "var": match.group(1),
            "mult": None if match.group(2) == "clear" else float(match.group(2)),
            "days": int(match.group(3)) if match.group(3) else None,
        }
    if match := _EFFECT_META_ADD.match(raw):
        return {"op": "meta_add", "name": match.group(1), "val": int(match.group(2))}
    if match := _EFFECT_SET.match(raw):
        return {"op": "set", "name": match.group(1)}
    # mood/rel effects
    if match := _EFFECT_DECAYMOD_REL.match(raw):
        return {
            "op": "decay_mod_rel",
            "a": match.group(1),
            "b": match.group(2),
            "axis": match.group(3),
            "mult": None if match.group(4) == "clear" else float(match.group(4)),
            "days": int(match.group(5)) if match.group(5) else None,
        }
    if match := _EFFECT_DECAYMOD.match(raw):
        return {
            "op": "decay_mod",
            "char": match.group(1),
            "axis": match.group(2),
            "mult": None if match.group(3) == "clear" else float(match.group(3)),
            "days": int(match.group(4)) if match.group(4) else None,
        }
    if match := _EFFECT_MOOD_DELTA.match(raw):
        return {"op": "mood_delta", "char": match.group(1), "emotion": match.group(2)}
    if match := _EFFECT_MOOD_SET.match(raw):
        return {"op": "mood_set", "char": match.group(1), "emotion": match.group(2)}
    if match := _EFFECT_MOOD_AXIS.match(raw):
        val = float(match.group(3).replace(" ", ""))
        return {
            "op": "mood_axis",
            "char": match.group(1),
            "axis": match.group(2),
            "val": int(val) if val.is_integer() else val,
        }
    if match := _EFFECT_REL_DELTA.match(raw):
        return {
            "op": "rel_delta",
            "a": match.group(1),
            "b": match.group(2),
            "status": match.group(3),
        }
    if match := _EFFECT_REL_SET.match(raw):
        return {
            "op": "rel_set",
            "a": match.group(1),
            "b": match.group(2),
            "status": match.group(3),
        }
    if match := _EFFECT_REL_AXIS.match(raw):
        val = float(match.group(4).replace(" ", ""))
        return {
            "op": "rel_axis",
            "a": match.group(1),
            "b": match.group(2),
            "axis": match.group(3),
            "val": int(val) if val.is_integer() else val,
        }
    # dot notation effects
    if match := _EFFECT_MOOD_DOT_DELTA.match(raw):
        return {"op": "mood_delta", "char": match.group(1), "emotion": match.group(2)}
    if match := _EFFECT_MOOD_DOT_AXIS.match(raw):
        val = float(match.group(3).replace(" ", ""))
        return {
            "op": "mood_axis_set",
            "char": match.group(1),
            "axis": match.group(2),
            "val": int(val) if val.is_integer() else val,
        }
    if match := _EFFECT_MOOD_DOT_FAIR.match(raw):
        amount = float(match.group(4))
        val = int(amount) if amount.is_integer() else amount
        return {
            "op": "mood_axis_add",
            "char": match.group(1),
            "axis": match.group(2),
            "val": val if match.group(3) == "+" else -val,
        }
    if match := _EFFECT_REL_DOT_DELTA.match(raw):
        return {
            "op": "rel_delta",
            "a": match.group(1),
            "b": match.group(2),
            "status": match.group(3),
        }
    if match := _EFFECT_REL_DOT_AXIS.match(raw):
        val = float(match.group(4).replace(" ", ""))
        return {
            "op": "rel_axis_set",
            "a": match.group(1),
            "b": match.group(2),
            "axis": match.group(3),
            "val": int(val) if val.is_integer() else val,
        }
    if match := _EFFECT_REL_DOT_FAIR.match(raw):
        amount = float(match.group(5))
        val = int(amount) if amount.is_integer() else amount
        return {
            "op": "rel_axis_add",
            "a": match.group(1),
            "b": match.group(2),
            "axis": match.group(3),
            "val": val if match.group(4) == "+" else -val,
        }
    raise EffectError(f"cannot parse effect {text!r}")


def _atom(text: str) -> str:
    """an item spelling: a quoted string unquoted, an identifier as-is (4.11)"""
    return text[1:-1] if text and text[0] in "\"'" else text


def _split_items(text: str) -> list[str]:
    """split `[a, "b, c"]` on the commas that sit outside quotes"""
    items: list[str] = []
    buf: list[str] = []
    quote = ""
    for char in text:
        if quote:
            buf.append(char)
            if char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
            buf.append(char)
        elif char == ",":
            items.append("".join(buf))
            buf = []
        else:
            buf.append(char)
    items.append("".join(buf))
    return items


def _list_value(text: str) -> list[str]:
    """`[rope, "long sword", 2]` -> item atoms; numbers are their text (4.11)"""
    inner = text[1:-1].strip()
    if not inner:
        return []
    pieces = _split_items(inner)
    if pieces and not pieces[-1].strip():
        pieces.pop()  # a trailing comma is YAML's own spelling
    items: list[str] = []
    for piece in pieces:
        piece = piece.strip()
        if not piece:
            raise EffectError(f"empty item in list {text!r}")
        if piece[0] in "\"'":
            if len(piece) < 2 or piece[-1] != piece[0]:
                raise EffectError(f"unterminated string in list {text!r}")
            items.append(piece[1:-1])
            continue
        if piece.lower() in {"true", "false"}:
            raise EffectError(f"{piece!r} is not a list item in {text!r}")
        items.append(piece)
    return items


def _effect_value(text: str) -> Any:
    value = text.strip()
    if len(value) >= 2 and value[0] == "[" and value[-1] == "]":
        return _list_value(value)
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    if value.lower() in {"true", "false"}:
        return value.lower() == "true"
    try:
        number = float(value)
        return int(number) if number.is_integer() else number
    except ValueError:
        return value


def _assign_value(text: str, raw: str) -> Any:
    """the right of `=`: a literal as always, an expression from 4.16

    A list, a quoted string and an operator-free word keep their literal
    spelling exactly; anything else parses as arithmetic, and a bare name
    that parses alone stays the string assign it has always been
    """
    value = text.strip()
    if len(value) >= 2 and value[0] == "[" and value[-1] == "]":
        return _effect_value(value)
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return _effect_value(value)
    if not any(op in value for op in "+-*/("):
        return _effect_value(value)
    try:
        result = parse_arith(value)
    except CondError as e:
        raise EffectError(f"cannot parse effect {raw!r}: {e}") from e
    if isinstance(result, dict) and result.get("op") == "math":
        return result
    if isinstance(result, (int, float)) and not isinstance(result, bool):
        return result  # a folded constant: `5 + 3` stores 8, not "5 + 3"
    return _effect_value(value)
