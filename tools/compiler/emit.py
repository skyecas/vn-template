"""Artifact: IR -> story.json v2 (design 2.1). Serialization only."""

from __future__ import annotations

from typing import Any

from .ir import PRESENTATION_KEYS, SCENE_KEYS, NodeIR, VariantIR

# ---------------------------------------------------------------------------
# emit story.json v2 (design 2.1): serialization only, no decisions here
# ---------------------------------------------------------------------------


def node_title(node: NodeIR) -> str | None:
    """frontmatter title, else the first text line (design 1.2)"""
    if node.title:
        return node.title
    for variant in node.variants:
        for line in variant.lines:
            text = "".join(tok["v"] for tok in line if tok["t"] == "lit").strip()
            if text:
                return text
    return None


def emit_variant(variant: VariantIR) -> dict[str, Any]:
    out: dict[str, Any] = {
        "lines": variant.lines,
        "choices": [
            # a heading entry (4.19) is only its header text
            (
                {"heading": choice.heading}
                if choice.heading
                else {
                    "label": choice.label,
                    "to": choice.target,
                    "once": choice.once,
                    "chance": choice.chance,
                    "fallback": choice.fallback,
                    "call": choice.call,
                    "return": choice.return_,
                    "menu": choice.menu,
                    "timeout": choice.timeout,
                    "timeoutTo": choice.timeoutTo,
                }
                | ({"if": choice.cond} if choice.cond else {})
                | ({"effects": choice.effects} if choice.effects else {})
                | ({"at": choice.at} if choice.at else {})
                | ({"lock": choice.lock} if choice.lock else {})
                | ({"push": choice.push} if choice.push else {})
                | ({"then": choice.then} if choice.then else {})
            )
            for choice in variant.choices
        ],
    }
    if variant.from_nodes:
        out["from"] = variant.from_nodes
    if variant.effects:
        out["effects"] = variant.effects
    for attr in PRESENTATION_KEYS.values():
        value = getattr(variant, attr)
        # a scene dial's falsy value is still a setting: mood 0, bars false
        if value or (attr in SCENE_KEYS and value is not None):
            out[attr] = value
    return out


def _merged_config_for_baselines() -> dict:
    """repo config deep-merged with the story overlay, mirroring
    generate_story.write_merged_config (baselines compile from the
    same effective config the morfcc runtime loads)"""
    from pathlib import Path as _Path

    from yaml import safe_load as _safe_load

    from .load import STORY_DIR

    base = _safe_load(_Path("config.yaml").read_text()) or {}

    def merge(b, o):
        merged = dict(b)
        for k, v in o.items():
            if v is None:
                merged.pop(k, None)
            elif isinstance(v, dict) and isinstance(merged.get(k), dict):
                merged[k] = merge(merged[k], v)
            else:
                merged[k] = v
        return merged

    overlay_path = STORY_DIR / "config.yaml"
    if overlay_path.is_file():
        base = merge(base, _safe_load(overlay_path.read_text()) or {})
    return base


def _compile_baselines(config: dict) -> dict:
    """derived baselines: config rule lists compiled to AST+centroid
    pairs the runtime evaluates per tick (first match wins)"""
    from .conditions import CondError, parse_condition_str

    out: dict[str, Any] = {"mood": {}, "relationship": {}}
    mood_cfg = config.get("mood") or {}
    for char, raw in (mood_cfg.get("baselines") or {}).items():
        rules = raw if isinstance(raw, list) else [{"emotion": raw}]
        compiled = []
        for rule in rules:
            if isinstance(rule, dict):
                cond_raw, pick = rule.get("if"), rule.get("emotion", rule.get("centroid"))
            else:
                cond_raw, pick = None, rule
            centroid = pick if isinstance(pick, list) else (
                (mood_cfg.get("emotions") or {}).get(pick) or {}
            ).get("centroid")
            cond = None
            if cond_raw:
                try:
                    cond = parse_condition_str(str(cond_raw))
                except CondError as e:
                    raise ValueError(
                        f"mood baseline for {char}: bad condition {cond_raw!r}: {e}"
                    ) from e
            compiled.append({"if": cond, "centroid": centroid})
        out["mood"][char] = compiled
    rel_cfg = config.get("relationship") or {}
    for pair, raw in (rel_cfg.get("baselines") or {}).items():
        rules = raw if isinstance(raw, list) else [{"status": raw}]
        compiled = []
        for rule in rules:
            if isinstance(rule, dict):
                cond_raw, pick = rule.get("if"), rule.get("status", rule.get("centroid"))
            else:
                cond_raw, pick = None, rule
            centroid = pick if isinstance(pick, list) else (
                (rel_cfg.get("statuses") or {}).get(pick) or {}
            ).get("centroid")
            cond = None
            if cond_raw:
                try:
                    cond = parse_condition_str(str(cond_raw))
                except CondError as e:
                    raise ValueError(
                        f"relationship baseline for {pair}: bad condition {cond_raw!r}: {e}"
                    ) from e
            compiled.append({"if": cond, "centroid": centroid})
        out["relationship"][pair] = compiled
    return out


def generate_json(
    parts: dict[str, NodeIR], i18n: dict[str, dict[str, str]] | None = None
) -> dict[str, Any]:
    nodes: dict[str, Any] = {}
    for node_id, node in parts.items():
        entry: dict[str, Any] = {
            "start": node.is_start,
            "end": node.is_end,
            "revisit": node.revisit,
            "title": node_title(node),
            "chapter": node.chapter,
        }
        if node.presentation:
            entry["presentation"] = node.presentation
        if node.transition:
            entry["transition"] = node.transition
        if node.graph_row is not None:
            entry["graphRow"] = node.graph_row
        if node.graph_order is not None:
            entry["graphOrder"] = node.graph_order
        if node.next:
            entry["next"] = node.next
        if node.next_if:
            entry["nextIf"] = node.next_if
        entry["variants"] = [emit_variant(v) for v in node.variants]
        nodes[node_id] = entry

    ends = [node_id for node_id, node in parts.items() if node.is_end]

    # the gallery catalog: end nodes entered outside a tunnel - a terminator
    # only ever reached with a pushed call is not an ending (design 1.9/4.3)
    plain_in: set[str] = set()
    called: set[str] = set()
    for node in parts.values():
        for variant in node.variants:
            for choice in variant.choices:
                if choice.target:
                    (called if choice.call else plain_in).add(choice.target)
                # a timeout exit is always a plain transition (4.5), so its
                # target is a real ending when the node ends the story
                if choice.timeoutTo:
                    plain_in.add(choice.timeoutTo)
        if node.next:
            plain_in.add(node.next)
    endings = [i for i in ends if i not in called or i in plain_in]

    return {
        "version": 2,
        "nodes": nodes,
        "baselines": _compile_baselines(_merged_config_for_baselines()),
        "ends": ends,
        "meta": {
            "endings": [{"id": i, "title": node_title(parts[i])} for i in endings]
        },
        # language is presentation: it never enters the state blob or the graph
        # (design 4.9), so a story that ships none leaves the key out entirely
        **({"i18n": i18n} if i18n else {}),
    }
