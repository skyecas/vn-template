"""Analysis tool outputs: graph files, report page, watch server (design 4.2)."""

from __future__ import annotations

import functools
import html
import math
import subprocess
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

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
<html lang="en">
<head>
<meta charset="utf-8">
<title>vn-template story graph</title>
<style>
  body { font: 15px/1.5 system-ui, sans-serif; margin: 0; color: #222;
         background: #f7f8fa; }
  header { padding: .5rem 1rem; border-bottom: 2px solid #444;
           display: flex; gap: 1rem; align-items: baseline; }
  h1 { font-size: 17px; margin: 0; }
  .muted { color: #777; font-style: italic; font-size: 13px; }
  #filter { padding: .3rem .5rem; border: 1px solid #ccc; border-radius: 4px;
            font-size: 14px; }
  main { display: flex; height: calc(100vh - 46px); }
  #canvas { flex: 1; cursor: grab; touch-action: none; }
  #canvas.panning { cursor: grabbing; }
  #panel { width: 22rem; border-left: 1px solid #ccc; background: #fff;
           padding: 1rem; overflow: auto; font-size: 14px; }
  #panel h2 { font-size: 16px; margin: 0 0 .5rem; word-break: break-all; }
  pre { background: #f4f4f4; padding: .5rem; border-radius: 4px;
        white-space: pre-wrap; font-size: 12px; }
  .tag { display: inline-block; padding: 0 .45rem; border-radius: 8px;
         font-size: 12px; margin: 0 .4rem .4rem 0; }
  .tag.start { background: #9f9; }
  .tag.end { background: #f99; }
  .tag.warn { background: #e55; color: #fff; }
  .hit { color: #c00; margin: .25rem 0; font-size: 13px; }
  .node { cursor: pointer; }
  .node .label { font: 13px system-ui, sans-serif; fill: #1c2733;
                 pointer-events: none; }
  .node .label-id { font-weight: 700; }
  .node .label2 { fill: #5b6b7d; font-size: 11.5px; }
  .node .label-end { fill: #b3261e; font-size: 11px; font-weight: 700;
                     letter-spacing: .08em; }
  .node .label-start { fill: #27803a; font-size: 11px; font-weight: 700;
                       letter-spacing: .08em; }
  .node .count { font: bold 11px system-ui, sans-serif; fill: #fff;
                 pointer-events: none; }
  .node rect { fill: #ffffff; stroke: #7a8aa0; stroke-width: 1.2; }
  .node polygon { fill: #eef1f6; stroke: #7a8aa0; }
  .node.start rect { fill: #dcf2dc; stroke: #27803a; stroke-width: 1.6; }
  .node.end rect { fill: #fde8e4; stroke: #c0392b; stroke-width: 2; }
  .node.missing rect { stroke-dasharray: 5 3; stroke: #9aa3ae; fill: #f1f2f4; }
  .node:hover rect, .node:hover polygon { stroke: #1a73e8; stroke-width: 2.4; }
  .node .warnbadge { fill: #d64541; stroke: #a33; }
  .rowlabel { font: 700 12px system-ui, sans-serif; fill: #9fb0c3;
              letter-spacing: .12em; }
  .edge { stroke: #93a5bb; fill: none; stroke-width: 1.3; }
  .edge.next { stroke-dasharray: 6 4; stroke: #a7b6c8; }
  .edge.call { stroke: #2563eb; stroke-width: 2.6; }
  .edge.return { stroke-dasharray: 2 3; stroke: #c05621; }
  .edge-label { font: 11.5px system-ui, sans-serif; fill: #51617a;
                paint-order: stroke; stroke: #f7f8fa; stroke-width: 4px;
                pointer-events: none; }
  .dim { opacity: .07; }
  .match rect, .match polygon { stroke: #1a73e8; stroke-width: 3; }
  .legend { display: inline-flex; gap: .4rem; align-items: center;
            font-size: 12px; color: #51617a; }
  .swatch { display: inline-block; width: .8rem; height: .8rem;
            border-radius: 3px; border: 1.5px solid #7a8aa0; background: #fff; }
  .swatch.start { background: #dcf2dc; border-color: #27803a; }
  .swatch.end { background: #fde8e4; border-color: #c0392b; }
  .swatch.missing { background: #f1f2f4; border-style: dashed; }
  .modebtn { padding: .25rem .6rem; border: 1px solid #b8c4d4; border-radius: 4px;
             background: #fff; color: #51617a; font-size: 13px; cursor: pointer; }
  .modebtn.active { background: #2563eb; border-color: #2563eb; color: #fff; }
  .state-node rect { fill: #eef4ff; stroke: #2563eb; }
  .state-node .label { font-size: 12px; }
  .edge.state-set { stroke: #0e9f8a; stroke-width: 1.6; }
  .edge.state-read { stroke: #2563eb; stroke-dasharray: 5 4; }
</style>
</head>
<body>
<header>
  <h1>Story graph</h1>
  <span class="muted">generated __GENERATED__</span>
  <span class="muted" id="counts"></span>
  <span class="legend"><span class="swatch start"></span>start
  <span class="swatch end"></span>ending
  <span class="swatch missing"></span>missing</span>
  <input id="filter" placeholder="filter nodes..." autocomplete="off">
  <button id="mode-chapters" class="modebtn active">Chapters</button>
  <button id="mode-states" class="modebtn">States</button>
</header>
<main>
  <svg id="canvas" xmlns="http://www.w3.org/2000/svg"></svg>
  <aside id="panel"><h2>Node</h2><p class="muted">click a node: source,
  first lines and warnings appear here</p></aside>
</main>
<script>
const DATA = __DATA__;
const NS = "http://www.w3.org/2000/svg";
const byId = {};
DATA.nodes.forEach(n => byId[n.id] = n);

// --- layout: fixed chapter rows: every node sits 260px below the
// previous chapter number, and all nodes sharing a chapter number
// share one row (width carries the route spread). Within a row,
// barycenter sweeps (neighbours in the rows above/below pull the
// order) minimise crossings; unnumbered nodes fall back to their
// longest-path depth as the row index ---
const depth = {};
const queue = [];
DATA.nodes.filter(n => n.start).forEach(n => { depth[n.id] = 0; queue.push(n.id); });
let guard = 0;
while (queue.length && guard++ < 10000) {
  const id = queue.shift();
  DATA.edges.forEach(e => {
    if (e.from !== id) return;
    const nd = depth[id] + 1;
    if (depth[e.to] === undefined || nd > depth[e.to]) { depth[e.to] = nd; queue.push(e.to); }
  });
}
const reachedDepth = Math.max(0, ...Object.values(depth));
DATA.nodes.forEach(n => { if (depth[n.id] === undefined) depth[n.id] = reachedDepth + 1; });
DATA.nodes.forEach(n => {
  const m = /^ch-(\\d+)/.exec(n.id);
  n.row = m ? Number(m[1]) : depth[n.id];
});
const layers = {};
DATA.nodes.forEach(n => { (layers[n.row] ??= []).push(n); });
Object.values(layers).forEach(ns =>
  ns.sort((a, b) => a.id.localeCompare(b.id, undefined, {numeric: true})));
const rowKeys = Object.keys(layers).map(Number).sort((a, b) => a - b);
const maxLayer = Math.max(1, ...Object.values(layers).map(ns => ns.length));
const minRow = rowKeys.length ? rowKeys[0] : 0;
const maxRow = rowKeys.length ? rowKeys[rowKeys.length - 1] : 0;
let W = Math.max(820, maxLayer * 400 + 280);
const ROW_H = 170;
let H = 200 + (maxRow - minRow + 1) * ROW_H;
DATA.nodes.forEach(n => {
  const longest = Math.max(n.id.length, (n.title || "").length,
    ((n.chapter || "") + " " + (n.pov || "")).length);
  n.rx = Math.min(175, Math.max(70, longest * 3.6 + 18));
  n.ry = n.title ? 46 : 34;
});
// barycenter ordering: alternate top-down (predecessor pull) and
// bottom-up (successor pull) sweeps over the initial id order
const preds = {}, succs = {};
DATA.edges.forEach(e => {
  if (!byId[e.from] || !byId[e.to]) return;
  (succs[e.from] ??= []).push(e.to);
  (preds[e.to] ??= []).push(e.from);
});
function rowPositions() {
  const pos = {};
  Object.values(layers).forEach(ns => ns.forEach((n, i) => { pos[n.id] = i; }));
  return pos;
}
function barycenterSort(row, neighbours) {
  const pos = rowPositions();
  const centre = (row.length - 1) / 2;
  row.sort((a, b) => {
    const avg = n => {
      const ns = neighbours[n.id] || [];
      return ns.length
        ? ns.reduce((s, id) => s + (pos[id] ?? centre), 0) / ns.length
        : pos[n.id];
    };
    return avg(a) - avg(b);
  });
}
for (let sweep = 0; sweep < 3; sweep++) {
  rowKeys.forEach(r => barycenterSort(layers[r], preds));
  [...rowKeys].reverse().forEach(r => barycenterSort(layers[r], succs));
}
Object.entries(layers).forEach(([d, ns]) => {
  ns.forEach(n => { n.y = 150 + (Number(d) - minRow) * ROW_H; });
});
// parent-anchored x: children sit beneath their parents (mean of
// above-row predecessors), then each row is spread to the minimum
// column spacing left-to-right and clamped into the canvas. Rows
// are never centred as a block, so a main line runs straight down
// and endings hang beside it instead of appearing to continue it.
rowKeys.forEach(r => {
  const ns = layers[r];
  ns.forEach((n, i) => {
    const ps = (preds[n.id] || []).filter(id => byId[id] && byId[id].row < r);
    n.x = ps.length
      ? ps.reduce((s, id) => s + byId[id].x, 0) / ps.length
      : W / 2 + (i - (ns.length - 1) / 2) * 400;
  });
  for (let i = 1; i < ns.length; i++) {
    if (ns[i].x < ns[i - 1].x + 400) ns[i].x = ns[i - 1].x + 400;
  }
  if (ns.length) {
    const over = ns[ns.length - 1].x - (W - 200);
    if (over > 0) ns.forEach(n => { n.x -= over; });
    const under = 200 - ns[0].x;
    if (under > 0) ns.forEach(n => { n.x += under; });
  }
});

// --- render ---
const svg = document.getElementById("canvas");
svg.setAttribute("width", "100%");
svg.setAttribute("height", "100%");
const defs = document.createElementNS(NS, "defs");
defs.innerHTML =
  '<marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" ' +
  'markerWidth="7" markerHeight="7" orient="auto-start-reverse">' +
  '<path d="M0,0 L10,5 L0,10 z" fill="#888"/></marker>';
svg.appendChild(defs);
const vp = document.createElementNS(NS, "g");
svg.appendChild(vp);
const bandG = document.createElementNS(NS, "g");
rowKeys.forEach((r, ri) => {
  const y = 150 + (r - minRow) * ROW_H;
  const band = document.createElementNS(NS, "rect");
  band.setAttribute("x", 0); band.setAttribute("y", y - ROW_H / 2);
  band.setAttribute("width", W); band.setAttribute("height", ROW_H);
  band.setAttribute("fill", ri % 2 ? "#eef1f6" : "#ffffff");
  bandG.appendChild(band);
  const lab = document.createElementNS(NS, "text");
  lab.setAttribute("class", "rowlabel");
  lab.setAttribute("x", 14); lab.setAttribute("y", y - ROW_H / 2 + 20);
  lab.textContent = String(r);
  bandG.appendChild(lab);
});
vp.appendChild(bandG);

const edgeEls = [];
DATA.edges.forEach(e => {
  const s = byId[e.from], t = byId[e.to];
  if (!s || !t) return;
  const line = document.createElementNS(NS, "line");
  line.setAttribute("class", "edge " + e.style);
  line.setAttribute("marker-end", "url(#arrow)");
  const label = document.createElementNS(NS, "text");
  label.setAttribute("class", "edge-label");
  label.setAttribute("text-anchor", "middle");
  label.textContent = e.style === "next" ? "" : e.label;
  vp.appendChild(line);
  vp.appendChild(label);
  edgeEls.push({e, line, label});
});

const nodeEls = {};
function focusNode(id) {
  if (document.getElementById("filter").value.trim()) return;
  const keep = new Set(id ? [id, ...(preds[id] || []), ...(succs[id] || [])] : []);
  Object.entries(nodeEls).forEach(([nid, {g}]) =>
    g.classList.toggle("dim", !!id && !keep.has(nid)));
  edgeEls.forEach(({e, line, label}) => {
    const on = !id || e.from === id || e.to === id;
    line.classList.toggle("dim", !!id && !on);
    label.classList.toggle("dim", !!id && !on);
  });
}
function shapeFor(n) {
  if (n.id === "__return__") {
    const poly = document.createElementNS(NS, "polygon");
    poly.setAttribute("points", "0,-24 52,0 0,24 -52,0");
    return poly;
  }
  if (n.missing) {
    const rect = document.createElementNS(NS, "rect");
    rect.setAttribute("x", -n.rx); rect.setAttribute("y", -n.ry);
    rect.setAttribute("width", n.rx * 2); rect.setAttribute("height", n.ry * 2);
    rect.setAttribute("rx", 4);
    return rect;
  }
  const rect = document.createElementNS(NS, "rect");
  rect.setAttribute("x", -n.rx); rect.setAttribute("y", -n.ry);
  rect.setAttribute("width", n.rx * 2); rect.setAttribute("height", n.ry * 2);
  rect.setAttribute("rx", 10);
  return rect;
}
DATA.nodes.forEach(n => {
  const g = document.createElementNS(NS, "g");
  g.setAttribute("class", "node" + (n.start ? " start" : "") +
    (n.end ? " end" : "") + (n.missing ? " missing" : ""));
  g.appendChild(shapeFor(n));
  const label = document.createElementNS(NS, "text");
  label.setAttribute("class", "label");
  label.setAttribute("text-anchor", "middle");
  const labelLines = [n.id];
  if (n.title && n.title !== n.id) labelLines.push(n.title.length > 30 ? n.title.slice(0, 29) + "\u2026" : n.title);
  const meta = [n.chapter, n.pov].filter(Boolean).join(" \u00b7 ") +
    ((n.choices || []).length ? ` \u00b7 ${n.choices.length} choice${n.choices.length > 1 ? "s" : ""}` : "");
  if (meta) labelLines.push(meta);
  const srCount = (n.sets || []).length + (n.reads || []).length;
  if (srCount) labelLines.push(srCount + " state touches");
  const outCount = (succs[n.id] || []).length;
  if (outCount) labelLines.push(outCount + (outCount > 1 ? " exits" : " exit"));
  if (n.end) labelLines.push("ending");
  if (n.start) labelLines.push("start");
  label.setAttribute("y", -((labelLines.length - 1) * 7));
  labelLines.forEach((text, li) => {
    const tsp = document.createElementNS(NS, "tspan");
    tsp.setAttribute("class", li === 0 ? "label-id"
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
  g.addEventListener("pointerenter", () => focusNode(n.id));
  g.addEventListener("pointerleave", () => focusNode(null));
  vp.appendChild(g);
  nodeEls[n.id] = {g, n};
});

function placeEdges() {
  edgeEls.forEach(({e, line, label}) => {
    const s = byId[e.from], t = byId[e.to];
    let dx = t.x - s.x, dy = t.y - s.y;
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
placeEdges();

document.getElementById("counts").textContent =
  DATA.nodes.length + " nodes, " + DATA.edges.length + " edges" +
  (DATA.badges ? ", " + DATA.badges + " warnings" : "");


// --- states mode: flags/vars/mood-rel buckets as their own layer ---
let viewMode = "chapters";
const chapterW = W, chapterH = H;
let stateBuilt = false, stateGroup = null, stateW = W, stateH = H, stateCount = 0;
function buildStates() {
  const names = new Set();
  DATA.nodes.forEach(n => {
    (n.sets || []).forEach(s => names.add(s));
    (n.reads || []).forEach(s => names.add(s));
  });
  const states = [...names].sort();
  stateCount = states.length;
  const byDepth = {};
  DATA.nodes.forEach(n => { const d = depth[n.id] ?? 0; (byDepth[d] ??= []).push(n); });
  const pos = {};
  let maxCol = 0;
  Object.entries(byDepth).forEach(([d, ns]) => {
    maxCol = Math.max(maxCol, ns.length);
    ns.slice().sort((a, b) => a.id.localeCompare(b.id)).forEach((n, i) => {
      pos[n.id] = {x: 620 + Number(d) * 380, y: 110 + i * 58};
    });
  });
  states.forEach((s, i) => { pos["state:" + s] = {x: 230, y: 110 + i * 58}; });
  stateW = 620 + Object.keys(byDepth).length * 380 + 260;
  stateH = 220 + Math.max(states.length, maxCol) * 58;
  const g = document.createElementNS(NS, "g");
  const mkLine = (x1, y1, x2, y2, cls) => {
    const line = document.createElementNS(NS, "line");
    line.setAttribute("class", "edge " + cls);
    line.setAttribute("x1", x1); line.setAttribute("y1", y1);
    line.setAttribute("x2", x2); line.setAttribute("y2", y2);
    g.appendChild(line);
  };
  DATA.nodes.forEach(n => {
    const c = pos[n.id];
    if (!c) return;
    (n.sets || []).forEach(s => { const t2 = pos["state:" + s]; if (t2) mkLine(c.x, c.y, t2.x, t2.y, "state-set"); });
    (n.reads || []).forEach(s => { const t2 = pos["state:" + s]; if (t2) mkLine(t2.x, t2.y, c.x, c.y, "state-read"); });
  });
  const mkBox = (x, y, w, h, idText, subText, cls) => {
    const bg = document.createElementNS(NS, "g");
    bg.setAttribute("class", cls);
    const rect = document.createElementNS(NS, "rect");
    rect.setAttribute("x", -w / 2); rect.setAttribute("y", -h / 2);
    rect.setAttribute("width", w); rect.setAttribute("height", h);
    rect.setAttribute("rx", 8);
    bg.appendChild(rect);
    const lab = document.createElementNS(NS, "text");
    lab.setAttribute("class", "label");
    lab.setAttribute("text-anchor", "middle");
    lab.setAttribute("y", subText ? -2 : 4);
    const idLine = document.createElementNS(NS, "tspan");
    idLine.setAttribute("class", "label-id");
    idLine.setAttribute("x", 0);
    idLine.textContent = idText.length > 34 ? idText.slice(0, 33) + "\u2026" : idText;
    lab.appendChild(idLine);
    if (subText) {
      const sub = document.createElementNS(NS, "tspan");
      sub.setAttribute("class", "label2");
      sub.setAttribute("x", 0); sub.setAttribute("dy", 14);
      sub.textContent = subText;
      lab.appendChild(sub);
    }
    bg.appendChild(lab);
    bg.setAttribute("transform", "translate(" + x + "," + y + ")");
    g.appendChild(bg);
  };
  DATA.nodes.forEach(n => {
    const c = pos[n.id];
    if (!c) return;
    mkBox(c.x, c.y, 340, 44, n.id, (n.choices || []).length + " choices", "node");
  });
  states.forEach(s => {
    const c = pos["state:" + s];
    mkBox(c.x, c.y, 340, 36, s, null, "node state-node");
  });
  g.style.display = "none";
  vp.appendChild(g);
  stateGroup = g;
}
function setMode(m) {
  viewMode = m;
  document.getElementById("mode-chapters").classList.toggle("active", m === "chapters");
  document.getElementById("mode-states").classList.toggle("active", m === "states");
  if (m === "states" && !stateBuilt) { buildStates(); stateBuilt = true; }
  const showStates = m === "states";
  Object.values(nodeEls).forEach(({g}) => { g.style.display = showStates ? "none" : ""; });
  edgeEls.forEach(({line, label}) => {
    line.style.display = showStates ? "none" : "";
    label.style.display = showStates ? "none" : "";
  });
  if (stateGroup) stateGroup.style.display = showStates ? "" : "none";
  W = showStates ? stateW : chapterW;
  H = showStates ? stateH : chapterH;
  document.getElementById("counts").textContent = showStates
    ? stateCount + " states, " + DATA.nodes.length + " chapters (teal = sets, blue dashed = reads)"
    : DATA.nodes.length + " nodes, " + DATA.edges.length + " edges" + (DATA.badges ? ", " + DATA.badges + " warnings" : "");
  fitView();
}
document.getElementById("mode-chapters").addEventListener("click", () => setMode("chapters"));
document.getElementById("mode-states").addEventListener("click", () => setMode("states"));

// --- panel ---
const panel = document.getElementById("panel");
function hintOf(choice) {
  const cap = s => s ? s.charAt(0).toUpperCase() + s.slice(1) : s;
  const words = {happy:"happier",sad:"sadder",angry:"angrier",anxious:"more anxious",calm:"calmer",content:"more content",excited:"more excited",confused:"more confused",frustrated:"more frustrated",lonely:"lonelier",determined:"more determined",powerless:"more powerless",confident:"more confident",surprised:"more surprised",disgusted:"more disgusted",trusting:"more trusting",submitting:"more submissive",resisting:"more resistant",horny:"hornier"};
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
      const phrases = {
        closeness: up ? `${A} feels closer to ${B}` : `${A} feels more distant from ${B}`,
        clarity: up ? `${A} has fewer unsaid things with ${B}` : `${A} has more unsaid things with ${B}`,
        stability: up ? `${A}'s trust in ${B} steadies` : `${A}'s trust in ${B} wobbles`,
        affect: up ? `${A} feels warmer toward ${B}` : `${A} feels cooler toward ${B}`,
        power: up ? `${B} holds more power` : `${A} holds more power`,
      };
      if (phrases[fx.axis]) hints.push(phrases[fx.axis]);
    }
    if (hints.length >= 3) break;
  }
  return hints.join("; ");
}
function select(n) {
  panel.innerHTML = "";
  const h = document.createElement("h2");
  h.textContent = n.id;
  panel.appendChild(h);
  const tags = document.createElement("p");
  if (n.start) {
    const s = document.createElement("span");
    s.className = "tag start"; s.textContent = "start";
    tags.appendChild(s);
  }
  if (n.end) {
    const e = document.createElement("span");
    e.className = "tag end"; e.textContent = "end";
    tags.appendChild(e);
  }
  if (n.records.length) {
    const w = document.createElement("span");
    w.className = "tag warn";
    w.textContent = n.records.length + " warning" +
      (n.records.length > 1 ? "s" : "");
    tags.appendChild(w);
  }
  panel.appendChild(tags);
  const meta = document.createElement("p");
  meta.className = "muted";
  meta.textContent = [n.title, n.chapter, n.pov].filter(Boolean).join(" \u00b7 ");
  if (meta.textContent) panel.appendChild(meta);
  const ins = DATA.edges.filter(e => e.to === n.id);
  if (ins.length) {
    const h = document.createElement("h3");
    h.textContent = "entrances";
    panel.appendChild(h);
    const ul = document.createElement("ul");
    const seenFrom = new Set();
    ins.forEach(e => {
      if (seenFrom.has(e.from)) return;
      seenFrom.add(e.from);
      const li = document.createElement("li");
      li.textContent = e.from + " \u2192 " + e.label;
      ul.appendChild(li);
    });
    panel.appendChild(ul);
  }
  const outs = DATA.edges.filter(e => e.from === n.id);
  if (outs.length) {
    const h = document.createElement("h3");
    h.textContent = "exits";
    panel.appendChild(h);
    const ul = document.createElement("ul");
    outs.forEach(e => {
      const li = document.createElement("li");
      li.textContent = `${e.label} \u2192 ${e.to}`;
      ul.appendChild(li);
    });
    panel.appendChild(ul);
  }
  if ((n.choices || []).length) {
    const h = document.createElement("h3");
    h.textContent = "choices here";
    panel.appendChild(h);
    const ul = document.createElement("ul");
    n.choices.forEach(c => {
      const li = document.createElement("li");
      let text = c.label + (c.to ? " \u2192 " + c.to : " (inline, reconvenes)");
      if (c.cond) text += "  [" + c.cond + "]";
      if (c.lock) text += "  lock: " + c.lock;
      const hint = hintOf(c);
      if (hint) text += "  \u00b7 " + hint;
      li.textContent = text;
      ul.appendChild(li);
    });
    panel.appendChild(ul);
  }
  if ((n.spends || []).length) {
    const h = document.createElement("h3");
    h.textContent = "state spent here";
    panel.appendChild(h);
    const ul = document.createElement("ul");
    n.spends.forEach(s => {
      const li = document.createElement("li");
      li.textContent = s;
      ul.appendChild(li);
    });
    panel.appendChild(ul);
  }
  for (const [title, key] of [["sets here", "sets"], ["reads here", "reads"]]) {
    const list = (n[key] || []).slice().sort();
    if (list.length) {
      const h = document.createElement("h3");
      h.textContent = title + " (" + list.length + ")";
      panel.appendChild(h);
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
      panel.appendChild(ul);
    }
  }
  const src = document.createElement("p");
  src.className = "muted";
  src.textContent = n.file ? n.file + ":" + n.line : "synthetic node";
  panel.appendChild(src);
  if (n.excerpt.length) {
    const pre = document.createElement("pre");
    pre.textContent = n.excerpt.join("\\n");
    panel.appendChild(pre);
  }
  n.records.forEach(r => {
    const p = document.createElement("p");
    p.className = "hit";
    p.textContent = r.message;
    panel.appendChild(p);
  });
}

// --- pan, zoom, drag, click (all in screen px; world maps as w*k + t) ---
let tx = 0, ty = 0, k = 1;
function apply() {
  vp.setAttribute("transform", `translate(${tx},${ty}) scale(${k})`);
}
function fitView() {
  const rect = svg.getBoundingClientRect();
  const fitK = Math.min(rect.width / W, rect.height / H);
  // a long linear story fits only at unreadable scale: prefer reading
  // size centred on the start and let the author pan/zoom out
  k = fitK >= 0.45 ? Math.min(1, fitK) : 1;
  const anchor = DATA.nodes.find(n => n.start) || DATA.nodes[0];
  const ax = k < 1 ? W / 2 : (anchor ? anchor.x : W / 2);
  const ay = k < 1 ? H / 2 : (anchor ? anchor.y : H / 2);
  tx = rect.width / 2 - ax * k;
  ty = rect.height / 2 - ay * k;
  apply();
}
fitView();
const wanted = new URLSearchParams(location.search).get("node");
if (wanted && byId[wanted]) {
  const n = byId[wanted];
  const rect = svg.getBoundingClientRect();
  tx = rect.width / 2 - n.x * k;
  ty = rect.height / 2 - n.y * k;
  apply();
  select(n);
}

svg.addEventListener("wheel", e => {
  e.preventDefault();
  const rect = svg.getBoundingClientRect();
  const mx = e.clientX - rect.left, my = e.clientY - rect.top;
  const nk = Math.min(8, Math.max(0.1, k * Math.exp(-e.deltaY * 0.001)));
  tx = mx - (mx - tx) * (nk / k);
  ty = my - (my - ty) * (nk / k);
  k = nk;
  apply();
}, {passive: false});

let mode = null, dragged = null, moved = 0, lastX = 0, lastY = 0;
svg.addEventListener("pointerdown", e => {
  const g = e.target.closest(".node");
  lastX = e.clientX; lastY = e.clientY; moved = 0;
  if (g) {
    mode = "node";
    dragged = nodeEls[Object.keys(nodeEls).find(id => nodeEls[id].g === g)];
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
    tx += dx;
    ty += dy;
    apply();
  } else if (dragged && moved > 4) {
    dragged.n.x += dx / k;
    dragged.n.y += dy / k;
    dragged.g.setAttribute(
      "transform", `translate(${dragged.n.x},${dragged.n.y})`);
    placeEdges();
  }
});
svg.addEventListener("pointerup", e => {
  if (mode === "node" && dragged && moved <= 4) select(dragged.n);
  mode = null; dragged = null;
  svg.classList.remove("panning");
});

// --- filter ---
document.getElementById("filter").addEventListener("input", e => {
  const q = e.target.value.trim().toLowerCase();
  const match = {};
  DATA.nodes.forEach(n => match[n.id] = q && [n.id, n.title, n.chapter, n.pov].filter(Boolean).join(" ").toLowerCase().includes(q));
  Object.entries(nodeEls).forEach(([id, {g}]) => {
    g.classList.toggle("dim", !!q && !match[id]);
    g.classList.toggle("match", !!match[id]);
  });
  edgeEls.forEach(({e, line, label}) => {
    const keep = !q || (match[e.from] && match[e.to]);
    line.classList.toggle("dim", !keep);
    label.classList.toggle("dim", !keep);
  });
});
</script>
</body>
</html>
"""


def write_graph_html(parts: dict[str, NodeIR], records: list[dict[str, Any]]) -> Path:
    """graph.html: the dot graph as a self-contained interactive page (4.2)

    Records come from the same mapping `--diagnostics` serialises, so a
    badge on a node and an editor's underline are the same hit.
    """
    from json import dumps

    from .emit import node_title

    edges = _graph_edges(parts)
    badges = _record_nodes(parts, records)

    nodes: list[dict[str, Any]] = []
    for name, node in sorted(parts.items()):
        excerpt = (
            [f"{line_no}: {text}" for line_no, text in node.variants[0].src[:5]]
            if node.variants
            else []
        )
        spends: list[str] = []
        for variant in node.variants:
            for _, line_text in variant.src:
                stripped = line_text.strip()
                if stripped.startswith(("/mood ", "/rel ")):
                    cleaned = stripped.lstrip("/").strip()
                    # /choices then-block lines arrive indented; the strip
                    # above already handles the common flush forms
                    if cleaned not in spends:
                        spends.append(cleaned)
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
        sets_all: set[str] = set()
        reads_all: set[str] = set()

        def _collect_fx(lines):
            for line in lines or []:
                for tok in line:
                    if not isinstance(tok, dict):
                        continue
                    if tok.get("t") == "fx":
                        yield tok
                    for key in ("then", "else"):
                        yield from _collect_fx(tok.get(key) or [])
                    for branch in tok.get("branches") or []:
                        yield from _collect_fx(branch)
                    for choice in tok.get("choices") or []:
                        yield from _collect_fx(choice.get("then") or [])

        def _cond_buckets(cond, acc):
            if isinstance(cond, dict):
                if cond.get("op") == "mood_char":
                    acc.add(f"mood.{cond.get('char')}")
                elif cond.get("op") == "rel_pair":
                    acc.add(f"relationship.{cond.get('a')}.{cond.get('b')}")
                for v in cond.values():
                    _cond_buckets(v, acc)
            elif isinstance(cond, list):
                for v in cond:
                    _cond_buckets(v, acc)

        for variant in node.variants:
            sets_all |= _part_writes(variant)
            all_fx = list(variant.effects or [])
            all_fx += [e for c in all_choices(variant) for e in (c.effects or [])]
            all_fx += list(_collect_fx(variant.lines))
            for fx in all_fx:
                op = fx.get("op") or ""
                if op.startswith("mood_"):
                    sets_all.add(f"mood.{fx.get('char')}")
                elif op.startswith("rel_"):
                    sets_all.add(f"relationship.{fx.get('a')}.{fx.get('b')}")
            for cond in variant_conds(variant):
                reads_all |= _all_reads(cond)
                _cond_buckets(cond, reads_all)

        nodes.append(
            {
                "id": name,
                "file": str(node.filepath),
                "line": node.line,
                "start": node.is_start,
                "end": node.is_end,
                "title": node_title(node),
                "chapter": node.chapter,
                "pov": node.variants[0].pov if node.variants else None,
                "choices": choices_payload,
                "spends": spends,
                "sets": sorted(sets_all),
                "reads": sorted(reads_all),
                "excerpt": excerpt,
                "records": badges.get(name, []),
            }
        )
    # the synthetic pop target, and stubs for links no part answers to
    ids = {node["id"] for node in nodes}
    # the synthetic pop target is not a node in the HTML graph;
    # return edges are filtered out below (the dot graph keeps both)
    ids.add(RETURN_NODE)
    for source, target, _, _ in edges:
        for missing in (source, target):
            if missing not in ids:
                ids.add(missing)
                nodes.append(
                    {
                        "id": missing,
                        "file": "",
                        "line": 0,
                        "start": False,
                        "end": False,
                        "missing": True,
                        "excerpt": ["linked but not found in the story"],
                        "records": badges.get(missing, []),
                    }
                )

    payload = {
        "nodes": nodes,
        "edges": [
            {"from": source, "to": target, "label": label, "style": style}
            for source, target, label, style in edges
            if style != "return"
        ],
        "badges": sum(len(hit) for hit in badges.values()),
    }
    # `<` never survives into the script: a stray </script> in prose
    # must not end the page early
    encoded = dumps(payload).replace("<", "\\u003c")
    document = GRAPH_TEMPLATE.replace("__DATA__", encoded).replace(
        "__GENERATED__", time.strftime("%Y-%m-%d %H:%M:%S")
    )
    graph_path = OUT_DIR / "graph.html"
    graph_path.write_text(document)
    return graph_path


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
        if isinstance(cell, tuple) and len(cell) == 2 and cell[0] == "html":
            return cell[1]
        return html.escape(str(cell))

    body = "".join(
        "<tr>" + "".join(f"<td>{cell_html(cell)}</td>" for cell in row) + "</tr>"
        for row in rows
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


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


def write_report(
    parts: dict[str, NodeIR],
    result: dict[str, Any],
    records: list[dict[str, Any]],
    total_checks: int,
    suppressions: list[tuple[Suppression, bool]] | None = None,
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

    sections: list[str] = []

    # -- verdict: the answer before the data ------------------------------
    failing = len({record["check"] for record in records})
    warn_hits = sum(1 for record in records if record["severity"] == "warning")
    dead = sum(stuck.values())
    done = sum(endings.values())
    verdict = (
        f"{total_checks - failing}/{total_checks} checks pass - "
        f"{failing} failing ({warn_hits} warning hits, "
        f"{len(records) - warn_hits} error hits); "
        f"{walks} walks: {done} reached an ending ({len(endings)} distinct), "
        f"{dead} hit a dead end, {sum(capped_at.values())} capped"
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
        sections.append("<h2>Findings</h2>")
        sections.append(
            '<ul class="findings">'
            + "".join(
                f'<li class="f-bad">{html.escape(f)}</li>'
                if ("never read" in f or "missing link" in f)
                else f'<li class="f-warn">{html.escape(f)}</li>'
                if ("converged" in f or "token" in f or "never moves" in f)
                else f'<li class="f-ok">{html.escape(f)}</li>'
                if "every choice" in f
                else f"<li>{html.escape(f)}</li>"
                for f in _findings
            )
            + "</ul>"
        )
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
        [node_id, count, f"{count / walks:.1%}"]
        for node_id, count in endings.most_common()
    ]
    sections.append(f"<h2>Simulation ({walks} walks)</h2>")
    sections.append(_table(["ending", "walks", "share"], sim_rows))
    if stuck:
        detail_rows = []
        for node_id, count in stuck.most_common():
            cause, pick, tail = stuck_detail.get(node_id, ("", None, []))
            detail_rows.append([node_id, count, cause, pick or "-", " -> ".join(tail)])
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
                [[node_id, count] for node_id, count in capped_at.most_common()],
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
                    [node_id, kind, count, f"{count / walks:.1%}"]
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
        reach_rows.append([node_id, static, 0, verdict])
    sections.append(_table(["node", "static", "walks", "verdict"], reach_rows))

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
                node_id,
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
                    node_id,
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
    sections.append(
        _table(["where", "condition", "example state"], _locked_rows(parts))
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
    def _entity_card(title, counts, axes, total):
        parts = [
            f'<div class="entity"><div class="entity-head">{html.escape(title)}</div>'
        ]
        for name, n in counts.most_common(3):
            human = name.replace("_", " ")
            parts.append(
                f'<div class="shareline"><span class="share-name">{html.escape(human)}</span>'
                f"{_share_bar(n / total)}<span>{n / total:.0%}</span>"
                f"<span class='raw-count'>(x{n})</span></div>"
            )
        for axis, (lo, hi) in sorted(axes.items()):
            parts.append(
                f'<div class="axisline">{axis} {_range_bar(lo, hi)} {lo:.1f}..{hi:.1f}</div>'
            )
        parts.append("</div>")
        return "".join(parts)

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
            body_html = "".join(
                [
                    _entity_card(char, counts, entry["mood_axes"].get(char, {}), total)
                    for char, counts in sorted(entry["mood"].items())
                ]
                + [
                    _entity_card(pair, counts, entry["rel_axes"].get(pair, {}), total)
                    for pair, counts in sorted(entry["rel"].items())
                ]
            )
            cards.append(
                f'<details class="nodecard"{" open" if idx == 0 else ""}>'
                f"<summary><b>{html.escape(node_id)}</b> \u00b7 {entry['walks']} arrivals"
                f" \u00b7 {' \u00b7 '.join(html.escape(x) for x in tops)}</summary>"
                f"{body_html}</details>"
            )
        sections.append("<h2>State ranges at nodes (first arrival, sim)</h2>")
        sections.append("".join(cards))

    picked = set(heat)
    never_rows = [
        [
            node_id,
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
                ", ".join(sorted(set(grant_sites.get(aid, [])))) or "-",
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
                ", ".join(sorted(set(open_sites.get(name, [])))) or "-",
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
            body_html = "".join(
                [
                    _entity_card(char, counts, entry["mood_axes"].get(char, {}), total)
                    for char, counts in sorted(entry["mood"].items())
                ]
                + [
                    _entity_card(pair, counts, entry["rel_axes"].get(pair, {}), total)
                    for pair, counts in sorted(entry["rel"].items())
                ]
            )
            outcome_cards.append(
                f'<details class="nodecard"{" open" if idx == 0 else ""}>'
                f"<summary><b>{html.escape(key)}</b> \u00b7 {entry['walks']} walks"
                f" \u00b7 {' \u00b7 '.join(html.escape(x) for x in tops)}</summary>"
                f"{body_html}</details>"
            )
        sections.append("<h2>Moods &amp; relationships at endings</h2>")
        sections.append("".join(outcome_cards))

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
    document = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>vn-template story report</title>
<style>
  :root {{ color-scheme: dark; }}
  body {{ font: 15px/1.55 system-ui, sans-serif; margin: 0 auto; max-width: 72rem;
         padding: 2rem 1.2rem 3rem; color: #e9ebf2; background: #101218; }}
  ::selection {{ background: #6d5bd0; color: #fff; }}
  h1 {{ font-size: 1.7rem; letter-spacing: .01em; border-bottom: 2px solid #2c3348;
       padding-bottom: .5rem; margin-top: 0; }}
  h2 {{ margin-top: 2.4rem; border-bottom: 1px solid #262d3d; padding-bottom: .35rem;
       font-size: 1.15rem; color: #cfd6e8; scroll-margin-top: 5.5rem; }}
  h3 {{ color: #aab4cc; margin-top: 1.4rem; }}
  a {{ color: #b7a6ff; }}
  .verdict {{ font-size: 15px; font-weight: 600; color: #e9ebf2;
             background: linear-gradient(90deg, #1d2233, #171b26);
             border: 1px solid #2c3348; border-left: 4px solid #b7a6ff;
             border-radius: 8px; padding: .8rem 1rem; }}
  table {{ border-collapse: collapse; width: 100%; margin: .6rem 0 1.2rem;
          background: #141824; border: 1px solid #262d3d; border-radius: 8px;
          overflow: hidden; font-size: 13.5px; }}
  th, td {{ border-bottom: 1px solid #222839; padding: .45rem .7rem; text-align: left;
           vertical-align: top; }}
  th {{ background: #1d2233; color: #9aa7c7; text-transform: uppercase;
       font-size: 11px; letter-spacing: .08em; }}
  tbody tr:nth-child(even) {{ background: #171b28; }}
  tbody tr:hover {{ background: #1f2536; }}
  .muted {{ color: #8b94a9; font-style: italic; }}
  .statcards {{ display: flex; gap: .7rem; flex-wrap: wrap; margin: .8rem 0 1.2rem; }}
  .statcard {{ background: #171b28; border: 1px solid #2c3348; border-radius: 8px;
              padding: .7rem 1rem; min-width: 9rem; }}
  .statcard b {{ display: block; font-size: 1.5rem; color: #b7a6ff; line-height: 1.2; }}
  .statcard span {{ color: #8b94a9; font-size: .78rem; text-transform: uppercase; letter-spacing: .06em; }}
  .findings {{ list-style: none; padding: 0; margin: .6rem 0 1.2rem; }}
  .findings li {{ margin: .45rem 0; padding: .55rem .9rem; border-radius: 6px;
                 border-left: 4px solid #3a4358; background: #171b28; font-size: 14px; }}
  .findings li.f-bad {{ border-left-color: #e5534b; background: #241a22; }}
  .findings li.f-warn {{ border-left-color: #d29922; background: #221e16; }}
  .findings li.f-ok {{ border-left-color: #3fb68b; background: #16211d; }}
  .sharebar {{ position: relative; display: inline-block; width: 5.5rem; height: .5rem;
              background: #262d3d; border-radius: 99px; vertical-align: middle; margin: 0 .35rem; }}
  .sharebar i {{ position: absolute; left: 0; top: 0; bottom: 0; background: #b7a6ff; border-radius: 99px; }}
  .rangebar {{ position: relative; display: inline-block; width: 8.5rem; height: .55rem;
              background: #262d3d; border-radius: 99px; vertical-align: middle; margin: 0 .3rem; }}
  .rangebar i {{ position: absolute; top: 0; bottom: 0; background: #6ee7c8; border-radius: 99px; }}
  .rangebar::after {{ content: ""; position: absolute; left: 50%; top: -2px; bottom: -2px; width: 1px; background: #6b7690; }}
  .axisline {{ white-space: nowrap; font-size: 12.5px; color: #c6cede; }}
  .nodecard {{ background: #141824; border: 1px solid #262d3d; border-radius: 8px;
               margin: .7rem 0; padding: .55rem .9rem; }}
  .nodecard summary {{ cursor: pointer; color: #cfd6e8; }}
  .nodecard summary:hover {{ color: #fff; }}
  .entity {{ margin: .7rem 0; padding-top: .6rem; border-top: 1px solid #222839; }}
  .entity-head {{ font-weight: 600; color: #aab4cc; margin-bottom: .35rem; }}
  .shareline {{ display: flex; align-items: center; gap: .45rem; margin: .22rem 0; }}
  .share-name {{ min-width: 10rem; }}
  .report-tools {{ display: flex; gap: .6rem; align-items: center; flex-wrap: wrap;
                   position: sticky; top: 0; background: rgba(16,18,24,.94); backdrop-filter: blur(8px);
                   padding: .65rem 0; z-index: 3; border-bottom: 1px solid #262d3d; }}
  .report-tools input {{ padding: .45rem .7rem; border: 1px solid #39415a; border-radius: 6px;
                        background: #171b28; color: #e9ebf2; font-size: 14px; min-width: 16rem; }}
  .report-tools button {{ padding: .45rem .9rem; border: 1px solid #4a5470; border-radius: 6px;
                         background: #1d2233; color: #cfd6e8; cursor: pointer; font-size: 14px; }}
  .report-tools button:hover {{ border-color: #b7a6ff; color: #fff; }}
  .report-nav {{ display: flex; flex-wrap: wrap; gap: .35rem .9rem; margin: .5rem 0 1rem; font-size: 13px; }}
  .report-nav a {{ color: #b7a6ff; text-decoration: none; padding: .15rem .4rem; border-radius: 4px; }}
  .report-nav a:hover {{ background: #1d2233; text-decoration: none; }}
  th[data-sortable] {{ cursor: pointer; }}
  body.ratio-mode .raw-count {{ display: none; }}
  body:not(.ratio-mode) .ratio-only {{ display: none; }}
  tr.row-bad {{ background: #2b1b22 !important; }}
  tr.row-good {{ background: #16241d !important; }}
  footer {{ margin-top: 3rem; color: #6b7690; font-size: 13px; border-top: 1px solid #262d3d; padding-top: .8rem; }}

</style>
</head>
<body>
<h1>Story report</h1>
<p class="muted">generated {generated} - {len(parts)} nodes,
{sum(1 for n in parts.values() for v in n.variants for c in all_choices(v) if not getattr(c, "heading", False))} choices</p>
<div class="report-tools">
  <input id="report-filter" type="search" placeholder="Filter rows\u2026" aria-label="Filter report rows">
  <button id="ratio-toggle" type="button" aria-pressed="false">Show ratios instead of counts</button>
  <span class="muted">click a column heading to sort</span>
</div>
<nav class="report-nav" id="report-nav" aria-label="Report sections"></nav>
{"".join(sections)}
<footer>vn-template compiler - design 4.2</footer>
<script>
// contents nav with anchor ids
(function () {{
  const nav = document.getElementById("report-nav");
  document.querySelectorAll("h2").forEach(h => {{
    const slug = h.textContent.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
    h.id = slug;
    const a = document.createElement("a");
    a.href = "#" + slug;
    a.textContent = h.textContent.trim();
    nav.appendChild(a);
  }});
  // colour dead-end / ending rows by their first cell
  document.querySelectorAll("tbody tr").forEach(tr => {{
    const first = (tr.cells[0]?.textContent || "").trim();
    if (first.startsWith("stuck:") || first.includes("dead end")) tr.classList.add("row-bad");
  }});
  // filter rows across every table
  const filter = document.getElementById("report-filter");
  filter.addEventListener("input", () => {{
    const q = filter.value.trim().toLowerCase();
    document.querySelectorAll("tbody tr").forEach(tr => {{
      tr.style.display = !q || tr.textContent.toLowerCase().includes(q) ? "" : "none";
    }});
  }});
  // count <-> ratio display
  const toggle = document.getElementById("ratio-toggle");
  toggle.addEventListener("click", () => {{
    const on = document.body.classList.toggle("ratio-mode");
    toggle.setAttribute("aria-pressed", String(on));
    toggle.textContent = on ? "Showing ratios \u00b7 click for counts" : "Show ratios instead of counts";
  }});
  // sortable column headers (numeric-aware)
  document.querySelectorAll("th").forEach(th => {{
    th.dataset.sortable = "1";
    th.title = "click to sort";
    th.addEventListener("click", () => {{
      const table = th.closest("table");
      const idx = th.cellIndex;
      const tbody = table.tBodies[0];
      const dir = th.dataset.dir === "asc" ? "desc" : "asc";
      table.querySelectorAll("th").forEach(o => delete o.dataset.dir);
      th.dataset.dir = dir;
      const num = s => {{
        const m = s.replace(/,/g, "").match(/-?\\d+(\\.\\d+)?/);
        return m ? parseFloat(m[0]) : NaN;
      }};
      const rows = [...tbody.rows];
      rows.sort((a, b) => {{
        const av = a.cells[idx]?.textContent || "", bv = b.cells[idx]?.textContent || "";
        const an = num(av), bn = num(bv);
        const cmp = !isNaN(an) && !isNaN(bn) ? an - bn : av.localeCompare(bv, undefined, {{numeric: true}});
        return dir === "asc" ? cmp : -cmp;
      }});
      rows.forEach(r => tbody.appendChild(r));
    }});
  }});
}})();
</script>
</body>
</html>
"""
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


def _locked_rows(parts: dict[str, NodeIR]) -> list[list[str]]:
    """(where, source, example) for every condition false at the start state"""
    from simulator import empty_state, eval_cond

    maybe = _settable_names(parts)
    rows: list[list[str]] = []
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
            rows.append([where, raw, rendered])
    return rows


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
