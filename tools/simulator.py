"""Shared runtime simulator for story.json v2 (docs/design.md 4.2).

Mirrors site/script.js line for line: same seeded rng stream, same condition
and effect semantics, same transition order, so `--sim N` and `play.py`
reproduce exactly what the browser does. The purity rule holds here too:
apply_transition is the only writer of state.
"""

from __future__ import annotations

import copy
import json
import math
import random
import re
from collections import Counter
from pathlib import Path
from typing import Any

from yaml import safe_load

try:
    from PIL import ImageColor
except ImportError:  # only the cosmetic pov-colour contrast filter needs PIL
    ImageColor = None  # type: ignore[assignment]

# set by load_artifact: the compiled story, the site config, the colour list
story: dict[str, Any] = {}
config: dict[str, Any] = {}
colours: list[str] = []

# whole-line markers run a command and never draw (script.js EXCLUSIVE_MARKERS)
EXCLUSIVE_MARKERS = {
    "pause",
    "focus",
    "effectReset",
    "background",
    "weather",
    "sfx",
    "ambience",
    "messageTitle",
    "anchor",
    "show",
    "expr",
    "hide",
    "voice",
    "move",
    "flip",
    "shake",
    "flash",
    "atmosphere",
    "atmosphereMood",
    "accent",
    "accentMood",
    "bars",
}

# the messaging events join the no-line rule, but their payload rides
# beside the mk, so the first token picks their path (script.js MESSAGE_EVENTS)
MESSAGE_EVENTS = {"edit", "delete", "react", "reply", "target", "recap", "read"}


def load_artifact(story_path: str | Path = "site/story.json") -> None:
    """load story.json + config.yaml + named_colours; run from the repo root.

    Updates the module dicts in place: `from simulator import story` stays
    valid across loads.
    """
    loaded = json.loads(Path(story_path).read_text())
    story.clear()
    story.update(loaded)
    config.clear()
    config.update(safe_load(Path("config.yaml").read_text()) or {})
    # a generated site/config.yaml beside the artifact is the merged
    # config for that build (repo base + story overlay); prefer it whole
    merged_path = Path(story_path).with_name("config.yaml")
    if merged_path.is_file():
        config.clear()
        config.update(safe_load(merged_path.read_text()) or {})
    BASELINES.clear()
    BASELINES.update(_compile_baselines_from_config())
    colours[:] = [
        line
        for line in Path("site/named_colours").read_text().lower().splitlines()
        if line
    ]


def empty_state() -> dict[str, Any]:
    return {
        "v": 2,
        "path": [],
        "variants": [],
        "vars": {},
        "visits": {},
        "used": [],
        "rng": {"seed": 0, "n": 0},
        "call": [],
        "resume": [],
        "inline": [],
        "picks": [],
        "anchors": [],
        "threads": {},
        "mood": {},
        "relationship": {},
        "lastDayNode": None,
        "threadDays": {},
        "flagTimers": {},
        "decayMods": {},
        "unlocks": {},
        "povColours": {},
        "later": [],
        "pushed": [],
        "popped": [],
    }


# ---- seeded rng + hashing (script.js) --------------------------------------


def new_seed() -> int:
    return random.randrange(0x7FFFFFFF)


def js_string(value: Any) -> str:
    """JS String(): booleans lowercase, integral floats drop the .0"""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def format_var(value: Any) -> str:
    """JS formatVar(): lists join, an empty list reads 'nothing' (4.11)"""
    if isinstance(value, list):
        return ", ".join(js_string(item) for item in value) if value else "nothing"
    return js_string(value)


def _human_label(name: str) -> str:
    """JS humanLabel(): close_friends -> Close friends (GUI display form)"""
    return " – ".join(
        (spaced[:1].upper() + spaced[1:])
        for part in name.split("-")
        for spaced in [part.replace("_", " ")]
    )


def _decay_rate(decay, char, axis, i):
    if isinstance(decay, list):
        v = decay[i] if i < len(decay) else 0
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0
    if isinstance(decay, dict):
        per = decay.get(char) if isinstance(decay.get(char), dict) else None
        v = (per.get(axis) if per else decay.get(axis)) or 0
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0
    return float(decay) if isinstance(decay, (int, float)) and not isinstance(decay, bool) else 0.0


def _band_for(band_cfg, axis):
    if isinstance(band_cfg, dict):
        v = band_cfg.get(axis) or 0
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0
    return float(band_cfg) if isinstance(band_cfg, (int, float)) and not isinstance(band_cfg, bool) else 0.0


BASELINES: dict[str, Any] = {"mood": {}, "relationship": {}}

META_VARS: dict[str, Any] = {}


def _resolve_baseline(kind, key, state):
    for rule in (BASELINES.get(kind) or {}).get(key) or []:
        cond = rule.get("if")
        if cond is not None and not eval_cond(cond, state):
            continue
        return rule.get("centroid")
    return None


def _decay_axes(bucket, axes, target, rate_for, band_for):
    for i, axis in enumerate(axes or []):
        val = bucket.get(axis)
        if not isinstance(val, (int, float)) or isinstance(val, bool):
            continue
        rate = rate_for(axis, i)
        if not rate:
            continue
        goal = float(target[i]) if target and i < len(target) and isinstance(target[i], (int, float)) else 0.0
        delta = val - goal
        excess = abs(delta) - band_for(axis)
        if excess <= 0:
            continue
        bucket[axis] = val - (1 if delta > 0 else -1) * excess * rate


def _decay_on(decay):
    if isinstance(decay, list):
        return any(_decay_rate(decay, "", "", i) > 0 for i in range(len(decay)))
    if isinstance(decay, dict):
        def any_num(o):
            if isinstance(o, dict):
                return any(any_num(v) for v in o.values())
            return isinstance(o, (int, float)) and not isinstance(o, bool) and o > 0

        return any_num(decay)
    return _decay_rate(decay, "", "", 0) > 0


def _apply_decay(state):
    # per-day settling toward derived baselines (dead-zone overshoot
    # only), mirroring script.js applyDecay
    mood_cfg = config.get("mood") or {}
    if state.get("mood") and _decay_on(mood_cfg.get("decay")):
        for char, axes_of in (state.get("mood") or {}).items():
            _decay_axes(
                axes_of,
                mood_cfg.get("axes") or [],
                _resolve_baseline("mood", char, state),
                lambda axis, i, c=char, s=state: _decay_rate(mood_cfg.get("decay"), c, axis, i)
                * ((s.get("decayMods") or {}).get(c + "." + axis, {}).get("mult", 1)),
                lambda axis: _band_for(mood_cfg.get("deadzone"), axis),
            )
    rel_cfg = config.get("relationship") or {}
    if state.get("relationship") and _decay_on(rel_cfg.get("decay")):
        for pair, axes_of in (state.get("relationship") or {}).items():
            _decay_axes(
                axes_of,
                rel_cfg.get("axes") or [],
                _resolve_baseline("relationship", pair, state),
                lambda axis, i, pr=pair, s=state: _decay_rate(rel_cfg.get("decay"), pr, axis, i)
                * ((s.get("decayMods") or {}).get(pr + "." + axis, {}).get("mult", 1)),
                lambda axis: _band_for(rel_cfg.get("deadzone"), axis),
            )
    _thread_cfg = config.get("threads") or {}
    _tdays = state.setdefault("threadDays", {})
    for _name, _tc in _thread_cfg.items():
        _thread = (state.get("threads") or {}).get(_name)
        if not _thread or _thread.get("done"):
            continue
        _per = _tc.get("decay") or 0
        if not _per:
            continue
        if (_tdays.get(_name) or 0) > (_tc.get("grace") or 0):
            _thread["n"] = max(0, _thread["n"] - int(_per))
    for _name in list(_tdays):
        _tdays[_name] += 1
    _var_decay = (config.get("vars") or {}).get("decay") or {}
    for _vname, _vc in _var_decay.items():
        _val = (state.get("vars") or {}).get(_vname)
        if not isinstance(_val, (int, float)) or isinstance(_val, bool):
            continue
        _goal = float(_vc.get("baseline") or 0)
        _band = float(_vc.get("deadzone") or 0)
        _rate = _decay_rate(_vc.get("rate"), _vname, _vname, 0) * (
            (state.get("decayMods") or {}).get("var:" + _vname, {}).get("mult", 1)
        )
        if not _rate:
            continue
        _delta = _val - _goal
        _excess = abs(_delta) - _band
        if _excess <= 0:
            continue
        state["vars"][_vname] = _val - (1 if _delta > 0 else -1) * _excess * _rate
    _ftimers = state.setdefault("flagTimers", {})
    for _fname, _left in list(_ftimers.items()):
        _next_left = _left - 1
        if _next_left <= 0:
            state["vars"].pop(_fname, None)
            del _ftimers[_fname]
        else:
            _ftimers[_fname] = _next_left
    for _key, _mod in list((state.get("decayMods") or {}).items()):
        if _mod.get("days") is None:
            continue
        _mod["days"] -= 1
        if _mod["days"] <= 0:
            del state["decayMods"][_key]


def _variant_has_day(lines):
    for line in lines or []:
        for tok in line:
            if not isinstance(tok, dict):
                continue
            if tok.get("t") == "mk" and tok.get("k") == "day":
                return True
            if _variant_has_day(tok.get("then")) or _variant_has_day(tok.get("else")):
                return True
            if any(_variant_has_day(br) for br in tok.get("branches") or []):
                return True
    return False


def _compile_baselines_from_config():
    from compiler.conditions import parse_condition_str

    out = {"mood": {}, "relationship": {}}
    mood_cfg = config.get("mood") or {}
    for char, raw in (mood_cfg.get("baselines") or {}).items():
        rules = raw if isinstance(raw, list) else [{"emotion": raw}]
        compiled = []
        for rule in rules:
            if isinstance(rule, dict):
                cond_raw = rule.get("if")
                pick = rule.get("emotion", rule.get("centroid"))
            else:
                cond_raw, pick = None, rule
            centroid = pick if isinstance(pick, list) else (
                (mood_cfg.get("emotions") or {}).get(pick) or {}
            ).get("centroid")
            compiled.append(
                {"if": parse_condition_str(str(cond_raw)) if cond_raw else None, "centroid": centroid}
            )
        out["mood"][char] = compiled
    rel_cfg = config.get("relationship") or {}
    for pair, raw in (rel_cfg.get("baselines") or {}).items():
        rules = raw if isinstance(raw, list) else [{"status": raw}]
        compiled = []
        for rule in rules:
            if isinstance(rule, dict):
                cond_raw = rule.get("if")
                pick = rule.get("status", rule.get("centroid"))
            else:
                cond_raw, pick = None, rule
            centroid = pick if isinstance(pick, list) else (
                (rel_cfg.get("statuses") or {}).get(pick) or {}
            ).get("centroid")
            compiled.append(
                {"if": parse_condition_str(str(cond_raw)) if cond_raw else None, "centroid": centroid}
            )
        out["relationship"][pair] = compiled
    return out


def _classify_mood(char: str, state: dict[str, Any]) -> dict[str, Any]:
    """mirror of script.js classifyMood"""
    mood_cfg = config.get("mood") or {}
    axes_names = mood_cfg.get("axes") or []
    mood = (state.get("mood") or {}).get(char) or {}
    axes = [float(mood.get(axis) or 0) for axis in axes_names]
    threshold = mood_cfg.get("threshold") or 15
    distances = sorted(
        (
            (
                name,
                sum(
                    (a - (b or 0)) ** 2
                    for a, b in zip(axes, data.get("centroid") or [])
                )
                ** 0.5,
            )
            for name, data in (mood_cfg.get("emotions") or {}).items()
        ),
        key=lambda item: item[1],
    )
    if not distances or distances[0][1] > threshold:
        return {"emotion": "neutral", "gradation": 0, "blend": None}
    primary, pd = distances[0]
    gradation = max(0.0, 1 - pd / threshold)
    if len(distances) > 1 and distances[1][1] < threshold and distances[1][1] - pd < 2:
        secondary, sd = distances[1]
        w1, w2 = 1 - pd / threshold, 1 - sd / threshold
        r1, r2 = w1 / (w1 + w2), w2 / (w1 + w2)
        if r1 <= 0.6 and r2 <= 0.6:
            return {
                "emotion": f"{primary}-{secondary}",
                "gradation": max(r1, r2),
                "blend": {primary: r1, secondary: r2},
            }
    return {"emotion": primary, "gradation": gradation, "blend": None}


def _classify_relationship(a: str, b: str, state: dict[str, Any]) -> dict[str, Any]:
    """mirror of script.js classifyRelationship (label gates + qualities)"""
    rel_cfg = config.get("relationship") or {}
    axes_names = rel_cfg.get("axes") or []
    rel = (state.get("relationship") or {}).get(f"{a}.{b}") or {}
    axes = [float(rel.get(axis) or 0) for axis in axes_names]
    threshold = rel_cfg.get("threshold") or 15

    def dist(centroid):
        return sum((x - (y or 0)) ** 2 for x, y in zip(axes, centroid or [])) ** 0.5

    def unlocked(data):
        reqs = data.get("requires") or []
        paired = data.get("pairs")
        return all((state.get("vars") or {}).get(flag) for flag in reqs) and (
            not paired or f"{a}.{b}" in paired
        )

    entries = []
    for name, data in (rel_cfg.get("statuses") or {}).items():
        entries.append(
            {
                "name": name,
                "kind": "quality" if data.get("kind") == "quality" else "identity",
                "unlocked": unlocked(data),
                "distance": dist(data.get("centroid")),
                "centroid": data.get("centroid") or [],
            }
        )
    identities = sorted(
        (e for e in entries if e["kind"] == "identity" and e["unlocked"]),
        key=lambda e: e["distance"],
    )
    primary_centroid = identities[0]["centroid"] if identities else None

    def centroid_dist(c1, c2):
        return sum((x - (y or 0)) ** 2 for x, y in zip(c1, c2)) ** 0.5

    qualities = [
        {
            "name": e["name"],
            "gradation": max(0.0, 1 - e["distance"] / threshold),
        }
        for e in sorted(
            (
                e
                for e in entries
                if e["kind"] == "quality"
                and e["distance"] <= threshold * 0.4
                and (
                    primary_centroid is None
                    or centroid_dist(e["centroid"], primary_centroid) > 2
                )
            ),
            key=lambda e: e["distance"],
        )[:2]
    ]
    if not identities or identities[0]["distance"] > threshold:
        return {
            "status": "neutral",
            "label": "neutral",
            "gradation": 0,
            "blend": None,
            "qualities": qualities,
        }
    primary = identities[0]
    gradation = max(0.0, 1 - primary["distance"] / threshold)
    if (
        len(identities) > 1
        and identities[1]["distance"] < threshold
        and identities[1]["distance"] - primary["distance"] < 2
    ):
        secondary = identities[1]
        w1 = 1 - primary["distance"] / threshold
        w2 = 1 - secondary["distance"] / threshold
        r1, r2 = w1 / (w1 + w2), w2 / (w1 + w2)
        if r1 <= 0.6 and r2 <= 0.6:
            return {
                "status": f"{primary['name']}-{secondary['name']}",
                "label": f"{primary['name'].replace('_', ' ')} / {secondary['name'].replace('_', ' ')}",
                "gradation": max(r1, r2),
                "blend": {primary["name"]: r1, secondary["name"]: r2},
                "qualities": qualities,
            }
    return {
        "status": primary["name"],
        "label": primary["name"].replace("_", " "),
        "gradation": gradation,
        "blend": None,
        "qualities": qualities,
    }


def subst_vars(
    text: str, values: dict[str, Any], state: dict[str, Any] | None = None
) -> str:
    """JS substVars(): {name} fills, an unset name stays literal (4.4);
    dot paths into mood/relationship resolve to classified labels (or
    axis values), mirroring the browser"""

    def repl(m: re.Match) -> str:
        name = m.group(1)
        if name in values:
            return format_var(values[name])
        if state is None:
            return m.group(0)
        parts = name.split(".")
        if parts[0] == "mood" and len(parts) == 2:
            result = _classify_mood(parts[1], state)
            return (
                parts[1]
                if result["emotion"] == "neutral"
                else _human_label(result["emotion"])
            )
        if parts[0] == "mood" and len(parts) == 3:
            value = float(
                ((state.get("mood") or {}).get(parts[1]) or {}).get(parts[2]) or 0
            )
            return format_var(round(value * 10) / 10)
        if parts[0] == "relationship" and len(parts) == 3:
            result = _classify_relationship(parts[1], parts[2], state)
            return (
                f"{parts[1]}-{parts[2]}"
                if result["status"] == "neutral"
                else _human_label(result["status"])
            )
        if parts[0] == "relationship" and len(parts) == 4:
            rel = (state.get("relationship") or {}).get(f"{parts[1]}.{parts[2]}") or {}
            value = float(rel.get(parts[3]) or 0)
            return format_var(round(value * 10) / 10)
        return m.group(0)

    return re.sub(r"\{([\w.]+)\}", repl, text)


def hash32(*parts: Any) -> int:
    """FNV-1a over each part's UTF-16 code units, 0xff separator per part"""
    h = 0x811C9DC5
    for part in parts:
        text = js_string(part)
        units = text.encode("utf-16-le", errors="surrogatepass")
        for i in range(0, len(units), 2):
            h ^= units[i] | (units[i + 1] << 8)
            h = (h * 0x01000193) & 0xFFFFFFFF
        h ^= 0xFF
        h = (h * 0x01000193) & 0xFFFFFFFF
    return h


def rng_value(state: dict[str, Any]) -> float:
    state["rng"]["n"] += 1
    n = state["rng"]["n"]
    x = (state["rng"]["seed"] ^ ((n * 0x9E3779B9) & 0xFFFFFFFF)) & 0xFFFFFFFF
    x = ((x ^ (x >> 16)) * 0x85EBCA6B) & 0xFFFFFFFF
    x = ((x ^ (x >> 13)) * 0xC2B2AE35) & 0xFFFFFFFF
    x = (x ^ (x >> 16)) & 0xFFFFFFFF
    return x / 4294967296


def shuffle_order(seed: int, node_id: str, line_index: int, length: int) -> list[int]:
    return sorted(range(length), key=lambda i: hash32(seed, node_id, line_index, i))


# ---- conditions (design 1.4) -----------------------------------------------


def js_number(value: Any) -> Any:
    """JS ToNumber; None stands for NaN"""
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        text = value.strip()
        if text == "":
            return 0.0
        if "_" in text:
            return None
        if text[:2].lower() in {"0x", "+0x", "-0x"}:
            try:
                return int(text, 16)
            except ValueError:
                return None
        try:
            number = float(text)
        except ValueError:
            return None
        return None if math.isnan(number) else number
    return None


def js_strict_eq(lhs: Any, rhs: Any) -> bool:
    """JS ===: one number type, no bool/number mixing"""
    lhs_num = isinstance(lhs, (int, float)) and not isinstance(lhs, bool)
    rhs_num = isinstance(rhs, (int, float)) and not isinstance(rhs, bool)
    if lhs_num and rhs_num:
        return lhs == rhs
    if isinstance(lhs, bool) and isinstance(rhs, bool):
        return lhs == rhs
    if isinstance(lhs, str) and isinstance(rhs, str):
        return lhs == rhs
    return False


def js_compare(op: str, lhs: Any, rhs: Any) -> bool:
    """JS relational/equality primitives: strings compare by UTF-16 unit,
    everything else coerces to number, NaN fails every relational test"""
    if op in {">=", "<=", ">", "<"}:
        if isinstance(lhs, str) and isinstance(rhs, str):
            left = lhs.encode("utf-16-le", errors="surrogatepass")
            right = rhs.encode("utf-16-le", errors="surrogatepass")
            ordered = (left > right) - (left < right)
        else:
            left_num = js_number(lhs)
            right_num = js_number(rhs)
            if left_num is None or right_num is None:
                return False
            ordered = (left_num > right_num) - (left_num < right_num)
        return {
            ">=": ordered >= 0,
            "<=": ordered <= 0,
            ">": ordered > 0,
            "<": ordered < 0,
        }[op]
    if op == "==":
        return js_strict_eq(lhs, rhs)
    if op == "!=":
        return not js_strict_eq(lhs, rhs)
    return False


def cond_side(side: Any, state: dict[str, Any]) -> Any:
    if isinstance(side, bool):
        return side
    if isinstance(side, (int, float)):
        return side
    if isinstance(side, str):
        return state["vars"].get(side, 0)
    if isinstance(side, dict) and "str" in side:
        return side["str"]
    return eval_cond(side, state)


def math_num(value: Any) -> int | float:
    """one arithmetic operand (4.16): JS Number semantics, 0 for the rest"""
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, int):
        # past the double range JS reads the same literal as Infinity -> 0
        return value if abs(value) <= 1.7976931348623157e308 else 0
    if isinstance(value, float):
        return value if math.isfinite(value) else 0
    if isinstance(value, str):
        number = js_number(value)
        if number is None:
            return 0
        return number if math.isfinite(number) else 0
    return 0


def math_operand(operand: Any, state: dict[str, Any]) -> int | float:
    if isinstance(operand, (bool, int, float)):
        return math_num(operand)
    if isinstance(operand, str):
        return math_num(state["vars"].get(operand, 0))
    if isinstance(operand, dict):
        return math_num(eval_cond(operand, state))
    return 0


def eval_math(node: dict[str, Any], state: dict[str, Any]) -> int | float:
    lhs = math_operand(node.get("lhs"), state)
    rhs = math_operand(node.get("rhs"), state)
    fn = node.get("fn")
    if fn == "+":
        total: Any = lhs + rhs
    elif fn == "-":
        total = lhs - rhs
    elif fn == "*":
        total = lhs * rhs
    else:
        total = 0 if rhs == 0 else lhs / rhs  # a zero divisor reads 0 (4.16)
    if isinstance(total, float):
        if not math.isfinite(total):
            return 0
        if total.is_integer():
            return int(total)  # blobs serialize identically to JS numbers
    if isinstance(total, int) and abs(total) > 1.7976931348623157e308:
        return 0
    return total


def eval_cond(cond: Any, state: dict[str, Any]) -> Any:
    if not cond:
        return True
    op = cond.get("op")
    if op == "truth":
        return bool(state["vars"].get(cond["name"]))
    if op == "not":
        return not eval_cond(cond["arg"], state)
    if op == "and":
        return all(eval_cond(arg, state) for arg in cond["args"])
    if op == "or":
        return any(eval_cond(arg, state) for arg in cond["args"])
    if op == "cmp":
        cmp = cond["cmp"]
        if cmp in {"has", "hasnt"}:
            # the atom side is a literal; an unset/non-list name holds nothing
            value = cond_side(cond["lhs"], state)
            item = cond["rhs"]
            if isinstance(item, dict) and "str" in item:
                item = item["str"]
            hit = isinstance(item, str) and isinstance(value, list) and item in value
            return hit if cmp == "has" else not hit
        return js_compare(
            cmp,
            cond_side(cond["lhs"], state),
            cond_side(cond["rhs"], state),
        )
    if op == "size":
        value = state["vars"].get(cond["name"])
        return len(value) if isinstance(value, list) else 0
    if op == "meta_var":
        return float(META_VARS.get(cond["name"]) or 0)
    if op == "visits":
        return state["visits"].get(cond["id"], 0)
    if op == "thread":
        thread = state["threads"].get(cond["id"])
        return thread["n"] if thread else 0
    if op == "thread_open":
        return cond["id"] in state["threads"]
    if op == "thread_done":
        thread = state["threads"].get(cond["id"])
        return bool(thread and thread["done"])
    if op == "from_node":
        return len(state.get("path") or []) > 1 and state["path"][-2] == cond["id"]
    if op == "unlocked":
        return cond["id"] in state.get("unlocks", {})
    if op == "mood_near":
        result = _classify_mood(cond["char"], state)
        return result["emotion"] == cond["emotion"] and result["gradation"] >= (
            cond.get("threshold") or 0.6
        )
    if op == "rel_near":
        result = _classify_relationship(cond["a"], cond["b"], state)
        threshold = cond.get("threshold") or 0.6
        if result["status"] == cond["status"] or result.get("label") == cond["status"]:
            return result["gradation"] >= threshold
        quality = next(
            (q for q in result.get("qualities") or [] if q["name"] == cond["status"]),
            None,
        )
        return bool(quality) and quality["gradation"] >= threshold
    if op == "mood_axis":
        mood = (state.get("mood") or {}).get(cond["char"]) or {}
        return float(mood.get(cond["axis"]) or 0)
    if op == "rel_axis":
        rel = (state.get("relationship") or {}).get(f"{cond['a']}.{cond['b']}") or {}
        return float(rel.get(cond["axis"]) or 0)
    if op == "count":
        hits = sum(1 for arg in cond["args"] if eval_cond(arg, state))
        return hits >= cond["min"] and (cond["max"] is None or hits <= cond["max"])
    if op == "math":
        return eval_math(cond, state)
    return False  # "bad" never renders: condition_syntax fails the build


# ---- effects (design 1.5): the only writer of state ------------------------


def apply_effect(effect: dict[str, Any], state: dict[str, Any]) -> None:
    # design 4.15: an effect carrying `after` is scheduled, not applied; the
    # tick strips the delay before it ever comes back here, so a fired effect
    # can never re-queue itself
    delay = effect.get("after")
    if isinstance(delay, int) and not isinstance(delay, bool) and delay > 0:
        fx = {key: value for key, value in effect.items() if key != "after"}
        state["later"].append({"n": delay, "fx": fx})
        return
    # conditional effects: evaluated at application time (delayed
    # conditionals therefore fire on their merits, mirroring script.js)
    if effect.get("if") is not None and not eval_cond(effect["if"], state):
        return
    op = effect["op"]
    if op == "set":
        state["vars"][effect["name"]] = True
    elif op == "clear":
        state["vars"].pop(effect["name"], None)
    elif op == "later_clear":
        # /after clear: wipe everything still pending (4.15)
        state["later"].clear()
    elif op == "assign":
        val = effect["val"]
        if isinstance(val, dict) and val.get("op") == "math":
            val = eval_math(val, state)  # expression assign (4.16)
        # a list val is copied: the IR must never be mutated in place
        state["vars"][effect["name"]] = list(val) if isinstance(val, list) else val
    elif op == "append":
        base = state["vars"].get(effect["name"])
        items = list(base) if isinstance(base, list) else []
        if effect["item"] not in items:
            items.append(effect["item"])  # unique items
        state["vars"][effect["name"]] = items
    elif op == "remove":
        base = state["vars"].get(effect["name"])
        items = base if isinstance(base, list) else []
        state["vars"][effect["name"]] = [x for x in items if x != effect["item"]]
    elif op == "add":
        current = js_number(state["vars"].get(effect["name"]))
        if current is None or current == 0:
            current = 0
        total = current + effect["val"]
        if isinstance(total, float) and total.is_integer():
            total = int(total)
        state["vars"][effect["name"]] = total
    elif op == "fair":
        # bounded stat: same base as add, then clamped into 0..100 (design 4.10)
        current = js_number(state["vars"].get(effect["name"]))
        if current is None or current == 0:
            current = 0
        total = max(0, min(100, current + effect["val"]))
        if isinstance(total, float) and total.is_integer():
            total = int(total)
        state["vars"][effect["name"]] = total
    elif op == "roll":
        count, sides, modifier = effect["dice"]
        total = modifier
        for _ in range(count):
            total += 1 + int(rng_value(state) * sides)
        state["vars"][effect["var"]] = total
    elif op == "thread_open":
        # plot threads (1.11): open is idempotent, done is terminal
        state["threads"].setdefault(effect["name"], {"n": 0, "done": False})
        state.setdefault("threadDays", {})[effect["name"]] = 0
    elif op == "thread_beat":
        thread = state["threads"].setdefault(effect["name"], {"n": 0, "done": False})
        if not thread["done"]:
            thread["n"] += effect["val"]
        state.setdefault("threadDays", {})[effect["name"]] = 0
    elif op == "thread_done":
        state["threads"].setdefault(effect["name"], {"n": 0, "done": False})["done"] = (
            True
        )
    elif op == "unlock":
        # badges stay meta (outside the blob), but a content gate is run
        # state the unlocked() condition reads (4.3); a fresh session - and
        # so every parity walk - starts with none
        state["unlocks"][effect["id"]] = True
    elif op == "decay_reset":
        state["decayMods"] = {}
        state["lastDayNode"] = None
    elif op == "flag_temp":
        state["vars"][effect["name"]] = True
        state.setdefault("flagTimers", {})[effect["name"]] = effect["days"]
    elif op == "decay_mod_var":
        bucket = state.setdefault("decayMods", {})
        key = "var:" + effect["var"]
        if effect.get("mult") is None:
            bucket.pop(key, None)
        else:
            bucket[key] = {"mult": effect["mult"], "days": effect.get("days")}
    elif op == "meta_add":
        META_VARS[effect["name"]] = int(META_VARS.get(effect["name"]) or 0) + int(effect["val"])
    elif op == "decay_mod":
        bucket = state.setdefault("decayMods", {})
        key = effect["char"] + "." + effect["axis"]
        if effect.get("mult") is None:
            bucket.pop(key, None)
        else:
            bucket[key] = {"mult": effect["mult"], "days": effect.get("days")}
    elif op == "decay_mod_rel":
        bucket = state.setdefault("decayMods", {})
        key = effect["a"] + "." + effect["b"] + "." + effect["axis"]
        if effect.get("mult") is None:
            bucket.pop(key, None)
        else:
            bucket[key] = {"mult": effect["mult"], "days": effect.get("days")}
    elif op in (
        "mood_set",
        "mood_delta",
        "mood_axis",
        "mood_axis_set",
        "mood_axis_add",
    ):
        # mood/relationship ops mirror script.js applyEffect (axis values
        # clamp to -10..+10 on set/add; deltas converge on the centroid)
        mood_cfg = config.get("mood") or {}
        axes_names = mood_cfg.get("axes") or []
        bucket = state.setdefault("mood", {}).setdefault(effect["char"], {})
        if op in ("mood_set", "mood_delta"):
            emotion = (mood_cfg.get("emotions") or {}).get(effect["emotion"])
            if emotion:
                centroid = emotion.get("centroid") or []
                if op == "mood_set":
                    for i, axis in enumerate(axes_names):
                        if i < len(centroid):
                            bucket[axis] = centroid[i]
                else:
                    step = mood_cfg.get("step") or 0.3
                    for i, axis in enumerate(axes_names):
                        if i < len(centroid):
                            current = float(bucket.get(axis) or 0)
                            bucket[axis] = current + (centroid[i] - current) * step
        elif op == "mood_axis":
            # signed body syntax adjusts; absolute sets are mood_axis_set
            current = float(bucket.get(effect["axis"]) or 0)
            bucket[effect["axis"]] = max(-10, min(10, current + effect["val"]))
        elif op == "mood_axis_set":
            bucket[effect["axis"]] = max(-10, min(10, effect["val"]))
        else:
            current = float(bucket.get(effect["axis"]) or 0)
            bucket[effect["axis"]] = max(-10, min(10, current + effect["val"]))
    elif op in ("rel_set", "rel_delta", "rel_axis", "rel_axis_set", "rel_axis_add"):
        rel_cfg = config.get("relationship") or {}
        axes_names = rel_cfg.get("axes") or []
        pair = f"{effect['a']}.{effect['b']}"
        bucket = state.setdefault("relationship", {}).setdefault(pair, {})
        if op in ("rel_set", "rel_delta"):
            status = (rel_cfg.get("statuses") or {}).get(effect["status"])
            if status:
                centroid = status.get("centroid") or []
                if op == "rel_set":
                    for i, axis in enumerate(axes_names):
                        if i < len(centroid):
                            bucket[axis] = centroid[i]
                else:
                    step = rel_cfg.get("step") or 0.3
                    for i, axis in enumerate(axes_names):
                        if i < len(centroid):
                            current = float(bucket.get(axis) or 0)
                            bucket[axis] = current + (centroid[i] - current) * step
        elif op == "rel_axis":
            current = float(bucket.get(effect["axis"]) or 0)
            bucket[effect["axis"]] = max(-10, min(10, current + effect["val"]))
        elif op == "rel_axis_set":
            bucket[effect["axis"]] = max(-10, min(10, effect["val"]))
        else:
            current = float(bucket.get(effect["axis"]) or 0)
            bucket[effect["axis"]] = max(-10, min(10, current + effect["val"]))


def tick_later(state: dict[str, Any]) -> None:
    """one turn: queued effects count down and due ones apply in queue order

    Design 4.15: runs when a step lands (2.3 step 3), before the fresh
    entry's own effects, so a node overrides what the world did on the way in.
    """
    later = state.get("later") or []
    if not later:
        return
    due: list[dict[str, Any]] = []
    rest: list[dict[str, Any]] = []
    for entry in later:
        if entry.get("n", 1) <= 1:
            due.append(entry["fx"])
        else:
            rest.append({"n": entry["n"] - 1, "fx": entry["fx"]})
    state["later"] = rest
    for fx in due:
        apply_effect(fx, state)


# ---- pov colours -----------------------------------------------------------


def pov_key(pov: str | None, existing: dict[str, str]) -> str | None:
    if not pov or not config.get("povCaseInsensitive"):
        return pov
    for key in existing:
        if key.lower() == pov.lower():
            return key
    return pov


def parse_color(color: str) -> list[int]:
    """RGB the browser's canvas would serialise this colour to"""
    text = color.strip()
    if text.startswith("#"):
        if len(text) == 4:
            return [int(text[i] * 2, 16) for i in (1, 2, 3)]
        return [int(text[i : i + 2], 16) for i in (1, 3, 5)]
    if re.fullmatch(r"rgba?\([^)]*\)", text):
        digits = re.findall(r"\d+", text)
        if digits:
            return [int(d) for d in digits[:3]]
    # named: CSS keywords only (canvas serialises those to hex); anything the
    # browser would reject leaves fillStyle at its #000000 default
    if text.isalpha() and ImageColor is not None:
        try:
            return list(ImageColor.getrgb(text))
        except ValueError:
            pass
    return [0, 0, 0]


def contrast(fg: str, bg: str) -> float:
    def brightness(rgb: list[int]) -> float:
        red, green, blue = rgb
        return (red * 299 + green * 587 + blue * 114) / 1000

    return abs(brightness(parse_color(fg)) - brightness(parse_color(bg)))


def assign_pov_colour(state: dict[str, Any], pov: str, partpov: str | None) -> None:
    if not pov:
        return
    key = pov_key(pov, state["povColours"])
    if state["povColours"].get(key):
        return

    used = list(state["povColours"].values())
    pool = [colour for colour in colours if colour not in used]
    if not pool:
        pool = colours

    partkey = pov_key(partpov, state["povColours"]) if partpov else None
    if partkey and state["povColours"].get(partkey) and ImageColor is not None:
        contrasting = [
            colour
            for colour in pool
            if contrast(colour, state["povColours"][partkey]) >= 10
        ]
        if contrasting:
            pool = contrasting

    state["povColours"][key] = pool[int(rng_value(state) * len(pool))]


# ---- alt branches (design 1.6) ---------------------------------------------


def pick_alt_branch(
    token: dict[str, Any],
    state: dict[str, Any],
    node_id: str,
    visit_number: int,
    line_index: int,
) -> list[Any]:
    branches = token["branches"]
    if not branches:
        return []
    if token["mode"] == "cycle":
        index = visit_number % len(branches)
    elif token["mode"] == "shuffle":
        order = shuffle_order(state["rng"]["seed"], node_id, line_index, len(branches))
        index = order[visit_number % len(branches)]
    else:
        index = min(visit_number, len(branches) - 1)
    return branches[index] or []


def walk_tokens(
    tokens: list[dict[str, Any]],
    state: dict[str, Any],
    node_id: str,
    visit_number: int,
    line_index: int,
    on_token: Any,
) -> None:
    for token in tokens:
        kind = token.get("t")
        if kind == "mk":
            on_token(token)
        elif kind == "fx":
            apply_effect(token, state)
        elif kind == "input":
            # fixed placeholder so conditions and substitutions stay
            # exerciseable (design 4.6); the live path asks the reader
            state["vars"].setdefault(token["var"], "traveller")
        elif kind == "if":
            branch = token["then"] if eval_cond(token["cond"], state) else token["else"]
            for entry in branch:
                walk_tokens(entry, state, node_id, visit_number, line_index, on_token)
        elif kind == "alt":
            branch = pick_alt_branch(token, state, node_id, visit_number, line_index)
            for entry in branch:
                walk_tokens(entry, state, node_id, visit_number, line_index, on_token)
        # lit and var carry no markers


def walk_line_list(
    lines: list[Any],
    state: dict[str, Any],
    node_id: str,
    visit_number: int,
    on_token: Any,
) -> None:
    for line_index, entry in enumerate(lines):
        if len(entry) == 1 and entry[0].get("t") == "if":
            branch = (
                entry[0]["then"]
                if eval_cond(entry[0]["cond"], state)
                else entry[0]["else"]
            )
            walk_line_list(branch, state, node_id, visit_number, on_token)
        else:
            walk_tokens(entry, state, node_id, visit_number, line_index, on_token)


def assign_visible_povs(
    state: dict[str, Any],
    node: dict[str, Any],
    variant: dict[str, Any],
    node_id: str,
) -> None:
    seen: set[str] = set()

    def consider(pov: str | None) -> None:
        if not pov or pov in seen:
            return
        seen.add(pov)
        assign_pov_colour(state, pov, variant.get("pov"))

    consider(variant.get("pov"))
    consider(variant.get("messagepov"))
    visit_number = state["visits"].get(node_id, 0)  # pre-increment: this visit
    walk_line_list(
        variant["lines"],
        state,
        node_id,
        visit_number,
        lambda token: (
            consider(token["v"])
            if token.get("k") in {"pov", "message", "messageUnsent"}
            else None
        ),
    )


# ---- flow (design 2.3) -----------------------------------------------------


def variant_index_for(state: dict[str, Any], node: dict[str, Any], index: int) -> int:
    stored = state["variants"][index] if 0 <= index < len(state["variants"]) else None
    if (
        isinstance(stored, int)
        and not isinstance(stored, bool)
        and 0 <= stored < len(node["variants"])
    ):
        return stored
    return 0


def used_key(node_id: str, variant_index: int, choice_index: int) -> str:
    return f"{node_id}:{variant_index}:{choice_index}"


def choice_used_key(
    node_id: str, variant_index: int, choice_index: int, choice: dict[str, Any]
) -> str:
    """a pushed choice prefers its global key over the triple (1.12)"""
    push = choice.get("push")
    return f"push:{push}" if push else used_key(node_id, variant_index, choice_index)


def chance_offered(
    state: dict[str, Any], node_id: str, choice_index: int, chance: Any
) -> bool:
    if chance is None or chance >= 100:
        return True
    if chance <= 0:
        return False
    visit = state["visits"].get(node_id, 0)
    return hash32(state["rng"]["seed"], node_id, choice_index, visit) % 100 < chance


def live_next(state: dict[str, Any], node: dict[str, Any]) -> bool:
    return bool(
        node.get("next")
        and not node.get("end")
        and (not node.get("nextIf") or eval_cond(node["nextIf"], state))
    )


def node_variant(node: dict[str, Any], index: Any) -> dict[str, Any]:
    variants = node.get("variants") or []
    if (
        isinstance(index, int)
        and not isinstance(index, bool)
        and 0 <= index < len(variants)
    ):
        return variants[index]
    return variants[0] if variants else {"lines": [], "choices": []}


def visible_choices(
    state: dict[str, Any],
    node: dict[str, Any],
    variant: dict[str, Any],
    path: list[str],
    index: int,
) -> list[tuple[int, dict[str, Any]]]:
    """(original index, choice) for every choice the reader would see"""
    if live_next(state, node):
        return []
    node_id = path[index]
    variant_index = variant_index_for(state, node, index)
    visible: list[tuple[int, dict[str, Any]]] = []
    for choice_index, choice in enumerate(variant.get("choices") or []):
        if choice.get("heading"):
            continue  # section header, not a choice (4.19)
        if (
            choice.get("once")
            and choice_used_key(node_id, variant_index, choice_index, choice)
            in state["used"]
        ):
            continue
        if choice.get("if") and not eval_cond(choice["if"], state):
            continue
        if not chance_offered(state, node_id, choice_index, choice.get("chance")):
            continue
        target = story["nodes"].get(choice["to"])
        if target is None:
            visible.append((choice_index, choice))  # unimplemented: show it
            continue
        already_visited = choice["to"] in path[: index + 1]
        if choice.get("menu"):
            # the shared menu is an index: hide what's read (design 1.8)
            if not already_visited:
                visible.append((choice_index, choice))
        elif not already_visited or target.get("revisit"):
            visible.append((choice_index, choice))
    return visible


def inline_used_key(node_id: str, variant_index: int, b: int, c: int) -> str:
    return f"{node_id}:{variant_index}:{b}:{c}"


def find_inline_block(lines: list | None, b: int) -> dict[str, Any] | None:
    """the /choices token with this block position anywhere in the variant"""
    for entry in lines or []:
        if len(entry) != 1:
            continue
        token = entry[0]
        if token.get("t") == "choices":
            if token.get("b") == b:
                return token
            # a `then` thread may hold a nested block (design 1.3)
            for choice in token.get("choices") or []:
                if choice.get("then"):
                    found = find_inline_block(choice["then"], b)
                    if found:
                        return found
            continue
        if token.get("t") == "if":
            found = find_inline_block(token.get("then"), b) or find_inline_block(
                token.get("else"), b
            )
            if found:
                return found
        if token.get("t") == "alt":
            for branch in token.get("branches") or []:
                found = find_inline_block(branch, b)
                if found:
                    return found
    return None


def inline_choice_visible(
    state: dict[str, Any],
    node_id: str,
    variant_index: int,
    step: int,
    b: int,
    c: int,
    choice: dict[str, Any],
) -> bool:
    """visible_choices minus liveNext, with the block in the keys (1.3)"""
    if (
        choice.get("once")
        and inline_used_key(node_id, variant_index, b, c) in state["used"]
    ):
        return False
    if choice.get("if") and not eval_cond(choice["if"], state):
        return False
    if not chance_offered(state, node_id, f"{b}:{c}", choice.get("chance")):
        return False
    if not choice.get("to"):
        return True  # continue flavor: no target to revisit
    target = story["nodes"].get(choice["to"])
    if target is None:
        return True
    already_visited = choice["to"] in state["path"][: step + 1]
    if choice.get("menu"):
        return not already_visited  # the index hides what's read (design 1.8)
    return not already_visited or bool(target.get("revisit"))


def next_inline_block(
    state: dict[str, Any],
    node: dict[str, Any],
    variant: dict[str, Any],
    passed: set[int],
    rng: random.Random | None = None,
    choose: Any = None,
) -> tuple[int, int] | None:
    """(b, c) for the first /choices block the walk stops at, None to advance

    Mirrors renderLineList in source order: blocks already fired this step
    or already passed with nothing visible drop out (design 1.3); random
    among the visible, the first fallback when only fallbacks remain. `choose`
    overrides the pick for interactive callers (play.py).
    """
    if not state["path"]:
        return None
    step = len(state["path"]) - 1
    node_id = state["path"][step]
    variant_index = variant_index_for(state, node, step)
    visit_number = max(0, state["visits"].get(node_id, 1) - 1)
    # display starts at the anchor: blocks before it are never reached
    # (design 1.6), exactly as renderLineList skips them
    anchors = state.get("anchors") or []
    landing = (
        anchors[step]
        if 0 <= step < len(anchors) and isinstance(anchors[step], str)
        else None
    )

    def landing_in(lines: list[Any] | None) -> bool:
        for entry in lines or []:
            if len(entry) == 1 and entry[0].get("t") == "if":
                token = entry[0]
                branch = (
                    token["then"] if eval_cond(token["cond"], state) else token["else"]
                )
                if landing_in(branch):
                    return True
            elif (
                len(entry) == 1
                and entry[0].get("t") == "mk"
                and entry[0].get("k") == "anchor"
                and entry[0].get("v") == landing
            ):
                return True
        return False

    def walk(lines: list[Any] | None) -> tuple[int, int] | None:
        nonlocal landing
        for line_index, entry in enumerate(lines or []):
            if len(entry) != 1:
                continue
            token = entry[0]
            kind = token.get("t")
            if kind == "if":
                branch = (
                    token["then"] if eval_cond(token["cond"], state) else token["else"]
                )
                if landing and not landing_in(branch):
                    continue
                found = walk(branch)
                if found:
                    return found
                continue
            if landing:
                # before the anchor: skip it entirely (the anchor clears)
                if (
                    kind == "mk"
                    and token.get("k") == "anchor"
                    and token.get("v") == landing
                ):
                    landing = None
                continue
            if kind == "choices":
                b = token["b"]
                if b in passed:
                    continue
                records = state["inline"][step]
                record = (
                    next((r for r in records if r["b"] == b), None)
                    if isinstance(records, list)
                    else None
                )
                if record:
                    # already fired: a continue's thread may still hold an
                    # unfired nested block the display would reach (1.3)
                    index = record.get("c")
                    choice = (
                        token["choices"][index]
                        if isinstance(index, int) and 0 <= index < len(token["choices"])
                        else None
                    )
                    if choice and choice.get("then"):
                        found = walk(choice["then"])
                        if found:
                            return found
                    continue
                visible = [
                    c
                    for c, choice in enumerate(token["choices"])
                    if inline_choice_visible(
                        state, node_id, variant_index, step, b, c, choice
                    )
                ]
                if not visible:
                    passed.add(b)  # empty set: the walk passes through
                    continue
                real = [c for c in visible if not token["choices"][c].get("fallback")]
                if choose is not None:
                    return b, choose(token, visible)
                if real and rng is not None:
                    return b, real[rng.randrange(len(real))]
                return b, real[0] if real else visible[0]  # only fallbacks: first
            if kind == "alt":
                found = walk(
                    pick_alt_branch(token, state, node_id, visit_number, line_index)
                )
                if found:
                    return found
        return None

    found = walk(variant.get("lines"))
    if found is None and landing:
        # the anchor's branch never rendered (a false condition hid it):
        # fall back to the whole node, like renderText does (design 1.6)
        landing = None
        found = walk(variant.get("lines"))
    return found


def block_label(variant: dict[str, Any], b: int, c: int) -> str:
    """heat label for an inline pick: its button text (design 4.2)"""
    block = find_inline_block(variant.get("lines"), b)
    choices = (block or {}).get("choices") or []
    if 0 <= c < len(choices) and choices[c].get("label"):
        return str(choices[c]["label"])
    return f"inline {b}:{c}"


def enter_node(
    state: dict[str, Any],
    node_id: str,
    at: str | None = None,
    entry_pick: int | None = None,
) -> None:
    state["path"].append(node_id)
    state["resume"].append(False)  # fresh entries are never resume steps
    state["inline"].append(None)
    state["anchors"].append(at or None)
    # the picking choice's index in the leaving node's variant, or no pick
    # (start, next, pop, inline exit); the echo resolves labels from it (4.4)
    state["picks"].append(
        entry_pick
        if isinstance(entry_pick, int)
        and not isinstance(entry_pick, bool)
        and entry_pick >= 0
        else None
    )
    tick_later(state)  # the step landed (2.3 step 3); the queue ticks before entry
    node = story["nodes"].get(node_id)
    if node is None:
        state["variants"].append(
            None
        )  # the validator warns; render shows a placeholder
        return

    pick = 0
    if len(node["variants"]) > 1:
        # origin-keyed variants (`from:`), mirroring script.js enterNode
        prev = state["path"][-2] if len(state["path"]) > 1 else None
        matches = [
            i for i, v in enumerate(node["variants"]) if prev in (v.get("from") or [])
        ]
        defaults = [i for i, v in enumerate(node["variants"]) if not v.get("from")]
        pool = matches or defaults or list(range(len(node["variants"])))
        pick = pool[int(rng_value(state) * len(pool))]
    state["variants"].append(pick)

    variant = node["variants"][pick]
    if _variant_has_day(variant.get("lines")) and state.get("lastDayNode") != node_id:
        if state.get("lastDayNode") is not None:
            _apply_decay(state)
        state["lastDayNode"] = node_id
    for effect in variant.get("effects") or []:
        apply_effect(effect, state)

    assign_visible_povs(state, node, variant, node_id)

    state["visits"][node_id] = state["visits"].get(node_id, 0) + 1


def apply_transition(
    state: dict[str, Any], action: dict[str, Any]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """the one place state changes: pure with respect to the caller's blob"""
    nxt = copy.deepcopy(state)
    if not isinstance(nxt.get("resume"), list):  # a save from before tunnels
        nxt["resume"] = [False] * len(nxt["path"])
    # a save from before mid-node picks has no records, picks or anchors
    # either; pad all three back to the path's length (script.js sanitizeState)
    for field in ("inline", "picks", "anchors"):
        old = nxt.get(field)
        if not isinstance(old, list) or len(old) != len(nxt["path"]):
            kept = old if isinstance(old, list) else []
            nxt[field] = (kept + [None] * len(nxt["path"]))[: len(nxt["path"])]
    # a save from before delayed effects has no queue; anything malformed in
    # one drops out (script.js sanitizeState, design 2.2)
    raw_later = nxt.get("later")
    nxt["later"] = (
        [
            {"n": entry["n"], "fx": entry["fx"]}
            for entry in raw_later
            if isinstance(entry, dict)
            and isinstance(entry.get("n"), int)
            and not isinstance(entry.get("n"), bool)
            and entry["n"] >= 1
            and isinstance(entry.get("fx"), dict)
            and isinstance(entry["fx"].get("op"), str)
        ]
        if isinstance(raw_later, list)
        else []
    )
    steps: list[dict[str, Any]] = []

    def enter(
        node_id: str, at: str | None = None, entry_pick: int | None = None
    ) -> None:
        enter_node(nxt, node_id, at, entry_pick)
        steps.append(
            {
                "index": len(nxt["path"]) - 1,
                "nodeId": node_id,
                "state": copy.deepcopy(nxt),
            }
        )

    def resume_call(record: dict[str, Any]) -> None:
        """the caller reappears with its choices only (design 1.9)"""
        nxt["path"].append(record["id"])
        nxt["variants"].append(record.get("variant"))
        nxt["resume"].append(True)
        nxt["inline"].append(None)
        nxt["picks"].append(None)  # the pop is no pick, the response inherits
        nxt["anchors"].append(None)
        tick_later(nxt)  # a pop is still a node entered (4.15)
        steps.append(
            {
                "index": len(nxt["path"]) - 1,
                "nodeId": record["id"],
                "state": copy.deepcopy(nxt),
            }
        )

    kind = action.get("type")
    if kind == "start":
        nxt["path"] = []
        nxt["variants"] = []
        nxt["vars"] = {}
        nxt["visits"] = {}
        nxt["used"] = []
        nxt["call"] = []
        nxt["resume"] = []
        nxt["inline"] = []
        nxt["anchors"] = []
        nxt["threads"] = {}
        nxt["povColours"] = dict(config.get("povColours") or {})
        nxt["later"] = []  # a fresh run starts with nothing pending (4.15)
        nxt["lastDayNode"] = None
        nxt["threadDays"] = {}
        nxt["flagTimers"] = {}
        nxt["decayMods"] = {}
        seed = action.get("seed")
        nxt["rng"] = {
            "seed": seed if seed is not None else new_seed(),
            "n": 0,
        }
        starts = [
            node_id for node_id, node in story["nodes"].items() if node.get("start")
        ]
        if not starts:
            raise SystemExit("No starting story nodes defined")
        # a replay can name the start node; a fresh run picks at random
        node_id = action.get("node") or starts[int(random.random() * len(starts))]
        enter(node_id)
        return nxt, steps

    if kind == "restart":
        return apply_transition(empty_state(), {"type": "start"})

    if kind in {"choice", "advance"}:
        if not nxt["path"]:
            return nxt, steps
        node_id = nxt["path"][-1]
        node = story["nodes"].get(node_id)
        if node is None:
            return nxt, steps
        variant = node_variant(node, nxt["variants"][-1])

        # a terminator inside a tunnel pops back to the caller instead of
        # offering restart (design 1.9)
        if kind == "advance" and node.get("end") and nxt["call"]:
            resume_call(nxt["call"].pop())
            return nxt, steps

        # next is unconditional: it wins over any choices on the node
        if kind == "advance" and live_next(state, node):
            enter(node["next"])
            return nxt, steps

        visible = visible_choices(nxt, node, variant, nxt["path"], len(nxt["path"]) - 1)
        choice: dict[str, Any] | None = None
        choice_index = -1
        if kind == "advance":
            # a lone visible choice follows itself; when only fallbacks are
            # visible the first one is taken (design 1.3)
            real = [
                candidate for _, candidate in visible if not candidate.get("fallback")
            ]
            if not real and visible or len(visible) == 1:
                choice_index, choice = visible[0]
        else:
            index = action.get("index")
            if isinstance(index, int) and 0 <= index < len(visible):
                choice_index, choice = visible[index]
        if choice is None:
            return nxt, steps

        # consume before effects, per the transition order (design 2.3)
        if choice.get("once"):
            key = choice_used_key(
                node_id,
                variant_index_for(nxt, node, len(nxt["path"]) - 1),
                choice_index,
                choice,
            )
            if key not in nxt["used"]:
                nxt["used"].append(key)
        for effect in choice.get("effects") or []:
            apply_effect(effect, nxt)
        if choice.get("then"):
            visit_number = max(0, nxt["visits"].get(node_id, 1) - 1)
            walk_line_list(
                choice["then"],
                nxt,
                node_id,
                visit_number,
                lambda token: (
                    assign_pov_colour(nxt, token["v"], variant.get("pov"))
                    if token.get("k") in {"pov", "message", "messageUnsent"}
                    else None
                ),
            )
        if choice.get("return"):
            # effects ran first; an empty stack goes nowhere (design 1.9)
            if not nxt["call"]:
                return nxt, steps
            record = nxt["call"].pop()
            if choice.get("to"):
                enter(choice["to"], choice.get("at"), choice_index)
            else:
                resume_call(record)
            return nxt, steps
        if choice.get("call"):
            # the record keeps the caller's id and picked variant (design 1.9)
            nxt["call"].append({"id": node_id, "variant": nxt["variants"][-1]})
        # a clock's expiry (action.timeout) enters timeoutTo with the same
        # effects and bookkeeping; no at lands there (design 4.5)
        if action.get("timeout") and choice.get("timeoutTo"):
            enter(choice["timeoutTo"], None, choice_index)
        else:
            enter(choice["to"], choice.get("at"), choice_index)
        return nxt, steps

    if kind == "inline":
        # a mid-node pick (design 1.3/2.3): continue flavors only deepen the
        # current step, exit flavors also enter their target; steps[0] is
        # always the current step's post-pick snapshot (the record itself)
        if not nxt["path"]:
            return nxt, steps
        step = len(nxt["path"]) - 1
        node_id = nxt["path"][step]
        node = story["nodes"].get(node_id)
        if node is None:
            return nxt, steps
        variant_index = variant_index_for(nxt, node, step)
        variant = node_variant(node, nxt["variants"][step])
        block = find_inline_block(variant.get("lines"), action.get("b", -1))
        c = action.get("c")
        choice = (
            block["choices"][c]
            if block and isinstance(c, int) and 0 <= c < len(block["choices"])
            else None
        )
        if choice is None:
            return nxt, steps
        if not inline_choice_visible(
            nxt, node_id, variant_index, step, block["b"], c, choice
        ):
            return nxt, steps

        # consume before effects, per the transition order (design 2.3)
        if choice.get("once"):
            key = inline_used_key(node_id, variant_index, block["b"], c)
            if key not in nxt["used"]:
                nxt["used"].append(key)
        for effect in choice.get("effects") or []:
            apply_effect(effect, nxt)
        if choice.get("then"):
            # a thread's fx and pov colours run at pick time, after the
            # choice's effects and before the record (design 2.3); the entry
            # walk never descended into the block's lines
            visit_number = max(0, nxt["visits"].get(node_id, 1) - 1)
            walk_line_list(
                choice["then"],
                nxt,
                node_id,
                visit_number,
                lambda token: (
                    assign_pov_colour(nxt, token["v"], variant.get("pov"))
                    if token.get("k") in {"pov", "message", "messageUnsent"}
                    else None
                ),
            )
        if choice.get("return") and not nxt["call"]:
            # effects ran first; an empty stack discards the pick (1.9)
            return nxt, steps

        # the record sits on the step it fired in (design 2.2); the snapshot
        # is taken here so replay can tell a record step from an entry step
        if not isinstance(nxt["inline"][step], list):
            nxt["inline"][step] = []
        nxt["inline"][step].append({"b": block["b"], "c": c})
        steps.append(
            {
                "index": step,
                "nodeId": node_id,
                "state": copy.deepcopy(nxt),
            }
        )

        if choice.get("return"):
            record = nxt["call"].pop()
            if choice.get("to"):
                enter(choice["to"], choice.get("at"))
            else:
                resume_call(record)
            return nxt, steps
        if not choice.get("to"):
            return nxt, steps  # continue flavor
        if choice.get("call"):
            nxt["call"].append({"id": node_id, "variant": nxt["variants"][step]})
        enter(choice["to"], choice.get("at"))
        return nxt, steps

    return nxt, steps


def compute_step_states(target: dict[str, Any]) -> list[dict[str, Any]]:
    """rebuild the state after every step of a save: same seed, same choices"""
    if not target.get("path"):
        return []
    states: list[dict[str, Any]] = []
    current, _ = apply_transition(
        empty_state(),
        {
            "type": "start",
            "node": target["path"][0],
            "seed": target["rng"]["seed"],
        },
    )
    states.append(current)

    def records_of(index: int) -> list[dict[str, Any]]:
        inline = target.get("inline")
        if isinstance(inline, list) and 0 <= index < len(inline):
            records = inline[index]
            if isinstance(records, list):
                return records
        return []

    for i in range(1, len(target["path"])):
        # inline records replay before the path transition that left the step
        # (design 2.2): continues deepen step i - 1, one exit produces path[i]
        step = i - 1
        produced = False
        for record in records_of(step):
            result = apply_transition(
                current, {"type": "inline", "b": record.get("b"), "c": record.get("c")}
            )
            if not result[1]:
                break  # stale or gated record
            if len(result[1]) == 2:
                if result[0]["path"][i] != target["path"][i]:
                    break
                states[step] = result[1][0]["state"]
                current = result[0]
                states.append(result[1][1]["state"])
                produced = True
                break
            current = result[0]
            states[step] = current
        if produced:
            continue

        prev_id = current["path"][-1]
        node = story["nodes"].get(prev_id)
        stack = current["call"][-1] if current.get("call") else None
        result = None
        if node and node.get("end") and stack and stack["id"] == target["path"][i]:
            # a pop: advancing the terminator resumes the caller (design 1.9)
            result = apply_transition(current, {"type": "advance"})
        elif node and live_next(current, node) and node["next"] == target["path"][i]:
            result = apply_transition(current, {"type": "advance"})
        elif node:
            variant = node_variant(node, current["variants"][-1])
            visible = visible_choices(
                current, node, variant, current["path"], len(current["path"]) - 1
            )
            # the blob's recorded pick wins when it still maps into the
            # visible list and really led here, so a same-target choice
            # echoes its real label on a shared link (design 4.4)
            recorded = None
            picks = target.get("picks")
            if isinstance(picks, list) and 0 <= i < len(picks):
                pick = picks[i]
                if isinstance(pick, int) and not isinstance(pick, bool) and pick >= 0:
                    recorded = pick
            index = -1
            timed = False
            if recorded is not None:
                chosen = (
                    (variant.get("choices") or [])[recorded]
                    if recorded < len(variant.get("choices") or [])
                    else None
                )
                mapped = next(
                    (
                        position
                        for position, (_, choice) in enumerate(visible)
                        if choice is chosen
                    ),
                    -1,
                )
                if mapped >= 0 and chosen is not None:
                    if chosen.get("to") == target["path"][i]:
                        index = mapped
                    elif chosen.get("timeoutTo") == target["path"][i]:
                        index = mapped
                        timed = True
                    elif (
                        chosen.get("return")
                        and not chosen.get("to")
                        and stack
                        and stack["id"] == target["path"][i]
                    ):
                        index = mapped
            if index < 0:
                # first visible choice leading to the recorded target; choice
                # effects are identical across same-target choices (design 1.3)
                index = next(
                    (
                        position
                        for position, (_, choice) in enumerate(visible)
                        if choice["to"] == target["path"][i]
                    ),
                    -1,
                )
                timed = False
                if index < 0:
                    # a clock's expiry recorded timeoutTo as the next step (4.5)
                    index = next(
                        (
                            position
                            for position, (_, choice) in enumerate(visible)
                            if choice.get("timeoutTo") == target["path"][i]
                        ),
                        -1,
                    )
                    timed = index >= 0
            if index >= 0:
                action: dict[str, Any] = {"type": "choice", "index": index}
                if timed:
                    action["timeout"] = True
                result = apply_transition(current, action)
            else:
                # a return choice pops to the caller without naming a target
                ret = next(
                    (
                        position
                        for position, (_, choice) in enumerate(visible)
                        if choice.get("return") and not choice.get("to")
                    ),
                    -1,
                )
                if ret >= 0 and stack and stack["id"] == target["path"][i]:
                    result = apply_transition(current, {"type": "choice", "index": ret})
        if not result or not result[1]:
            break  # stale link: render as far as it still makes sense
        current = result[0]
        states.append(current)

    # the last step's continues replay after the loop: they never grow the
    # path, so no path[i] guards them (accept only steps of length one);
    # a link that already went stale mid-replay gets no trailing pass
    if len(states) == len(target["path"]):
        last = len(states) - 1
        for record in records_of(last):
            result = apply_transition(
                current, {"type": "inline", "b": record.get("b"), "c": record.get("c")}
            )
            if len(result[1]) != 1:
                break
            current = result[0]
            states[last] = current
    return states


# ---- display (mirrors renderLineList / renderLineTokens for play.py) -------


def _record_label(variant: dict[str, Any], b: Any, c: Any) -> str | None:
    """the label of an inline record's pick, or None when it has none"""
    if not isinstance(b, int) or not isinstance(c, int):
        return None
    block = find_inline_block(variant.get("lines"), b)
    choices = (block or {}).get("choices") or []
    if 0 <= c < len(choices):
        label = choices[c].get("label")
        return str(label) if label else None
    return None


def step_response(state: dict[str, Any], step: int) -> str | None:
    """the standing choice-response when `step` starts drawing (design 4.4)

    The render walk carries it: each step's entry pick overwrites it, then
    that step's inline records in order - so a pass that starts mid-route
    seeds itself from the picks of the steps it does not draw.
    """
    response: str | None = None
    path = state.get("path") or []
    variants = state.get("variants") or []
    picks = state.get("picks") or []
    inline = state.get("inline") or []
    for i in range(step + 1):
        if i > 0 and i < len(picks):
            entry = picks[i]
            if isinstance(entry, int) and not isinstance(entry, bool) and entry >= 0:
                prev = story["nodes"].get(path[i - 1]) if i - 1 < len(path) else None
                if prev is not None:
                    choices = (
                        node_variant(
                            prev, variants[i - 1] if i - 1 < len(variants) else None
                        ).get("choices")
                        or []
                    )
                    if entry < len(choices):
                        # a pick overwrites; a labelless one clears (4.4)
                        label = choices[entry].get("label")
                        response = str(label) if label else None
        if i >= step or i >= len(inline) or not isinstance(inline[i], list):
            continue
        node = story["nodes"].get(path[i]) if i < len(path) else None
        if node is None:
            continue
        variant = node_variant(node, variants[i] if i < len(variants) else None)
        for record in inline[i]:
            if not isinstance(record, dict):
                continue
            label = _record_label(variant, record.get("b"), record.get("c"))
            response = str(label) if label else None
    return response


def _has_recap(entries: list[Any]) -> bool:
    """whether any branch of the variant can run a /recap (4.39)"""
    for entry in entries or []:
        for token in entry:
            kind = token.get("t")
            if kind == "mk" and token.get("k") == "recap":
                return True
            if kind in ("if", "alt"):
                if _has_recap(token.get("then") or []) or _has_recap(
                    token.get("else") or []
                ):
                    return True
                for branch in token.get("branches") or []:
                    if _has_recap(branch or []):
                        return True
            elif kind == "choices":
                for choice in token.get("choices") or []:
                    if _has_recap(choice.get("then") or []):
                        return True
    return False


def _session_thread(
    state: dict[str, Any],
) -> list[tuple[str, str, bool]]:
    """the messages every step before this one drew, for a /recap (4.39)"""
    step = len(state.get("path") or []) - 1
    thread: list[tuple[str, str, bool]] = []
    if step < 1:
        return thread
    for earlier in compute_step_states(state)[:step]:
        # a resume step shows choices only: its node drew long ago (1.9)
        if earlier.get("resume") and earlier["resume"][-1]:
            continue
        path = earlier.get("path") or []
        node = story["nodes"].get(path[-1]) if path else None
        if node is None:
            continue
        variant = node_variant(node, (earlier.get("variants") or [None])[-1])
        out: list[tuple[str | None, str]] = []
        _display_lines(earlier, node, variant, path[-1], out, thread)
    return thread


def display_lines(
    state: dict[str, Any],
    node: dict[str, Any],
    variant: dict[str, Any],
    node_id: str,
) -> list[tuple[str | None, str]]:
    """visible (speaker, text) lines exactly as the browser would draw them"""
    out: list[tuple[str | None, str]] = []
    # a /recap samples the session's saved thread: the steps before this
    # one rebuild it, the way the history panel holds the whole session (4.39)
    thread: list[tuple[str, str, bool]] = (
        _session_thread(state) if _has_recap(variant.get("lines") or []) else []
    )
    _display_lines(state, node, variant, node_id, out, thread)
    return out


def _display_lines(
    state: dict[str, Any],
    node: dict[str, Any],
    variant: dict[str, Any],
    node_id: str,
    out: list[tuple[str | None, str]],
    thread: list[tuple[str, str, bool]],
) -> None:
    """one step's lines; `thread` carries the session's messages in and
    this step's own messages out, so a send resolves only against what
    this step drew - the browser's thread resets at every node (4.39)"""
    partpov = variant.get("pov")
    base = len(thread)
    # pre-increment visit number, matching the walk done while entering
    visit_number = max(0, state["visits"].get(node_id, 1) - 1)
    step = len(state["path"]) - 1
    # the standing response the `[...]` echo draws: seeded by the picks of
    # every step this one inherits from, updated as this step's records draw
    response = step_response(state, step)
    anchors = state.get("anchors") or []
    # entry this step's display starts at, when a choice landed on an anchor
    landing = (
        anchors[step]
        if 0 <= step < len(anchors) and isinstance(anchors[step], str)
        else None
    )

    def render_entry(entry: list[dict[str, Any]], line_index: int) -> None:
        # a messaging event runs against the thread and draws no line of
        # its own; the payload rides beside the mk, so the first token
        # decides (4.39)
        if entry and entry[0].get("t") == "mk" and entry[0].get("k") in MESSAGE_EVENTS:
            render_event(entry[0])
            return
        if (
            len(entry) == 1
            and entry[0].get("t") == "mk"
            and entry[0].get("k") in EXCLUSIVE_MARKERS
        ):
            return
        if len(entry) == 1 and entry[0].get("t") == "fx":
            return
        if len(entry) == 1 and entry[0].get("t") == "echo":
            # brackets around the standing pick's label, or nothing at all
            # when no response stands: no line, no history (design 4.4)
            if not response:
                return
            out.append((partpov, f"[{subst_vars(response, state['vars'], state)}]"))
            return
        text = ""
        pov: str | None = None
        message: str | None = None
        unsent: str | None = None
        deleted: str | None = None  # the name a flashback tombstone speaks as
        image: str | None = None  # the picture riding inside the bubble

        def collect(tokens: list[dict[str, Any]]) -> None:
            nonlocal text, pov, message, unsent, deleted, image
            for token in tokens:
                kind = token.get("t")
                if kind == "lit":
                    text += token["v"]
                elif kind == "var":
                    name = token["name"]
                    # unknown names stay visible as {name}
                    text += (
                        format_var(state["vars"][name])
                        if name in state["vars"]
                        else "{" + name + "}"
                    )
                elif kind == "input":
                    # walk_tokens already wrote the placeholder (4.6), so a
                    # terminal pass reads exactly like a replayed blob
                    name = token["var"]
                    if name in state["vars"]:
                        text += js_string(state["vars"][name])
                elif kind == "if":
                    collect(
                        token["then"]
                        if eval_cond(token["cond"], state)
                        else token["else"]
                    )
                elif kind == "alt":
                    for sub_entry in pick_alt_branch(
                        token, state, node_id, visit_number, line_index
                    ):
                        collect(sub_entry)
                elif kind == "mk":
                    key = token.get("k")
                    if key == "pov" and pov is None:
                        pov = token["v"]
                    elif key == "message" and message is None:
                        message = token["v"]
                    elif key == "messageUnsent" and unsent is None:
                        unsent = token["v"]
                    elif key == "messageDeleted" and deleted is None:
                        deleted = token["v"]
                    elif key == "image" and image is None:
                        image = token["v"]

        collect(entry)
        if message is not None:
            # a send resolves its own indicator in place, wherever it sits
            # in the thread: the line draws nothing of its own and the
            # payload swaps the draft (4.39)
            key = message.casefold()
            for i in range(len(thread) - 1, base - 1, -1):
                speaker, draft, sent = thread[i]
                if not sent and speaker.casefold() == key:
                    thread[i] = (speaker, text or draft, True)
                    return
        # the bubble's author: a message marker's name wins, an image rides
        # the message pov, prose takes the line's pov (4.39, browser order)
        if unsent or message or deleted:
            sender: str | None = unsent or message or deleted
            is_message = True
        elif image is not None:
            sender = pov or variant.get("messagepov") or partpov
            is_message = bool(sender)
        else:
            sender = pov or partpov
            is_message = False
        if deleted and not text:
            text = "This message was deleted"  # fixed chrome (4.39)
        if text:
            out.append((sender, text))
        if is_message:
            # (speaker, text, sent): the thread recap samples and the next
            # send resolves against (4.39)
            thread.append((sender or "", text, unsent is None))

    def render_event(token: dict[str, Any]) -> None:
        """one of the seven line events: only a /recap draws (4.39)

        edit/delete/react/reply/target/read rewrite bubbles in the browser;
        the sim keeps its rows as drawn - a display-only divergence
        """
        if token.get("k") != "recap":
            return
        count = token.get("v") or 2
        samples = [entry for entry in thread if entry[2]][-count:]
        for speaker, text, _sent in samples:
            out.append((speaker, text))

    def render_line_list(entries: list[Any]) -> bool:
        """walk the lines; True stops early (a recorded exit or a live park)"""
        nonlocal landing
        for line_index, entry in enumerate(entries):
            if len(entry) == 1 and entry[0].get("t") == "if":
                branch = (
                    entry[0]["then"]
                    if eval_cond(entry[0]["cond"], state)
                    else entry[0]["else"]
                )
                # display starts at the anchor: anything before it never draws
                if landing and not landing_in(branch):
                    continue
                if render_line_list(branch):
                    return True
                continue
            if landing:
                if (
                    len(entry) == 1
                    and entry[0].get("t") == "mk"
                    and entry[0].get("k") == "anchor"
                    and entry[0].get("v") == landing
                ):
                    landing = None  # this marker is where display begins
                continue  # before the anchor: skip it entirely
            if len(entry) == 1 and entry[0].get("t") == "choices":
                if block_stops(entry[0]):
                    return True
                continue
            render_entry(entry, line_index)
        return False

    def landing_in(lines: list[Any]) -> bool:
        """whether this line list reaches the anchor (design 1.6)"""
        for entry in lines or []:
            if len(entry) == 1 and entry[0].get("t") == "if":
                token = entry[0]
                branch = (
                    token["then"] if eval_cond(token["cond"], state) else token["else"]
                )
                if landing_in(branch):
                    return True
            elif (
                len(entry) == 1
                and entry[0].get("t") == "mk"
                and entry[0].get("k") == "anchor"
                and entry[0].get("v") == landing
            ):
                return True
        return False

    def block_stops(token: dict[str, Any]) -> bool:
        """a recorded exit pick ends the display; an unfired block with
        visible choices parks it (design 1.3)"""
        nonlocal response
        records = state.get("inline")
        record = None
        if (
            isinstance(records, list)
            and 0 <= step < len(records)
            and isinstance(records[step], list)
        ):
            record = next(
                (
                    r
                    for r in records[step]
                    if isinstance(r, dict) and r.get("b") == token["b"]
                ),
                None,
            )
        if record:
            index = record.get("c")
            choice = (
                token["choices"][index]
                if isinstance(index, int) and 0 <= index < len(token["choices"])
                else None
            )
            if choice:
                # the recorded pick is the standing response from here on,
                # so a `then` thread echoes the pick it belongs to (4.4)
                label = choice.get("label")
                response = str(label) if label else None
            # the recorded thread draws in place first (also on exit
            # flavors: the thread plays out, then the gather stops and
            # the transition enters the target, mirroring script.js); a
            # nested block inside it can still stop the display (1.3)
            if choice and choice.get("then") and render_line_list(choice["then"]):
                return True
            return bool(choice and (choice.get("to") or choice.get("return")))
        variant_index = variant_index_for(state, node, step)
        return any(
            inline_choice_visible(
                state, node_id, variant_index, step, token["b"], c, choice
            )
            for c, choice in enumerate(token["choices"])
        )

    lines = variant.get("lines") or []
    render_line_list(lines)
    if landing:
        # the anchor's branch never rendered (a false condition hid it):
        # fall back to drawing the node from the top (design 1.6)
        landing = None
        render_line_list(lines)
    # a recorded frontmatter pick's thread draws after the node's
    # lines, mirroring script.js renderChoices
    picks = state.get("picks") or []
    if (
        step + 1 < len(picks)
        and isinstance(picks[step + 1], int)
        and not isinstance(picks[step + 1], bool)
    ):
        recorded_choices = variant.get("choices") or []
        if 0 <= picks[step + 1] < len(recorded_choices):
            chosen_then = recorded_choices[picks[step + 1]].get("then")
            if chosen_then:
                render_line_list(chosen_then)


def _record_mood_summary(
    store: dict[str, Any], key: str, state: dict[str, Any]
) -> None:
    """aggregate one walk's final mood/relationship state under its outcome
    key: classification counters plus per-axis min/max, for the author
    report (console --sim and report.html)"""
    entry = store.setdefault(
        key,
        {"walks": 0, "mood": {}, "rel": {}, "mood_axes": {}, "rel_axes": {}},
    )
    entry["walks"] += 1
    mood_cfg = config.get("mood") or {}
    for char in state.get("mood") or {}:
        result = _classify_mood(char, state)
        entry["mood"].setdefault(char, Counter())[result["emotion"]] += 1
        axes = entry["mood_axes"].setdefault(char, {})
        values = (state.get("mood") or {}).get(char) or {}
        for axis in mood_cfg.get("axes") or []:
            value = float(values.get(axis) or 0)
            lo_hi = axes.setdefault(axis, [value, value])
            lo_hi[0] = min(lo_hi[0], value)
            lo_hi[1] = max(lo_hi[1], value)
    rel_cfg = config.get("relationship") or {}
    for pair in state.get("relationship") or {}:
        a, _, b = pair.partition(".")
        result = _classify_relationship(a, b, state)
        entry["rel"].setdefault(pair, Counter())[result["status"]] += 1
        axes = entry["rel_axes"].setdefault(pair, {})
        values = (state.get("relationship") or {}).get(pair) or {}
        for axis in rel_cfg.get("axes") or []:
            value = float(values.get(axis) or 0)
            lo_hi = axes.setdefault(axis, [value, value])
            lo_hi[0] = min(lo_hi[0], value)
            lo_hi[1] = max(lo_hi[1], value)


def _record_meta_summaries(ach_store, thr_store, key, state):
    """per-walk achievements (declared ids present in unlocks) and thread
    end-states, aggregated by outcome for the author report"""
    achievements = config.get("achievements") or {}
    for aid in state.get("unlocks") or {}:
        if aid in achievements:
            entry = ach_store.setdefault(aid, {"walks": 0, "outcomes": Counter()})
            entry["walks"] += 1
            entry["outcomes"][key] += 1
    for name, thread in (state.get("threads") or {}).items():
        entry = thr_store.setdefault(
            name, {"walks": 0, "done": 0, "n_values": Counter()}
        )
        entry["walks"] += 1
        if thread.get("done"):
            entry["done"] += 1
        entry["n_values"][thread.get("n", 0)] += 1


# ---- random walks (design 4.2: --sim N) ------------------------------------


def simulate(walks: int, max_steps: int = 300, record: bool = False) -> dict[str, Any]:
    """seeded random walks over the compiled artifact, as data (design 4.2)

    `record` also returns each walk's action log, the exact sequence the JS
    runtime replays in the mirror-parity test (design roadmap P14)
    """
    starts = [node_id for node_id, node in story["nodes"].items() if node.get("start")]
    if not starts:
        raise SystemExit("No starting story nodes defined")

    endings: Counter[str] = Counter()
    stuck: Counter[str] = Counter()
    heat: Counter[tuple[str, str]] = Counter()
    reached: set[str] = set()
    routes: dict[str, list[str]] = {}
    # first walk per stuck node: (cause, the pick that got it there, path tail)
    stuck_detail: dict[str, tuple[str, str | None, list[str]]] = {}
    capped_at: Counter[str] = Counter()
    walk_lengths: Counter[int] = Counter()
    mood_summary: dict[str, Any] = {}
    achievements_summary: dict[str, Any] = {}
    threads_summary: dict[str, Any] = {}
    node_states: dict[str, Any] = {}
    log: list[list[dict[str, Any]]] = []
    capped = 0

    for walk in range(walks):
        rng = random.Random(walk)  # the walker's own dice, not the story's
        actions: list[dict[str, Any]] = []
        last_pick: str | None = None
        start_action: dict[str, Any] = {
            "type": "start",
            "node": starts[int(rng.random() * len(starts))],
            "seed": walk,
        }
        if record:
            actions.append(start_action)
        state, _ = apply_transition(empty_state(), start_action)
        reached.add(state["path"][-1])
        outcome: tuple[str, str, str] | None = None
        passed: set[int] = set()  # blocks passed with nothing visible (1.3)
        passed_step = len(state["path"])
        walk_seen: set[str] = set()  # first-arrival state snapshots per node
        for _ in range(max_steps):
            node_id = state["path"][-1]
            if node_id not in walk_seen:
                walk_seen.add(node_id)
                _record_mood_summary(node_states, node_id, state)
            node = story["nodes"].get(node_id)
            if node is None:
                outcome = ("stuck", node_id, "the link points at a missing node")
                break
            variant = node_variant(node, state["variants"][-1])

            # mid-node picks park the walk first: they sit in the text, so
            # they always happen before any end-of-node choice or advance
            if len(state["path"]) != passed_step:
                passed.clear()
                passed_step = len(state["path"])
            inline_pick = next_inline_block(state, node, variant, passed, rng)
            if inline_pick is not None:
                b, c = inline_pick
                inline_action: dict[str, Any] = {"type": "inline", "b": b, "c": c}
                last_pick = block_label(variant, b, c)
                if record:
                    actions.append(inline_action)
                state, steps = apply_transition(state, inline_action)
                if not steps:
                    outcome = ("stuck", node_id, "the inline pick went nowhere")
                    break
                heat[(node_id, block_label(variant, b, c))] += 1
                reached.add(state["path"][-1])
                continue

            if node.get("end") and not state["call"]:
                outcome = ("end", node_id, "")
                break

            visible = visible_choices(
                state, node, variant, state["path"], len(state["path"]) - 1
            )
            real = [
                candidate for _, candidate in visible if not candidate.get("fallback")
            ]
            if live_next(state, node):
                action: dict[str, Any] = {"type": "advance"}
                last_pick = None
            elif node.get("end") and state["call"]:
                action = {"type": "advance"}  # the pop (design 1.9)
                last_pick = None
            elif not visible:
                outcome = ("stuck", node_id, "no visible choices")
                break
            elif real:
                # buttons: every visible choice (fallbacks show while any
                # non-fallback does); pick one at random, and a timed choice
                # may expire under a slow reader instead (design 4.5)
                index = rng.randrange(len(visible))
                _, choice = visible[index]
                heat[(node_id, choice["label"])] += 1
                action = {"type": "choice", "index": index}
                last_pick = choice["label"]
                if choice.get("timeoutTo") and rng.random() < 0.5:
                    action["timeout"] = True
            else:
                action = {"type": "advance"}  # only fallbacks: first is taken
                last_pick = None
            if record:
                actions.append(action)
            state, steps = apply_transition(state, action)
            if not steps:
                outcome = ("stuck", node_id, "the transition went nowhere")
                break
            reached.add(state["path"][-1])
        else:
            capped += 1
            capped_at[state["path"][-1]] += 1
            _record_mood_summary(mood_summary, f"capped:{state['path'][-1]}", state)
            _record_meta_summaries(
                achievements_summary,
                threads_summary,
                f"capped:{state['path'][-1]}",
                state,
            )
        if outcome:
            kind, node_id, cause = outcome
            if kind == "end":
                endings[node_id] += 1
                routes.setdefault(node_id, list(state["path"]))
                _record_mood_summary(mood_summary, node_id, state)
                _record_meta_summaries(
                    achievements_summary, threads_summary, node_id, state
                )
            else:
                stuck[node_id] += 1
                routes.setdefault(f"stuck:{node_id}", list(state["path"]))
                _record_mood_summary(mood_summary, f"stuck:{node_id}", state)
                _record_meta_summaries(
                    achievements_summary, threads_summary, f"stuck:{node_id}", state
                )
                stuck_detail.setdefault(
                    node_id, (cause, last_pick, list(state["path"][-4:]))
                )
        walk_lengths[len(state["path"])] += 1
        if record:
            log.append(actions)

    result = {
        "walks": walks,
        "max_steps": max_steps,
        "endings": endings,
        "stuck": stuck,
        "stuck_detail": stuck_detail,
        "capped_at": capped_at,
        "walk_lengths": walk_lengths,
        "heat": heat,
        "reached": reached,
        "capped": capped,
        "routes": routes,
        "mood_summary": mood_summary,
        "achievements_summary": achievements_summary,
        "threads_summary": threads_summary,
        "node_states": node_states,
    }
    if record:
        result["log"] = log
    return result


def run_sim(walks: int, max_steps: int = 300) -> None:
    """seeded random walks over the compiled artifact, printed (design 4.2)"""
    print_sim(simulate(walks, max_steps))


def print_sim(result: dict[str, Any]) -> None:
    """the --sim console view over a simulate() result (design 4.2)"""
    endings: Counter[str] = result["endings"]
    stuck: Counter[str] = result["stuck"]
    heat: Counter[tuple[str, str]] = result["heat"]
    reached: set[str] = result["reached"]
    capped = result["capped"]
    walks = result["walks"]
    max_steps = result["max_steps"]

    print(f"\nSimulated {walks} walks (story seed = walk index, cap {max_steps})")
    print(
        f"  endings: {sum(endings.values())}"
        f"  stuck: {sum(stuck.values())}"
        f"  capped: {capped}"
    )
    if endings:
        print("Ending distribution:")
        for node_id, count in endings.most_common():
            print(f"  {count:5} ({count / walks:>5.1%})  {node_id}")
    if stuck:
        print("Dead-end walks:")
        for node_id, count in stuck.most_common():
            print(f"  {count:5}  {node_id}")
    unreached = [node_id for node_id in story["nodes"] if node_id not in reached]
    if unreached:
        print(f"Unreached nodes ({len(unreached)} of {len(story['nodes'])}):")
        for node_id in unreached:
            print(f"  {node_id}")
    if heat:
        print(f"Choice pick heat (top 15 of {len(heat)} picks):")
        for (node_id, label), count in heat.most_common(15):
            print(f"  {count:5}  {node_id}: {label[:48]}")
    mood_summary = result.get("mood_summary") or {}
    if mood_summary:
        print("Moods & relationships at outcomes (top classification, axis ranges):")
        for key in sorted(mood_summary):
            entry = mood_summary[key]
            total = entry["walks"]
            bits = []
            for char, counts in sorted(entry["mood"].items()):
                top, n = counts.most_common(1)[0]
                ranges = " ".join(
                    f"{axis} {lo:.1f}..{hi:.1f}"
                    for axis, (lo, hi) in sorted(
                        entry["mood_axes"].get(char, {}).items()
                    )
                )
                bits.append(f"{char}: {top} ({n / total:.0%}) [{ranges}]")
            for pair, counts in sorted(entry["rel"].items()):
                top, n = counts.most_common(1)[0]
                ranges = " ".join(
                    f"{axis} {lo:.1f}..{hi:.1f}"
                    for axis, (lo, hi) in sorted(
                        entry["rel_axes"].get(pair, {}).items()
                    )
                )
                bits.append(f"{pair}: {top} ({n / total:.0%}) [{ranges}]")
            print(f"  {key} ({total} walks)")
            for bit in bits:
                print(f"      {bit}")
    node_states = result.get("node_states") or {}
    if node_states:
        print("State at first arrival per node (top classification):")
        for node_id in sorted(node_states):
            entry = node_states[node_id]
            total = entry["walks"]
            bits = []
            for char, counts in sorted(entry["mood"].items()):
                top, n = counts.most_common(1)[0]
                bits.append(f"{char} {top} {n / total:.0%}")
            for pair, counts in sorted(entry["rel"].items()):
                top, n = counts.most_common(1)[0]
                bits.append(f"{pair} {top} {n / total:.0%}")
            print(f"  {node_id} ({total}): " + " · ".join(bits))
    ach_summary = result.get("achievements_summary") or {}
    if ach_summary:
        print("Achievements earned in sim:")
        for aid in sorted(ach_summary):
            entry = ach_summary[aid]
            print(
                f"  {aid}: {entry['walks']}/{walks} walks ({entry['walks'] / walks:.0%})"
            )
    thr_summary = result.get("threads_summary") or {}
    if thr_summary:
        print("Threads in sim (open / done / top beats):")
        for name in sorted(thr_summary):
            entry = thr_summary[name]
            top_n, top_count = entry["n_values"].most_common(1)[0]
            print(
                f"  {name}: open {entry['walks']}/{walks} · done {entry['done']}"
                f" · common beats n={top_n} ({top_count}x)"
            )
