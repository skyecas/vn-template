"""Analysis tool outputs: graph files, report page, watch server (design 4.2)."""

from __future__ import annotations

import functools
import html
import math
import re
import subprocess
import threading
import time
from base64 import b64encode
from collections import Counter
from collections.abc import Callable, Iterator
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from json import dumps
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .checks import (
    STRIPPABLE_MARKERS,
    _all_reads,
    _cond_satisfiable,
    _part_writes,
    _settable_names,
    all_choices,
    iter_conds,
    label_reads,
    part_var_names,
    shortest_paths,
    unreachable_nodes,
    variant_conds,
)
from .emit import node_title
from .ir import NodeIR, Suppression
from .patterns import CLEAR_VALUES, SFX_PATTERN

OUT_DIR = Path("site")

# the synthetic node every return choice points at; the caller is only
# known at runtime, so the graph shows the pop itself
RETURN_NODE = "__return__"

WORDS_PER_MINUTE = 200
REPORT_WALKS = 200


def _state_token(state: dict[str, Any]) -> str:
    """URL-quoted ?state= blob from the simulator's own empty_state (4.2/4.40)"""
    raw = b64encode(dumps(state).encode()).decode()
    return quote(raw, safe="")


def _launch_token(
    node_id: str, overrides: dict[str, Any] | None = None
) -> str:
    """one reusable per-node state blob: empty_state() parked on node_id"""
    from simulator import empty_state

    state = empty_state()
    state["path"] = [node_id]
    if overrides:
        # _example_state renders vars flat beside the special keys
        var_override = dict(overrides.get("vars") or {})
        for key, value in overrides.items():
            if key in ("visits", "threads", "unlocks"):
                if value:
                    state[key] = value
            elif key != "vars":
                var_override[key] = value
        if var_override:
            state["vars"] = var_override
    return _state_token(state)


def _launch_links(node_id: str, token: str | None = None) -> str:
    """Play here / Debug here anchors; the graph/report JS docks them if asked"""
    token = token or _launch_token(node_id)
    play = f"index.html?state={token}&autostart=1"
    debug = f"{play}&debug=1"
    return (
        f'<span class="launch-links">'
        f'<a class="launch" href="{play}" target="_blank" rel="noopener" '
        f'data-launch="play">Play here</a>'
        f'<a class="launch" href="{debug}" target="_blank" rel="noopener" '
        f'data-launch="debug">Debug here</a>'
        f"</span>"
    )


def _state_usage(parts: dict[str, NodeIR]) -> dict[str, dict[str, list[str]]]:
    """node id -> {sets, reads, spends} for the graph panel/report explorer"""
    usage: dict[str, dict[str, list[str]]] = {}
    mood_agg: dict[str, Any] = {}
    mood_top: dict[str, Any] = {}
    try:
        import simulator as _sim

        _sim.load_artifact()
        _logs = _sim.simulate(36, 250, record=True).get("log") or []
        _sums: dict[str, dict[str, dict[str, float]]] = {}
        _counts: dict[str, dict[str, int]] = {}
        for _log in _logs:
            _state = _sim.empty_state()
            for _action in _log:
                _state, _steps = _sim.apply_transition(_state, _action)
                if not _state.get("path"):
                    continue
                _nid = _state["path"][-1]
                for _char, _axes in (_state.get("mood") or {}).items():
                    _csum = _sums.setdefault(_nid, {}).setdefault(_char, {})
                    _counts.setdefault(_nid, {})[_char] = _counts.get(_nid, {}).get(_char, 0) + 1
                    for _ax, _val in (_axes or {}).items():
                        if isinstance(_val, (int, float)) and not isinstance(_val, bool):
                            _csum[_ax] = _csum.get(_ax, 0.0) + float(_val)
        for _nid, _chars in _sums.items():
            mood_agg[_nid] = {
                _char: {
                    _ax: round(_total / _counts[_nid][_char], 1)
                    for _ax, _total in _axes_sums.items()
                }
                for _char, _axes_sums in _chars.items()
            }
            _node = parts.get(_nid)
            _pov = (_node.variants[0].pov if _node and _node.variants else None) or ""
            _char = _pov.lower()
            if _char not in mood_agg[_nid]:
                _char = "skye" if "skye" in mood_agg[_nid] else next(iter(mood_agg[_nid]), None)
            if _char:
                mood_top[_nid] = _sim._classify_mood(
                    _char, {"mood": {_char: mood_agg[_nid][_char]}}
                ).get("emotion")
    except Exception:  # noqa: BLE001 - tinting is best-effort
        mood_agg = {}
        mood_top = {}

    for name, node in sorted(parts.items()):
        spends: list[str] = []
        for variant in node.variants:
            for _, line_text in variant.src:
                stripped = line_text.strip()
                if stripped.startswith(("/mood ", "/rel ")):
                    cleaned = stripped.lstrip("/").strip()
                    if cleaned not in spends:
                        spends.append(cleaned)
        sets_all: set[str] = set()
        reads_all: set[str] = set()

        def collect_fx(lines):
            for line in lines or []:
                for tok in line:
                    if not isinstance(tok, dict):
                        continue
                    if tok.get("t") == "fx":
                        yield tok
                    for key in ("then", "else"):
                        yield from collect_fx(tok.get(key) or [])
                    for branch in tok.get("branches") or []:
                        yield from collect_fx(branch)
                    for choice in tok.get("choices") or []:
                        yield from collect_fx(choice.get("then") or [])

        def cond_buckets(cond, acc):
            if isinstance(cond, dict):
                if cond.get("op") == "mood_char":
                    acc.add(f"mood.{cond.get('char')}")
                elif cond.get("op") == "rel_pair":
                    acc.add(f"relationship.{cond.get('a')}.{cond.get('b')}")
                for value in cond.values():
                    cond_buckets(value, acc)
            elif isinstance(cond, list):
                for value in cond:
                    cond_buckets(value, acc)

        for variant in node.variants:
            sets_all |= _part_writes(variant)
            all_fx = list(variant.effects or [])
            all_fx += [e for c in all_choices(variant) for e in (c.effects or [])]
            all_fx += list(collect_fx(variant.lines))
            for fx in all_fx:
                op = fx.get("op") or ""
                if op.startswith("mood_"):
                    sets_all.add(f"mood.{fx.get('char')}")
                elif op.startswith("rel_"):
                    sets_all.add(f"relationship.{fx.get('a')}.{fx.get('b')}")
            for cond in variant_conds(variant):
                reads_all |= _all_reads(cond)
                cond_buckets(cond, reads_all)
        usage[name] = {
            "sets": sorted(sets_all),
            "reads": sorted(reads_all),
            "moodAvg": mood_agg.get(name, {}),
            "moodTop": mood_top.get(name),
            "spends": spends,
        }
    return usage


# ---------------------------------------------------------------------------
# --dot: story.dot and story.mmd (design 4.2)
# ---------------------------------------------------------------------------


def _graph_edges(parts: dict[str, NodeIR]) -> list[tuple[str, str, str, str]]:
    """unique (source, target, label, style) edges: choices and next"""
    edges: list[tuple[str, str, str, str]] = []
    for source, node in parts.items():
        seen: set[tuple[str, str, str, str]] = set()
        for variant in node.variants:
            # frontmatter plus every inline exit: both are real edges (1.3)
            for choice in all_choices(variant):
                if choice.return_:
                    target, style = RETURN_NODE, "return"
                elif choice.target:
                    target, style = choice.target, "call" if choice.call else "choice"
                else:
                    continue
                edge = (source, target, choice.label, style)
                if edge not in seen:
                    seen.add(edge)
                    edges.append(edge)
            if node.next:
                edge = (source, node.next, "next", "next")
                if edge not in seen:
                    seen.add(edge)
                    edges.append(edge)
    return edges


def _dot_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def write_graphs(parts: dict[str, NodeIR]) -> list[Path]:
    """story.dot and story.mmd: choice edges, next dashed, end boxed (4.2)"""
    edges = _graph_edges(parts)

    dot = ["digraph story {", "    rankdir=LR;", "    node [shape=ellipse];"]
    for name, node in sorted(parts.items()):
        attrs = []
        title = node_title(node)
        if title and title != name:
            attrs.append(f'label="{_dot_escape(name + chr(10) + title)}"')
        if node.is_end:
            attrs.append("shape=box")
        if node.is_start:
            attrs += ["style=filled", "fillcolor=lightgreen"]
        suffix = f" [{', '.join(attrs)}]" if attrs else ""
        dot.append(f'    "{_dot_escape(name)}"{suffix}')
    dot.append(f'    "{RETURN_NODE}" [shape=diamond, label="return to caller"];')
    for source, target, label, style in edges:
        attrs = [f'label="{_dot_escape(label)}"']
        if style == "next":
            attrs.append("style=dashed")
        elif style == "call":
            attrs.append("style=bold")
        elif style == "return":
            attrs.append("style=dotted")
        dot.append(
            f'    "{_dot_escape(source)}" -> "{_dot_escape(target)}" '
            f"[{', '.join(attrs)}];"
        )
    dot.append("}")
    dot_path = OUT_DIR / "story.dot"
    dot_path.write_text("\n".join(dot) + "\n")

    # mermaid ids cannot keep story punctuation, so ids are sanitised while
    # labels show the real node ids; "end" is a flowchart keyword
    reserved = {"end", "graph", "subgraph", "flowchart", "class", "style", "click"}

    def mid(node_id: str) -> str:
        clean = node_id.replace("-", "_")
        return f"n_{clean}" if clean in reserved else clean

    mmd = ["flowchart LR"]
    for name, node in sorted(parts.items()):
        suffix = ":::end" if node.is_end else ""
        if node.is_start:
            suffix = ":::start"
        title = node_title(node)
        label = name if not title or title == name else f"{name}<br/>{title}"
        mmd.append(f'    {mid(name)}["{_dot_escape(label)}"]{suffix}')
    mmd.append(f'    {mid(RETURN_NODE)}(["return to caller"])')
    for source, target, label, style in edges:
        quoted = f'"{label.replace(chr(34), chr(39))}"'
        if style == "next":
            mmd.append(f"    {mid(source)} -.->|{quoted}| {mid(target)}")
        elif style == "call":
            mmd.append(f"    {mid(source)} ==>|{quoted}| {mid(target)}")
        elif style == "return":
            mmd.append(f"    {mid(source)} -.->|{quoted}| {mid(target)}")
        else:
            mmd.append(f"    {mid(source)} -->|{quoted}| {mid(target)}")
    mmd += [
        "    classDef end stroke:#d33,stroke-width:2px;",
        "    classDef start fill:#9f9,stroke:#333;",
    ]
    mmd_path = OUT_DIR / "story.mmd"
    mmd_path.write_text("\n".join(mmd) + "\n")
    return [dot_path, mmd_path]


# ---------------------------------------------------------------------------
# --graph: graph.html (design 4.2)
# ---------------------------------------------------------------------------


def _record_nodes(
    parts: dict[str, NodeIR], records: list[dict[str, Any]]
) -> dict[str, list[dict[str, Any]]]:
    """badge each record onto the node whose file and line cover it (4.2)"""
    starts: dict[str, list[tuple[int, str]]] = {}
    for node_id, node in parts.items():
        starts.setdefault(str(node.filepath), []).append((node.line, node_id))
    for entries in starts.values():
        entries.sort()

    badges: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        entries = starts.get(str(record.get("file") or ""))
        if not entries:
            continue
        line = record.get("line") or 0
        owner = entries[0][1]  # a hit above the first node lands on it
        for start, node_id in entries:
            if start > line:
                break
            owner = node_id
        badges.setdefault(owner, []).append(record)
    return badges


GRAPH_TEMPLATE = """<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>vn-template story graph</title>
<script>
// theme: dark by default, shared with the report page
(function () {
  try {
    var t = localStorage.getItem("vn-tools-theme");
    if (t === "light" || t === "dark") document.documentElement.dataset.theme = t;
  } catch (e) {}
})();
</script>
<style>
  :root {
    color-scheme: dark;
    --bg: #0f1117; --bg-2: #131722; --panel: #151925; --panel-2: #1b2131;
    --border: #2a3145; --border-soft: #20263a;
    --fg: #e6e9f2; --fg-2: #bfc7dc; --muted: #8b94a9;
    --accent: #b7a6ff; --accent-soft: rgba(183, 166, 255, .16);
    --ok: #3fb68b; --bad: #e5534b; --warn: #d29922; --info: #6f8cff; --orange: #e08b4a;
    --canvas: #0c0e14; --band-a: #0f1219; --band-b: #12161f;
    --node-fill: #1b2131; --node-stroke: #4d5a75;
    --start-fill: #12301f; --start-stroke: #3fb68b;
    --end-fill: #35191d; --end-stroke: #e5534b;
    --missing-fill: #171b26; --missing-stroke: #6d7990;
    --edge: #5c6a84; --edge-next: #7c8aa3;
    --hover: #8fa0ff;
  }
  [data-theme="light"] {
    color-scheme: light;
    --bg: #f7f8fa; --bg-2: #eef1f6; --panel: #ffffff; --panel-2: #f0f3f8;
    --border: #d3d9e4; --border-soft: #e4e8f0;
    --fg: #1c2733; --fg-2: #3a4a5e; --muted: #637083;
    --accent: #5a45c2; --accent-soft: rgba(90, 69, 194, .10);
    --ok: #27803a; --bad: #c0392b; --warn: #a86400; --info: #2563eb; --orange: #c05621;
    --canvas: #f7f8fa; --band-a: #ffffff; --band-b: #eef1f6;
    --node-fill: #ffffff; --node-stroke: #7a8aa0;
    --start-fill: #dcf2dc; --start-stroke: #27803a;
    --end-fill: #fde8e4; --end-stroke: #c0392b;
    --missing-fill: #f1f2f4; --missing-stroke: #9aa3ae;
    --edge: #93a5bb; --edge-next: #a7b6c8;
    --hover: #1a73e8;
  }
  * { box-sizing: border-box; }
  html, body { height: 100%; }
  body { margin: 0; display: flex; flex-direction: column; background: var(--bg); color: var(--fg);
         font: 14px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; }
  a { color: var(--accent); text-decoration: none; }
  a:hover { text-decoration: underline; }
  :focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  header { padding: .55rem 1rem; background: var(--panel); border-bottom: 1px solid var(--border);
           display: flex; flex-direction: column; gap: .5rem; }
  header .row { display: flex; align-items: center; gap: .75rem; flex-wrap: wrap; }
  h1 { font-size: 17px; margin: 0; letter-spacing: .01em; }
  .spacer { flex: 1 1 auto; }
  .muted { color: var(--muted); font-size: 12.5px; }
  button, select { font: inherit; color: var(--fg-2); background: var(--panel-2);
    border: 1px solid var(--border); border-radius: 6px; padding: .28rem .65rem; cursor: pointer; }
  button:hover { border-color: var(--accent); color: var(--fg); }
  button.on { background: var(--accent-soft); border-color: var(--accent); color: var(--accent); }
  input[type="search"], #jump { font: inherit; color: var(--fg); background: var(--bg-2);
    border: 1px solid var(--border); border-radius: 6px; padding: .32rem .6rem; min-width: 13rem; }
  input[type="search"]::placeholder, #jump::placeholder { color: var(--muted); }
  .check { display: inline-flex; align-items: center; gap: .35rem; color: var(--fg-2);
           font-size: 13px; cursor: pointer; }
  .chips { display: inline-flex; gap: .3rem; flex-wrap: wrap; }
  .chip { border-radius: 999px; padding: .18rem .7rem; font-size: 12.5px; }
  .chip.on { background: var(--accent-soft); border-color: var(--accent); color: var(--accent); }
  .mood-chips { display: inline-flex; gap: .3rem; flex-wrap: wrap; align-items: center; }
  .mood-chips .mood-label { font-size: 11.5px; color: var(--muted); }
  .chip .mood-dot { display: inline-block; width: .7rem; height: .7rem; border-radius: 50%;
    border: 1px solid var(--node-stroke); margin-right: .32rem; vertical-align: -1px;
    background: color-mix(in srgb, var(--mood) 30%, var(--node-fill)); }
  .chip.mood-chip { display: inline-flex; align-items: center; }
  .legend { display: inline-flex; gap: .3rem .8rem; align-items: center; flex-wrap: wrap;
            font-size: 12px; color: var(--muted); margin-left: auto; }
  .legend .item { display: inline-flex; align-items: center; gap: .32rem; }
  .swatch { display: inline-block; width: .8rem; height: .8rem; border-radius: 3px;
            border: 1.5px solid var(--node-stroke); background: var(--node-fill); }
  .swatch.start { background: var(--start-fill); border-color: var(--start-stroke); }
  .swatch.end { background: var(--end-fill); border-color: var(--end-stroke); }
  .swatch.missing { background: var(--missing-fill); border-style: dashed; border-color: var(--missing-stroke); }
  .swatch.warn { background: var(--bad); border-color: var(--bad); border-radius: 50%; }
  .ek { display: inline-block; width: 1.4rem; height: 0; border-top: 2px solid var(--edge); }
  .ek.next { border-top-style: dashed; border-color: var(--edge-next); }
  .ek.call { border-color: var(--info); }
  .ek.ret { border-top-style: dotted; border-color: var(--orange); }
  main { flex: 1 1 auto; min-height: 0; display: flex; }
  #stage { position: relative; flex: 1 1 auto; min-width: 0; }
  #canvas { width: 100%; height: 100%; display: block; cursor: grab; touch-action: none;
            background: var(--canvas); }
  #canvas.panning { cursor: grabbing; }
  #zoom { position: absolute; right: .8rem; bottom: .8rem; display: flex; gap: .25rem;
          background: var(--panel); border: 1px solid var(--border); border-radius: 8px; padding: .25rem; }
  #zoom button { padding: .12rem .5rem; min-width: 2rem; }
  #panel { width: 23rem; max-width: 45vw; border-left: 1px solid var(--border); background: var(--panel);
           padding: 1rem 1.1rem 2rem; overflow: auto; }
  #panel h2 { font-size: 16px; margin: 0 0 .45rem; word-break: break-all; }
  #panel h3 { font-size: 11.5px; text-transform: uppercase; letter-spacing: .07em; color: var(--muted);
              margin: 1rem 0 .3rem; }
  #panel ul { margin: .2rem 0; padding-left: 1.1rem; }
  #panel li { margin: .15rem 0; }
  #panel pre { background: var(--bg-2); border: 1px solid var(--border-soft); padding: .55rem .65rem;
               border-radius: 6px; white-space: pre-wrap; font-size: 12px; line-height: 1.45;
               color: var(--fg-2); }
  .tag { display: inline-block; padding: .1rem .5rem; border-radius: 999px; font-size: 11.5px;
         margin: 0 .3rem .3rem 0; border: 1px solid transparent; }
  .tag.start { background: var(--start-fill); color: var(--start-stroke); border-color: var(--start-stroke); }
  .tag.end { background: var(--end-fill); color: var(--end-stroke); border-color: var(--end-stroke); }
  .tag.warn { background: var(--bad); color: #fff; }
  .tag.unreachable { background: var(--accent-soft); color: var(--accent); border-color: var(--accent); }
  .hit { color: var(--bad); margin: .3rem 0; font-size: 13px; }
  .panel-actions { display: flex; gap: .4rem; flex-wrap: wrap; margin: .3rem 0 .5rem; }
  .panel-actions button, .panel-actions a.btn { font-size: 12.5px; padding: .2rem .6rem;
    border-radius: 6px; background: var(--panel-2); border: 1px solid var(--border);
    color: var(--fg-2); cursor: pointer; }
  .panel-actions a.btn:hover, .panel-actions button:hover { border-color: var(--accent);
    color: var(--fg); text-decoration: none; }
  .node { cursor: pointer; }
  .node .label { font: 13px system-ui, sans-serif; fill: var(--fg); pointer-events: none; }
  .node .label-id { font-weight: 700; }
  .node .label2 { fill: var(--muted); font-size: 11.5px; }
  .node .label-end { fill: var(--bad); font-size: 11px; font-weight: 700; letter-spacing: .08em; }
  .node .label-start { fill: var(--ok); font-size: 11px; font-weight: 700; letter-spacing: .08em; }
  .node .count { font: bold 11px system-ui, sans-serif; fill: #fff; pointer-events: none; }
  .node rect { fill: var(--node-fill); stroke: var(--node-stroke); stroke-width: 1.2; }
  .node rect.mood-node { fill: color-mix(in srgb, var(--mood) 30%, var(--node-fill));
    stroke: color-mix(in srgb, var(--mood) 62%, var(--node-stroke)); }
  .node polygon { fill: var(--panel-2); stroke: var(--node-stroke); }
  .node.start rect { fill: var(--start-fill); stroke: var(--start-stroke); stroke-width: 1.6; }
  .node.end rect { fill: var(--end-fill); stroke: var(--end-stroke); stroke-width: 2; }
  .node.missing rect { stroke-dasharray: 5 3; stroke: var(--missing-stroke); fill: var(--missing-fill); }
  .node.unreachable rect { stroke-dasharray: 2 4; }
  .node:hover rect, .node:hover polygon, .node:focus rect, .node:focus polygon {
    stroke: var(--hover); stroke-width: 2.4; }
  .node:focus { outline: none; }
  .node .warnbadge { fill: var(--bad); stroke: rgba(0, 0, 0, .25); }
  .band { fill: var(--band-a); }
  .band.odd { fill: var(--band-b); }
  .rowlabel { font: 700 12px system-ui, sans-serif; fill: var(--muted); letter-spacing: .12em; }
  .edge { stroke: var(--edge); fill: none; stroke-width: 1.3; pointer-events: none; }
  .edge.next { stroke-dasharray: 6 4; stroke: var(--edge-next); }
  .edge.call { stroke: var(--info); stroke-width: 2.4; }
  .edge.return { stroke-dasharray: 2 3; stroke: var(--orange); }
  .edge-label { font: 11.5px system-ui, sans-serif; fill: var(--fg-2); paint-order: stroke;
    stroke: var(--canvas); stroke-width: 4px; pointer-events: none; }
  #canvas.hide-edge-labels .edge-label { display: none; }
  .dim { opacity: .07; }
  .hidden { display: none !important; }
  .match rect, .match polygon { stroke: var(--accent); stroke-width: 3; }
  .arrowhead-0 { fill: var(--edge); }
  .arrowhead-1 { fill: var(--edge-next); }
  .arrowhead-2 { fill: var(--info); }
  .arrowhead-3 { fill: var(--orange); }
  .minigraph { width: 100%; height: auto; margin: .3rem 0 .2rem; }
  .mininode.target rect { fill: var(--panel-2); }
  .moodbar { display: flex; align-items: center; gap: .4rem; font-size: 12px; margin: .15rem 0; }
  .moodbar-label { width: 5.2rem; color: var(--fg-2); text-transform: capitalize; }
  .moodbar-track { flex: 1; height: .55rem; background: var(--bg-2); border: 1px solid var(--border-soft);
    border-radius: 3px; overflow: hidden; }
  .moodbar-fill { display: block; height: 100%; background: var(--info); }
  .moodbar-val { width: 2.4rem; text-align: right; color: var(--fg-2); }
  details.more { margin: .5rem 0; }
  details.more summary { cursor: pointer; color: var(--fg-2); font-size: 13px; }
  details.more summary:hover { color: var(--fg); }
  .legend .swatch.add { background: var(--ok); border-color: var(--ok); }
  .legend .swatch.change { background: var(--warn); border-color: var(--warn); }
  .legend .swatch.remove { background: var(--bad); border-color: var(--bad); }
  .ek.back { border-top-style: dashed; border-color: var(--accent); transform: rotate(-12deg); }
  .edge.back { stroke: var(--accent); stroke-dasharray: 4 4; stroke-width: 1.1; }
  .edge.selected, .edge:hover { stroke: var(--hover); stroke-width: 2.6; }
  .edge-label.selected, .edge-label:hover { fill: var(--fg); }
  svg.show-diff .node.diff-added rect, svg.show-diff .node.diff-added polygon { stroke: var(--ok); stroke-width: 2.6; }
  svg.show-diff .node.diff-changed rect, svg.show-diff .node.diff-changed polygon { stroke: var(--warn); stroke-width: 2.6; }
  svg.show-diff .node.diff-removed rect { stroke: var(--bad); stroke-dasharray: 3 3; fill: color-mix(in srgb, var(--bad) 14%, var(--node-fill)); }
  svg:not(.show-diff) .node.diff-removed,
  svg:not(.show-diff) .edge.diff-removed,
  svg:not(.show-diff) .edge-label.diff-removed,
  .node.group rect { stroke: var(--info); stroke-width: 3px; stroke-dasharray: 2 3; }
  .node .label-group { fill: var(--info); font-size: 10.5px; font-weight: 700; }
  .launch-links { display: inline-flex; gap: .35rem; flex-wrap: wrap; }
  .launch-links a { color: var(--accent); }
  #reader { width: 34rem; max-width: 46vw; border-left: 1px solid var(--border);
            background: var(--panel); display: flex; flex-direction: column; }
  #reader[hidden] { display: none; }
  #reader .reader-head { display: flex; align-items: center; gap: .5rem; padding: .5rem .7rem;
                         border-bottom: 1px solid var(--border); font-size: 12.5px; }
  #reader iframe { flex: 1 1 auto; width: 100%; border: 0; background: #111; }
  @media print {
    header .row:last-child, #zoom, .panel-actions, #reader { display: none; }
    main { display: block; }
    #panel { width: auto; max-width: none; border-left: 0; }
  }
</style>
</head>
<body>
<header>
  <div class="row">
    <h1>Story graph</h1>
    <span class="muted">generated __GENERATED__</span>
    <span class="muted" aria-live="polite" id="counts"></span>
    <span class="spacer"></span>
    <a class="nav-link" href="report.html">Story report →</a>
    <button id="theme-toggle" type="button">Light</button>
  </div>
  <div class="row">
    <input id="filter" type="search" placeholder="Filter nodes, choices, state…" autocomplete="off" aria-label="Filter nodes">
    <label class="check"><input id="hide-nonmatch" type="checkbox"> hide others</label>
    <span class="chips" role="group" aria-label="Quick filters">
      <button type="button" class="chip" data-chip="warn">warnings</button>
      <button type="button" class="chip" data-chip="end">endings</button>
      <button type="button" class="chip" data-chip="unreachable">unreachable</button>
    </span>
    <span class="chips mood-chips" id="mood-chips" role="group" aria-label="Mood filters">
      <span class="mood-label">mood</span>
    </span>
    <input id="jump" list="jump-list" placeholder="Jump to node…" autocomplete="off" aria-label="Jump to node">
    <datalist id="jump-list"></datalist>
    <select id="collapse" aria-label="Collapse graph">
      <option value="">No collapse</option>
      <option value="chapter">Collapse chapters</option>
      <option value="folder">Collapse folders</option>
      <option value="choices">Collapse choice groups</option>
    </select>
    <button id="focus-toggle" type="button" aria-pressed="false" title="Focus the selected node's neighbourhood">focus</button>
    <button id="trace-toggle" type="button" aria-pressed="false" title="Trace everything reachable from a start">trace</button>
    <button id="diff-toggle" type="button" aria-pressed="false" title="Overlay changes since the last build">diff</button>
    <button id="labels-toggle" type="button" aria-pressed="true" title="Show or hide edge labels (L)">labels</button>
    <label class="check"><input id="dock-reader" type="checkbox"> dock player</label>
    <span class="legend" aria-label="Legend">
      <span class="item"><span class="swatch start"></span>start</span>
      <span class="item"><span class="swatch end"></span>ending</span>
      <span class="item"><span class="swatch missing"></span>missing <span class="muted">node tint = dominant mood (simulated walks); mood chips filter too</span></span>
      <span class="item"><span class="swatch warn"></span>warning</span>
      <span class="item"><span class="swatch add"></span>added</span>
      <span class="item"><span class="swatch change"></span>changed</span>
      <span class="item"><span class="swatch remove"></span>removed</span>
      <span class="item"><span class="ek"></span>goto</span>
      <span class="item"><span class="ek next"></span>next</span>
      <span class="item"><span class="ek call"></span>call</span>
      <span class="item"><span class="ek ret"></span>return</span>
      <span class="item"><span class="ek back"></span>back</span>
    </span>
  </div>
</header>
<main>
  <div id="stage">
    <svg id="canvas" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Story graph"></svg>
    <div id="zoom" role="group" aria-label="Zoom">
      <button type="button" id="zoom-out" title="Zoom out (-)">−</button>
      <button type="button" id="zoom-in" title="Zoom in (+)">+</button>
      <button type="button" id="zoom-fit" title="Fit to screen (F)">fit</button>
    </div>
  </div>
  <aside id="panel" aria-label="Node details">
    <div id="panel-body" aria-live="polite"><h2>Node</h2><p class="muted">Click a node (or tab to it and
    press Enter): source, variants and warnings appear here.</p></div>
  </aside>
  <aside id="reader" aria-label="Docked player" hidden>
    <div class="reader-head"><b id="reader-title">Player</b><span class="spacer"></span>
      <button type="button" id="reader-close" aria-label="Close player">close</button></div>
    <iframe id="reader-frame" title="Docked story player"></iframe>
  </aside>
</main>
<script>
const DATA = __DATA__;
const NS = "http://www.w3.org/2000/svg";
const diffInfo = DATA.diff || null;
const diffSets = {
  added: new Set((diffInfo && diffInfo.added) || []),
  changed: new Set(((diffInfo && (diffInfo.changed_ids || diffInfo.changed)) || []).map(v => typeof v === "string" ? v : v.id)),
  removed: new Set((diffInfo && diffInfo.removed) || []),
};
const svg = document.getElementById("canvas");
svg.setAttribute("width", "100%");
svg.setAttribute("height", "100%");
const defs = document.createElementNS(NS, "defs");
[["choice", 0], ["next", 1], ["call", 2], ["return", 3], ["back", 4]].forEach(([style, i]) => {
  const marker = document.createElementNS(NS, "marker");
  marker.setAttribute("id", "arrow-" + style);
  marker.setAttribute("viewBox", "0 0 10 10");
  marker.setAttribute("refX", "9");
  marker.setAttribute("refY", "5");
  marker.setAttribute("markerWidth", "7");
  marker.setAttribute("markerHeight", "7");
  marker.setAttribute("orient", "auto-start-reverse");
  const head = document.createElementNS(NS, "path");
  head.setAttribute("class", "arrowhead-" + Math.min(i, 3));
  if (style === "back") head.style.fill = "var(--accent)";
  head.setAttribute("d", "M0,0 L10,5 L0,10 z");
  marker.appendChild(head);
  defs.appendChild(marker);
});
svg.appendChild(defs);
let vp = document.createElementNS(NS, "g");
svg.appendChild(vp);

let collapseMode = "";
let focusMode = false;
let traceMode = false;
let diffMode = false;
let selectedId = null;
let selectedParam = "";
let selectedEdgeId = null;
let view = null;
let currentLayout = null;
let filterActive = false;
let matchMap = {};
let activeChips = new Set();
let activeMoods = new Set();
let edgeLabels = true;
const SELECTED_NODE_KEY = "vn-tools-selected-node";
let tx = 0, ty = 0, k = 1;

function primaryMood(n) {
  return n && n.moodTop ? n.moodTop.split("-")[0] : null;
}
function publishSelectedNode(id) {
  try {
    if (id) localStorage.setItem(SELECTED_NODE_KEY, id);
    else localStorage.removeItem(SELECTED_NODE_KEY);
  } catch (e) {}
}

function cloneNode(n) { return Object.assign({}, n); }
function cloneEdge(e) { return Object.assign({}, e); }

function groupKey(n, byId) {
  if (collapseMode === "chapter") {
    return n.chapter ? "chapter:" + n.chapter : null;
  }
  if (collapseMode === "folder") {
    if (!n.folder || n.folder === "." || n.folder === "story") return null;
    return "folder:" + n.folder;
  }
  if (collapseMode === "choices") {
    const incoming = DATA.edges.filter(e => e.to === n.id && e.style !== "return");
    if (!incoming.length) return null;
    return "choices:" + incoming[0].from;
  }
  return null;
}

function buildView() {
  const nodes = DATA.nodes.map(cloneNode);
  const edges = DATA.edges.map(cloneEdge);
  if (!collapseMode) return {nodes, edges};
  const byId = {};
  nodes.forEach(n => { byId[n.id] = n; });
  const groups = {};
  nodes.forEach(n => {
    const key = groupKey(n, byId);
    if (!key) return;
    (groups[key] ??= []).push(n);
  });
  const remap = {};
  const outNodes = [];
  nodes.forEach(n => {
    const key = groupKey(n, byId);
    if (!key || groups[key].length < 2) { outNodes.push(n); remap[n.id] = n.id; return; }
    if (remap[n.id]) return;
    const members = groups[key];
    const first = members[0];
    members.forEach(m => { remap[m.id] = key; });
    const records = members.flatMap(m => m.records || []);
    const rows = members.map(m => m.graphRow).filter(v => Number.isInteger(v));
    const orders = members.map(m => m.graphOrder).filter(v => Number.isInteger(v));
    outNodes.push({
      id: key,
      group: true,
      title: collapseMode === "chapter" ? "Chapter: " + first.chapter
        : collapseMode === "folder" ? "Folder: " + first.folder
        : "Choices from " + key.slice("choices:".length),
      chapter: first.chapter || "",
      folder: first.folder || "",
      members: members.map(m => m.id),
      count: members.length,
      start: members.some(m => m.start),
      end: members.some(m => m.end),
      records: records,
      choices: [], spends: [], sets: [], reads: [],
      excerpt: members.map(m => m.id + (m.title ? " · " + m.title : "")),
      excerpts: [], unreachable: members.every(m => m.unreachable),
      graphRow: rows.length ? Math.min(...rows) : null,
      graphOrder: orders.length ? Math.min(...orders) : null,
    });
  });
  const outEdges = [];
  const seen = new Map();
  edges.forEach(e => {
    const from = remap[e.from] || e.from, to = remap[e.to] || e.to;
    if (from === to) return;
    const key = from + "|" + to + "|" + e.style + "|" + e.label;
    const existing = seen.get(key);
    if (existing) {
      if (!existing.orig.includes(e.id)) existing.orig.push(e.id);
      return;
    }
    const merged = {id: e.id, orig: [e.id], from, to, label: e.label, style: e.style};
    seen.set(key, merged);
    outEdges.push(merged);
  });
  return {nodes: outNodes, edges: outEdges};
}

function nodeMeta(n) {
  const count = (n.choices || []).length;
  return [n.chapter, n.pov].filter(Boolean).join(" · ") +
    (count ? " · " + count + " choice" + (count > 1 ? "s" : "") : "");
}

function layoutView(nodes, edges) {
  const byId = {};
  nodes.forEach(n => { byId[n.id] = n; });
  const out = {}, inc = {};
  nodes.forEach(n => { out[n.id] = []; inc[n.id] = []; });
  edges.forEach((e, idx) => {
    e._order = idx;
    if (!byId[e.from] || !byId[e.to]) return;
    out[e.from].push(e);
    inc[e.to].push(e);
  });
  const depth = {}, parentOrder = {};
  const starts = nodes.filter(n => n.start);
  const seeds = starts.length ? starts : nodes.filter(n => !inc[n.id].length);
  const queue = [];
  let seq = 0;
  seeds.forEach(n => { if (depth[n.id] === undefined) { depth[n.id] = 0; queue.push(n.id); } });
  while (queue.length) {
    const id = queue.shift();
    const ordered = out[id].slice().sort((a, b) => a._order - b._order);
    ordered.forEach(e => {
      if (e.style === "return" || depth[e.to] !== undefined) return;
      depth[e.to] = depth[id] + 1;
      parentOrder[e.to] = seq++;
      queue.push(e.to);
    });
  }
  const maxDepth = Math.max(-1, ...Object.values(depth));
  nodes.forEach(n => {
    if (depth[n.id] === undefined) { depth[n.id] = maxDepth + 1; parentOrder[n.id] = seq++; }
  });
  nodes.forEach(n => {
    n.row = Number.isInteger(n.graphRow) ? n.graphRow : depth[n.id];
    n.order = Number.isInteger(n.graphOrder) ? n.graphOrder : (parentOrder[n.id] ?? 1e9);
    const longest = Math.max(n.id.length, (n.title || "").length,
      ((n.chapter || "") + " " + (n.pov || "")).length);
    const metaLen = Math.min(30, nodeMeta(n).length);
    n.rx = Math.min(175, Math.max(70, Math.max(longest * 3.6, metaLen * 3.0) + 18));
    n.ry = (n.title && !n.group) || n.group ? 46 : 34;
  });
  const rows = {};
  nodes.forEach(n => { (rows[n.row] ??= []).push(n); });
  const rowKeys = Object.keys(rows).map(Number).sort((a, b) => a - b);
  const baseSort = (a, b) => (a.order - b.order) || a.id.localeCompare(b.id, undefined, {numeric: true});
  rowKeys.forEach(r => rows[r].sort(baseSort));

  const preds = {}, succs = {};
  nodes.forEach(n => { preds[n.id] = []; succs[n.id] = []; });
  edges.forEach(e => {
    if (!byId[e.from] || !byId[e.to]) return;
    const forward = byId[e.from].row < byId[e.to].row && e.style !== "return";
    e.back = !forward;
    if (!e.back) {
      succs[e.from].push(e.to);
      preds[e.to].push(e.from);
    }
  });

  const MAX_PER_LINE = 5;
  const LEFT = 230;
  const COL_GAP = 400;
  function placeRow(items, desired) {
    const pref = [0];
    for (let i = 1; i < items.length; i++) {
      pref.push(pref[i - 1] + items[i - 1].rx + items[i].rx + 56);
    }
    const blocks = [];
    items.forEach((n, i) => {
      const v = desired[i] - pref[i];
      blocks.push({sum: v, count: 1});
      while (blocks.length > 1) {
        const b = blocks[blocks.length - 1], a = blocks[blocks.length - 2];
        if (a.sum / a.count <= b.sum / b.count) break;
        a.sum += b.sum; a.count += b.count; blocks.pop();
      }
    });
    const out = [];
    let idx = 0;
    blocks.forEach(b => {
      const mean = b.sum / b.count;
      for (let j = 0; j < b.count; j++) {
        out.push(mean + pref[idx]);
        idx++;
      }
    });
    const min = out.length ? Math.min(...out) : LEFT;
    if (min < LEFT) for (let i = 0; i < out.length; i++) out[i] += LEFT - min;
    return out;
  }

  let nextY = 150;
  const rowInfo = {};
  rowKeys.forEach(r => {
    const ns = rows[r];
    const lines = Math.max(1, Math.ceil(ns.length / MAX_PER_LINE));
    rowInfo[r] = {y: nextY, height: 70 + lines * 100, ns};
    nextY += rowInfo[r].height;
  });
  const H = nextY + 70;

  rowKeys.forEach(r => {
    const ns = rows[r];
    ns.forEach((n, i) => {
      const ps = (preds[n.id] || []).map(id => byId[id]).filter(p => p && p.row < r && p.x !== undefined);
      n._desired = ps.length ? ps.reduce((s, p) => s + p.x, 0) / ps.length
        : LEFT + (i % MAX_PER_LINE) * COL_GAP;
    });
    const lanes = [];
    for (let i = 0; i < ns.length; i += MAX_PER_LINE) lanes.push(ns.slice(i, i + MAX_PER_LINE));
    lanes.forEach((lane, laneIdx) => {
      const y = rowInfo[r].y + 30 + laneIdx * 100;
      if (lanes.length === 1) {
        const xs = placeRow(lane, lane.map(n => n._desired));
        lane.forEach((n, i) => { n.x = xs[i]; n.y = y; n.lane = laneIdx; });
      } else {
        lane.forEach((n, i) => { n.x = LEFT + i * COL_GAP; n.y = y; n.lane = laneIdx; });
      }
    });
  });
  const minX = nodes.length ? Math.min(...nodes.map(n => n.x)) : LEFT;
  if (minX < LEFT) nodes.forEach(n => { n.x += LEFT - minX; });
  const W = Math.max(820, ...nodes.map(n => n.x + n.rx + 60));
  return {byId, rows, rowKeys, rowInfo, W, H, preds, succs, anchorNode: nodes.find(n => n.start)};
}

function edgeUrl(n, debug) {
  if (!n || !n.play) return "";
  let url = "index.html?state=" + n.play + "&autostart=1";
  if (debug) url += "&debug=1";
  return url;
}

function openReader(url, title) {
  const reader = document.getElementById("reader");
  document.getElementById("reader-title").textContent = title || "Player";
  const withEmbed = url.includes("embed=1") ? url : url + "&embed=1";
  document.getElementById("reader-frame").src = withEmbed;
  reader.hidden = false;
}
function closeReader() {
  const reader = document.getElementById("reader");
  reader.hidden = true;
  document.getElementById("reader-frame").src = "about:blank";
}
document.getElementById("reader-close").addEventListener("click", closeReader);
function launchHref(n, debug) {
  const base = edgeUrl(n, debug);
  return base ? base + "&embed=1" : "";
}
function launchAnchor(n, debug) {
  const a = document.createElement("a");
  a.className = "btn launch";
  a.href = edgeUrl(n, debug);
  a.target = "_blank";
  a.rel = "noopener";
  a.dataset.embed = launchHref(n, debug);
  a.textContent = debug ? "Debug here" : "Play here";
  a.addEventListener("click", ev => {
    if (!document.getElementById("dock-reader").checked) return;
    ev.preventDefault();
    openReader(a.dataset.embed, debug ? "Debug " + n.id : "Play " + n.id);
  });
  return a;
}

function findViewNode(id) {
  if (!view || !id) return null;
  return view.nodes.find(n => n.id === id)
    || view.nodes.find(n => n.group && (n.members || []).includes(id))
    || null;
}
function findViewEdge(id) {
  if (!view || !id) return null;
  return view.edges.find(e => e.id === id || (e.orig || []).includes(id)) || null;
}
function renderGraph() {
  view = buildView();
  const previous = selectedId, previousEdge = selectedEdgeId;
  const keptNode = findViewNode(previous);
  selectedId = keptNode ? keptNode.id : null;
  const keptEdge = findViewEdge(previousEdge);
  selectedEdgeId = keptEdge ? keptEdge.id : null;
  const layout = layoutView(view.nodes, view.edges);
  currentLayout = layout;
  vp.remove();
  vp = document.createElementNS(NS, "g");
  svg.appendChild(vp);
  const bandG = document.createElementNS(NS, "g");
  layout.rowKeys.forEach((r, ri) => {
    const info = layout.rowInfo[r];
    const band = document.createElementNS(NS, "rect");
    band.setAttribute("x", 0);
    band.setAttribute("y", info.y - 30);
    band.setAttribute("width", layout.W);
    band.setAttribute("height", info.height);
    band.setAttribute("class", "band" + (ri % 2 ? " odd" : ""));
    bandG.appendChild(band);
    const lab = document.createElementNS(NS, "text");
    lab.setAttribute("class", "rowlabel");
    lab.setAttribute("x", 14);
    lab.setAttribute("y", info.y - 8);
    lab.textContent = String(r);
    bandG.appendChild(lab);
  });
  vp.appendChild(bandG);

  const edgeEls = [];
  view.edges.forEach(e => {
    const s = layout.byId[e.from], t = layout.byId[e.to];
    if (!s || !t) return;
    let style = ["choice", "next", "call", "return"].includes(e.style) ? e.style : "choice";
    if (e.back && style !== "return") style = "back";
    const diffEdge = diffSets.removed.has(e.from) || diffSets.removed.has(e.to);
    const line = document.createElementNS(NS, "line");
    line.setAttribute("class", "edge " + style + (e.back ? " back" : "") +
      (diffEdge ? " diff-removed" : "") +
      (e.id === selectedEdgeId ? " selected" : ""));
    line.setAttribute("data-edge", e.id);
    line.setAttribute("marker-end", "url(#arrow-" + style + ")");
    const label = document.createElementNS(NS, "text");
    label.setAttribute("class", "edge-label" + (diffEdge ? " diff-removed" : ""));
    label.setAttribute("data-edge", e.id);
    label.setAttribute("text-anchor", "middle");
    label.textContent = e.style === "next" ? "" : e.label;
    vp.appendChild(line);
    vp.appendChild(label);
    edgeEls.push({e, line, label, style});
  });

  const nodeEls = {};
  view.nodes.forEach(n => {
    const g = document.createElementNS(NS, "g");
    const diffCls = diffSets.added.has(n.id) ? " diff-added"
      : diffSets.changed.has(n.id) ? " diff-changed"
      : diffSets.removed.has(n.id) ? " diff-removed" : "";
    g.setAttribute("class", "node" + (n.start ? " start" : "") +
      (n.end ? " end" : "") + (n.missing ? " missing" : "") +
      (n.unreachable ? " unreachable" : "") + (n.return ? " return" : "") +
      (n.group ? " group" : "") + diffCls +
      (n.id === selectedId ? " match" : ""));
    g.setAttribute("tabindex", "0");
    g.setAttribute("role", "button");
    g.setAttribute("aria-label", "Node " + n.id +
      (n.end ? ", ending" : "") + (n.start ? ", start" : "") +
      (n.group ? ", group of " + n.count + " nodes" : "") +
      (n.moodTop ? ", mood " + n.moodTop : "") +
      (n.records.length ? ", " + n.records.length + " warning" + (n.records.length > 1 ? "s" : "") : ""));
    const tip = document.createElementNS(NS, "title");
    tip.textContent = [n.id, n.title, n.chapter, n.moodTop ? "mood: " + n.moodTop : ""]
      .filter(Boolean).join(" · ");
    g.appendChild(tip);
    g.appendChild(shapeFor(n));
    const label = document.createElementNS(NS, "text");
    label.setAttribute("class", "label");
    label.setAttribute("text-anchor", "middle");
    const labelLines = [n.return ? "return to caller" : (n.group ? n.title : n.id)];
    if (!n.return && !n.group && n.title && n.title !== n.id) {
      labelLines.push(n.title.length > 30 ? n.title.slice(0, 29) + "…" : n.title);
    }
    if (n.group) labelLines.push(n.count + " nodes");
    else {
      const meta = nodeMeta(n);
      if (meta) labelLines.push(meta.length > 30 ? meta.slice(0, 29) + "…" : meta);
      const srCount = (n.sets || []).length + (n.reads || []).length;
      if (srCount) labelLines.push(srCount + " state touches");
      const outCount = (layout.succs[n.id] || []).length;
      if (outCount) labelLines.push(outCount + (outCount > 1 ? " exits" : " exit"));
      if (n.end) labelLines.push("ending");
      if (n.start) labelLines.push("start");
      if (n.graphRow !== undefined && n.graphRow !== null) {
        labelLines.push("row " + n.graphRow + (n.graphOrder !== undefined && n.graphOrder !== null ? " · order " + n.graphOrder : ""));
      }
    }
    label.setAttribute("y", -((labelLines.length - 1) * 7));
    labelLines.forEach((text, li) => {
      const tsp = document.createElementNS(NS, "tspan");
      tsp.setAttribute("class", li === 0 ? (n.group ? "label-group" : "label-id")
        : (text === "ending" ? "label-end"
        : (text === "start" ? "label-start" : "label2")));
      tsp.setAttribute("x", 0);
      tsp.setAttribute("dy", li === 0 ? 0 : 14);
      tsp.textContent = text;
      label.appendChild(tsp);
    });
    g.appendChild(label);
    if (n.records.length) {
      const badge = document.createElementNS(NS, "circle");
      badge.setAttribute("class", "warnbadge");
      badge.setAttribute("cx", n.rx - 6);
      badge.setAttribute("cy", -n.ry + 2);
      badge.setAttribute("r", 9);
      const count = document.createElementNS(NS, "text");
      count.setAttribute("class", "count");
      count.setAttribute("x", n.rx - 6);
      count.setAttribute("y", -n.ry + 6);
      count.setAttribute("text-anchor", "middle");
      count.textContent = String(n.records.length);
      g.appendChild(badge);
      g.appendChild(count);
    }
    g.setAttribute("transform", `translate(${n.x},${n.y})`);
    g.addEventListener("pointerenter", () => { if (!selectedId && !selectedEdgeId) hoverNode(n.id); });
    g.addEventListener("pointerleave", () => { if (!selectedId && !selectedEdgeId) hoverNode(null); });
    g.addEventListener("focus", () => { if (!selectedId && !selectedEdgeId) hoverNode(n.id); });
    g.addEventListener("blur", () => { if (!selectedId && !selectedEdgeId) hoverNode(null); });
    g.addEventListener("keydown", ev => {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        centreOnNode(n);
        selectNode(n);
      }
    });
    vp.appendChild(g);
    nodeEls[n.id] = {g, n};
  });
  view.nodeEls = nodeEls;
  view.edgeEls = edgeEls;
  view.layout = layout;
  placeEdges();
  applyVisibility();
  if (selectedId && view.nodeEls[selectedId]) {
    const n = view.nodes.find(x => x.id === selectedId);
    selectNode(n, n.group ? selectedParam : undefined);
  } else if (selectedEdgeId) {
    const edge = view.edges.find(e => e.id === selectedEdgeId);
    if (edge) selectEdge(edge);
  } else if (!selectedId && !selectedEdgeId) showEmptyPanel();
}

const MOOD_COLORS = {
  happy: "#f2c14e", content: "#7ac74f", calm: "#5bc0be", excited: "#ff9f43",
  anxious: "#d99a2b", confused: "#9b8ce8", sad: "#6495ed", lonely: "#7f8fb3",
  angry: "#e5534b", frustrated: "#d97b4a", disgusted: "#8aa84b", powerless: "#8c8c9c",
  surprised: "#e8c547", determined: "#2fb8a6", confident: "#3fa66b", trusting: "#58c4a0",
  submitting: "#a77fd9", resisting: "#c97a5a", horny: "#e56b9f", neutral: "#9aa7bd",
};
function shapeFor(n) {
  if (n.id === "__return__") {
    const poly = document.createElementNS(NS, "polygon");
    poly.setAttribute("points", "0,-24 52,0 0,24 -52,0");
    return poly;
  }
  const rect = document.createElementNS(NS, "rect");
  rect.setAttribute("x", -n.rx);
  rect.setAttribute("y", -n.ry);
  rect.setAttribute("width", n.rx * 2);
  rect.setAttribute("height", n.ry * 2);
  rect.setAttribute("rx", n.missing ? 4 : 10);
  const moodColor = n.moodTop ? MOOD_COLORS[n.moodTop.split("-")[0]] : null;
  if (!n.end && !n.start && !n.missing && moodColor) {
    rect.setAttribute("class", "mood-node");
    rect.style.setProperty("--mood", moodColor);
  }
  return rect;
}

function placeEdges() {
  if (!view) return;
  const layout = view.layout;
  view.edgeEls.forEach(({e, line, label}) => {
    const s = layout.byId[e.from], t = layout.byId[e.to];
    if (!s || !t) return;
    const dx = t.x - s.x, dy = t.y - s.y;
    const d = Math.sqrt(dx * dx + dy * dy) || 1;
    const ux = dx / d, uy = dy / d;
    const x1 = s.x + ux * (s.rx + 3), y1 = s.y + uy * (s.ry + 3);
    const x2 = t.x - ux * (t.rx + 8), y2 = t.y - uy * (t.ry + 8);
    line.setAttribute("x1", x1); line.setAttribute("y1", y1);
    line.setAttribute("x2", x2); line.setAttribute("y2", y2);
    label.setAttribute("x", (x1 + x2) / 2);
    label.setAttribute("y", (y1 + y2) / 2 - 4);
  });
}

function reachableFromStarts() {
  const layout = view.layout;
  const starts = view.nodes.filter(n => n.start);
  const seeds = starts.length ? starts : view.nodes.filter(n => !(layout.preds[n.id] || []).length);
  const seen = new Set();
  const queue = seeds.map(n => n.id);
  seeds.forEach(n => seen.add(n.id));
  while (queue.length) {
    const id = queue.shift();
    view.edges.forEach(e => {
      if (e.from !== id || e.style === "return" || e.back) return;
      if (!layout.byId[e.to] || seen.has(e.to)) return;
      seen.add(e.to);
      queue.push(e.to);
    });
  }
  return seen;
}
function focusSet() {
  if (!selectedId || !view.layout.byId[selectedId]) return null;
  const keep = new Set([selectedId]);
  view.edges.forEach(e => {
    if (e.from === selectedId) keep.add(e.to);
    if (e.to === selectedId) keep.add(e.from);
  });
  return keep;
}

function applyVisibility() {
  if (!view) return;
  const focus = focusMode ? focusSet() : null;
  const trace = traceMode ? reachableFromStarts() : null;
  const hiding = document.getElementById("hide-nonmatch").checked;
  Object.entries(view.nodeEls).forEach(([id, {g}]) => {
    const filterKeep = !filterActive || !!matchMap[id];
    const modeKeep = (!focus || focus.has(id)) && (!trace || trace.has(id));
    const visible = filterKeep && modeKeep;
    g.classList.toggle("match", (filterActive && !!matchMap[id]) || id === selectedId);
    g.classList.toggle("dim", !visible);
    g.classList.toggle("hidden", !visible && hiding && filterActive);
  });
  view.edgeEls.forEach(({e, line, label}) => {
    const filterKeep = !filterActive || (!!matchMap[e.from] && !!matchMap[e.to]);
    const modeKeep = (!focus || (focus.has(e.from) || focus.has(e.to)))
      && (!trace || (trace.has(e.from) && trace.has(e.to)));
    const visible = filterKeep && modeKeep;
    line.classList.toggle("dim", !visible);
    line.classList.toggle("hidden", !visible && hiding && filterActive);
    label.classList.toggle("dim", !visible);
    label.classList.toggle("hidden", !visible && hiding && filterActive);
  });
}
function hoverNode(id) {
  if (filterActive || focusMode || traceMode) return;
  Object.entries(view.nodeEls).forEach(([nid, {g}]) =>
    g.classList.toggle("dim", !!id && nid !== id && !(view.layout.preds[id] || []).includes(nid) && !(view.layout.succs[id] || []).includes(nid)));
  view.edgeEls.forEach(({e, line, label}) => {
    const keep = !id || e.from === id || e.to === id;
    line.classList.toggle("dim", !!id && !keep);
    label.classList.toggle("dim", !!id && !keep);
  });
}

// --- panel ---
const panelBody = document.getElementById("panel-body");
function hintOf(choice) {
  const cap = s => s ? s.charAt(0).toUpperCase() + s.slice(1) : s;
  const words = DATA.hintWords?.mood || {};
  const hints = [];
  const seenMood = new Set(), seenRel = new Set();
  for (const fx of choice.effects || []) {
    if (fx.op === "mood_delta" && !seenMood.has(fx.char)) {
      seenMood.add(fx.char);
      hints.push(`${cap(fx.char)} feels ${words[fx.emotion] || ("more " + fx.emotion)}`);
    } else if (fx.op === "rel_axis_add") {
      const pair = fx.a + "." + fx.b;
      if (seenRel.has(pair)) continue;
      seenRel.add(pair);
      const A = cap(fx.a), B = cap(fx.b), up = fx.val >= 0;
      const tpl = (DATA.hintWords?.relationship || {})[fx.axis];
      if (tpl) {
        const text = up ? tpl.up : tpl.down;
        if (text) hints.push(text.replaceAll("{a}", A).replaceAll("{b}", B));
      }
    }
    if (hints.length >= 3) break;
  }
  return hints.join("; ");
}
function setParam(key, value) {
  const url = new URL(location.href);
  if (value) url.searchParams.set(key, value);
  else url.searchParams.delete(key);
  history.replaceState(null, "", url);
}
function showEmptyPanel() {
  panelBody.innerHTML = "";
  const h = document.createElement("h2");
  h.textContent = "Node";
  panelBody.appendChild(h);
  const p = document.createElement("p");
  p.className = "muted";
  p.textContent = "Click a node (or tab to it and press Enter): source, variants and warnings appear here.";
  panelBody.appendChild(p);
}
function clearSelectionClasses() {
  if (!view) return;
  Object.values(view.nodeEls).forEach(({g}) => g.classList.remove("match"));
  view.edgeEls.forEach(({line, label}) => {
    line.classList.remove("selected");
    label.classList.remove("selected");
  });
}
function selectNode(n, paramId) {
  if (!view || !n) {
    selectedId = null;
    selectedParam = "";
    selectedEdgeId = null;
    clearSelectionClasses();
    publishSelectedNode("");
    setParam("node", "");
    setParam("edge", "");
    showEmptyPanel();
    applyVisibility();
    return;
  }
  selectedId = n.id;
  selectedParam = n.group ? (paramId || "") : n.id;
  selectedEdgeId = null;
  publishSelectedNode(n.group ? "" : n.id);
  clearSelectionClasses();
  if (view.nodeEls[n.id]) view.nodeEls[n.id].g.classList.add("match");
  setParam("node", selectedParam);
  setParam("edge", "");
  panelBody.innerHTML = "";
  const h = document.createElement("h2");
  h.textContent = n.group ? n.title : n.id;
  panelBody.appendChild(h);
  const tags = document.createElement("p");
  const addTag = (cls, text) => {
    const s = document.createElement("span");
    s.className = "tag " + cls;
    s.textContent = text;
    tags.appendChild(s);
  };
  if (n.start) addTag("start", "start");
  if (n.end) addTag("end", "ending");
  if (n.missing) addTag("unreachable", "missing");
  if (n.unreachable) addTag("unreachable", "unreachable");
  if (n.return) addTag("unreachable", "synthetic");
  if (n.removed) addTag("warn", "removed");
  if (n.group) addTag("unreachable", n.count + " nodes");
  if (n.records.length) addTag("warn", n.records.length + " warning" + (n.records.length > 1 ? "s" : ""));
  if (tags.childNodes.length) panelBody.appendChild(tags);
  if (n.group) {
    const list = document.createElement("div");
    list.className = "panel-actions";
    n.members.forEach(id => {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = id;
      b.addEventListener("click", () => {
        if (collapseMode) {
          collapseMode = "";
          document.getElementById("collapse").value = "";
          setParam("collapse", "");
          renderGraph();
        }
        const m = view.nodes.find(x => x.id === id);
        if (!m) return;
        centreOnNode(m);
        selectNode(m);
      });
      list.appendChild(b);
    });
    panelBody.appendChild(list);
    const note = document.createElement("p");
    note.className = "muted";
    note.textContent = "Collapsed group. Switch collapse off to inspect individual nodes.";
    panelBody.appendChild(note);
    applyVisibility();
    return;
  }
  const meta = document.createElement("p");
  meta.className = "muted";
  meta.textContent = [n.title, n.chapter, n.pov, n.folder].filter(Boolean).join(" · ");
  if (meta.textContent) panelBody.appendChild(meta);
  const actions = document.createElement("div");
  actions.className = "panel-actions";
  const copyBtn = document.createElement("button");
  copyBtn.type = "button";
  copyBtn.textContent = "Copy link";
  copyBtn.addEventListener("click", () => {
    const url = new URL(location.href);
    url.searchParams.set("node", n.id);
    const text = url.toString();
    const done = () => {
      copyBtn.textContent = "Copied";
      setTimeout(() => { copyBtn.textContent = "Copy link"; }, 1200);
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, () => {});
    } else {
      const ta = document.createElement("textarea");
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      try { document.execCommand("copy"); done(); } catch (err) {}
      ta.remove();
    }
  });
  actions.appendChild(copyBtn);
  if (n.file) {
    const rep = document.createElement("a");
    rep.className = "btn";
    rep.href = "report.html?node=" + encodeURIComponent(n.id);
    rep.target = "_blank";
    rep.rel = "noopener";
    rep.textContent = "Report row";
    actions.appendChild(rep);
  }
  if (n.play) {
    actions.appendChild(launchAnchor(n, false));
    actions.appendChild(launchAnchor(n, true));
  }
  panelBody.appendChild(actions);

  const ins = view.edges.filter(e => e.to === n.id);
  if (ins.length) {
    const ih = document.createElement("h3");
    ih.textContent = "entrances";
    panelBody.appendChild(ih);
    const ul = document.createElement("ul");
    const seenFrom = new Set();
    ins.forEach(e => {
      if (seenFrom.has(e.from)) return;
      seenFrom.add(e.from);
      const li = document.createElement("li");
      li.textContent = e.from + " → " + e.label + (e.back ? " (back)" : "");
      ul.appendChild(li);
    });
    panelBody.appendChild(ul);
  }
  const outs = view.edges.filter(e => e.from === n.id);
  const inch = n.choices || [];
  if (inch.length) {
    const mh = document.createElement("h3");
    mh.textContent = "inside this node (" + inch.length + " choices)";
    panelBody.appendChild(mh);
    const MW = 300, cardH = 52, gap = 14, topY = 70;
    const MH = topY + inch.length * (cardH + gap) + 6;
    const mg = document.createElementNS(NS, "svg");
    mg.setAttribute("class", "minigraph");
    mg.setAttribute("viewBox", "0 0 " + MW + " " + MH);
    const mkText = (parent, x, y, text, cls) => {
      const tx = document.createElementNS(NS, "text");
      tx.setAttribute("class", cls); tx.setAttribute("x", x); tx.setAttribute("y", y);
      tx.setAttribute("text-anchor", "middle"); tx.textContent = text;
      parent.appendChild(tx);
    };
    const mkBox = (x, y, w, hgt, cls) => {
      const g = document.createElementNS(NS, "g");
      g.setAttribute("class", cls);
      const r = document.createElementNS(NS, "rect");
      r.setAttribute("x", x); r.setAttribute("y", y); r.setAttribute("width", w); r.setAttribute("height", hgt); r.setAttribute("rx", 7);
      g.appendChild(r); mg.appendChild(g); return g;
    };
    const centre = mkBox(20, 8, 260, 44, "node mininode");
    mkText(centre, 150, 28, n.id.length > 36 ? n.id.slice(0, 35) + "…" : n.id, "label label-id");
    mkText(centre, 150, 44, (n.title || "") + " · " + inch.length + " choices", "label label2");
    inch.forEach((c, i) => {
      const cy = topY + i * (cardH + gap);
      const hint = hintOf(c);
      const sub = hint || (c.cond ? "[" + c.cond + "]" : (c.lock ? "lock: " + c.lock : "reconvenes"));
      const line = document.createElementNS(NS, "line");
      line.setAttribute("class", "edge");
      line.setAttribute("x1", 150); line.setAttribute("y1", 52);
      line.setAttribute("x2", 103); line.setAttribute("y2", cy);
      mg.appendChild(line);
      const cg = mkBox(8, cy, 190, cardH, "node mininode");
      const ttl = document.createElementNS(NS, "title");
      ttl.textContent = c.label + (c.to ? " → " + c.to : " (reconvenes)") + (c.cond ? " [" + c.cond + "]" : "");
      cg.appendChild(ttl);
      mkText(cg, 103, cy + 22, c.label.length > 30 ? c.label.slice(0, 29) + "…" : c.label, "label label-id");
      mkText(cg, 103, cy + 39, sub.length > 34 ? sub.slice(0, 33) + "…" : sub, "label label2");
      if (c.to) {
        const el = document.createElementNS(NS, "line");
        el.setAttribute("class", "edge call");
        el.setAttribute("x1", 198); el.setAttribute("y1", cy + 26);
        el.setAttribute("x2", 208); el.setAttribute("y2", cy + 26);
        mg.appendChild(el);
        const tg = mkBox(208, cy, 84, cardH, "node mininode target");
        mkText(tg, 250, cy + 22, c.to.length > 15 ? c.to.slice(0, 14) + "…" : c.to, "label label-id");
        mkText(tg, 250, cy + 39, "exit", "label label2");
      } else {
        const pl = document.createElementNS(NS, "polyline");
        pl.setAttribute("class", "edge next");
        pl.setAttribute("fill", "none");
        pl.setAttribute("points", "198," + (cy + 26) + " 294," + (cy + 26) + " 294,30 282,30");
        mg.appendChild(pl);
      }
    });
    panelBody.appendChild(mg);
  }
  if (outs.length) {
    const oh = document.createElement("h3");
    oh.textContent = "exits";
    panelBody.appendChild(oh);
    const ul = document.createElement("ul");
    outs.forEach(e => {
      const li = document.createElement("li");
      li.textContent = `${e.label} → ${e.to}${e.back ? " (back)" : ""}`;
      ul.appendChild(li);
    });
    panelBody.appendChild(ul);
  }
  if (inch.length) {
    const det = document.createElement("details");
    det.className = "more";
    const sum = document.createElement("summary");
    sum.textContent = "choice details (" + inch.length + ")";
    det.appendChild(sum);
    const ul = document.createElement("ul");
    inch.forEach(c => {
      const li = document.createElement("li");
      let text = c.label + (c.to ? " → " + c.to : " (inline, reconvenes)");
      if (c.cond) text += "  [" + c.cond + "]";
      if (c.lock) text += "  lock: " + c.lock;
      const hint = hintOf(c);
      if (hint) text += "  · " + hint;
      li.textContent = text;
      ul.appendChild(li);
    });
    det.appendChild(ul);
    panelBody.appendChild(det);
  }
  if ((n.spends || []).length) {
    const sh = document.createElement("h3");
    sh.textContent = "state spent here";
    panelBody.appendChild(sh);
    const ul = document.createElement("ul");
    n.spends.forEach(s => {
      const li = document.createElement("li");
      li.textContent = s;
      ul.appendChild(li);
    });
    panelBody.appendChild(ul);
  }
  const moodChar = (n.pov || "").toLowerCase();
  const moodAvg = n.moodAvg || {};
  const shownChar = moodAvg[moodChar] ? moodChar : (moodAvg.skye ? "skye" : Object.keys(moodAvg)[0]);
  if (shownChar && moodAvg[shownChar]) {
    const h = document.createElement("h3");
    h.textContent = "mood here (" + shownChar + (n.moodTop ? ": " + n.moodTop : "") + ", simulated walks)";
    panelBody.appendChild(h);
    for (const [axis, val] of Object.entries(moodAvg[shownChar])) {
      const row = document.createElement("div");
      row.className = "moodbar";
      const pct = Math.max(0, Math.min(100, ((val + 10) / 20) * 100));
      row.innerHTML = '<span class="moodbar-label">' + axis + "</span>" +
        '<span class="moodbar-track"><span class="moodbar-fill" style="width:' + pct.toFixed(0) + '%"></span></span>' +
        '<span class="moodbar-val">' + Number(val).toFixed(1) + "</span>";
      panelBody.appendChild(row);
    }
  }
  for (const [title, key] of [["sets here", "sets"], ["reads here", "reads"]]) {
    const list = (n[key] || []).slice().sort();
    if (list.length) {
      const lh = document.createElement("h3");
      lh.textContent = title + " (" + list.length + ")";
      panelBody.appendChild(lh);
      const ul = document.createElement("ul");
      list.slice(0, 60).forEach(s => {
        const li = document.createElement("li");
        li.textContent = s;
        ul.appendChild(li);
      });
      if (list.length > 60) {
        const li = document.createElement("li");
        li.textContent = "... and " + (list.length - 60) + " more";
        ul.appendChild(li);
      }
      panelBody.appendChild(ul);
    }
  }
  const src = document.createElement("p");
  src.className = "muted";
  src.textContent = n.file ? n.file + ":" + n.line : "synthetic node";
  panelBody.appendChild(src);
  const excerpts = (n.excerpts && n.excerpts.length)
    ? n.excerpts : (n.excerpt ? [n.excerpt] : []);
  if (excerpts.length) {
    const eh = document.createElement("h3");
    eh.textContent = excerpts.length > 1
      ? "excerpts (" + excerpts.length + " variants)" : "excerpt";
    panelBody.appendChild(eh);
    const pre = document.createElement("pre");
    const show = i => { pre.textContent = (excerpts[i] || []).join("\\n"); };
    if (excerpts.length > 1) {
      const sel = document.createElement("select");
      sel.setAttribute("aria-label", "Variant");
      excerpts.forEach((_, i) => {
        const o = document.createElement("option");
        o.value = String(i);
        o.textContent = "variant " + (i + 1);
        sel.appendChild(o);
      });
      sel.addEventListener("change", () => show(Number(sel.value)));
      panelBody.appendChild(sel);
    }
    show(0);
    panelBody.appendChild(pre);
  }
  n.records.forEach(r => {
    const p = document.createElement("p");
    p.className = "hit";
    p.textContent = r.message;
    panelBody.appendChild(p);
  });
  applyVisibility();
}

function selectEdge(e) {
  if (!view) return;
  selectedEdgeId = e.id;
  selectedId = null;
  publishSelectedNode("");
  clearSelectionClasses();
  const entry = view.edgeEls.find(x => x.e.id === e.id);
  if (entry) {
    entry.line.classList.add("selected");
    entry.label.classList.add("selected");
  }
  setParam("node", "");
  setParam("edge", e.id);
  panelBody.innerHTML = "";
  const h = document.createElement("h2");
  h.textContent = "Edge " + e.id;
  panelBody.appendChild(h);
  const tags = document.createElement("p");
  const addTag = (cls, text) => {
    const s = document.createElement("span");
    s.className = "tag " + cls;
    s.textContent = text;
    tags.appendChild(s);
  };
  addTag("unreachable", e.style);
  if (e.back) addTag("warn", "back edge");
  panelBody.appendChild(tags);
  const meta = document.createElement("p");
  meta.className = "muted";
  meta.textContent = "identity: " + e.id + " · " + e.from + " → " + e.to;
  panelBody.appendChild(meta);
  const actions = document.createElement("div");
  actions.className = "panel-actions";
  const fromBtn = document.createElement("button");
  fromBtn.type = "button";
  fromBtn.textContent = "from: " + e.from;
  fromBtn.addEventListener("click", () => {
    const n = view.layout.byId[e.from];
    if (n) { centreOnNode(n); selectNode(n); }
  });
  const toBtn = document.createElement("button");
  toBtn.type = "button";
  toBtn.textContent = "to: " + e.to;
  toBtn.addEventListener("click", () => {
    const n = view.layout.byId[e.to];
    if (n) { centreOnNode(n); selectNode(n); }
  });
  const copyBtn = document.createElement("button");
  copyBtn.type = "button";
  copyBtn.textContent = "Copy edge link";
  copyBtn.addEventListener("click", () => {
    const url = new URL(location.href);
    url.searchParams.set("edge", e.id);
    const text = url.toString();
    const done = () => {
      copyBtn.textContent = "Copied";
      setTimeout(() => { copyBtn.textContent = "Copy edge link"; }, 1200);
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, () => {});
    } else {
      const ta = document.createElement("textarea");
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      try { document.execCommand("copy"); done(); } catch (err) {}
      ta.remove();
    }
  });
  actions.appendChild(fromBtn);
  actions.appendChild(toBtn);
  actions.appendChild(copyBtn);
  panelBody.appendChild(actions);
  const label = document.createElement("p");
  label.textContent = e.label ? "label: " + e.label : "(no label)";
  panelBody.appendChild(label);
  applyVisibility();
}

// --- pan and zoom (all in screen px; world maps as w*k + t) ---
function apply() {
  vp.setAttribute("transform", `translate(${tx},${ty}) scale(${k})`);
}
function fitView() {
  if (!view) return;
  const rect = svg.getBoundingClientRect();
  const W = view.layout.W, H = view.layout.H;
  const fitK = Math.min(rect.width / W, rect.height / H);
  k = Math.min(1, Math.max(0.08, fitK));
  const anchor = view.layout.anchorNode || view.nodes[0];
  const ax = k < 1 ? W / 2 : (anchor ? anchor.x : W / 2);
  const ay = k < 1 ? H / 2 : (anchor ? anchor.y : H / 2);
  tx = rect.width / 2 - ax * k;
  ty = rect.height / 2 - ay * k;
  apply();
}
function centreOnNode(n) {
  const rect = svg.getBoundingClientRect();
  tx = rect.width / 2 - n.x * k;
  ty = rect.height / 2 - n.y * k;
  apply();
}
function zoomAt(mx, my, factor) {
  const nk = Math.min(8, Math.max(0.05, k * factor));
  tx = mx - (mx - tx) * (nk / k);
  ty = my - (my - ty) * (nk / k);
  k = nk;
  apply();
}
function zoomCentre(factor) {
  const rect = svg.getBoundingClientRect();
  zoomAt(rect.width / 2, rect.height / 2, factor);
}
document.getElementById("zoom-in").addEventListener("click", () => zoomCentre(1.25));
document.getElementById("zoom-out").addEventListener("click", () => zoomCentre(0.8));
document.getElementById("zoom-fit").addEventListener("click", () => fitView());
svg.addEventListener("wheel", e => {
  e.preventDefault();
  const rect = svg.getBoundingClientRect();
  zoomAt(e.clientX - rect.left, e.clientY - rect.top, Math.exp(-e.deltaY * 0.001));
}, {passive: false});

let mode = null, pressed = null, moved = 0, lastX = 0, lastY = 0;
svg.addEventListener("pointerdown", e => {
  const g = e.target.closest(".node");
  lastX = e.clientX; lastY = e.clientY; moved = 0;
  if (g && view) {
    mode = "node";
    pressed = Object.values(view.nodeEls).find(entry => entry.g === g);
    svg.setPointerCapture(e.pointerId);
  } else {
    mode = "pan";
    svg.classList.add("panning");
    svg.setPointerCapture(e.pointerId);
  }
});
svg.addEventListener("pointermove", e => {
  if (!mode) return;
  moved += Math.abs(e.clientX - lastX) + Math.abs(e.clientY - lastY);
  const dx = e.clientX - lastX, dy = e.clientY - lastY;
  lastX = e.clientX; lastY = e.clientY;
  if (mode === "pan") {
    tx += dx; ty += dy; apply();
  }
});
svg.addEventListener("pointerup", () => {
  if (mode === "node" && pressed && moved <= 4) selectNode(pressed.n);
  else if (mode === "pan" && moved <= 4) {
    if (selectedId || selectedEdgeId) {
      selectedId = null; selectedEdgeId = null;
      clearSelectionClasses(); setParam("node", ""); setParam("edge", "");
      showEmptyPanel(); applyVisibility();
    }
  }
  mode = null; pressed = null;
  svg.classList.remove("panning");
});

// --- filter, chips and modes ---
const filterInput = document.getElementById("filter");
const hideBox = document.getElementById("hide-nonmatch");
function haystackOf(n) {
  if (n._hay === undefined) {
    n._hay = [
      n.id, n.title, n.chapter, n.pov, n.folder,
      ...(n.members || []),
      ...(n.choices || []).flatMap(c => [c.label, c.cond, c.lock]),
      ...(n.spends || []), ...(n.sets || []), ...(n.reads || []),
      ...(n.records || []).map(r => r.message),
      ...(n.excerpts || []).flat(), ...(n.excerpt || []),
    ].filter(Boolean).join(" ").toLowerCase();
  }
  return n._hay;
}
function nodeMatches(n, q) {
  if (q && !haystackOf(n).includes(q)) return false;
  if (activeMoods.size) {
    const mood = primaryMood(n);
    if (!mood || !activeMoods.has(mood)) return false;
  }
  for (const chip of activeChips) {
    if (chip === "warn" && !n.records.length) return false;
    if (chip === "end" && !n.end) return false;
    if (chip === "unreachable" && !n.unreachable) return false;
  }
  return true;
}
const moodChipsEl = document.getElementById("mood-chips");
const moodCounts = new Map();
DATA.nodes.forEach(n => {
  const mood = primaryMood(n);
  if (mood) moodCounts.set(mood, (moodCounts.get(mood) || 0) + 1);
});
[...moodCounts.entries()]
  .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
  .forEach(([mood, count]) => {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "chip mood-chip";
    chip.dataset.mood = mood;
    chip.title = count + " node" + (count === 1 ? "" : "s") + " with dominant mood " + mood;
    chip.setAttribute("aria-pressed", "false");
    const dot = document.createElement("span");
    dot.className = "mood-dot";
    dot.style.setProperty("--mood", MOOD_COLORS[mood] || "#9aa7bd");
    chip.appendChild(dot);
    chip.appendChild(document.createTextNode(mood));
    chip.addEventListener("click", () => {
      if (activeMoods.has(mood)) activeMoods.delete(mood);
      else activeMoods.add(mood);
      chip.classList.toggle("on", activeMoods.has(mood));
      chip.setAttribute("aria-pressed", String(activeMoods.has(mood)));
      applyFilter();
    });
    moodChipsEl.appendChild(chip);
  });
if (!moodCounts.size) moodChipsEl.hidden = true;
const countsEl = document.getElementById("counts");
let baseCounts = DATA.nodes.length + " nodes, " + DATA.edges.length + " edges" +
  (DATA.badges ? ", " + DATA.badges + " warnings" : "");
function applyFilter() {
  if (!view) return;
  const q = filterInput.value.trim().toLowerCase();
  const active = q !== "" || activeChips.size > 0 || activeMoods.size > 0;
  filterActive = active;
  matchMap = {};
  let matched = 0;
  view.nodes.forEach(n => {
    matchMap[n.id] = active && nodeMatches(n, q);
    if (matchMap[n.id]) matched += 1;
  });
  applyVisibility();
  countsEl.textContent = active ? matched + " of " + view.nodes.length + " nodes match" : baseCounts;
  setParam("q", filterInput.value.trim());
  setParam("chips", [...activeChips].join(","));
  setParam("mood", [...activeMoods].sort().join(","));
}
filterInput.addEventListener("input", applyFilter);
hideBox.addEventListener("change", applyVisibility);
document.querySelectorAll(".chip[data-chip]").forEach(chip => {
  chip.addEventListener("click", () => {
    const key = chip.dataset.chip;
    if (activeChips.has(key)) activeChips.delete(key);
    else activeChips.add(key);
    chip.classList.toggle("on", activeChips.has(key));
    chip.setAttribute("aria-pressed", String(activeChips.has(key)));
    applyFilter();
  });
});
function clearFilter() {
  filterInput.value = "";
  activeChips.clear();
  activeMoods.clear();
  document.querySelectorAll(".chip[data-chip]").forEach(c => {
    c.classList.remove("on");
    c.setAttribute("aria-pressed", "false");
  });
  document.querySelectorAll(".chip[data-mood]").forEach(c => {
    c.classList.remove("on");
    c.setAttribute("aria-pressed", "false");
  });
  applyFilter();
}
document.getElementById("collapse").addEventListener("change", ev => {
  collapseMode = ev.target.value;
  setParam("collapse", collapseMode);
  renderGraph();
});
const focusBtn = document.getElementById("focus-toggle");
focusBtn.addEventListener("click", () => {
  focusMode = !focusMode;
  focusBtn.classList.toggle("on", focusMode);
  focusBtn.setAttribute("aria-pressed", String(focusMode));
  setParam("focus", focusMode ? "1" : "");
  applyVisibility();
});
const traceBtn = document.getElementById("trace-toggle");
traceBtn.addEventListener("click", () => {
  traceMode = !traceMode;
  traceBtn.classList.toggle("on", traceMode);
  traceBtn.setAttribute("aria-pressed", String(traceMode));
  setParam("trace", traceMode ? "1" : "");
  applyVisibility();
});
const diffBtn = document.getElementById("diff-toggle");
if (!diffInfo) diffBtn.hidden = true;
diffBtn.addEventListener("click", () => {
  diffMode = !diffMode;
  diffBtn.classList.toggle("on", diffMode);
  diffBtn.setAttribute("aria-pressed", String(diffMode));
  svg.classList.toggle("show-diff", diffMode);
  setParam("diff", diffMode ? "1" : "");
});
function applyDiffMode() {
  diffBtn.classList.toggle("on", diffMode);
  diffBtn.setAttribute("aria-pressed", String(diffMode));
  svg.classList.toggle("show-diff", diffMode);
}
const labelsBtn = document.getElementById("labels-toggle");
function setEdgeLabels(on) {
  edgeLabels = on;
  svg.classList.toggle("hide-edge-labels", !on);
  labelsBtn.classList.toggle("on", on);
  labelsBtn.setAttribute("aria-pressed", String(on));
  setParam("labels", on ? "" : "0");
}
labelsBtn.addEventListener("click", () => setEdgeLabels(!edgeLabels));

// --- jump-to picker ---
const jumpInput = document.getElementById("jump");
const jumpList = document.getElementById("jump-list");
DATA.nodes.forEach(n => {
  const o = document.createElement("option");
  o.value = n.id;
  o.label = [n.title, n.chapter].filter(Boolean).join(" · ");
  jumpList.appendChild(o);
});
function jumpTo() {
  if (!view) return;
  const q = jumpInput.value.trim().toLowerCase();
  if (!q) return;
  const n = view.nodes.find(x => x.id.toLowerCase() === q)
    || view.nodes.find(x => x.id.toLowerCase().includes(q))
    || view.nodes.find(x => [x.title, x.chapter].filter(Boolean).join(" ").toLowerCase().includes(q));
  if (!n) return;
  jumpInput.value = n.id;
  centreOnNode(n);
  selectNode(n);
  if (view.nodeEls[n.id]) view.nodeEls[n.id].g.focus({ preventScroll: true });
}
jumpInput.addEventListener("change", jumpTo);
jumpInput.addEventListener("keydown", e => {
  if (e.key === "Enter") { e.preventDefault(); jumpTo(); }
});

// --- keyboard shortcuts ---
window.addEventListener("keydown", e => {
  const tag = (e.target.tagName || "").toLowerCase();
  if (tag === "input" || tag === "textarea" || tag === "select") {
    if (e.key === "Escape" && e.target === filterInput) {
      clearFilter();
      filterInput.blur();
    }
    return;
  }
  if (e.key === "+" || e.key === "=") zoomCentre(1.25);
  else if (e.key === "-") zoomCentre(0.8);
  else if (e.key === "f" || e.key === "0") fitView();
  else if (e.key === "l" || e.key === "L") setEdgeLabels(!edgeLabels);
  else if (e.key === "/") { e.preventDefault(); filterInput.focus(); }
  else if (e.key === "Escape") {
    if (filterInput.value.trim() || activeChips.size || activeMoods.size) clearFilter();
    else selectNode(null);
  } else if (e.key.startsWith("Arrow")) {
    e.preventDefault();
    const step = e.shiftKey ? 180 : 70;
    if (e.key === "ArrowLeft") tx += step;
    else if (e.key === "ArrowRight") tx -= step;
    else if (e.key === "ArrowUp") ty += step;
    else if (e.key === "ArrowDown") ty -= step;
    apply();
  }
});

// --- theme toggle (shared key with the report page) ---
const root = document.documentElement;
const themeBtn = document.getElementById("theme-toggle");
function syncThemeBtn() {
  themeBtn.textContent = root.dataset.theme === "light" ? "Dark" : "Light";
}
themeBtn.addEventListener("click", () => {
  const next = root.dataset.theme === "light" ? "dark" : "light";
  root.dataset.theme = next;
  try { localStorage.setItem("vn-tools-theme", next); } catch (e) {}
  syncThemeBtn();
});
syncThemeBtn();

// --- deep links and boot ---
const params = new URLSearchParams(location.search);
collapseMode = params.get("collapse") || "";
document.getElementById("collapse").value = collapseMode;
if (!["", "chapter", "folder", "choices"].includes(collapseMode)) {
  collapseMode = "";
  document.getElementById("collapse").value = "";
}
focusMode = params.get("focus") === "1";
traceMode = params.get("trace") === "1";
diffMode = params.get("diff") === "1" && !!diffInfo;
const labelsParam = params.get("labels");
edgeLabels = labelsParam !== "0" && labelsParam !== "off";
refreshModeButtons();
function refreshModeButtons() {
  focusBtn.classList.toggle("on", focusMode);
  focusBtn.setAttribute("aria-pressed", String(focusMode));
  traceBtn.classList.toggle("on", traceMode);
  traceBtn.setAttribute("aria-pressed", String(traceMode));
  applyDiffMode();
  svg.classList.toggle("hide-edge-labels", !edgeLabels);
  labelsBtn.classList.toggle("on", edgeLabels);
  labelsBtn.setAttribute("aria-pressed", String(edgeLabels));
}
const initialQ = params.get("q");
if (initialQ) filterInput.value = initialQ;
const initialChips = (params.get("chips") || "").split(",").filter(Boolean);
initialChips.forEach(key => {
  if (!["warn", "end", "unreachable"].includes(key)) return;
  activeChips.add(key);
  const chip = document.querySelector('.chip[data-chip="' + key + '"]');
  if (chip) { chip.classList.add("on"); chip.setAttribute("aria-pressed", "true"); }
});
const initialMoods = (params.get("mood") || "").split(",").filter(Boolean);
initialMoods.forEach(mood => {
  const chip = document.querySelector('.chip[data-mood="' + mood + '"]');
  if (!chip) return;
  activeMoods.add(mood);
  chip.classList.add("on");
  chip.setAttribute("aria-pressed", "true");
});
countsEl.textContent = baseCounts;
renderGraph();
if (initialQ || activeChips.size || activeMoods.size) applyFilter();
const wanted = params.get("node");
if (wanted) {
  const n = findViewNode(wanted);
  if (n) { centreOnNode(n); selectNode(n, n.group ? wanted : undefined); }
}
const wantedEdge = params.get("edge");
if (wantedEdge) {
  const edge = findViewEdge(wantedEdge);
  if (edge) selectEdge(edge);
}
fitView();
window.addEventListener("storage", ev => {
  if (ev.key !== SELECTED_NODE_KEY) return;
  const id = ev.newValue || "";
  if (!id) {
    if (selectedId || selectedEdgeId) selectNode(null);
    return;
  }
  if (selectedId === id) return;
  const n = findViewNode(id);
  if (n) { centreOnNode(n); selectNode(n, n.group ? id : undefined); }
});

</script>
</body>
</html>
"""


def write_graph_html(
    parts: dict[str, NodeIR],
    records: list[dict[str, Any]],
    changes: dict[str, Any] | None = None,
) -> Path:
    """graph.html: the dot graph as a self-contained interactive page (4.2)

    Records come from the same mapping `--diagnostics` serialises, so a
    badge on a node and an editor's underline are the same hit.
    """
    from .emit import _merged_config_for_baselines, node_title

    edges = _graph_edges(parts)
    badges = _record_nodes(parts, records)
    unreachable_ids = {node.pathname for node in unreachable_nodes(parts)}
    usage = _state_usage(parts)

    nodes: list[dict[str, Any]] = []
    for name, node in sorted(parts.items()):
        excerpts = [
            [f"{line_no}: {text}" for line_no, text in variant.src[:20]]
            for variant in node.variants
        ]
        excerpt = excerpts[0] if excerpts else []
        choices_payload = []
        for variant in node.variants:
            for choice in all_choices(variant):
                if not choice.label:
                    continue
                choices_payload.append(
                    {
                        "label": choice.label,
                        "to": choice.target,
                        "cond": _cond_source(choice.cond)
                        if getattr(choice, "cond", None)
                        else "",
                        "lock": getattr(choice, "lock", None) or "",
                        "effects": choice.effects or [],
                    }
                )
        folder = str(node.filepath.parent)
        nodes.append(
            {
                "id": name,
                "file": str(node.filepath),
                "folder": folder,
                "line": node.line,
                "start": node.is_start,
                "end": node.is_end,
                "title": node_title(node),
                "chapter": node.chapter,
                "graphRow": node.graph_row,
                "graphOrder": node.graph_order,
                "pov": node.variants[0].pov if node.variants else None,
                "choices": choices_payload,
                "spends": usage[name]["spends"],
                "sets": usage[name]["sets"],
                "reads": usage[name]["reads"],
                "moodAvg": usage[name].get("moodAvg", {}),
                "moodTop": usage[name].get("moodTop"),
                "unreachable": name in unreachable_ids,
                "excerpt": excerpt,
                "excerpts": excerpts,
                "records": badges.get(name, []),
                "play": _launch_token(name),
            }
        )
    # the synthetic pop target, and stubs for links no part answers to
    ids = {node["id"] for node in nodes}
    ids.add(RETURN_NODE)
    for source, target, _, _ in edges:
        for missing in (source, target):
            if missing not in ids:
                ids.add(missing)
                nodes.append(
                    {
                        "id": missing,
                        "file": "",
                        "folder": "",
                        "line": 0,
                        "start": False,
                        "end": False,
                        "missing": True,
                        "unreachable": False,
                        "excerpt": ["linked but not found in the story"],
                        "excerpts": [],
                        "records": badges.get(missing, []),
                    }
                )
    if any(style == "return" for _, _, _, style in edges):
        nodes.append(
            {
                "id": RETURN_NODE,
                "file": "",
                "folder": "",
                "line": 0,
                "start": False,
                "end": False,
                "return": True,
                "title": "return to caller",
                "chapter": "",
                "pov": "",
                "choices": [],
                "spends": [],
                "sets": [],
                "reads": [],
                "unreachable": False,
                "excerpt": [
                    "synthetic node: the return choice pops back to the caller"
                ],
                "excerpts": [],
                "records": badges.get(RETURN_NODE, []),
            }
        )
    if changes:
        for removed_id in changes.get("removed", []):
            nodes.append(
                {
                    "id": removed_id,
                    "file": "",
                    "folder": "",
                    "line": 0,
                    "start": False,
                    "end": False,
                    "removed": True,
                    "title": "removed since last build",
                    "chapter": "",
                    "pov": "",
                    "choices": [],
                    "spends": [],
                    "sets": [],
                    "reads": [],
                    "unreachable": False,
                    "excerpt": ["this node existed in the previous build"],
                    "excerpts": [],
                    "records": [],
                }
            )

    payload = {
        "nodes": nodes,
        "edges": [
            {
                "id": f"e{index}",
                "from": source,
                "to": target,
                "label": label,
                "style": style,
            }
            for index, (source, target, label, style) in enumerate(edges)
        ],
        "badges": sum(len(hit) for hit in badges.values()),
        "hintWords": (_merged_config_for_baselines().get("hintWords") or {}),
        "diff": changes,
    }
    # `<` never survives into the script (a stray </script> in prose must
    # not end the page early); `};` is split so scripts that find the inline
    # data with a non-greedy regex still match the whole object
    encoded = dumps(payload).replace("<", "\\u003c").replace("};", "}\\u003b")
    document = GRAPH_TEMPLATE.replace("__DATA__", encoded).replace(
        "__GENERATED__", time.strftime("%Y-%m-%d %H:%M:%S")
    )
    graph_path = OUT_DIR / "graph.html"
    graph_path.write_text(document)
    return graph_path


REPORT_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>vn-template story report</title>
<script>
// theme: dark by default, shared with the graph page
(function () {
  try {
    var t = localStorage.getItem("vn-tools-theme");
    if (t === "light" || t === "dark") document.documentElement.dataset.theme = t;
  } catch (e) {}
})();
</script>
<style>
  :root {
    color-scheme: dark;
    --bg: #0f1117; --bg-2: #131722; --panel: #151925; --panel-2: #1b2131;
    --card: #141824;
    --border: #2a3145; --border-soft: #20263a;
    --fg: #e6e9f2; --fg-2: #bfc7dc; --muted: #8b94a9;
    --accent: #b7a6ff; --accent-soft: rgba(183, 166, 255, .16);
    --ok: #3fb68b; --bad: #e5534b; --warn: #d29922; --info: #6f8cff;
    --row-even: #171b28; --row-hover: #1f2536;
  }
  html[data-theme="light"] {
    color-scheme: light;
    --bg: #f7f8fa; --bg-2: #eef1f6; --panel: #ffffff; --panel-2: #f0f3f8;
    --card: #ffffff;
    --border: #d3d9e4; --border-soft: #e4e8f0;
    --fg: #1c2733; --fg-2: #3a4a5e; --muted: #637083;
    --accent: #5a45c2; --accent-soft: rgba(90, 69, 194, .10);
    --ok: #27803a; --bad: #c0392b; --warn: #a86400; --info: #2563eb;
    --row-even: #ffffff; --row-hover: #eef2f8;
  }
  * { box-sizing: border-box; }
  html { scroll-behavior: smooth; }
  @media (prefers-reduced-motion: reduce) { html { scroll-behavior: auto; } }
  body { font: 15px/1.55 system-ui, -apple-system, "Segoe UI", sans-serif;
         margin: 0 auto; max-width: 78rem; padding: 0 1.2rem 3rem;
         color: var(--fg); background: var(--bg); }
  ::selection { background: var(--accent); color: #fff; }
  :focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .masthead { display: flex; align-items: center; justify-content: space-between;
              gap: .8rem; flex-wrap: wrap; padding: 1.5rem 0 .8rem; }
  .masthead h1 { font-size: 1.7rem; letter-spacing: .01em; margin: 0; }
  .masthead .meta { margin: .2rem 0 0; }
  .mast-actions { display: flex; align-items: center; gap: .5rem; flex-wrap: wrap; }
  .btn-link { display: inline-block; padding: .32rem .7rem; border: 1px solid var(--border);
              border-radius: 6px; background: var(--panel-2); color: var(--fg-2);
              font-size: 13px; text-decoration: none; }
  .btn-link:hover { border-color: var(--accent); color: var(--fg); text-decoration: none; }
  .topbar-shell { position: sticky; top: 0; z-index: 5; margin: 0 -1.2rem;
                  padding: .5rem 1.2rem .45rem; border-bottom: 1px solid var(--border);
                  background: var(--bg);
                  background: color-mix(in srgb, var(--bg) 94%, transparent);
                  backdrop-filter: blur(8px); }
  .report-tools { display: flex; gap: .5rem; align-items: center; flex-wrap: wrap; }
  .report-tools input { padding: .42rem .7rem; border: 1px solid var(--border); border-radius: 6px;
                        background: var(--bg-2); color: var(--fg); font: inherit;
                        font-size: 14px; min-width: 16rem; }
  .report-tools input::placeholder { color: var(--muted); }
  .report-tools button, .mast-actions button { padding: .4rem .75rem; border: 1px solid var(--border);
                        border-radius: 6px; background: var(--panel-2); color: var(--fg-2);
                        cursor: pointer; font: inherit; font-size: 13px; }
  .report-tools button:hover, .mast-actions button:hover { border-color: var(--accent); color: var(--fg); }
  .report-tools button[aria-pressed="true"] { border-color: var(--accent); color: var(--accent);
                                              background: var(--accent-soft); }
  .report-tools .hint { margin-left: auto; font-size: 12.5px; }
  #filter-count { font-size: 12.5px; color: var(--accent); }
  .report-nav { display: flex; flex-wrap: wrap; gap: .15rem .4rem; margin-top: .4rem;
                padding-top: .35rem; border-top: 1px solid var(--border-soft);
                font-size: 12.5px; max-height: 4.5rem; overflow-y: auto; }
  .report-nav a { color: var(--fg-2); text-decoration: none; padding: .12rem .4rem;
                  border-radius: 4px; white-space: nowrap; }
  .report-nav a:hover { background: var(--panel-2); color: var(--fg); }
  .report-nav a.active { color: var(--accent); background: var(--accent-soft); }
  h2 { margin-top: 2.4rem; border-bottom: 1px solid var(--border); padding-bottom: .35rem;
       font-size: 1.2rem; color: var(--fg); scroll-margin-top: 8.5rem;
       display: flex; align-items: center; gap: .4rem; }
  h3 { color: var(--fg-2); margin-top: 1.4rem; font-size: .98rem; }
  a { color: var(--accent); }
  .anchor { color: var(--muted); text-decoration: none; font-size: .8em; opacity: 0;
            padding: 0 .15rem; border-radius: 3px; }
  h2:hover .anchor, .anchor:focus-visible, .findings li:hover .anchor { opacity: 1; }
  .anchor:hover { color: var(--accent); }
  .node-link { text-decoration: none; border-bottom: 1px dotted var(--accent); }
  .node-link:hover { border-bottom-style: solid; }
  .node-link.cross-hit { background: var(--accent-soft); color: var(--fg);
    border-bottom-style: solid; border-radius: 3px; }
  .verdict { font-size: 15px; font-weight: 600; color: var(--fg);
             background: linear-gradient(90deg, var(--panel-2), var(--card));
             border: 1px solid var(--border); border-left: 4px solid var(--accent);
             border-radius: 8px; padding: .8rem 1rem; }
  .table-wrap { border: 1px solid var(--border); border-radius: 8px; overflow: auto;
                max-height: 75vh; margin: .6rem 0 1.2rem; background: var(--card); }
  table { border-collapse: collapse; width: 100%; font-size: 13.5px; }
  th, td { border-bottom: 1px solid var(--border-soft); padding: .45rem .7rem;
           text-align: left; vertical-align: top; }
  th { position: sticky; top: 0; z-index: 1; background: var(--panel-2);
       color: var(--muted); text-transform: uppercase; font-size: 11px;
       letter-spacing: .08em; white-space: nowrap; }
  tbody tr:nth-child(even) { background: var(--row-even); }
  tbody tr:hover { background: var(--row-hover); }
  .muted { color: var(--muted); font-style: italic; }
  .statcards { display: flex; gap: .7rem; flex-wrap: wrap; margin: .8rem 0 1.2rem; }
  .statcard { background: var(--card); border: 1px solid var(--border); border-radius: 8px;
              padding: .7rem 1rem; min-width: 9rem; }
  .statcard b { display: block; font-size: 1.5rem; color: var(--accent); line-height: 1.2; }
  .statcard span { color: var(--muted); font-size: .78rem; text-transform: uppercase;
                   letter-spacing: .06em; }
  .dist-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(18rem, 1fr));
               gap: .8rem; margin: .8rem 0 1.2rem; }
  .dist-card { background: var(--card); border: 1px solid var(--border); border-radius: 8px;
               padding: .8rem 1rem; }
  .dist-card h3 { margin: 0 0 .55rem; font-size: 11.5px; text-transform: uppercase;
                  letter-spacing: .07em; color: var(--muted); }
  .stackbar { display: flex; height: 1.1rem; border-radius: 99px; overflow: hidden;
              background: var(--panel-2); border: 1px solid var(--border-soft); }
  .stackbar i { display: block; height: 100%; min-width: 2px; }
  .dist-legend { display: flex; flex-wrap: wrap; gap: .25rem .8rem; font-size: 12.5px;
                 margin-top: .5rem; color: var(--fg-2); }
  .dist-legend b { display: inline-block; width: .65rem; height: .65rem; border-radius: 2px;
                   margin-right: .35rem; }
  .minibar { display: flex; align-items: center; gap: .5rem; margin: .22rem 0;
             font-size: 12.5px; }
  .minibar-label { width: 4.5rem; text-align: right; color: var(--muted);
                   font-variant-numeric: tabular-nums; }
  .minibar-track { flex: 1; height: .5rem; background: var(--panel-2);
                   border-radius: 99px; overflow: hidden; }
  .minibar-track i { display: block; height: 100%; background: var(--accent);
                     border-radius: 99px; }
  .minibar-val { width: 5.5rem; color: var(--fg-2); font-variant-numeric: tabular-nums; }
  .findings { list-style: none; padding: 0; margin: .6rem 0 1.2rem; }
  .findings li { margin: .45rem 0; padding: .55rem .9rem; border-radius: 6px;
                 border-left: 4px solid var(--border); background: var(--card); font-size: 14px; }
  .findings li.f-bad { border-left-color: var(--bad); background: color-mix(in srgb, var(--bad) 12%, var(--card)); }
  .findings li.f-warn { border-left-color: var(--warn); background: color-mix(in srgb, var(--warn) 12%, var(--card)); }
  .findings li.f-ok { border-left-color: var(--ok); background: color-mix(in srgb, var(--ok) 12%, var(--card)); }
  .sharebar { position: relative; display: inline-block; width: 5.5rem; height: .5rem;
              background: var(--border); border-radius: 99px; vertical-align: middle;
              margin: 0 .35rem; }
  .sharebar i { position: absolute; left: 0; top: 0; bottom: 0; background: var(--accent);
                border-radius: 99px; }
  .rangebar { position: relative; display: inline-block; width: 8.5rem; height: .55rem;
              background: var(--border); border-radius: 99px; vertical-align: middle;
              margin: 0 .3rem; }
  .rangebar i { position: absolute; top: 0; bottom: 0; background: var(--ok); border-radius: 99px; }
  .rangebar::after { content: ""; position: absolute; left: 50%; top: -2px; bottom: -2px;
                     width: 1px; background: var(--muted); }
  .axisline { white-space: nowrap; font-size: 12.5px; color: var(--fg-2); }
  .nodecard { background: var(--card); border: 1px solid var(--border); border-radius: 8px;
              margin: .7rem 0; padding: .55rem .9rem; scroll-margin-top: 8.5rem; }
  .nodecard summary { cursor: pointer; color: var(--fg-2); }
  .nodecard summary:hover { color: var(--fg); }
  .nodecard[open] { border-color: var(--border); }
  .entity { margin: .7rem 0; padding-top: .6rem; border-top: 1px solid var(--border-soft); }
  .entity-head { font-weight: 600; color: var(--fg-2); margin-bottom: .35rem; }
  .shareline { display: flex; align-items: center; gap: .45rem; margin: .22rem 0; }
  .share-name { min-width: 10rem; }
  .static-line { display: none; margin: .6rem 0 0; padding: .45rem .6rem; border-radius: 6px;
                 background: var(--panel-2); color: var(--muted); font-size: 12.5px; }
  .static-tag { text-transform: uppercase; font-size: 10.5px; letter-spacing: .07em;
                color: var(--fg-2); margin-right: .35rem; }
  body.show-static .static-line,
  .nodecard.all-static .static-line,
  .nodecard.filter-hit .static-line { display: block; }
  .filter-hidden { display: none !important; }
  th[data-sortable] { cursor: pointer; user-select: none; }
  th[data-sortable]:hover { color: var(--fg); }
  th[data-dir="asc"]::after { content: " \25B2"; color: var(--accent); }
  th[data-dir="desc"]::after { content: " \25BC"; color: var(--accent); }
  body.ratio-mode .raw-count { display: none; }
  body:not(.ratio-mode) .ratio-only { display: none; }
  tr.row-bad { background: color-mix(in srgb, var(--bad) 12%, var(--card)) !important; }
  tr.row-good { background: color-mix(in srgb, var(--ok) 12%, var(--card)) !important; }
  .target-hit { outline: 2px solid var(--accent); outline-offset: 2px;
                background: var(--accent-soft); }
  footer { margin-top: 3rem; color: var(--muted); font-size: 13px;
           border-top: 1px solid var(--border); padding-top: .8rem; }
  .check { display: inline-flex; align-items: center; gap: .35rem; color: var(--fg-2);
           font-size: 13px; cursor: pointer; }
  .launch-links { display: inline-flex; gap: .35rem; flex-wrap: wrap; }
  .launch { color: var(--accent); white-space: nowrap; }
  #reader { position: fixed; right: 1rem; top: 7.5rem; bottom: 1rem; width: 34rem;
            max-width: 46vw; z-index: 20; border: 1px solid var(--border);
            border-radius: 8px; background: var(--panel); display: flex;
            flex-direction: column; box-shadow: 0 8px 30px rgba(0,0,0,.35); }
  #reader[hidden] { display: none; }
  #reader .reader-head { display: flex; align-items: center; gap: .5rem; padding: .5rem .7rem;
                         border-bottom: 1px solid var(--border); font-size: 12.5px; }
  #reader iframe { flex: 1 1 auto; width: 100%; border: 0; background: #111; border-radius: 0 0 8px 8px; }
  @media print {
    html, html[data-theme], html[data-theme="light"] {
      color-scheme: light; --bg: #fff; --panel: #fff; --panel-2: #f3f4f6;
      --card: #fff; --border: #bbb; --border-soft: #ddd; --fg: #111;
      --fg-2: #333; --muted: #555; --accent: #4b3bb0; --row-even: #fff;
      --row-hover: #fff;
    }
    body { max-width: none; padding: 0; background: #fff; color: #111; }
    .topbar-shell, .mast-actions, #report-nav { display: none !important; }
    .table-wrap { max-height: none; overflow: visible; border-color: #bbb; }
    th { position: static; }
    a { color: inherit; text-decoration: none; }
    .report-section { break-inside: avoid; }
    .anchor { display: none; }
  }
</style>
</head>
<body>
<header class="masthead">
  <div>
    <h1>Story report</h1>
    <p class="muted meta">generated __GENERATED__ &middot; __META__</p>
  </div>
  <div class="mast-actions">
    <a class="btn-link" href="graph.html">Story graph &rarr;</a>
    <button id="theme-toggle" type="button">Light</button>
  </div>
</header>
<div class="topbar-shell">
  <div class="report-tools" role="search">
    <input id="report-filter" type="search" placeholder="Filter report&hellip;" autocomplete="off" aria-label="Filter report">
    <span id="filter-count" aria-live="polite"></span>
    <button id="ratio-toggle" type="button" aria-pressed="false">Show ratios instead of counts</button>
    <button id="static-toggle" type="button" aria-pressed="false">Show static states</button>
    <label class="check"><input id="dock-reader" type="checkbox"> dock player</label>
    <span class="muted hint">click a column heading to sort &middot; / to search</span>
  </div>
  <nav class="report-nav" id="report-nav" aria-label="Report sections"></nav>
</div>
<main id="report-main">
__BODY__
</main>
<aside id="reader" aria-label="Docked player" hidden>
  <div class="reader-head"><b id="reader-title">Player</b><span class="spacer"></span>
    <button type="button" id="reader-close" aria-label="Close player">close</button></div>
  <iframe id="reader-frame" title="Docked story player"></iframe>
</aside>
<footer>vn-template compiler - design 4.2 / 4.40</footer>
<script>
(function () {
  "use strict";
  const params = new URLSearchParams(location.search);
  const root = document.documentElement;
  const main = document.getElementById("report-main");
  const filter = document.getElementById("report-filter");
  const filterCount = document.getElementById("filter-count");

  // group each h2 with everything up to the next h2
  main.querySelectorAll("h2").forEach(h => {
    const slug = h.textContent.trim().toLowerCase()
      .replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
    h.id = slug;
    const section = document.createElement("section");
    section.className = "report-section";
    section.dataset.section = slug;
    h.parentNode.insertBefore(section, h);
    section.appendChild(h);
    let next = section.nextSibling;
    while (next && !(next.nodeType === 1 && next.tagName === "H2")) {
      const after = next.nextSibling;
      section.appendChild(next);
      next = after;
    }
  });
  const sections = [...main.querySelectorAll(".report-section")];

  // contents nav + section anchor links
  const nav = document.getElementById("report-nav");
  const navLinks = new Map();
  main.querySelectorAll("h2").forEach(h => {
    const text = h.textContent.trim();
    h.dataset.title = text;
    const a = document.createElement("a");
    a.href = "#" + h.id;
    a.textContent = text;
    nav.appendChild(a);
    navLinks.set(h.id, a);
    const anchor = document.createElement("a");
    anchor.className = "anchor";
    anchor.href = "#" + h.id;
    anchor.textContent = "#";
    anchor.setAttribute("aria-label", "Link to section: " + text);
    h.appendChild(anchor);
  });
  if ("IntersectionObserver" in window) {
    const seen = new Map();
    const io = new IntersectionObserver(entries => {
      entries.forEach(e => seen.set(e.target.dataset.section, e.isIntersecting));
      const visible = sections.filter(s => seen.get(s.dataset.section));
      navLinks.forEach((a, id) => a.classList.toggle("active", visible.length > 0 && visible[0].dataset.section === id));
    }, { rootMargin: "-130px 0px -65% 0px", threshold: 0 });
    sections.forEach(s => io.observe(s));
  }

  main.querySelectorAll("tbody tr").forEach(tr => {
    const first = (tr.cells[0] && tr.cells[0].textContent || "").trim();
    if (first.startsWith("stuck:") || first.includes("dead end")) tr.classList.add("row-bad");
  });

  // filter: tables, findings, statcards and node cards; hide empty sections
  const filterSelector = "tbody tr, .findings li, details.nodecard, .statcard";
  const allItems = [...main.querySelectorAll(filterSelector)];
  function itemText(el) {
    return (el.dataset.search || el.textContent || "").toLowerCase();
  }
  function syncFilterUrl() {
    const url = new URL(location.href);
    const val = filter.value.trim();
    if (val) url.searchParams.set("q", val);
    else url.searchParams.delete("q");
    history.replaceState(null, "", url);
  }
  function applyFilter() {
    const q = filter.value.trim().toLowerCase();
    sections.forEach(sec => {
      const heading = sec.querySelector("h2");
      const headingText = heading ? (heading.dataset.title || heading.textContent) : "";
      const headingMatch = !!q && headingText.toLowerCase().includes(q);
      let any = false;
      sec.querySelectorAll(filterSelector).forEach(el => {
        const show = !q || headingMatch || itemText(el).includes(q);
        el.classList.toggle("filter-hidden", !show);
        if (show) {
          any = true;
          if (q && el.matches("details.nodecard")) {
            el.classList.add("filter-hit");
            if (!el.open) { el.dataset.autoOpen = "1"; el.open = true; }
          }
        } else if (el.matches("details.nodecard")) {
          el.classList.remove("filter-hit");
        }
      });
      const showSec = !q || headingMatch || any;
      sec.classList.toggle("filter-hidden", !showSec);
      sec.querySelectorAll(".table-wrap").forEach(wrap => {
        const rows = [...wrap.querySelectorAll("tbody tr")];
        const hasVisible = rows.some(r => !r.classList.contains("filter-hidden"));
        wrap.classList.toggle("filter-hidden", !!q && !headingMatch && rows.length > 0 && !hasVisible);
      });
    });
    if (!q) {
      main.querySelectorAll("details.nodecard[data-auto-open]").forEach(el => {
        el.open = false;
        delete el.dataset.autoOpen;
        el.classList.remove("filter-hit");
      });
    }
    let hidden = 0;
    allItems.forEach(el => {
      if (el.classList.contains("filter-hidden") || el.closest(".report-section.filter-hidden")) hidden += 1;
    });
    filterCount.textContent = q ? hidden + " hidden" : "";
    syncFilterUrl();
  }
  filter.addEventListener("input", applyFilter);

  // count <-> ratio display, remembered
  const ratioBtn = document.getElementById("ratio-toggle");
  function setRatio(on) {
    document.body.classList.toggle("ratio-mode", on);
    ratioBtn.setAttribute("aria-pressed", String(on));
    ratioBtn.textContent = on ? "Showing ratios \u00b7 click for counts" : "Show ratios instead of counts";
  }
  let savedRatio = false;
  try { savedRatio = localStorage.getItem("vn-tools-report-ratio") === "1"; } catch (e) {}
  setRatio(savedRatio);
  ratioBtn.addEventListener("click", () => {
    const on = !document.body.classList.contains("ratio-mode");
    setRatio(on);
    try { localStorage.setItem("vn-tools-report-ratio", on ? "1" : "0"); } catch (e) {}
  });

  // static states toggle
  const staticBtn = document.getElementById("static-toggle");
  const staticCount = main.querySelectorAll(".static-line").length;
  function setStatic(on) {
    document.body.classList.toggle("show-static", on);
    staticBtn.setAttribute("aria-pressed", String(on));
    staticBtn.textContent = (on ? "Hide" : "Show") + " static states (" + staticCount + ")";
  }
  if (staticCount === 0) {
    staticBtn.hidden = true;
  } else {
    let savedStatic = false;
    try { savedStatic = localStorage.getItem("vn-tools-report-static") === "1"; } catch (e) {}
    setStatic(savedStatic);
    staticBtn.addEventListener("click", () => {
      const on = !document.body.classList.contains("show-static");
      setStatic(on);
      try { localStorage.setItem("vn-tools-report-static", on ? "1" : "0"); } catch (e) {}
    });
  }

  // sortable column headers (numeric-aware), skipped on single-row tables
  function sortTable(th) {
    const table = th.closest("table");
    const tbody = table.tBodies[0];
    if (!tbody || tbody.rows.length < 2) return;
    const idx = th.cellIndex;
    const dir = th.dataset.dir === "asc" ? "desc" : "asc";
    table.querySelectorAll("thead th").forEach(o => {
      if (o !== th) { delete o.dataset.dir; o.setAttribute("aria-sort", "none"); }
    });
    th.dataset.dir = dir;
    th.setAttribute("aria-sort", dir === "asc" ? "ascending" : "descending");
    const num = s => {
      const m = s.replace(/,/g, "").match(/-?\d+(\.\d+)?/);
      return m ? parseFloat(m[0]) : NaN;
    };
    const rows = [...tbody.rows];
    rows.sort((a, b) => {
      const av = a.cells[idx] ? a.cells[idx].textContent : "";
      const bv = b.cells[idx] ? b.cells[idx].textContent : "";
      const an = num(av), bn = num(bv);
      const cmp = !isNaN(an) && !isNaN(bn) ? an - bn
        : av.localeCompare(bv, undefined, { numeric: true });
      return dir === "asc" ? cmp : -cmp;
    });
    rows.forEach(r => tbody.appendChild(r));
  }
  main.querySelectorAll("table").forEach(table => {
    const rows = table.tBodies[0] ? table.tBodies[0].rows.length : 0;
    if (rows < 2) return;
    table.querySelectorAll("thead th").forEach(th => {
      th.dataset.sortable = "1";
      th.title = "click to sort";
      th.tabIndex = 0;
      th.setAttribute("role", "button");
      th.setAttribute("aria-sort", "none");
      th.addEventListener("click", () => sortTable(th));
      th.addEventListener("keydown", e => {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); sortTable(th); }
      });
    });
  });

  // theme toggle (shared key with the graph page)
  const themeBtn = document.getElementById("theme-toggle");
  function syncTheme() {
    themeBtn.textContent = root.dataset.theme === "light" ? "Dark" : "Light";
  }
  themeBtn.addEventListener("click", () => {
    const next = root.dataset.theme === "light" ? "dark" : "light";
    root.dataset.theme = next;
    try { localStorage.setItem("vn-tools-theme", next); } catch (e) {}
    syncTheme();
  });
  syncTheme();

  // print: open every details first, restore afterwards
  let closedForPrint = [];
  window.addEventListener("beforeprint", () => {
    closedForPrint = [...document.querySelectorAll("details:not([open])")];
    closedForPrint.forEach(d => { d.open = true; });
  });
  window.addEventListener("afterprint", () => {
    closedForPrint.forEach(d => { d.open = false; });
    closedForPrint = [];
  });

  // cross-highlight a selected graph node across every report row and link
  let crossTargets = [];
  function clearNodeHighlight() {
    crossTargets.forEach(el => el.classList.remove("target-hit", "cross-hit"));
    crossTargets = [];
  }
  function highlightNode(id, opts) {
    clearNodeHighlight();
    if (!id) return;
    const refs = [...document.querySelectorAll("[data-node]")]
      .filter(el => el.dataset.node === id);
    const boxes = new Set();
    refs.forEach(el => {
      if (el.matches("a.node-link")) {
        el.classList.add("cross-hit");
        crossTargets.push(el);
      }
      const box = el.closest("tr, details.nodecard, .findings li, .statcard, .entity, li") || el;
      if (box) boxes.add(box);
    });
    boxes.forEach(box => {
      box.classList.add("target-hit");
      box.classList.remove("filter-hidden");
      crossTargets.push(box);
      if (box.tagName === "DETAILS") box.open = true;
      const sec = box.closest(".report-section");
      if (sec) sec.classList.remove("filter-hidden");
      const wrap = box.closest(".table-wrap");
      if (wrap) wrap.classList.remove("filter-hidden");
    });
    if (opts && opts.scroll && boxes.size) {
      const first = [...boxes].find(box => !box.closest(".report-section.filter-hidden")) || [...boxes][0];
      if (first) first.scrollIntoView({ block: "center" });
    }
  }
  const NODE_SYNC_KEY = "vn-tools-selected-node";
  function focusNode() {
    const wanted = params.get("node");
    if (wanted) highlightNode(wanted, {scroll: true});
  }
  main.addEventListener("click", ev => {
    const a = ev.target.closest && ev.target.closest("a.node-link[data-node]");
    if (!a) return;
    highlightNode(a.dataset.node, {scroll: false});
    try { localStorage.setItem(NODE_SYNC_KEY, a.dataset.node); } catch (e) {}
  });
  window.addEventListener("storage", ev => {
    if (ev.key !== NODE_SYNC_KEY) return;
    highlightNode(ev.newValue || "", {scroll: false});
  });

  // keyboard: "/" focuses the filter, Escape clears it
  window.addEventListener("keydown", e => {
    const tag = (e.target.tagName || "").toLowerCase();
    if (tag === "input" || tag === "textarea" || tag === "select") {
      if (e.key === "Escape" && e.target === filter) {
        filter.value = "";
        applyFilter();
        filter.blur();
      }
      return;
    }
    if (e.key === "/") { e.preventDefault(); filter.focus(); }
  });

  // docked launch links (4.40): new tabs by default, an embed=1 drawer on request
  const dockBox = document.getElementById("dock-reader");
  const reader = document.getElementById("reader");
  const readerFrame = document.getElementById("reader-frame");
  const readerTitle = document.getElementById("reader-title");
  function closeReader() {
    reader.hidden = true;
    readerFrame.src = "about:blank";
  }
  document.getElementById("reader-close").addEventListener("click", closeReader);
  main.addEventListener("click", ev => {
    const a = ev.target.closest && ev.target.closest("a.launch, a[data-launch]");
    if (!a || !dockBox || !dockBox.checked) return;
    const href = a.getAttribute("href") || "";
    if (!href.includes("index.html?")) return;
    ev.preventDefault();
    readerTitle.textContent = a.dataset.launch === "debug" ? "Debug reader" : "Player";
    readerFrame.src = href + (href.includes("embed=1") ? "" : "&embed=1");
    reader.hidden = false;
  });

  const initialQ = params.get("q");
  if (initialQ) {
    filter.value = initialQ;
    applyFilter();
  }
  focusNode();
})();
</script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# --report: report.html (design 4.2)
# ---------------------------------------------------------------------------


def _visible_line(line: str) -> str:
    stripped = line
    for regex in STRIPPABLE_MARKERS:
        stripped = regex.sub("", stripped)
    return stripped.strip()


def _node_words(node: NodeIR) -> int:
    """prose words in every variant, markers stripped"""
    return sum(
        len(_visible_line(line).split())
        for variant in node.variants
        for _, line in variant.src
    )


def _asset_refs(parts: dict[str, NodeIR]) -> dict[str, dict[Path, int]]:
    """node id -> {asset path: bytes}: images/music frontmatter + /sfx markers"""
    refs: dict[str, dict[Path, int]] = {}
    for node_id, node in parts.items():
        assets: dict[Path, int] = {}
        for variant in node.variants:
            for key, sub in (("image", "images"), ("music", "audio")):
                value = getattr(variant, key)
                if value and value.lower() not in CLEAR_VALUES:
                    assets[OUT_DIR / sub / value] = 0
            for _, line in variant.src:
                if match := SFX_PATTERN.match(line.strip()):
                    assets[OUT_DIR / "audio" / match.group(1)] = 0
        if assets:
            refs[node_id] = assets
    return refs


def _table(headers: list[str], rows: list) -> str:
    if not rows:
        return '<p class="muted">none</p>'
    head = "".join(f"<th>{html.escape(h)}</th>" for h in headers)

    def cell_html(cell):
        if isinstance(cell, tuple) and len(cell) == 2:
            if cell[0] == "html":
                return cell[1]
            if cell[0] == "node":
                return _node_link(str(cell[1]))
        return html.escape(str(cell))

    body = "".join(
        "<tr>" + "".join(f"<td>{cell_html(cell)}</td>" for cell in row) + "</tr>"
        for row in rows
    )
    return (
        '<div class="table-wrap">'
        f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"
        "</div>"
    )


def _share_bar(pct: float) -> str:
    """visual share: a 0..100% track filled to the classification share"""
    return (
        '<span class="sharebar"><i style="width:'
        f"{max(0.0, min(1.0, pct)) * 100:.0f}%"
        '"></i></span>'
    )


def _range_bar(lo: float, hi: float) -> str:
    """visual axis range: a -10..+10 track with the observed span filled"""
    left = (max(-10.0, lo) + 10) / 20 * 100
    width = max(0.0, (min(10.0, hi) - max(-10.0, lo)) / 20 * 100)
    return (
        '<span class="rangebar"><i style="left:'
        f"{left:.0f}%;width:{width:.0f}%"
        '"></i></span>'
    )


def _node_link(node_id: str) -> str:
    """a node id that opens the graph on that node"""
    return (
        f'<a class="node-link" data-node="{html.escape(node_id)}" '
        f'href="graph.html?node={quote(node_id, safe="")}" '
        f'target="_blank" rel="noopener">{html.escape(node_id)}</a>'
    )


def _node_actions(node_id: str) -> str:
    """Report-side launch links (4.40), dockable via the report's dock toggle"""
    return _launch_links(node_id)


def _link_nodes(text: str, known: set[str]) -> str:
    """escape text and turn any whole node-id mention into a graph link"""
    if not known:
        return html.escape(text)
    ids = sorted(known, key=len, reverse=True)
    pattern = re.compile(
        r"(?<![\w-])(" + "|".join(re.escape(node_id) for node_id in ids) + r")(?![\w-])"
    )
    out: list[str] = []
    cursor = 0
    for match in pattern.finditer(text):
        out.append(html.escape(text[cursor : match.start()]))
        out.append(_node_link(match.group(1)))
        cursor = match.end()
    out.append(html.escape(text[cursor:]))
    return "".join(out)


def _link_chain(tail: list[str], known: set[str]) -> str:
    """html for an 'entered via' node chain, each id linking to the graph"""
    return " &rarr; ".join(_link_nodes(node_id, known) for node_id in tail)


def _entity_card(title, counts, axes, total) -> tuple[str, str | None]:
    """(varying card html, static one-line summary) for one mood/rel entity"""
    axis_ranges = sorted((axis, lo, hi) for axis, (lo, hi) in axes.items())
    varying = len(counts) > 1 or any(hi - lo >= 0.01 for _, lo, hi in axis_ranges)
    top_name, top_n = counts.most_common(1)[0] if counts else ("-", 0)
    if not varying:
        line = f"{title}: {top_name.replace('_', ' ')} {top_n / total:.0%}"
        if axis_ranges:
            line += (
                " ("
                + ", ".join(
                    f"{axis} {lo:.1f}..{hi:.1f}" for axis, lo, hi in axis_ranges
                )
                + ")"
            )
        return "", line
    parts = [f'<div class="entity"><div class="entity-head">{html.escape(title)}</div>']
    for name, n in counts.most_common(3):
        human = name.replace("_", " ")
        parts.append(
            f'<div class="shareline"><span class="share-name">{html.escape(human)}</span>'
            f"{_share_bar(n / total)}<span>{n / total:.0%}</span>"
            f"<span class='raw-count'>(x{n})</span></div>"
        )
    for axis, lo, hi in axis_ranges:
        parts.append(
            f'<div class="axisline">{html.escape(axis)} '
            f"{_range_bar(lo, hi)} {lo:.1f}..{hi:.1f}</div>"
        )
    parts.append("</div>")
    return "".join(parts), None


def _state_body(entry: dict[str, Any], total: int) -> tuple[str, bool]:
    """(card body html, has varying entities): static entities collapse to one line"""
    varying: list[str] = []
    static: list[str] = []
    for group, axes_group in (
        ("mood", entry["mood_axes"]),
        ("rel", entry["rel_axes"]),
    ):
        for name, counts in sorted(entry[group].items()):
            card, line = _entity_card(name, counts, axes_group.get(name, {}), total)
            if card:
                varying.append(card)
            if line:
                static.append(line)
    body = "".join(varying)
    if static:
        body += (
            '<div class="static-line" data-static="1">'
            f'<span class="static-tag">static</span> {html.escape("; ".join(static))}'
            "</div>"
        )
    return body, bool(varying)


def _length_bins(lengths: Counter[int]) -> list[tuple[str, int]]:
    """walk-length histogram rows, grouped into at most ten ranges"""
    if not lengths:
        return []
    keys = sorted(lengths)
    lo, hi = keys[0], keys[-1]
    if hi - lo <= 11:
        return [(str(k), lengths[k]) for k in keys]
    span = (hi - lo + 1) / 10
    bins: list[tuple[str, int]] = []
    for i in range(10):
        start = lo + int(i * span)
        end = hi if i == 9 else lo + int((i + 1) * span) - 1
        count = sum(c for k, c in lengths.items() if start <= k <= end)
        if count:
            bins.append((f"{start}-{end}", count))
    return bins


def write_report(
    parts: dict[str, NodeIR],
    result: dict[str, Any],
    records: list[dict[str, Any]],
    total_checks: int,
    suppressions: list[tuple[Suppression, bool]] | None = None,
    changes: dict[str, Any] | None = None,
) -> Path:
    """report.html: verdict, problems, sim flow, reachability, ending
    difficulty, heat, assets, reading time, dead names, unlock examples,
    suppressions (design 4.2)"""
    from simulator import story

    walks = result["walks"]
    endings = result["endings"]
    stuck = result["stuck"]
    stuck_detail: dict[str, tuple[str, str | None, list[str]]] = result["stuck_detail"]
    capped_at: Counter[str] = result["capped_at"]
    heat = result["heat"]
    reached: set[str] = result["reached"]
    routes: dict[str, list[str]] = result["routes"]
    known_nodes = set(parts)

    sections: list[str] = []

    # -- verdict: the answer before the data ------------------------------
    failing = len({record["check"] for record in records})
    warn_hits = sum(1 for record in records if record["severity"] == "warning")
    dead = sum(stuck.values())
    done = sum(endings.values())
    capped = sum(capped_at.values())
    verdict = (
        f"{total_checks - failing}/{total_checks} checks pass - "
        f"{failing} failing ({warn_hits} warning hits, "
        f"{len(records) - warn_hits} error hits); "
        f"{walks} walks: {done} reached an ending ({len(endings)} distinct), "
        f"{dead} hit a dead end, {capped} capped"
    )
    sections.append(f'<p class="verdict">{html.escape(verdict)}</p>')

    # -- author summary: the questions an author actually asks first ------
    _pending: dict[str, list[str]] = {}
    for _part, _names in _dead_name_rows(parts):
        for _name in _names.split(", "):
            _pending.setdefault(_name.strip(), []).append(_part)
    _gate_kinds = {
        "mood_axis": "mood axis",
        "rel_axis": "relationship axis",
        "mood_near": "mood status",
        "rel_near": "relationship status",
    }
    _gates: list[list[str]] = []
    _gate_seen: set[tuple[str, str]] = set()

    def _gate_ops(cond):
        found = []
        if isinstance(cond, dict):
            if cond.get("op") in _gate_kinds:
                found.append(cond["op"])
            for _v in cond.values():
                found.extend(_gate_ops(_v))
        elif isinstance(cond, list):
            for _v in cond:
                found.extend(_gate_ops(_v))
        return found

    def _collect_roots(obj, where):
        if isinstance(obj, dict):
            cond = obj.get("cond")
            if isinstance(cond, dict) and cond:
                ops = _gate_ops(cond)
                if ops:
                    src = _cond_source(cond)
                    key = (where, src)
                    if key not in _gate_seen:
                        _gate_seen.add(key)
                        _gates.append([where, src, _gate_kinds[ops[0]]])
            for _v in obj.values():
                _collect_roots(_v, where)
        elif isinstance(obj, list):
            for _v in obj:
                _collect_roots(_v, where)

    _total_choices = 0
    _with_effects = 0
    _locked = 0
    _pov_counts: Counter[str] = Counter()
    for _nid, _node in sorted(parts.items()):
        if _node.variants:
            _pov_counts[_node.variants[0].pov or "(none)"] += 1
        if _node.next_if:
            _collect_roots(_node.next_if, _nid)
        for _part in _node.variants:
            _collect_roots(_part.lines, _nid)
            for _choice in all_choices(_part):
                if not _choice.label:
                    continue
                _total_choices += 1
                if _choice.effects:
                    _with_effects += 1
                if getattr(_choice, "lock", None):
                    _locked += 1
                if getattr(_choice, "cond", None):
                    _collect_roots({"cond": _choice.cond}, _nid)
    _missing = [
        record["message"]
        for record in records
        if record.get("check") == "invalid_links"
    ]
    # -- findings: synthesized conclusions the tables below support ----
    _findings: list[str] = []
    if _pending:
        _findings.append(
            f"{len(_pending)} flag(s) set but never read anywhere \u2014 payoffs pending or dead code: "
            + ", ".join(sorted(_pending)[:10])
        )
    if _missing:
        _findings.append(
            f"{len(_missing)} missing link(s) \u2014 chapters referenced but not yet written: "
            + "; ".join(_missing)
        )
    _ns = result.get("node_states") or {}
    if _ns:
        for _node_id in sorted(_ns):
            _entry = _ns[_node_id]
            if _entry["walks"] < 20:
                continue
            for _char, _counts in sorted(_entry["mood"].items()):
                _top, _n = _counts.most_common(1)[0]
                if _n / _entry["walks"] >= 0.95:
                    _findings.append(
                        f"{_char}'s mood has converged at {_node_id} ({_top} {_n / _entry['walks']:.0%}) \u2014 a mood gate there would be token"
                    )
                    break
        _rel_totals: Counter[str] = Counter()
        _rel_walks = 0
        for _entry in _ns.values():
            _rel_walks += _entry["walks"]
            for _pair, _counts in _entry["rel"].items():
                for _name, _n in _counts.items():
                    _rel_totals[f"{_pair}:{_name}"] += _n
        for _key, _top_n in list(_rel_totals.items()):
            _pair, _, _status = _key.partition(":")
            if _rel_walks and _top_n / _rel_walks >= 0.95:
                _findings.append(
                    f"{_pair} classifies as {_status} on {_top_n / _rel_walks:.0%} of arrivals \u2014 status gates there would be token until labels unlock"
                )
        _axis_spans: dict[str, tuple[float, float]] = {}
        for _entry in _ns.values():
            for _group in (_entry["mood_axes"], _entry["rel_axes"]):
                for _owner, _axes in _group.items():
                    for _axis, (_lo, _hi) in _axes.items():
                        _k = f"{_owner}.{_axis}"
                        _old = _axis_spans.get(_k)
                        _axis_spans[_k] = (
                            (_lo, _hi)
                            if _old is None
                            else (min(_old[0], _lo), max(_old[1], _hi))
                        )
        for _k in sorted(_axis_spans):
            _lo, _hi = _axis_spans[_k]
            if _hi - _lo < 0.01:
                _findings.append(
                    f"{_k} never moves anywhere in the sim (stuck at {_lo:.1f})"
                )
    _picked = set(result.get("heat") or {})
    _never = [
        f"{_nid}: {_choice.label}"
        for _nid, _node in sorted(parts.items())
        for _part in _node.variants
        for _choice in all_choices(_part)
        if _choice.label and (_nid, _choice.label) not in _picked
    ]
    if _never:
        _findings.append(
            f"{len(_never)} choice(s) never picked in {walks} sim walks: "
            + "; ".join(_never[:6])
        )
    else:
        _findings.append(f"every choice was picked at least once in {walks} sim walks")
    if _findings:
        finding_items = []
        for _idx, _finding in enumerate(_findings, 1):
            _cls = (
                "f-bad"
                if ("never read" in _finding or "missing link" in _finding)
                else "f-warn"
                if (
                    "converged" in _finding
                    or "token" in _finding
                    or "never moves" in _finding
                )
                else "f-ok"
                if "every choice" in _finding
                else ""
            )
            finding_items.append(
                f'<li id="finding-{_idx}" class="{_cls}">{_link_nodes(_finding, known_nodes)}'
                f'<a class="anchor" href="#finding-{_idx}" '
                f'aria-label="Link to finding {_idx}">#</a></li>'
            )
        sections.append("<h2>Findings</h2>")
        sections.append('<ul class="findings">' + "".join(finding_items) + "</ul>")
    sections.append("<h2>Author summary</h2>")
    sections.append(
        '<div class="statcards">'
        f'<div class="statcard"><b>{len(parts)}</b><span>nodes</span></div>'
        f'<div class="statcard"><b>{_total_choices}</b><span>choices ({_with_effects} with effects, {_locked} locked)</span></div>'
        f'<div class="statcard"><b>{len(_pending)}</b><span>pending payoffs (set, never read)</span></div>'
        f'<div class="statcard"><b>{len(_missing)}</b><span>missing links</span></div>'
        '<div class="statcard"><b>'
        + ", ".join(
            f"{html.escape(str(pov))} x{n}" for pov, n in _pov_counts.most_common()
        )
        + "</b><span>POV split</span></div>"
        "</div>"
    )

    # -- distribution strip: where walks end and how long they run ---------
    walk_lengths: Counter[int] = result.get("walk_lengths") or Counter(
        {len(path): 1 for path in routes.values()}
    )
    palette = ["#b7a6ff", "#6ee7c8", "#f6a96b", "#7fb7ff", "#f58bb0", "#c7e36b"]
    stack_segs: list[str] = []
    legend_bits: list[str] = []
    for _i, (_end, _count) in enumerate(endings.most_common()):
        _color = palette[_i % len(palette)]
        _pct = _count / walks * 100 if walks else 0
        stack_segs.append(
            f'<i style="width:{_pct:.1f}%;background:{_color}" '
            f'title="{html.escape(_end)}: {_count} ({_pct:.1f}%)"></i>'
        )
        _label = _node_link(_end) if _end in known_nodes else html.escape(_end)
        legend_bits.append(
            f'<span><b style="background:{_color}"></b>{_label} '
            f'<span class="muted">{_count} ({_pct:.0f}%)</span></span>'
        )
    if dead:
        _pct = dead / walks * 100 if walks else 0
        stack_segs.append(
            f'<i style="width:{_pct:.1f}%;background:var(--bad)" '
            f'title="dead end: {dead} ({_pct:.1f}%)"></i>'
        )
        legend_bits.append(
            f'<span><b style="background:var(--bad)"></b>dead end '
            f'<span class="muted">{dead} ({_pct:.0f}%)</span></span>'
        )
    if capped:
        _pct = capped / walks * 100 if walks else 0
        stack_segs.append(
            f'<i style="width:{_pct:.1f}%;background:var(--warn)" '
            f'title="capped: {capped} ({_pct:.1f}%)"></i>'
        )
        legend_bits.append(
            f'<span><b style="background:var(--warn)"></b>capped '
            f'<span class="muted">{capped} ({_pct:.0f}%)</span></span>'
        )
    if walks and walk_lengths:
        _len_rows = _length_bins(walk_lengths)
        _len_html = "".join(
            f'<div class="minibar"><span class="minibar-label">{html.escape(_lab)}</span>'
            f'<span class="minibar-track"><i style="width:{_cnt / walks * 100:.1f}%">'
            f'</i></span><span class="minibar-val">{_cnt} ({_cnt / walks:.0%})</span></div>'
            for _lab, _cnt in _len_rows
        )
        sections.append(
            '<div class="dist-grid">'
            '<div class="dist-card"><h3>Where walks end</h3>'
            f'<div class="stackbar" role="img" aria-label="Ending distribution">'
            f"{''.join(stack_segs)}</div>"
            f'<div class="dist-legend">{"".join(legend_bits)}</div></div>'
            '<div class="dist-card"><h3>Walk length (nodes visited)</h3>'
            f'<div class="minibars">{_len_html}</div></div>'
            "</div>"
        )
    if _pending:
        sections.append(
            _table(
                ["set but never read (payoff pending or dead)", "set in"],
                [
                    [name, ", ".join(sorted(set(where)))]
                    for name, where in sorted(_pending.items())
                ],
            )
        )
    if _missing:
        sections.append("<h3>Missing links</h3>")
        sections.append(_table(["warning"], [[m] for m in _missing]))
    if _gates:
        sections.append("<h3>Gates in this story (mood / relationship conditions)</h3>")
        sections.append(_table(["where", "condition", "kind"], _gates))

    # -- problems: every hit the checks produced, one row each ------------
    sections.append("<h2>Problems</h2>")
    problem_rows = [
        [
            record["check"],
            record["severity"],
            (
                f"{record['file']}:{record['line']}"
                if record["file"] and record["line"]
                else record["file"] or "-"
            ),
            record["message"].removeprefix(f"{record['check']}: "),
        ]
        for record in sorted(
            records,
            key=lambda r: (r["check"], r["file"], r["line"] or 0),
        )
    ]
    sections.append(_table(["check", "severity", "where", "problem"], problem_rows))

    # -- simulation --------------------------------------------------------
    sim_rows = [
        [("node", node_id), count, f"{count / walks:.1%}"]
        for node_id, count in endings.most_common()
    ]
    sections.append(f"<h2>Simulation ({walks} walks)</h2>")
    sections.append(_table(["ending", "walks", "share"], sim_rows))
    if stuck:
        detail_rows = []
        for node_id, count in stuck.most_common():
            cause, pick, tail = stuck_detail.get(node_id, ("", None, []))
            detail_rows.append(
                [
                    ("node", node_id),
                    count,
                    _link_nodes(cause, known_nodes) if cause else "-",
                    pick or "-",
                    ("html", _link_chain(tail, known_nodes)) if tail else "-",
                ]
            )
        sections.append(
            "<h3>Dead-end walks</h3>"
            + _table(
                ["node", "walks", "cause", "last pick", "entered via"],
                detail_rows,
            )
        )
    if capped_at:
        sections.append(
            "<h3>Capped walks</h3>"
            + _table(
                ["node", "walks"],
                [
                    [("node", node_id), count]
                    for node_id, count in capped_at.most_common()
                ],
            )
        )
    funnels = [
        (node_id, count, "ending")
        for node_id, count in endings.most_common()
        if count / walks >= 0.2
    ] + [
        (node_id, count, "dead end")
        for node_id, count in stuck.most_common()
        if count / walks >= 0.2
    ]
    if funnels:
        sections.append(
            "<h3>Funnels (20%+ of walks)</h3>"
            + _table(
                ["node", "kind", "walks", "share"],
                [
                    [("node", node_id), kind, count, f"{count / walks:.1%}"]
                    for node_id, count, kind in funnels
                ],
            )
        )

    # -- reachability: the static verdict beside the sim's sample ----------
    sections.append("<h2>Reachability</h2>")
    unreach = {node.pathname for node in unreachable_nodes(parts)}
    reach_rows = []
    for node_id in sorted(story["nodes"]):
        if node_id in reached:
            continue
        if node_id in unreach:
            verdict = "never reachable from a start"
            static = "unreachable"
        elif story["nodes"][node_id].get("end"):
            verdict = f"ending, not found in {walks} walks"
            static = "reachable"
        else:
            verdict = f"reachable, rare in {walks} walks"
            static = "reachable"
        reach_rows.append(
            [
                ("node", node_id),
                static,
                0,
                verdict,
                ("html", _node_actions(node_id)),
            ]
        )
    sections.append(
        _table(["node", "static", "walks", "verdict", "actions"], reach_rows)
    )

    # -- ending difficulty: how far each ending sits from a start ----------
    distances = shortest_paths(parts)
    diff_rows = []
    for node_id, node in sorted(parts.items()):
        if not node.is_end:
            continue
        distance = distances.get(node_id)
        count = endings.get(node_id, 0)
        diff_rows.append(
            [
                ("node", node_id),
                "unreachable" if distance is None else distance,
                count,
                f"{count / walks:.1%}",
            ]
        )
    diff_rows.sort(
        key=lambda row: (
            row[1] == "unreachable",
            row[1] if isinstance(row[1], int) else 0,
        )
    )
    sections.append("<h2>Ending difficulty</h2>")
    sections.append(
        _table(
            ["ending", "choices from a start", "walks", "share"],
            diff_rows,
        )
    )

    # -- branch heat -------------------------------------------------------
    sections.append("<h2>Branch heat</h2>")
    sections.append(
        _table(
            ["node", "choice", "picks"],
            [
                [
                    ("node", node_id),
                    label,
                    (
                        "html",
                        f'<span class="raw-count">{count}</span>'
                        f'<span class="ratio-only">{count / walks:.0%}</span>'
                        if walks
                        else str(count),
                    ),
                ]
                for (node_id, label), count in heat.most_common(30)
            ],
        )
    )

    # -- reading time ------------------------------------------------------
    words = {node_id: _node_words(node) for node_id, node in parts.items()}
    total_words = sum(words.values())
    sections.append("<h2>Reading time</h2>")
    sections.append(
        _table(
            ["metric", "value"],
            [
                ["words", total_words],
                ["minutes at 200 wpm", f"{total_words / WORDS_PER_MINUTE:.1f}"],
                ["minutes per full route", "see routes below"],
            ],
        )
    )

    # -- asset weight per route -------------------------------------------
    assets = _asset_refs(parts)
    for sizes in assets.values():
        for path in sizes:
            try:
                sizes[path] = path.stat().st_size
            except OSError:
                sizes[path] = 0

    route_rows = []
    for name, path in sorted(routes.items()):
        used: dict[Path, int] = {}
        route_words = 0
        for node_id in path:
            route_words += words.get(node_id, 0)
            for asset, size in assets.get(node_id, {}).items():
                used[asset] = size
        total_bytes = sum(used.values())
        route_rows.append(
            [
                name,
                len(path),
                f"{route_words / WORDS_PER_MINUTE:.1f} min",
                f"{total_bytes / 1024:.0f} KB",
                ", ".join(sorted(p.name for p in used)),
            ]
        )
    sections.append("<h2>Asset weight per route</h2>")
    sections.append(
        _table(["route", "nodes", "reading", "assets", "files"], route_rows)
    )

    # -- set but never read ------------------------------------------------
    sections.append("<h2>Set but never read</h2>")
    sections.append(_table(["part", "names"], _dead_name_rows(parts)))

    # -- unlock examples ---------------------------------------------------
    sections.append("<h2>Locked conditions and example states</h2>")
    locked_rows = []
    for where, raw, rendered, example, node_id in _locked_entries(parts):
        if example is not None and node_id:
            token = _launch_token(node_id, example)
            play = (
                f'<a class="launch" href="index.html?state={token}&autostart=1" '
                f'target="_blank" rel="noopener" data-launch="example">'
                "Play this example state</a>"
            )
            example_html = html.escape(rendered) + " " + play
        else:
            example_html = html.escape(rendered)
        locked_rows.append([where, raw, ("html", example_html)])
    sections.append(
        _table(["where", "condition", "example state"], locked_rows)
    )

    # -- locked-visible choices (4.4) --------------------------------------
    lock_rows = [
        [f"{node_id}: choice {choice.label!r}", _cond_source(choice.cond), choice.lock]
        for node_id, node in sorted(parts.items())
        for part in node.variants
        for choice in all_choices(part)
        if getattr(choice, "lock", None)
    ]
    if lock_rows:
        sections.append("<h2>Locked choices</h2>")
        sections.append(_table(["where", "condition", "reason"], lock_rows))

    # -- state at nodes + never-picked choices (sim first arrivals) ----------
    node_states = result.get("node_states") or {}
    if node_states:
        cards = []
        for idx, node_id in enumerate(sorted(node_states)):
            entry = node_states[node_id]
            total = entry["walks"] or 1
            tops = []
            for char, counts in sorted(entry["mood"].items()):
                top, n = counts.most_common(1)[0]
                tops.append(f"{char}: {top.replace('_', ' ')} {n / total:.0%}")
            for pair, counts in sorted(entry["rel"].items()):
                top, n = counts.most_common(1)[0]
                tops.append(f"{pair}: {top.replace('_', ' ')} {n / total:.0%}")
            body_html, has_varying = _state_body(entry, total)
            static_cls = "" if has_varying else " all-static"
            cards.append(
                f'<details class="nodecard{static_cls}" data-node="{html.escape(node_id)}"'
                f"{' open' if idx == 0 else ''}>"
                f"<summary><b>{_node_link(node_id)}</b> {_node_actions(node_id)}"
                f" \u00b7 {entry['walks']} arrivals"
                f" \u00b7 {' \u00b7 '.join(html.escape(x) for x in tops)}</summary>"
                f"{body_html}</details>"
            )
        sections.append("<h2>State ranges at nodes (first arrival, sim)</h2>")
        sections.append("".join(cards))

    picked = set(heat)
    never_rows = [
        [
            ("node", node_id),
            choice.label,
            _cond_source(choice.cond) if getattr(choice, "cond", None) else "-",
            getattr(choice, "lock", None) or "-",
        ]
        for node_id, node in sorted(parts.items())
        for part in node.variants
        for choice in all_choices(part)
        if choice.label and (node_id, choice.label) not in picked
    ]
    if never_rows:
        sections.append("<h2>Never-picked choices (sim)</h2>")
        sections.append(_table(["where", "choice", "condition", "lock"], never_rows))

    # -- achievements & threads in the sim ---------------------------------
    ach_summary = result.get("achievements_summary") or {}
    if ach_summary:
        grant_sites: dict[str, list[str]] = {}
        for node_id, node in sorted(parts.items()):
            for part in node.variants:
                for fx in part.effects or []:
                    if fx.get("op") == "unlock":
                        grant_sites.setdefault(fx.get("id", ""), []).append(node_id)
                for choice in all_choices(part):
                    for fx in choice.effects or []:
                        if fx.get("op") == "unlock":
                            grant_sites.setdefault(fx.get("id", ""), []).append(node_id)
        ach_rows = [
            [
                aid,
                (
                    "html",
                    ", ".join(
                        _node_link(site)
                        for site in sorted(set(grant_sites.get(aid, [])))
                    )
                    or "-",
                ),
                f"{entry['walks']}/{walks} ({entry['walks'] / walks:.0%})"
                if walks
                else str(entry["walks"]),
                ", ".join(f"{k} x{n}" for k, n in entry["outcomes"].most_common(3)),
            ]
            for aid, entry in sorted(ach_summary.items())
        ]
        sections.append("<h2>Achievements earned in sim</h2>")
        sections.append(
            _table(["achievement", "granted in", "walks earned", "outcomes"], ach_rows)
        )

    thr_summary = result.get("threads_summary") or {}
    if thr_summary:
        open_sites: dict[str, list[str]] = {}
        for node_id, node in sorted(parts.items()):
            for part in node.variants:
                for fx in part.effects or []:
                    if fx.get("op") == "thread_open":
                        open_sites.setdefault(fx.get("name", ""), []).append(node_id)
        thr_rows = [
            [
                name,
                (
                    "html",
                    ", ".join(
                        _node_link(site)
                        for site in sorted(set(open_sites.get(name, [])))
                    )
                    or "-",
                ),
                f"{entry['walks']}/{walks} ({entry['walks'] / walks:.0%})"
                if walks
                else str(entry["walks"]),
                f"{entry['done']} ({entry['done'] / walks:.0%})"
                if walks
                else str(entry["done"]),
                ", ".join(f"n={n} x{c}" for n, c in entry["n_values"].most_common(3)),
            ]
            for name, entry in sorted(thr_summary.items())
        ]
        sections.append("<h2>Threads in sim</h2>")
        sections.append(
            _table(
                ["thread", "opened in", "walks open", "walks done", "common beats"],
                thr_rows,
            )
        )

    # -- moods & relationships at endings (sim final states) ----------------
    mood_summary = result.get("mood_summary") or {}
    if mood_summary:
        outcome_cards = []
        for idx, key in enumerate(sorted(mood_summary)):
            entry = mood_summary[key]
            total = entry["walks"] or 1
            tops = []
            for char, counts in sorted(entry["mood"].items()):
                top, n = counts.most_common(1)[0]
                tops.append(f"{char}: {top.replace('_', ' ')} {n / total:.0%}")
            for pair, counts in sorted(entry["rel"].items()):
                top, n = counts.most_common(1)[0]
                tops.append(f"{pair}: {top.replace('_', ' ')} {n / total:.0%}")
            body_html, has_varying = _state_body(entry, total)
            static_cls = "" if has_varying else " all-static"
            key_html = _node_link(key) if key in known_nodes else html.escape(key)
            node_attr = f' data-node="{html.escape(key)}"' if key in known_nodes else ""
            outcome_cards.append(
                f'<details class="nodecard{static_cls}"{node_attr}'
                f"{' open' if idx == 0 else ''}>"
                f"<summary><b>{key_html}</b> \u00b7 {entry['walks']} walks"
                f" \u00b7 {' \u00b7 '.join(html.escape(x) for x in tops)}</summary>"
                f"{body_html}</details>"
            )
        sections.append("<h2>Moods &amp; relationships at endings</h2>")
        sections.append("".join(outcome_cards))

    # -- state dependency explorer (4.40) ---------------------------------
    usage = _state_usage(parts)
    badges = _record_nodes(parts, records)
    dep_rows = []
    state_index: dict[str, dict[str, list[str]]] = {}

    def _add_index(name: str, kind: str, node_id: str) -> None:
        entry = state_index.setdefault(name, {"sets": [], "reads": [], "spends": []})
        if node_id not in entry[kind]:
            entry[kind].append(node_id)

    for node_id in sorted(parts):
        entry = usage[node_id]
        for name in entry["sets"]:
            _add_index(name, "sets", node_id)
        for name in entry["reads"]:
            _add_index(name, "reads", node_id)
        for name in entry["spends"]:
            _add_index(name, "spends", node_id)
        hit_html = (
            "".join(
                f'<div class="hit">{html.escape(str(hit.get("message", "")))}</div>'
                for hit in badges.get(node_id, [])
            )
            or "-"
        )
        dep_rows.append(
            [
                ("node", node_id),
                ("html", ", ".join(html.escape(x) for x in entry["sets"]) or "-"),
                ("html", ", ".join(html.escape(x) for x in entry["reads"]) or "-"),
                ("html", ", ".join(html.escape(x) for x in entry["spends"]) or "-"),
                ("html", hit_html),
                ("html", _node_actions(node_id)),
            ]
        )
    sections.append("<h2>State dependency explorer</h2>")
    sections.append(
        _table(
            ["node", "sets", "reads", "spends", "warnings", "actions"],
            dep_rows,
        )
    )
    if state_index:
        sections.append("<h3>State names across nodes</h3>")
        sections.append(
            _table(
                ["state", "set in", "read in", "spent in"],
                [
                    [
                        name,
                        ("html", ", ".join(_node_link(n) for n in sorted(info["sets"])) or "-"),
                        ("html", ", ".join(_node_link(n) for n in sorted(info["reads"])) or "-"),
                        ("html", ", ".join(_node_link(n) for n in sorted(info["spends"])) or "-"),
                    ]
                    for name, info in sorted(state_index.items())
                ],
            )
        )

    # -- changes since last build (4.2/4.40) ------------------------------
    if changes is not None:
        sections.append("<h2>Changes since last build</h2>")
        source = changes.get("source") or "previous story.json"
        added_ids = changes.get("added") or []
        removed_ids = changes.get("removed") or []
        changed_entries = changes.get("changed") or []
        end_added = changes.get("endings_added") or []
        end_removed = changes.get("endings_removed") or []
        end_retitled = changes.get("endings_retitled") or []
        change_rows = []
        for node_id in added_ids:
            change_rows.append(
                [
                    "added",
                    ("html", _node_link(node_id)),
                    ("html", _node_actions(node_id)),
                ]
            )
        for item in changed_entries:
            node_id = item.get("id") if isinstance(item, dict) else str(item)
            aspects = item.get("aspects", []) if isinstance(item, dict) else []
            change_rows.append(
                [
                    "changed",
                    ("html", _node_link(node_id)),
                    ("html", ", ".join(html.escape(str(a)) for a in aspects) or "structure"),
                ]
            )
        for node_id in removed_ids:
            change_rows.append(
                ["removed", ("html", html.escape(node_id)), "-"]
            )
        for end_id in end_added:
            change_rows.append(
                ["ending added", ("html", html.escape(str(end_id))), "-"]
            )
        for end_id in end_removed:
            change_rows.append(
                ["ending removed", ("html", html.escape(str(end_id))), "-"]
            )
        for item in end_retitled:
            change_rows.append(
                [
                    "ending retitled",
                    ("html", html.escape(str(item.get("id")))),
                    ("html", html.escape(f"{item.get('before')} -> {item.get('after')}")),
                ]
            )
        sections.append(
            f'<p class="muted">compared against {html.escape(str(source))}</p>'
        )
        sections.append(
            _table(["change", "node / ending", "aspects"], change_rows)
            if change_rows
            else '<p class="muted">no differences</p>'
        )

    # -- suppressions (4.1) ------------------------------------------------
    if suppressions:
        sections.append("<h2>Suppressions</h2>")
        sections.append(
            _table(
                ["file", "line", "check", "reason", "fired"],
                [
                    [s.file, s.line, s.check, s.reason, "yes" if fired else "no"]
                    for s, fired in suppressions
                ],
            )
        )

    generated = time.strftime("%Y-%m-%d %H:%M:%S")
    meta = (
        f"{len(parts)} nodes, "
        f"{sum(1 for n in parts.values() for v in n.variants for c in all_choices(v) if not getattr(c, 'heading', False))} "
        "choices"
    )
    document = (
        REPORT_TEMPLATE.replace("__GENERATED__", generated)
        .replace("__META__", html.escape(meta))
        .replace("__BODY__", "".join(sections))
    )
    report_path = OUT_DIR / "report.html"
    report_path.write_text(document)
    return report_path


def _dead_name_rows(parts: dict[str, NodeIR]) -> list[list[str]]:
    """mirrors set_but_never_read but keeps the names for the report"""
    reads: set[str] = set()
    for path in parts.values():
        reads |= _all_reads(path.next_if)
        for part in path.variants:
            for cond in variant_conds(part):
                reads |= _all_reads(cond)
            reads |= part_var_names(part)
            reads |= set(label_reads(part))

    rows = []
    for path in parts.values():
        for part in path.variants:
            dead = sorted(_part_writes(part) - reads)
            if dead:
                rows.append([part.pathname, ", ".join(dead)])
    return rows


# polarity: making a comparison false flips it, negating a whole side flips the
# relational pair the other way, and swapping sides flips only the relational
# ones (a == b is the same as b == a) (4.2)
NEGATED_CMP = {"<": ">=", "<=": ">", ">": "<=", ">=": "<", "==": "!=", "!=": "=="}
NEGATE_SIDE = {"<": ">", ">": "<", "<=": ">=", ">=": "<="}
SWAPPED_CMP = {"<": ">", "<=": ">=", ">": "<", ">=": "<=", "==": "==", "!=": "!="}
ITEM = "item"  # filler atom for a list the example only needs to be long enough


def _fresh_state() -> dict[str, Any]:
    return {
        "vars": {},
        "visits": {},
        "bounds": {},
        "lengths": {},
        "atoms": {},
        "beats": {},
        "open": set(),
        "done": set(),
        "unlocks": set(),
    }


def _bound_value(direction: str, value: float) -> float | None:
    """the boundary opening `... {direction} value`, None for `!=`"""
    if direction == ">=":
        return math.ceil(value)
    if direction == ">":
        return math.floor(value) + 1
    if direction == "<=":
        return math.floor(value)
    if direction == "<":
        return math.ceil(value) - 1
    if direction == "==":
        return value
    return None


def _resolve(
    constraints: list[tuple[str, float]],
    floor: float | None = None,
    prefer_low: bool = False,
) -> float | None:
    """one value meeting every bound, or None when they contradict

    `prefer_low` keeps counts at the smallest opening value (0 unless a floor
    asks for more), so an example never claims a visit or beat it need not.
    """
    low: float | None = None
    high: float | None = None
    avoid: set[float] = set()
    for direction, value in constraints:
        if direction == "!=":
            avoid.add(value)
            continue
        bound = _bound_value(direction, value)
        if bound is None:
            continue
        if direction in {">=", ">"}:
            low = bound if low is None else max(low, bound)
        else:
            high = bound if high is None else min(high, bound)
    if low is not None and high is not None and low > high:
        return None
    if low is not None:
        pick = low
    elif high is not None and not prefer_low:
        pick = high
    else:
        pick = 0.0 if floor is None else floor
    if floor is not None:
        pick = max(pick, floor)
    while pick in avoid:
        pick += 1
    return pick


def _count_bound(direction: str, value: float) -> int | None:
    """the visit/beat count opening `... {direction} value`, else None"""
    if direction == "!=":
        return 0 if value else 1
    bound = _bound_value(direction, value)
    if bound is None or not float(bound).is_integer():
        return None  # no whole count sits on that boundary
    return max(0, int(bound))


def _linear(node: Any) -> tuple[dict[str, float], float] | None:
    """(coefficient per var, constant) for an affine operand, else None

    A cond operand (`visited(x)`, a flag) reads as 0/1 and a second variable
    leaves two unknowns: neither is guessed (4.16).
    """
    if _is_number(node):
        return {}, float(node)
    if isinstance(node, str):
        return {node: 1.0}, 0.0
    if not isinstance(node, dict) or node.get("op") != "math":
        return None
    lhs, rhs = _linear(node.get("lhs")), _linear(node.get("rhs"))
    if lhs is None or rhs is None:
        return None
    fn = node.get("fn")
    if fn in {"+", "-"}:
        coef = dict(lhs[0])
        for name, amount in rhs[0].items():
            coef[name] = coef.get(name, 0.0) + (amount if fn == "+" else -amount)
        return coef, lhs[1] + (rhs[1] if fn == "+" else -rhs[1])
    if fn == "*":
        if not lhs[0]:
            coef = {name: amount * lhs[1] for name, amount in rhs[0].items()}
            return coef, rhs[1] * lhs[1]
        if not rhs[0]:
            coef = {name: amount * rhs[1] for name, amount in lhs[0].items()}
            return coef, lhs[1] * rhs[1]
        return None  # two variables: not affine in one unknown
    if rhs[1] == 0:
        return {}, 0.0  # a zero divisor reads 0 whatever the left holds (4.16)
    if rhs[0]:
        return None  # dividing by a variable is not affine
    return {name: amount / rhs[1] for name, amount in lhs[0].items()}, lhs[1] / rhs[1]


def _constant_holds(direction: str, value: float) -> bool:
    return {
        ">=": value >= 0,
        ">": value > 0,
        "<=": value <= 0,
        "<": value < 0,
        "==": value == 0,
        "!=": value != 0,
    }.get(direction, True)


def _wish_visits(state: dict[str, Any], node_id: str, count: int | None) -> None:
    if count and count > 0:  # zero visits is the start state already
        state["visits"][node_id] = max(state["visits"].get(node_id, 0), count)


def _solve_count(
    node: dict, state: dict[str, Any], want: bool, maybe: set[str], offset: int
) -> dict[str, Any] | None:
    """the arms opening a count group, rotated by `offset` when greedy fails"""
    args = node.get("args", [])
    low = node.get("min", 0)
    high = node.get("max")
    total = len(args)
    if want:
        if low == 0 and (high is None or high >= total):
            return state  # whatever the arms do, the count already passes
        if low > total:
            return None  # more arms required than the group holds
        true = {(offset + index) % total for index in range(low)}
    elif high is None:
        if low == 0:
            return None  # no ceiling and no floor: the count never fails
        true = set()  # all-false already fails a floor of at least one arm
    elif low == 0:
        if high >= total:
            return None  # the ceiling clears the group: never fails
        true = {(offset + index) % total for index in range(high + 1)}
    else:
        true = set()  # a floor of one is failed by all-false too
    for index, arg in enumerate(args):
        state = _solve(arg, state, index in true, maybe, offset)
        if state is None:
            return None
    return state


def _solve(
    node: Any, state: dict[str, Any], want: bool, maybe: set[str], offset: int
) -> dict[str, Any] | None:
    """state parts making `node` evaluate to `want`, or None if unsolvable"""
    if not isinstance(node, dict):
        return None if want else state
    op = node.get("op")
    if op == "not":
        return _solve(node.get("arg"), state, not want, maybe, offset)
    if op in {"and", "or"}:
        args = node.get("args", [])
        if (op == "or") == bool(want):
            # one arm is enough: the first that can do it wins, so the example
            # carries only what a single branch needs
            for arg in args:
                done = _solve(arg, state, want, maybe, offset)
                if done is not None:
                    return done
            return None
        branch = want if op == "and" else not want
        for arg in args:
            state = _solve(arg, state, branch, maybe, offset)
            if state is None:
                return None
        return state
    if op == "count":
        return _solve_count(node, state, want, maybe, offset)
    if op == "truth":
        name = str(node.get("name", ""))
        if not want:
            return state  # an unset name already reads false
        if name not in maybe:
            return None  # nothing writes it, so no session ever opens this
        state["vars"][name] = True
        return state
    if op == "visits":
        if want:
            _wish_visits(state, str(node.get("id", "")), 1)
        return state
    if op == "size":
        if want:
            state["lengths"].setdefault(str(node.get("name", "")), []).append((">=", 1))
        return state
    if op in {"unlocked", "thread_open", "thread_done"}:
        if want:
            node_id = str(node.get("id", ""))
            if op == "unlocked":
                state["unlocks"].add(node_id)
            else:
                state["done" if op == "thread_done" else "open"].add(node_id)
        return state
    if op != "cmp":
        return None if want else state

    raw = str(node.get("cmp", ""))
    lhs, rhs = node.get("lhs"), node.get("rhs")
    if raw in {"has", "hasnt"}:
        # membership: wish the item in (or out of) the list; an absent name
        # already holds nothing, so a negated has needs no wish
        atom = rhs.get("str") if isinstance(rhs, dict) else rhs
        if isinstance(lhs, str) and isinstance(atom, str):
            held = state["atoms"].get(lhs)
            if (raw == "has") == want:
                if held is None:
                    held = state["atoms"][lhs] = []
                if atom not in held:
                    held.append(atom)
            elif held and atom in held:
                held.remove(atom)
        return state
    direction = raw if want else NEGATED_CMP.get(raw, raw)

    visits_lhs = isinstance(lhs, dict) and lhs.get("op") == "visits"
    visits_rhs = isinstance(rhs, dict) and rhs.get("op") == "visits"
    if visits_lhs and _is_number(rhs):
        _wish_visits(state, str(lhs["id"]), _count_bound(direction, float(rhs)))
        return state
    if visits_rhs and _is_number(lhs):
        swapped = SWAPPED_CMP.get(direction, direction)
        _wish_visits(state, str(rhs["id"]), _count_bound(swapped, float(lhs)))
        return state

    size_lhs = isinstance(lhs, dict) and lhs.get("op") == "size"
    size_rhs = isinstance(rhs, dict) and rhs.get("op") == "size"
    if size_lhs and _is_number(rhs):
        lengths = state["lengths"].setdefault(str(lhs["name"]), [])
        lengths.append((direction, float(rhs)))
        return state
    if size_rhs and _is_number(lhs):
        swapped = SWAPPED_CMP.get(direction, direction)
        lengths = state["lengths"].setdefault(str(rhs["name"]), [])
        lengths.append((swapped, float(lhs)))
        return state

    thread_lhs = isinstance(lhs, dict) and lhs.get("op") == "thread"
    thread_rhs = isinstance(rhs, dict) and rhs.get("op") == "thread"
    if thread_lhs and _is_number(rhs):
        state["beats"].setdefault(str(lhs["id"]), []).append((direction, float(rhs)))
        return state
    if thread_rhs and _is_number(lhs):
        swapped = SWAPPED_CMP.get(direction, direction)
        state["beats"].setdefault(str(rhs["id"]), []).append((swapped, float(lhs)))
        return state

    if isinstance(lhs, str) and isinstance(rhs, dict) and "str" in rhs:
        if direction in {"==", "!="}:
            state["vars"][lhs] = rhs["str"] if direction == "==" else rhs["str"] + "!"
        return state
    if isinstance(rhs, str) and isinstance(lhs, dict) and "str" in lhs:
        if direction in {"==", "!="}:
            state["vars"][rhs] = lhs["str"] if direction == "==" else lhs["str"] + "!"
        return state
    if isinstance(lhs, str) and _is_number(rhs):
        state["bounds"].setdefault(lhs, []).append((direction, float(rhs)))
        return state
    if isinstance(rhs, str) and _is_number(lhs):
        swapped = SWAPPED_CMP.get(direction, direction)
        state["bounds"].setdefault(rhs, []).append((swapped, float(lhs)))
        return state

    # arithmetic sides (4.16): solve the one affine unknown to its boundary
    sides = _linear(lhs), _linear(rhs)
    if sides[0] is None or sides[1] is None:
        return None if want else state
    left, right = sides
    coef = dict(left[0])
    for name, amount in right[0].items():
        coef[name] = coef.get(name, 0.0) - amount
    const = left[1] - right[1]
    active = {name: amount for name, amount in coef.items() if amount}
    if not active:
        holds = _constant_holds(direction, const)
        return state if holds == bool(want) else None
    if len(active) > 1:
        return None if want else state  # two variables: not affine in one unknown
    name, amount = next(iter(active.items()))
    if amount < 0:
        # dividing by a negative flips the comparison; == and != are symmetric
        direction = NEGATE_SIDE.get(direction, direction)
    state["bounds"].setdefault(name, []).append((direction, -const / amount))
    return state


def _numeric_wishes(cond: dict | None, maybe: set[str]) -> Iterator[dict[str, Any]]:
    """vars, visits, threads and unlocks opening `cond` (4.2)

    Polarity matters: inside a `not` the comparisons flip, so a locked
    `not (score >= 0)` opens with score = -1 rather than 0. Siblings share one
    state, so `exactly N` can force the earlier arms true and the later ones
    false in the same pass; when that greedy arm choice fights another branch
    the arms rotate and the caller keeps whichever candidate evaluates.
    """
    for offset in range(6):
        state = _solve(cond, _fresh_state(), True, maybe, offset)
        if state is None:
            continue
        wishes = _resolve_wishes(state)
        if wishes is not None:
            yield wishes


def _resolve_wishes(state: dict[str, Any]) -> dict[str, Any] | None:
    """concrete vars, visits, threads and unlocks, or None if they contradict"""
    values = state["vars"]
    for name, constraints in state["bounds"].items():
        value = _resolve(constraints)
        if value is None:
            return None
        values[name] = _scalar(value)
    for name, constraints in state["lengths"].items():
        length = _resolve(constraints, floor=0.0, prefer_low=True)
        if length is None or not float(length).is_integer():
            return None
        atoms = state["atoms"].get(name, [])
        total = max(int(length), len(atoms))
        values[name] = atoms[:total] + [ITEM] * (total - len(atoms))
    for name, atoms in state["atoms"].items():
        values.setdefault(name, list(atoms))
    threads: dict[str, Any] = {}
    for node_id in sorted(state["open"] | state["done"] | set(state["beats"])):
        beats = _resolve(state["beats"].get(node_id, []), floor=0.0, prefer_low=True)
        if beats is None or not float(beats).is_integer():
            return None
        count = int(beats)
        done = node_id in state["done"]
        if not count and not done and node_id not in state["open"]:
            continue  # an absent thread reads the same (n = 0, closed)
        if node_id in state["open"] and not done:
            count = max(count, 1)  # a thread opens by being beaten, never at zero
        threads[node_id] = {"n": count, "done": done}
    return {
        "vars": values,
        "visits": state["visits"],
        "threads": threads,
        "unlocks": {node_id: True for node_id in sorted(state["unlocks"])},
    }


def _scalar(value: float) -> int | float:
    return int(value) if isinstance(value, float) and value.is_integer() else value


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _example_state(cond: dict, maybe: set[str]) -> dict[str, Any] | None:
    """a state eval_cond accepts, for a condition locked at the start (4.2)"""
    from simulator import empty_state, eval_cond

    for wishes in _numeric_wishes(cond, maybe):
        state = empty_state()
        state.update(wishes)
        if not eval_cond(cond, state):
            continue  # the solver's pick missed: no example beats a wrong one
        example: dict[str, Any] = dict(sorted(state["vars"].items()))
        for key in ("visits", "threads", "unlocks"):
            if state[key]:
                example[key] = state[key]
        return example
    return None


def _cond_source(cond: dict | None) -> str:
    """level-4 style rendering of an AST for the report's condition column"""
    if not cond:
        return ""
    op = cond.get("op")
    if op == "truth":
        return str(cond.get("name", ""))
    if op == "not":
        return f"not {_cond_source(cond.get('arg'))}"
    if op == "and":
        return "(" + " and ".join(_cond_source(a) for a in cond.get("args", [])) + ")"
    if op == "or":
        return "(" + " or ".join(_cond_source(a) for a in cond.get("args", [])) + ")"
    if op == "count":
        args = ", ".join(_cond_source(a) for a in cond.get("args", []))
        high = cond.get("max")
        want = (
            f"exactly {cond.get('min', 0)}"
            if high is not None and high == cond.get("min")
            else f"at least {cond.get('min', 0)}"
            + ("" if high is None else f" (max {high})")
        )
        return f"count: {want} of ({args})"
    if op == "visits":
        return f"visits({cond.get('id', '')})"
    if op == "size":
        return f"count({cond.get('name', '')})"
    if op in {"thread", "thread_open", "thread_done"}:
        prefix = "thread_done" if op == "thread_done" else "thread"
        return f"{prefix}({cond.get('id', '')})"
    if op == "unlocked":
        return f"unlocked({cond.get('id', '')})"
    if op == "mood_near":
        base = f"{cond.get('char', '')} is near {cond.get('emotion', '')}"
        return base + (
            f" (gradation > {cond['threshold']})" if cond.get("threshold") else ""
        )
    if op == "rel_near":
        base = f"{cond.get('a', '')} towards {cond.get('b', '')} is near {cond.get('status', '')}"
        return base + (
            f" (gradation > {cond['threshold']})" if cond.get("threshold") else ""
        )
    if op == "mood_axis":
        return f"{cond.get('char', '')}.{cond.get('axis', '')}"
    if op == "rel_axis":
        return f"{cond.get('a', '')}.{cond.get('b', '')}.{cond.get('axis', '')}"
    if op == "cmp":
        return (
            f"{_cond_side(cond.get('lhs'))} {cond.get('cmp', '')} "
            f"{_cond_side(cond.get('rhs'))}"
        )
    if op == "math":
        return _math_source(cond)
    if op == "bad":
        return str(cond.get("raw", "invalid condition"))
    return str(cond.get("raw", op))


def _math_source(node: dict) -> str:
    """level-4 rendering of an arithmetic term, parens by precedence (4.16)"""
    fn = str(node.get("fn", "+"))
    prec = 1 if fn in {"+", "-"} else 2

    def side(value: Any, right: bool) -> str:
        text = _cond_side(value)
        if isinstance(value, dict) and value.get("op") == "math":
            sub = str(value.get("fn", "+"))
            sub_prec = 1 if sub in {"+", "-"} else 2
            if sub_prec < prec or (sub_prec == prec and right):
                return f"({text})"
        return text

    return f"{side(node.get('lhs'), False)} {fn} {side(node.get('rhs'), True)}"


def _cond_side(side: Any) -> str:
    if isinstance(side, dict):
        if "str" in side:
            return repr(side["str"])
        return _cond_source(side)
    return str(side)  # bare names and numbers read like the source


def _locked_entries(
    parts: dict[str, NodeIR],
) -> list[tuple[str, str, str, dict[str, Any] | None, str]]:
    """(where, source, rendered, example, node_id) for locked conditions"""
    from simulator import empty_state, eval_cond

    maybe = _settable_names(parts)
    entries: list[tuple[str, str, str, dict[str, Any] | None, str]] = []
    seen: set[tuple[str, str]] = set()

    for node_id, node in sorted(parts.items()):
        sites: list[tuple[str, dict | None]] = []
        if node.next_if:
            sites.append((f"{node_id}: next", node.next_if))
        for part in node.variants:
            for choice in all_choices(part):
                if choice.cond:
                    sites.append((f"{node_id}: choice {choice.label!r}", choice.cond))
            for cond in iter_conds(part.lines):
                sites.append((f"{node_id}: text", cond))

        for where, cond in sites:
            if not cond:
                continue
            raw = _cond_source(cond)
            if (where, raw) in seen:
                continue
            seen.add((where, raw))
            if eval_cond(cond, empty_state()):
                continue  # open at the start: nothing to unlock
            if not _cond_satisfiable(cond, maybe):
                continue  # never true: the satisfiability check owns it
            example = _example_state(cond, maybe)
            rendered = str(example) if example is not None else "(no static example)"
            entries.append((where, raw, rendered, example, node_id))
    return entries


def _locked_rows(parts: dict[str, NodeIR]) -> list[list[str]]:
    """(where, source, example) for every condition false at the start state"""
    return [[where, raw, rendered] for where, raw, rendered, _, _ in _locked_entries(parts)]


# ---------------------------------------------------------------------------
# --diff: story.json delta against an older build (design 4.2)
# ---------------------------------------------------------------------------


# what moved inside a changed node: aspect -> projection. `choices` is the
# choice structure minus its condition and effects, which report under their
# own aspect, `flags` the node-level booleans and titles; a difference no
# projection catches (a future key) still reports as `structure`
def _aspect_text(node: dict[str, Any]) -> list[Any]:
    return [variant.get("lines") for variant in node.get("variants", [])]


def _aspect_choices(node: dict[str, Any]) -> list[Any]:
    return [
        [
            {k: v for k, v in choice.items() if k not in ("if", "effects")}
            for choice in variant.get("choices", [])
        ]
        for variant in node.get("variants", [])
    ]


def _aspect_effects(node: dict[str, Any]) -> list[Any]:
    return [variant.get("effects") for variant in node.get("variants", [])] + [
        choice.get("effects")
        for variant in node.get("variants", [])
        for choice in variant.get("choices", [])
    ]


def _aspect_conditions(node: dict[str, Any]) -> list[Any]:
    return [
        choice.get("if")
        for variant in node.get("variants", [])
        for choice in variant.get("choices", [])
    ]


def _aspect_next(node: dict[str, Any]) -> list[Any]:
    return [node.get("next"), node.get("nextIf")]


def _aspect_markers(node: dict[str, Any]) -> list[Any]:
    keys = ("colour", "image", "music", "pace", "pov", "messagepov")
    return [{k: v.get(k) for k in keys} for v in node.get("variants", [])]


def _aspect_flags(node: dict[str, Any]) -> list[Any]:
    return [node.get(k) for k in ("start", "end", "revisit", "title", "chapter")]


_DIFF_ASPECTS: list[tuple[str, Callable[[dict[str, Any]], list[Any]]]] = [
    ("text", _aspect_text),
    ("choices", _aspect_choices),
    ("effects", _aspect_effects),
    ("conditions", _aspect_conditions),
    ("next", _aspect_next),
    ("markers", _aspect_markers),
    ("flags", _aspect_flags),
]


def diff_changes(
    old: dict[str, Any], new: dict[str, Any], source: str
) -> dict[str, Any]:
    """structured diff for graph/report overlays; mirrors diff_stories (4.2/4.40)"""
    old_nodes = old.get("nodes", {})
    new_nodes = new.get("nodes", {})
    added = sorted(set(new_nodes) - set(old_nodes))
    removed = sorted(set(old_nodes) - set(new_nodes))
    changed: list[dict[str, Any]] = []
    for node_id in sorted(set(old_nodes) & set(new_nodes)):
        before, after = old_nodes[node_id], new_nodes[node_id]
        if before == after:
            continue
        aspects = [
            name for name, project in _DIFF_ASPECTS if project(before) != project(after)
        ]
        changed.append({"id": node_id, "aspects": aspects or ["structure"]})

    def endings(entry: dict[str, Any]) -> dict[str, str]:
        catalogue = entry.get("meta", {}).get("endings", [])
        return {e.get("id"): e.get("title", "") for e in catalogue}

    old_ends, new_ends = endings(old), endings(new)
    end_added = sorted(set(new_ends) - set(old_ends))
    end_removed = sorted(set(old_ends) - set(new_ends))
    end_retitle = [
        {"id": i, "before": old_ends[i], "after": new_ends[i]}
        for i in sorted(set(old_ends) & set(new_ends))
        if old_ends[i] != new_ends[i]
    ]
    return {
        "source": source,
        "added": added,
        "removed": removed,
        "changed": changed,
        "changed_ids": [entry["id"] for entry in changed],
        "endings_added": end_added,
        "endings_removed": end_removed,
        "endings_retitled": end_retitle,
    }


def diff_stories(old: dict[str, Any], new: dict[str, Any], source: str) -> str:
    """Report what moved between two story.json dicts (design 4.2)"""

    old_nodes = old.get("nodes", {})
    new_nodes = new.get("nodes", {})
    added = sorted(set(new_nodes) - set(old_nodes))
    removed = sorted(set(old_nodes) - set(new_nodes))
    changed: list[tuple[str, list[str]]] = []
    for node_id in sorted(set(old_nodes) & set(new_nodes)):
        before, after = old_nodes[node_id], new_nodes[node_id]
        if before == after:
            continue
        aspects = [
            name for name, project in _DIFF_ASPECTS if project(before) != project(after)
        ]
        changed.append((node_id, aspects or ["structure"]))

    def endings(entry: dict[str, Any]) -> dict[str, str]:
        catalogue = entry.get("meta", {}).get("endings", [])
        return {e.get("id"): e.get("title", "") for e in catalogue}

    old_ends, new_ends = endings(old), endings(new)
    end_added = sorted(set(new_ends) - set(old_ends))
    end_removed = sorted(set(old_ends) - set(new_ends))
    end_retitle = [
        (i, old_ends[i], new_ends[i])
        for i in sorted(set(old_ends) & set(new_ends))
        if old_ends[i] != new_ends[i]
    ]

    header = f"Diff against {source}"
    if not (added or removed or changed or end_added or end_removed or end_retitle):
        return (
            f"{header}\n"
            f"  no differences ({len(new_nodes)} nodes, {len(new_ends)} endings)"
        )

    lines = [
        header,
        (
            f"  nodes {len(old_nodes)} -> {len(new_nodes)}, "
            f"endings {len(old_ends)} -> {len(new_ends)}"
        ),
    ]
    if added:
        lines.append("  + nodes: " + ", ".join(added))
    if removed:
        lines.append("  - nodes: " + ", ".join(removed))
    for node_id, aspects in changed:
        lines.append(f"  ~ {node_id}: {', '.join(aspects)}")
    if end_added:
        lines.append(
            "  + endings: " + ", ".join(f'{i} "{new_ends[i]}"' for i in end_added)
        )
    if end_removed:
        lines.append("  - endings: " + ", ".join(end_removed))
    for i, before, after in end_retitle:
        lines.append(f'  ~ ending {i}: "{before}" -> "{after}"')
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# --watch: serve site/ with rebuild + live reload (design 4.2)
# ---------------------------------------------------------------------------

RELOAD_SCRIPT = (
    b'<script>new EventSource("/__reload").onmessage=()=>location.reload();</script>'
)

_watch = {"error": None, "lock": threading.Lock()}


class _ReloadHub:
    """SSE subscribers the poller notifies after every rebuild"""

    def __init__(self) -> None:
        self._subs: list[Any] = []
        self._lock = threading.Lock()

    def add(self, writer: Any) -> None:
        with self._lock:
            self._subs.append(writer)

    def remove(self, writer: Any) -> None:
        with self._lock:
            if writer in self._subs:
                self._subs.remove(writer)

    def broadcast(self) -> None:
        with self._lock:
            subs, self._subs = list(self._subs), list(self._subs)
        for writer in subs:
            try:
                writer.write(b"data: reload\n\n")
                writer.flush()
            except OSError:
                self.remove(writer)


def _watch_handler(hub: _ReloadHub) -> type[SimpleHTTPRequestHandler]:
    class WatchHandler(SimpleHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:  # keep the console readable
            pass

        def do_GET(self) -> None:
            if self.path.split("?")[0] == "/__reload":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                hub.add(self.wfile)
                try:
                    while True:
                        time.sleep(15)
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                except OSError:
                    hub.remove(self.wfile)
                return

            target = Path(self.translate_path(self.path))
            if target.is_file() and target.suffix == ".html":
                body = target.read_bytes()
                injection = RELOAD_SCRIPT
                error = _watch["error"]
                if error:
                    overlay = (
                        '<div style="position:fixed;left:0;right:0;bottom:0;'
                        "max-height:40vh;overflow:auto;background:#2a0000;"
                        "color:#f9a;font:12px monospace;padding:.6rem;"
                        'z-index:9999;white-space:pre-wrap">build failed:\n'
                        + html.escape(str(error)[-4000:])
                        + "</div>"
                    )
                    injection = overlay.encode() + injection
                if b"</body>" in body:
                    body = body.replace(b"</body>", injection + b"</body>", 1)
                else:
                    body += injection
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            super().do_GET()

    return WatchHandler


def _rebuild(cmd: list[str], hub: _ReloadHub) -> bool:
    """run the compiler as a subprocess; True when the build passed"""
    print("rebuilding...", flush=True)
    done = subprocess.run(cmd, check=False, capture_output=True, text=True)
    output = (done.stdout + done.stderr).strip()
    with _watch["lock"]:
        if done.returncode:
            tail = "\n".join(output.splitlines()[-15:])
            _watch["error"] = tail
            print(tail, flush=True)
        else:
            _watch["error"] = None
            print("build ok", flush=True)
    hub.broadcast()
    return done.returncode == 0


def _watched_files(story_dir: Path) -> dict[Path, float]:
    files: dict[Path, float] = {}
    watched = list(story_dir.glob("**/*.md")) + [story_dir / "config.yaml"]
    for pattern in ("config.yaml", "site/named_colours"):
        watched.extend(Path(".").glob(pattern))
    for path in watched:
        try:
            files[path] = path.stat().st_mtime
        except OSError:
            continue
    return files


def run_watch(port: int, cmd: list[str], story_dir: Path) -> None:
    """serve site/ on :port, rebuilding on story/config/colour changes (4.2)"""
    hub = _ReloadHub()
    _rebuild(cmd, hub)  # serve a fresh artifact before the first edit

    def poll() -> None:
        known = _watched_files(story_dir)
        while True:
            time.sleep(0.5)
            try:
                current = _watched_files(story_dir)
            except OSError:
                continue
            if current != known:
                known = current
                _rebuild(cmd, hub)

    threading.Thread(target=poll, daemon=True).start()

    handler = _watch_handler(hub)
    server = ThreadingHTTPServer(
        ("", port), functools.partial(handler, directory=str(OUT_DIR))
    )
    print(f"watching {story_dir}/, config.yaml and site/named_colours", flush=True)
    print(f"serving site/ on http://localhost:{port}/ (Ctrl+C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
