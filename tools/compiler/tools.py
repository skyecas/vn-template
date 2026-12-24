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
        mmd.append(f'    {mid(name)}["{_dot_escape(name)}"]{suffix}')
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
         background: #fafafa; }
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
  .node .label { font: 12px system-ui, sans-serif; fill: #222;
                 pointer-events: none; }
  .node .count { font: bold 11px system-ui, sans-serif; fill: #fff;
                 pointer-events: none; }
  .node ellipse, .node rect, .node polygon { fill: #fff; stroke: #444; }
  .node.start ellipse { fill: #9f9; }
  .node.end rect { stroke: #d33; stroke-width: 2; }
  .node.missing polygon, .node.missing ellipse, .node.missing rect
    { stroke-dasharray: 4 3; stroke: #999; fill: #f0f0f0; }
  .node .warnbadge { fill: #e55; stroke: #a33; }
  .edge { stroke: #888; fill: none; }
  .edge.next { stroke-dasharray: 6 4; }
  .edge.call { stroke-width: 2.5; }
  .edge.return { stroke-dasharray: 2 3; }
  .edge-label { font: 11px system-ui, sans-serif; fill: #666;
                paint-order: stroke; stroke: #fafafa; stroke-width: 3px;
                pointer-events: none; }
  .dim { opacity: .1; }
  .match ellipse, .match rect, .match polygon { stroke: #06c; stroke-width: 3; }
</style>
</head>
<body>
<header>
  <h1>Story graph</h1>
  <span class="muted">generated __GENERATED__</span>
  <span class="muted" id="counts"></span>
  <input id="filter" placeholder="filter nodes..." autocomplete="off">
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

// --- layout: circle seed, then force ticks (one pass, deterministic) ---
const W = 2400, H = 1600, R = Math.min(W, H) * 0.4;
DATA.nodes.forEach((n, i) => {
  const a = 2 * Math.PI * i / DATA.nodes.length;
  n.x = W / 2 + Math.cos(a) * R;
  n.y = H / 2 + Math.sin(a) * R;
  n.vx = 0; n.vy = 0;
  n.rx = Math.min(130, Math.max(42, n.id.length * 3.6 + 14));
  n.ry = 20;
});
const springs = DATA.edges
  .map(e => ({s: byId[e.from], t: byId[e.to], w: e.style === "next" ? 70 : 100}))
  .filter(s => s.s && s.t);
for (let tick = 0; tick < 400; tick++) {
  for (let i = 0; i < DATA.nodes.length; i++) {
    for (let j = i + 1; j < DATA.nodes.length; j++) {
      const a = DATA.nodes[i], b = DATA.nodes[j];
      let dx = a.x - b.x, dy = a.y - b.y;
      const d2 = dx * dx + dy * dy || 1;
      const d = Math.sqrt(d2);
      const f = 4000 / d2;
      dx /= d; dy /= d;
      a.vx += dx * f; a.vy += dy * f;
      b.vx -= dx * f; b.vy -= dy * f;
    }
  }
  springs.forEach(s => {
    let dx = s.t.x - s.s.x, dy = s.t.y - s.s.y;
    const d = Math.sqrt(dx * dx + dy * dy) || 1;
    const f = (d - s.w) * 0.02;
    dx /= d; dy /= d;
    s.s.vx += dx * f; s.s.vy += dy * f;
    s.t.vx -= dx * f; s.t.vy -= dy * f;
  });
  DATA.nodes.forEach(n => {
    n.vx += (W / 2 - n.x) * 0.002;
    n.vy += (H / 2 - n.y) * 0.002;
    n.vx *= 0.85; n.vy *= 0.85;
    n.x += n.vx; n.y += n.vy;
  });
}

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
  label.textContent = e.label;
  vp.appendChild(line);
  vp.appendChild(label);
  edgeEls.push({e, line, label});
});

const nodeEls = {};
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
  const ellipse = document.createElementNS(NS, "ellipse");
  ellipse.setAttribute("rx", n.rx); ellipse.setAttribute("ry", n.ry);
  return ellipse;
}
DATA.nodes.forEach(n => {
  const g = document.createElementNS(NS, "g");
  g.setAttribute("class", "node" + (n.start ? " start" : "") +
    (n.end ? " end" : "") + (n.missing ? " missing" : ""));
  g.appendChild(shapeFor(n));
  const label = document.createElementNS(NS, "text");
  label.setAttribute("class", "label");
  label.setAttribute("text-anchor", "middle");
  label.setAttribute("y", n.ry + 14);
  label.textContent = n.id;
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

// --- panel ---
const panel = document.getElementById("panel");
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
function centre() {
  const rect = svg.getBoundingClientRect();
  tx = rect.width / 2 - (W / 2) * k;
  ty = rect.height / 2 - (H / 2) * k;
  apply();
}
centre();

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
  DATA.nodes.forEach(n => match[n.id] = q && n.id.toLowerCase().includes(q));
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

    edges = _graph_edges(parts)
    badges = _record_nodes(parts, records)

    nodes: list[dict[str, Any]] = []
    for name, node in sorted(parts.items()):
        excerpt = (
            [f"{line_no}: {text}" for line_no, text in node.variants[0].src[:5]]
            if node.variants
            else []
        )
        nodes.append(
            {
                "id": name,
                "file": str(node.filepath),
                "line": node.line,
                "start": node.is_start,
                "end": node.is_end,
                "excerpt": excerpt,
                "records": badges.get(name, []),
            }
        )
    # the synthetic pop target, and stubs for links no part answers to
    ids = {node["id"] for node in nodes}
    nodes.append(
        {
            "id": RETURN_NODE,
            "file": "",
            "line": 0,
            "start": False,
            "end": False,
            "excerpt": ["synthetic: pops back to the caller"],
            "records": badges.get(RETURN_NODE, []),
        }
    )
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


def _table(headers: list[str], rows: list[list[str]]) -> str:
    if not rows:
        return '<p class="muted">none</p>'
    head = "".join(f"<th>{html.escape(h)}</th>" for h in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{html.escape(str(cell))}</td>" for cell in row) + "</tr>"
        for row in rows
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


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
                [node_id, label, count]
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
  body {{ font: 15px/1.5 system-ui, sans-serif; margin: 2rem auto; max-width: 70rem;
         padding: 0 1rem; color: #222; background: #fafafa; }}
  h1 {{ border-bottom: 2px solid #444; }}
  h2 {{ margin-top: 2rem; border-bottom: 1px solid #ccc; }}
  .verdict {{ font-size: 16px; font-weight: 600; color: #234;
              background: #eef3f8; border: 1px solid #ccd;
              border-radius: 4px; padding: .6rem .8rem; }}
  table {{ border-collapse: collapse; width: 100%; margin: .5rem 0; }}
  th, td {{ border: 1px solid #ddd; padding: .35rem .6rem; text-align: left;
           vertical-align: top; font-size: 14px; }}
  th {{ background: #eee; }}
  .muted {{ color: #777; font-style: italic; }}
  footer {{ margin-top: 3rem; color: #777; font-size: 13px; }}
</style>
</head>
<body>
<h1>Story report</h1>
<p class="muted">generated {generated} - {len(parts)} nodes,
{sum(1 for n in parts.values() for v in n.variants for c in v.choices if not c.heading)} choices</p>
{"".join(sections)}
<footer>vn-template compiler - design 4.2</footer>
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
    watched = list(story_dir.glob("**/*.md"))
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
