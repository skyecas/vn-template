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
        "ends": ends,
        "meta": {
            "endings": [{"id": i, "title": node_title(parts[i])} for i in endings]
        },
        # language is presentation: it never enters the state blob or the graph
        # (design 4.9), so a story that ships none leaves the key out entirely
        **({"i18n": i18n} if i18n else {}),
    }
