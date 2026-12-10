"""Analysis tool outputs: graph files, report page, watch server (design 4.2)."""

from __future__ import annotations

import functools
import html
import itertools
import subprocess
import threading
import time
from collections.abc import Callable
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .checks import (
    STRIPPABLE_MARKERS,
    _all_reads,
    _cond_satisfiable,
    _eval_flag_cond,
    _part_writes,
    _settable_names,
    _truth_reads,
    all_choices,
    contrast,
    iter_conds,
    label_reads,
    part_var_names,
    variant_conds,
)
from .ir import NodeIR
from .patterns import CLEAR_VALUES, SFX_PATTERN

OUT_DIR = Path("src")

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


def write_report(parts: dict[str, NodeIR], result: dict[str, Any]) -> Path:
    """report.html: sim, heat, assets, reading time, dead names, contrast,
    unlock examples (design 4.2)"""
    from simulator import story

    walks = result["walks"]
    endings = result["endings"]
    stuck = result["stuck"]
    heat = result["heat"]
    reached: set[str] = result["reached"]
    routes: dict[str, list[str]] = result["routes"]

    sections: list[str] = []

    # -- simulation --------------------------------------------------------
    sim_rows = [
        [node_id, count, f"{count / walks:.1%}"]
        for node_id, count in endings.most_common()
    ]
    sections.append(f"<h2>Simulation ({walks} walks)</h2>")
    sections.append(_table(["ending", "walks", "share"], sim_rows))
    if stuck:
        sections.append(
            "<h3>Dead-end walks</h3>"
            + _table(
                ["node", "walks"],
                [[node_id, count] for node_id, count in stuck.most_common()],
            )
        )
    unreached = [node_id for node_id in story["nodes"] if node_id not in reached]
    sections.append(
        "<h3>Unreached nodes</h3>" + _table(["node"], [[node] for node in unreached])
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

    # -- contrast ----------------------------------------------------------
    failures = contrast(parts)
    sections.append("<h2>Contrast failures (WCAG AA)</h2>")
    sections.append(_table(["failure"], [[hit] for hit in failures]))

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
{sum(len(v.choices) for n in parts.values() for v in n.variants)} choices</p>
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


def _numeric_wishes(cond: dict | None) -> dict[str, Any]:
    """{var: value} and visits counts making every numeric node pass

    Polarity matters: inside a `not` the comparisons flip, so a locked
    `not (score >= 0)` unlocks with score = -1 rather than 0.
    """
    # negating flips relational ops and equality; swapping sides flips only
    # the relational ones (a == b is the same as b == a)
    negated_cmp = {"<": ">=", "<=": ">", ">": "<=", ">=": "<", "==": "!=", "!=": "=="}
    swapped_cmp = {"<": ">", "<=": ">=", ">": "<", ">=": "<=", "==": "==", "!=": "!="}
    offset = {">=": 0, ">": 1, "<=": 0, "<": -1, "==": 0, "!=": 1}
    wishes: dict[str, Any] = {}
    visits: dict[str, int] = {}

    def scalar(value: float) -> int | float:
        return int(value) if isinstance(value, float) and value.is_integer() else value

    def wish_visits(node_id: str, count: int) -> None:
        if count:  # zero visits is the start state already
            visits[node_id] = max(visits.get(node_id, 0), count)

    def walk(node: Any, neg: bool) -> None:
        if not isinstance(node, dict):
            return
        op = node.get("op")
        if op == "not":
            walk(node.get("arg"), not neg)
            return
        if op in {"and", "or", "count"}:
            for arg in node.get("args", []):
                walk(arg, neg)
            return
        if op == "visits":
            wish_visits(str(node.get("id", "")), 0 if neg else 1)
            return
        if op != "cmp":
            return
        raw_cmp = str(node.get("cmp", ""))
        if raw_cmp in {"has", "hasnt"}:
            # membership: wish the item in (or out of) the list; an absent
            # name already holds nothing, so a negated has needs no wish
            name, atom = node.get("lhs"), node.get("rhs")
            if isinstance(atom, dict):
                atom = atom.get("str")
            needs = (raw_cmp == "has") != neg
            if needs and isinstance(name, str) and isinstance(atom, str):
                wishes[name] = [atom]
            return
        direction = negated_cmp.get(raw_cmp, raw_cmp) if neg else raw_cmp
        lhs, rhs = node.get("lhs"), node.get("rhs")
        visits_lhs = isinstance(lhs, dict) and lhs.get("op") == "visits"
        visits_rhs = isinstance(rhs, dict) and rhs.get("op") == "visits"

        if visits_lhs and _is_number(rhs):
            wish_visits(str(lhs["id"]), max(0, int(rhs) + offset.get(direction, 0)))
        elif visits_rhs and _is_number(lhs):
            name_side = swapped_cmp.get(direction, direction)
            wish_visits(str(rhs["id"]), max(0, int(lhs) + offset.get(name_side, 0)))
        elif isinstance(lhs, str) and isinstance(rhs, dict) and "str" in rhs:
            if direction == "==":
                wishes[lhs] = rhs["str"]
            elif direction == "!=":
                wishes[lhs] = rhs["str"] + "!"
        elif isinstance(rhs, str) and isinstance(lhs, dict) and "str" in lhs:
            if direction == "==":
                wishes[rhs] = lhs["str"]
            elif direction == "!=":
                wishes[rhs] = lhs["str"] + "!"
        elif isinstance(lhs, str) and _is_number(rhs) and direction in offset:
            wishes[lhs] = scalar(rhs + offset[direction])
        elif isinstance(rhs, str) and _is_number(lhs):
            name_side = swapped_cmp.get(direction, direction)
            if name_side in offset:
                wishes[rhs] = scalar(lhs + offset[name_side])

    walk(cond, False)
    if visits:
        wishes["visits"] = visits
    return wishes


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _example_state(cond: dict, maybe: set[str]) -> dict[str, Any] | None:
    """a state eval_cond accepts, for a condition locked at the start (4.2)"""
    from simulator import empty_state, eval_cond

    names = sorted(_truth_reads(cond) & maybe)
    if len(names) > 8:
        return None  # same bail as satisfiability rather than guess
    flags: set[str] = set()
    found = False
    for bits in itertools.product((False, True), repeat=len(names)):
        assignment = dict(zip(names, bits, strict=True))
        if _eval_flag_cond(cond, assignment):
            flags = {name for name, ok in assignment.items() if ok}
            found = True
            break
    if not found:
        return None

    wishes = _numeric_wishes(cond)
    visits = wishes.pop("visits", {})
    state = empty_state()
    state["vars"] = {**{name: True for name in flags}, **wishes}
    state["visits"] = visits
    if not eval_cond(cond, state):
        return None
    example: dict[str, Any] = dict(sorted(state["vars"].items()))
    if visits:
        example["visits"] = visits
    return example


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
# --watch: serve src/ with rebuild + live reload (design 4.2)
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


def _watched_files() -> dict[Path, float]:
    files: dict[Path, float] = {}
    for pattern in ("story/**/*.md", "config.yaml", "src/named_colours"):
        for path in Path(".").glob(pattern):
            try:
                files[path] = path.stat().st_mtime
            except OSError:
                continue
    return files


def run_watch(port: int, cmd: list[str]) -> None:
    """serve src/ on :port, rebuilding on story/config/colour changes (4.2)"""
    hub = _ReloadHub()
    _rebuild(cmd, hub)  # serve a fresh artifact before the first edit

    def poll() -> None:
        known = _watched_files()
        while True:
            time.sleep(0.5)
            try:
                current = _watched_files()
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
    print("watching story/, config.yaml and src/named_colours", flush=True)
    print(f"serving src/ on http://localhost:{port}/ (Ctrl+C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
