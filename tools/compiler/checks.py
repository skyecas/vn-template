"""Validation: every check from design 4.1 over the IR."""

from __future__ import annotations

import itertools
import json
import re
from collections import deque
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from yaml import YAMLError, safe_load

from .conditions import math_names, thread_reads, unlock_reads, walk_cond
from .ir import NodeIR, VariantIR, all_nodes
from .lexer import iter_anchor_tokens, iter_inline_choices
from .patterns import (
    ACCENT_MOOD_PATTERN,
    ACCENT_PATTERN,
    AFTER_CLEAR_PATTERN,
    AFTER_PATTERN,
    AMBIENCE_PATTERN,
    ANCHOR_PATTERN,
    ASIDE_PATTERN,
    ATMOSPHERE_MOOD_PATTERN,
    ATMOSPHERE_PATTERN,
    BACKGROUND_COLOUR_PATTERN,
    BACKGROUND_EFFECTS_PATTERN,
    BARS_PATTERN,
    CHOICES_PATTERN,
    CLEAR_VALUES,
    COLOUR_PATTERN,
    COLOUR_RGB,
    DAY_PATTERN,
    DELETE_PATTERN,
    EDIT_PATTERN,
    EDITED_PATTERN,
    EFFECT_LINE_STRIP,
    EFFECT_PATTERN,
    ELSE_PATTERN,
    ENDCHOICES_PATTERN,
    ENDIF_PATTERN,
    EXPR_PATTERN,
    FLASH_PATTERN,
    FLIP_PATTERN,
    HANDWRITING_PATTERN,
    HEX_COLOURS,
    HIDE_PATTERN,
    IF_PATTERN,
    IMAGE_PATTERN,
    INPUT_PATTERN,
    JOURNAL_PATTERN,
    LETTER_PATTERN,
    MESSAGE_DELETED_PATTERN,
    MESSAGE_LINE_PATTERN,
    MESSAGE_PATTERN,
    MESSAGE_TITLE_PATTERN,
    MESSAGE_UNSENT_PATTERN,
    META_COLOUR_PATTERN,
    META_EFFECT_PATTERN,
    META_MESSAGE_PATTERN,
    META_MESSAGE_TITLE_PATTERN,
    META_PACE_PATTERN,
    META_POV_PATTERN,
    META_WEATHER_PATTERN,
    MOVE_PATTERN,
    NAMED_COLOURS,
    NOTE_PATTERN,
    PACE_PATTERN,
    PAUSE_PATTERN,
    POV_PATTERN,
    REACT_PATTERN,
    READ_PATTERN,
    RECAP_PATTERN,
    REPLY_PATTERN,
    SCENE_CLEAR_WORDS,
    SFX_PATTERN,
    SHAKE_PATTERN,
    SHOW_PATTERN,
    TARGET_PATTERN,
    TIME_PATTERN,
    VOICE_PATTERN,
    WEATHER_PATTERN,
    sprite_file,
)
from .report import debug

# plot threads (1.11): effects in these ops write the thread domain, never
# a var - the var-domain collectors below skip them by construction
THREAD_EFFECT_OPS = {"thread_open", "thread_beat", "thread_done"}

# ---------------------------------------------------------------------------
# condition gathering for checks: walk token lines for every cond AST
# ---------------------------------------------------------------------------


def iter_conds(lines: list) -> Iterator[dict]:
    """every cond in a token line-list: block ifs, inline ifs, alt branches"""
    for line in lines:
        for token in line:
            if token["t"] == "if":
                yield token["cond"]
                yield from iter_conds(token["then"])
                yield from iter_conds(token["else"])
            elif token["t"] == "alt":
                for branch in token["branches"]:
                    yield from iter_conds(branch)
            elif token["t"] == "choices":
                for choice in token["choices"]:
                    if choice.get("then"):
                        yield from iter_conds(choice["then"])


def variant_conds(variant: VariantIR) -> Iterator[dict]:
    """every cond a variant reads: choice gates plus /if and {cond:} sites"""
    for choice in variant.choices:
        if choice.cond:
            yield choice.cond
    for choice in iter_inline_choices(variant.lines):
        if choice.get("if"):
            yield choice["if"]
    for effect in variant.effects or []:
        if isinstance(effect, dict) and effect.get("if"):
            yield effect["if"]
    for choice in all_choices(variant):
        for effect in getattr(choice, "effects", None) or []:
            if isinstance(effect, dict) and effect.get("if"):
                yield effect["if"]
    for fx in iter_fx(variant.lines):
        if fx.get("if"):
            yield fx["if"]
    yield from iter_conds(variant.lines)


class _InlineChoice:
    """an inline choice dict presented with ChoiceIR's attribute surface"""

    __slots__ = (
        "at",
        "call",
        "chance",
        "cond",
        "effects",
        "fallback",
        "label",
        "lock",
        "once",
        "return_",
        "target",
    )

    def __init__(self, data: dict) -> None:
        self.label = data.get("label")
        self.target = data.get("to")
        self.cond = data.get("if")
        self.effects = data.get("effects") or []
        self.once = bool(data.get("once", False))
        self.chance = data.get("chance", 100)
        self.fallback = bool(data.get("fallback", False))
        self.call = bool(data.get("call", False))
        self.return_ = bool(data.get("return", False))
        self.at = data.get("at")
        self.lock = data.get("lock")


def all_choices(variant: VariantIR) -> list:
    """every choice the node offers: frontmatter plus every inline block (1.3)

    graph checks walk this so an inline exit is a real edge; the renderer keeps
    reading variant.choices alone, because inline blocks offer at their own
    text position instead of at the node's end. Heading entries (4.19) are
    not choices and never count here
    """
    return [
        *(choice for choice in variant.choices if not choice.heading),
        *(_InlineChoice(data) for data in iter_inline_choices(variant.lines)),
    ]


def choice_edges(choice: Any) -> list[str]:
    """every node this choice can land in: its target plus a timeout exit (4.5)

    timeoutTo is a real transition, so links, reachability, loops and the
    endings catalogue all have to see it; inline choices never carry one
    """
    edges = [choice.target] if choice.target else []
    timeout_to = getattr(choice, "timeoutTo", None)
    if timeout_to:
        edges.append(timeout_to)
    return edges


def iter_fx(lines: list) -> Iterator[dict]:
    """every line-level fx token: block ifs, inline ifs, alt branches"""
    for line in lines:
        for token in line:
            if token["t"] == "fx":
                yield token
            elif token["t"] == "if":
                yield from iter_fx(token["then"])
                yield from iter_fx(token["else"])
            elif token["t"] == "alt":
                for branch in token["branches"]:
                    yield from iter_fx(branch)
            elif token["t"] == "choices":
                for choice in token["choices"]:
                    if choice.get("then"):
                        yield from iter_fx(choice["then"])


def iter_inputs(lines: list) -> Iterator[dict]:
    """every /input token: block ifs, inline ifs, alt branches"""
    for line in lines:
        for token in line:
            if token["t"] == "input":
                yield token
            elif token["t"] == "if":
                yield from iter_inputs(token["then"])
                yield from iter_inputs(token["else"])
            elif token["t"] == "alt":
                for branch in token["branches"]:
                    yield from iter_inputs(branch)
            elif token["t"] == "choices":
                for choice in token["choices"]:
                    if choice.get("then"):
                        yield from iter_inputs(choice["then"])


def _label_vars(text: str) -> Iterator[str]:
    """{name} substitution sites inside a raw label or lock reason (4.4)"""
    yield from re.findall(r"\{(\w+)\}", text)


# mood tokens carry a term over vars (design 4.14); they read names the way
# {name} does, so the var-domain collectors see them through iter_var_names
MOOD_TOKENS = {"atmosphereMood", "accentMood"}


def mood_atoms(term: str) -> Iterator[str]:
    """var names one mood term reads; numbers and clear words are not reads"""
    text = str(term).strip()
    if text.lower() in SCENE_CLEAR_WORDS:
        return
    for part in text.split():
        if re.fullmatch(r"[A-Za-z_]\w*", part):
            yield part


def iter_var_names(lines: list) -> Iterator[str]:
    """every {name} substitution site in a token line-list"""
    for line in lines:
        for token in line:
            if token["t"] == "var":
                yield token["name"]
            elif token["t"] == "mk" and token.get("k") in MOOD_TOKENS:
                yield from mood_atoms(str(token.get("v") or ""))
            elif token["t"] == "if":
                yield from iter_var_names(token["then"])
                yield from iter_var_names(token["else"])
            elif token["t"] == "alt":
                for branch in token["branches"]:
                    yield from iter_var_names(branch)
            elif token["t"] == "choices":
                for choice in token["choices"]:
                    # labels and lock reasons are raw text, not tokens (4.4)
                    yield from _label_vars(str(choice.get("label", "")))
                    if choice.get("lock"):
                        yield from _label_vars(str(choice["lock"]))
                    if choice.get("then"):
                        yield from iter_var_names(choice["then"])


def label_reads(part: VariantIR) -> Iterator[str]:
    """{name} sites in the frontmatter choices' labels and lock reasons (4.4)"""
    for choice in part.choices:
        yield from _label_vars(choice.label)
        if choice.lock:
            yield from _label_vars(choice.lock)


def part_var_names(part: VariantIR) -> set[str]:
    """every name one part reads: {name} sites, moods and effect math (4.16)"""
    names = set(iter_var_names(part.lines))
    for term in (part.atmosphermood, part.accentmood):
        if term is not None:
            names |= set(mood_atoms(term))
    for effect in [
        *part.effects,
        *(e for c in all_choices(part) for e in c.effects),
        *iter_fx(part.lines),
    ]:
        val = effect.get("val")
        if isinstance(val, dict) and val.get("op") == "math":
            names |= math_names(val)
    return names


def _effect_writes(parts: dict[str, NodeIR]) -> set[str]:
    """every name any effect writes (design: flags and vars unified)"""
    names: set[str] = set()
    for path in parts.values():
        for part in path.variants:
            for effect in [
                *part.effects,
                *(e for c in all_choices(part) for e in c.effects),
                *iter_fx(part.lines),
            ]:
                if effect.get("op") in THREAD_EFFECT_OPS:
                    continue  # the thread domain has its own writers (1.11)
                if "name" in effect:
                    names.add(effect["name"])
                elif effect.get("op") == "roll":
                    names.add(effect["var"])
            # an /input line writes its var too, from the reader (design 4.6)
            names |= {token["var"] for token in iter_inputs(part.lines)}
    return names


def _part_thread_writes(part: VariantIR) -> set[str]:
    """one variant's plot-thread writes: frontmatter, choices, line fx (1.11)"""
    return {
        effect["name"]
        for effect in [
            *part.effects,
            *(e for c in all_choices(part) for e in c.effects),
            *iter_fx(part.lines),
        ]
        if effect.get("op") in THREAD_EFFECT_OPS
    }


def _thread_writes(parts: dict[str, NodeIR]) -> set[str]:
    """every plot thread any effect opens, beats or completes (1.11)"""
    names: set[str] = set()
    for path in parts.values():
        for part in path.variants:
            names |= _part_thread_writes(part)
    return names


def _truth_reads(cond: dict | None) -> set[str]:
    """names read for truthiness (the old unknown_flags domain)"""
    return {
        node.get("name", "") for node in walk_cond(cond) if node.get("op") == "truth"
    } - {""}


def _cmp_reads(cond: dict | None) -> set[str]:
    """names read through comparisons (the old unknown_vars domain)"""
    names: set[str] = set()
    for node in walk_cond(cond):
        op = node.get("op")
        if op == "size":
            names.add(node.get("name", ""))
        elif op == "math":
            names |= math_names(node)  # arithmetic operands are reads (4.16)
        elif op == "cmp":
            sides = (node.get("lhs"),)
            if node.get("cmp") not in {"has", "hasnt"}:
                # the atom side of has/hasnt is a literal, never a name
                sides = (node.get("lhs"), node.get("rhs"))
            for side in sides:
                if isinstance(side, str):
                    names.add(side)
                elif isinstance(side, dict) and side.get("op") == "size":
                    names.add(side.get("name", ""))
    return names


# ---------------------------------------------------------------------------
# checks (design 4.1): 44 migrated + unknown_keys + count_range = 46
# ---------------------------------------------------------------------------

# strips a whole conditional marker so unknown_markers does not flag it
CONDITIONAL_STRIP_PATTERN = re.compile(r"^/(?:if\s+.+|else|endif)$", re.IGNORECASE)

# every marker pattern a source line can carry, for the unknown_markers sweep
# and for contrast's visible-text test
STRIPPABLE_MARKERS = [
    PACE_PATTERN,
    COLOUR_PATTERN,
    BACKGROUND_COLOUR_PATTERN,
    EFFECT_PATTERN,
    POV_PATTERN,
    MESSAGE_PATTERN,
    MESSAGE_TITLE_PATTERN,
    EDIT_PATTERN,
    DELETE_PATTERN,
    MESSAGE_DELETED_PATTERN,
    REACT_PATTERN,
    REPLY_PATTERN,
    TARGET_PATTERN,
    RECAP_PATTERN,
    DAY_PATTERN,
    TIME_PATTERN,
    READ_PATTERN,
    IMAGE_PATTERN,
    EDITED_PATTERN,
    LETTER_PATTERN,
    HANDWRITING_PATTERN,
    NOTE_PATTERN,
    ASIDE_PATTERN,
    JOURNAL_PATTERN,
    PAUSE_PATTERN,
    WEATHER_PATTERN,
    SFX_PATTERN,
    VOICE_PATTERN,
    AMBIENCE_PATTERN,
    BACKGROUND_EFFECTS_PATTERN,
    CONDITIONAL_STRIP_PATTERN,
    EFFECT_LINE_STRIP,
    ANCHOR_PATTERN,
    CHOICES_PATTERN,
    ENDCHOICES_PATTERN,
    INPUT_PATTERN,
    SHOW_PATTERN,
    EXPR_PATTERN,
    HIDE_PATTERN,
    MOVE_PATTERN,
    FLIP_PATTERN,
    SHAKE_PATTERN,
    FLASH_PATTERN,
    ATMOSPHERE_PATTERN,
    ATMOSPHERE_MOOD_PATTERN,
    ACCENT_PATTERN,
    ACCENT_MOOD_PATTERN,
    BARS_PATTERN,
    AFTER_PATTERN,
    AFTER_CLEAR_PATTERN,
]


def starting_nodes(parts: dict[str, NodeIR]) -> list[VariantIR]:
    nodes = []
    for path in parts.values():
        if path.is_start:
            nodes.extend(path.variants)
    return nodes


def ending_nodes(parts: dict[str, NodeIR]) -> list[VariantIR]:
    nodes = []
    for path in parts.values():
        if path.is_end:
            nodes.extend(path.variants)
    return nodes


def start_end_nodes(parts: dict[str, NodeIR]) -> list[VariantIR]:
    nodes = []
    for path in parts.values():
        if path.is_end and path.is_start:
            nodes.extend(path.variants)
    return nodes


def empty_nodes(parts: dict[str, NodeIR]) -> list[VariantIR]:
    nodes = []
    for path in parts.values():
        for part in path.variants:
            if not part.text:
                nodes.append(part)
    return nodes


def duplicate_nodes(parts: dict[str, NodeIR]) -> list[VariantIR]:
    text = []
    nodes = []
    for path in parts.values():
        for part in path.variants:
            if part.text in text:
                nodes.append(part)
            else:
                text.append(part.text)
    return nodes


# a word repeated with only whitespace between, and a gap with prose on
# both sides (a trailing double space is markdown's hard break, not a typo)
REPEAT_WORD = re.compile(r"\b(\w+)\s+\1\b", re.IGNORECASE)
PROSE_GAP = re.compile(r"\S {2,}\S")


def prose_lint(parts: dict[str, NodeIR]) -> list[str]:
    """repeated words and double spaces in prose lines (design 4.1)

    Marker lines (`/set`, `\bounce`) and blanks are not prose; choice
    labels are, since the reader sees them. Every hit carries its origin
    file and line, macro chain included.
    """
    hits: list[str] = []
    for path in parts.values():
        for part in path.variants:
            for index, (line_no, raw) in enumerate(part.src):
                stripped = raw.strip()
                # a sheet or annotation marker hands its text to the lint
                # (design 4.23 / 4.26)
                for pattern in (
                    LETTER_PATTERN,
                    HANDWRITING_PATTERN,
                    NOTE_PATTERN,
                    ASIDE_PATTERN,
                    JOURNAL_PATTERN,
                ):
                    if marked := pattern.match(stripped):
                        stripped = marked.group(1)
                        break
                if not stripped or stripped.startswith(("/", "\\")):
                    continue
                where = _located(part, index, line_no)
                if PROSE_GAP.search(stripped):
                    hits.append(f"{where}: double space in prose")
                    debug(f"{where}: double space in prose")
                if match := REPEAT_WORD.search(stripped):
                    hits.append(f"{where}: repeated word {match.group(1)!r}")
                    debug(f"{where}: repeated word {match.group(1)!r}")
    return hits


def invalid_links(parts: dict[str, NodeIR]) -> list[VariantIR]:
    nodes = []
    for path in parts.values():
        if path.is_end:
            continue

        broken_next = bool(path.next) and path.next not in parts
        for part in path.variants:
            bad = broken_next
            if broken_next:
                debug(f"{part.pathname}: next {path.next} was not in {parts.keys()}")
            for target in part.storylets:
                if target not in parts:
                    debug(
                        f"{part.pathname}: storylet {target} was not in {parts.keys()}"
                    )
                    bad = True
            for choice in all_choices(part):
                edges = choice_edges(choice)
                if any(edge not in parts for edge in edges):
                    debug(
                        f"{part.pathname}: "
                        f"{choice.target or getattr(choice, 'timeoutTo', None)} "
                        f"was not in {parts.keys()}"
                    )
                    bad = True
                    break
            if bad:
                nodes.append(part)
    return nodes


def dead_ends(parts: dict[str, NodeIR]) -> list[VariantIR]:
    nodes = []
    for path in parts.values():
        # a next: fall-through is a continuation, not a dead end
        if not path.is_end and not path.next:
            for part in path.variants:
                if not all_choices(part):
                    nodes.append(part)
    return nodes


def fully_conditional(parts: dict[str, NodeIR]) -> list[VariantIR]:
    """every choice needs a flag, so a player missing all of them is stuck"""
    nodes = []
    for path in parts.values():
        if path.is_end or (path.next and not path.next_if):
            continue
        for part in path.variants:
            offered = all_choices(part)
            if offered and all(choice.cond for choice in offered):
                nodes.append(part)
    return nodes


def _all_reads(cond: dict | None) -> set[str]:
    """every var/flag name a condition reads, truth or comparison"""
    return _truth_reads(cond) | _cmp_reads(cond)


def unknown_names(parts: dict[str, NodeIR]) -> list[VariantIR]:
    """conditions and {vars} reading a name no effect ever writes (design 4.1)"""
    writes = _effect_writes(parts)
    thread_writes = _thread_writes(parts)
    nodes = []
    for path in parts.values():
        node_reads = _all_reads(path.next_if)
        node_threads = thread_reads(path.next_if)
        for part in path.variants:
            needed = set(node_reads)
            needed_threads = set(node_threads)
            for cond in variant_conds(part):
                needed |= _all_reads(cond)
                needed_threads |= thread_reads(cond)
            needed |= part_var_names(part)
            needed |= set(label_reads(part))
            missing = (needed - writes) | (needed_threads - thread_writes)
            if missing:
                nodes.append(part)
                debug(f"{part.pathname}: unknown names: " + ", ".join(sorted(missing)))
    return nodes


def _part_writes(part: VariantIR) -> set[str]:
    """names one variant's effects write (frontmatter, choices, line fx)"""
    names: set[str] = set()
    for effect in [
        *part.effects,
        *(e for c in all_choices(part) for e in c.effects),
        *iter_fx(part.lines),
    ]:
        if effect.get("op") in THREAD_EFFECT_OPS or effect.get("op") == "meta_add":
            continue  # thread/meta domains have their own writers (1.11, 30 Dec)
        if "name" in effect:
            names.add(effect["name"])
        elif effect.get("op") == "roll":
            names.add(effect["var"])
    names |= {token["var"] for token in iter_inputs(part.lines)}
    return names


def _fx_writes(effect: dict) -> set[str]:
    """vars a line fx mutates right now (4.15 delays and thread ops never do)"""
    if effect.get("after") or effect.get("op") in THREAD_EFFECT_OPS:
        return set()
    if "name" in effect:
        return {effect["name"]}
    if effect.get("op") == "roll":
        return {effect["var"]}
    return set()


def _draws(lines: list) -> bool:
    """whether any line here can put something on screen (1.7)

    An fx-only subtree is the lazy-init idiom: display may pick the other
    branch but nobody sees it, and entry already settled the state.
    """
    for line in lines:
        for token in line:
            if token["t"] == "fx":
                continue
            if token["t"] == "if":
                if _draws(token["then"]) or _draws(token["else"]):
                    return True
                continue
            return True  # lit, var, alt, mk, choices, input, echo, ...
    return False


def _walk_events(lines: list) -> Iterator[tuple[str, Any]]:
    """(if | fx) events of one walk in source order (1.7)

    Inline choice `then` blocks are skipped here: a pick walks those later,
    each as its own domain (`_iter_choice_blocks` enumerates them).
    """
    for line in lines:
        for token in line:
            if token["t"] == "fx":
                yield ("fx", token)
            elif token["t"] == "if":
                yield ("if", token)
                yield from _walk_events(token["then"])
                yield from _walk_events(token["else"])
            elif token["t"] == "alt":
                for branch in token["branches"]:
                    yield from _walk_events(branch)


def _iter_choice_blocks(lines: list) -> Iterator[list]:
    """every inline choice `then` block, nested ones included (1.7)"""
    for line in lines:
        for token in line:
            if token["t"] == "if":
                yield from _iter_choice_blocks(token["then"])
                yield from _iter_choice_blocks(token["else"])
            elif token["t"] == "alt":
                for branch in token["branches"]:
                    yield from _iter_choice_blocks(branch)
            elif token["t"] == "choices":
                for choice in token["choices"]:
                    if block := choice.get("then"):
                        yield block
                        yield from _iter_choice_blocks(block)


def _divergent_lines(lines: list) -> bool:
    """whether an /if here reads a var a later fx in this walk mutates (1.7)"""
    conds: list[tuple[int, set[str]]] = []
    writers: list[tuple[int, set[str]]] = []
    for pos, (kind, token) in enumerate(_walk_events(lines)):
        if kind == "if":
            if not (_draws(token["then"]) or _draws(token["else"])):
                continue  # an fx-only /if draws nothing to disagree about
            if reads := _all_reads(token["cond"]):
                conds.append((pos, reads))
        elif writes := _fx_writes(token):
            writers.append((pos, writes))
    for cond_pos, reads in conds:
        for fx_pos, writes in writers:
            if fx_pos > cond_pos and reads & writes:
                return True
    return False


def line_effect_divergence(parts: dict[str, NodeIR]) -> list[VariantIR]:
    """an /if reading a var a later line fx mutates (design 1.7, 4.1)

    Entry evaluates the /if where it stands, display against the post-entry
    state, so the branch whose fx ran and the branch that draws can disagree.
    Conservative: any fx after the /if counts, taken or not; each walk domain
    (node lines, every choice `then` block) pairs only within itself.
    """
    nodes = []
    for path in parts.values():
        for part in path.variants:
            if _divergent_lines(part.lines) or any(
                _divergent_lines(block) for block in _iter_choice_blocks(part.lines)
            ):
                nodes.append(part)
                debug(f"{part.pathname}: /if and a later line effect share a var")
    return nodes


def set_but_never_read(parts: dict[str, NodeIR]) -> list[VariantIR]:
    """names effects write but no condition or {var} ever reads (design 4.1)"""
    reads: set[str] = set()
    thread_read: set[str] = set()
    for path in parts.values():
        reads |= _all_reads(path.next_if)
        thread_read |= thread_reads(path.next_if)
        for part in path.variants:
            for cond in variant_conds(part):
                reads |= _all_reads(cond)
                thread_read |= thread_reads(cond)
            reads |= part_var_names(part)
            reads |= set(label_reads(part))

    # status gates in config.yaml are runtime reads of those flags
    # (labels classified against them), so they count as read
    from .load import STORY_DIR

    gate_reads: set[str] = set()
    for cfg_name in (f"{STORY_DIR}/config.yaml", "config.yaml"):
        cfg_path = Path(cfg_name)
        if cfg_path.exists():
            cfg = safe_load(cfg_path.read_text(encoding="utf-8")) or {}

            def _gate_walk(o):
                if isinstance(o, dict):
                    for k, v in o.items():
                        if k in ("gates", "requires") and isinstance(v, list):
                            gate_reads.update(str(x) for x in v)
                        _gate_walk(v)
                elif isinstance(o, list):
                    for x in o:
                        _gate_walk(x)

            _gate_walk(cfg)
    reads |= gate_reads

    nodes = []
    for path in parts.values():
        for part in path.variants:
            dead = (_part_writes(part) - reads) | (
                _part_thread_writes(part) - thread_read
            )
            if dead:
                nodes.append(part)
                debug(
                    f"{part.pathname}: set but never read: " + ", ".join(sorted(dead))
                )
    return nodes


def _cond_numeric(cond: dict | None) -> bool:
    """whether a cond reads through comparisons or visits(): flag domain only"""
    return any(node.get("op") in {"cmp", "visits", "size"} for node in walk_cond(cond))


def _runtime_gates(cond: dict | None) -> list[str]:
    """searched runtime keys a cond reads: meta gates and thread state

    Each is achievable in some session (a gate can be granted, a thread
    opened, beaten or completed), so the solver picks the state it needs
    rather than assuming the domain away (4.3, 1.11).
    """
    gates: set[str] = set()
    for node in walk_cond(cond):
        op = node.get("op")
        node_id = str(node.get("id", ""))
        if op == "unlocked":
            gates.add(f"unlocked:{node_id}")
        elif op == "thread_open":
            gates.add(f"thread_open:{node_id}")
        elif op == "thread_done":
            gates.add(f"thread_done:{node_id}")
        elif op == "thread":
            gates.add(f"thread:{node_id}")
    return sorted(gates)


def _eval_flag_cond(
    cond: dict, assignment: dict[str, bool], gates: dict[str, bool]
) -> bool:
    """concrete eval over a flag assignment and searched runtime gates"""
    op = cond.get("op")
    if op == "truth":
        return assignment.get(cond.get("name", ""), False)
    if op == "not":
        return not _eval_flag_cond(cond.get("arg") or {}, assignment, gates)
    if op == "and":
        return all(
            _eval_flag_cond(arg, assignment, gates) for arg in cond.get("args", [])
        )
    if op == "or":
        return any(
            _eval_flag_cond(arg, assignment, gates) for arg in cond.get("args", [])
        )
    if op == "count":
        hits = sum(
            1 for arg in cond.get("args", []) if _eval_flag_cond(arg, assignment, gates)
        )
        high = cond.get("max")
        return hits >= cond.get("min", 0) and (high is None or hits <= high)
    if op in {"unlocked", "thread_open", "thread_done", "thread"}:
        return gates.get(f"{op}:{cond.get('id', '')}", False)
    return True  # bad/numeric conds never disprove satisfiability


def _cond_satisfiable(cond: dict | None, maybe: set[str]) -> bool:
    """can the cond ever be true? names outside maybe are stuck false"""
    if not cond:
        return True
    if _cond_numeric(cond):
        return True  # number domain: unknown_names owns unread names
    names = sorted(_truth_reads(cond) & maybe)
    if len(names) > 8:
        return True  # bail out of big conjunctions rather than guess
    gates = _runtime_gates(cond)
    if len(names) + len(gates) > 8:
        return True  # same bail, now across both searched domains
    for bits in itertools.product((False, True), repeat=len(names)):
        assignment = dict(zip(names, bits))
        for gate_bits in itertools.product((False, True), repeat=len(gates)):
            gate_state = dict(zip(gates, gate_bits))
            if _eval_flag_cond(cond, assignment, gate_state):
                return True
    return False


def _set_sites(parts: dict[str, NodeIR]) -> list[tuple[str, list[dict]]]:
    """(name, guard conds) per write site; empty guards = unconditional"""
    sites: list[tuple[str, list[dict]]] = []

    def take(effect: dict, guards: list[dict]) -> None:
        if effect.get("op") in THREAD_EFFECT_OPS:
            return  # the thread domain is outside the flag fixpoint (1.11)
        if "name" in effect:
            sites.append((effect["name"], guards))
        elif effect.get("op") == "roll":
            sites.append((effect["var"], guards))

    def walk(lines: list, guards: list[dict]) -> None:
        for line in lines:
            for token in line:
                if token["t"] == "fx":
                    take(token, guards)
                elif token["t"] == "input":
                    # a reader may type anything, so the var can be truthy
                    # (design 4.6); an empty answer only makes it false
                    sites.append((token["var"], guards))
                elif token["t"] == "if":
                    walk(token["then"], guards + [token["cond"]])
                    walk(
                        token["else"],
                        guards + [{"op": "not", "arg": token["cond"]}],
                    )
                elif token["t"] == "alt":
                    for branch in token["branches"]:
                        walk(branch, guards)
                elif token["t"] == "choices":
                    # a thread's fx run at pick time, under its own gate (1.3)
                    for choice in token["choices"]:
                        if choice.get("then"):
                            gate = [choice["if"]] if choice.get("if") else []
                            walk(choice["then"], guards + gate)

    for path in parts.values():
        for part in path.variants:
            for effect in part.effects:
                take(effect, [])
            walk(part.lines, [])
            for choice in all_choices(part):
                for effect in choice.effects:
                    take(effect, [choice.cond] if choice.cond else [])
    return sites


def _settable_names(parts: dict[str, NodeIR]) -> set[str]:
    """names that can actually become true: monotone fixpoint over guards"""
    maybe: set[str] = set()
    sites = _set_sites(parts)
    changed = True
    while changed:
        changed = False
        for name, guards in sites:
            if name in maybe:
                continue
            if all(_cond_satisfiable(guard, maybe) for guard in guards):
                maybe.add(name)
                changed = True
    return maybe


def satisfiability(parts: dict[str, NodeIR]) -> list[VariantIR]:
    """never-true conditions in the flag domain (design 4.1)"""
    writes = _effect_writes(parts)
    maybe = _settable_names(parts)
    nodes = []
    for path in parts.values():
        node_conds = [path.next_if] if path.next_if else []
        for part in path.variants:
            problem = None
            for cond in [*node_conds, *variant_conds(part)]:
                if thread_reads(cond):
                    continue  # the flag solver cannot see threads (1.11)
                reads = _truth_reads(cond)
                if not reads or not reads <= writes:
                    continue  # no flag reads, or unknown_names' domain
                if not _cond_satisfiable(cond, maybe):
                    problem = "condition can never be true: " + ", ".join(sorted(reads))
                    break
            if problem:
                nodes.append(part)
                debug(f"{part.pathname}: {problem}")
    return nodes


def _in_range(value: Any) -> bool:
    """a number literal that already sits inside the fairmath bound (4.10)"""
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and 0 <= value <= 100
    )


def _fair_writes(parts: dict[str, NodeIR]) -> dict[str, list[tuple[str, VariantIR]]]:
    """how every write site treats a name, grouped by name (design 4.10)

    "fair" is the bounded op itself, "range" keeps a name inside 0..100 (an
    in-range literal assign, or a set/clear, which coerce to 1 and undefined)
    and "break" is anything that can leave the bound
    """
    sites: dict[str, list[tuple[str, VariantIR]]] = {}

    def take(effect: dict, part: VariantIR) -> None:
        if "name" in effect:
            name = effect["name"]
        elif effect.get("op") == "roll":
            name = effect["var"]
        else:
            return
        op = effect.get("op")
        if op == "fair":
            kind = "fair"
        elif op in {"set", "clear"} or (
            op == "assign" and _in_range(effect.get("val"))
        ):
            kind = "range"
        else:
            kind = "break"
        sites.setdefault(name, []).append((kind, part))

    for path in parts.values():
        for part in path.variants:
            for effect in part.effects:
                take(effect, part)
            for choice in all_choices(part):
                for effect in choice.effects:
                    take(effect, part)
            for token in iter_fx(part.lines):
                take(token, part)
            for token in iter_inputs(part.lines):
                sites.setdefault(token["var"], []).append(("break", part))
    return sites


def _fair_cmp_impossible(num: float, op: str) -> bool:
    """whether a stat in 0..100 can never satisfy `stat op num` (4.10)"""
    if op == ">":
        return num >= 100
    if op == ">=":
        return num > 100
    if op == "<":
        return num <= 0
    if op == "<=":
        return num < 0
    if op == "==":
        return num < 0 or num > 100
    return False  # != needs a single-valued range, which a bound is not


def _fair_side(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("str") or value.get("id") or "?")
    return str(value)


def _fair_impossible(cond: dict | None, bounded: set[str]) -> dict | None:
    """the node a fair-bounded name rules out, or None (design 4.10)

    two-valued on purpose: "never" has to follow from the bound alone, so
    `not` and every shape the range cannot decide stay None
    """
    if not cond:
        return None
    op = cond.get("op")
    if op == "and":
        for arg in cond.get("args", []):
            if hit := _fair_impossible(arg, bounded):
                return hit
        return None
    if op == "or":
        hits = [_fair_impossible(arg, bounded) for arg in cond.get("args", [])]
        return hits[0] if hits and all(hits) else None
    if op == "count":
        args = cond.get("args", [])
        possible = sum(1 for arg in args if not _fair_impossible(arg, bounded))
        return cond if possible < cond.get("min", 0) else None
    if op != "cmp":
        return None
    lhs, rhs, cmp = cond.get("lhs"), cond.get("rhs"), cond.get("cmp")
    for name_side, num_side, flip in ((lhs, rhs, False), (rhs, lhs, True)):
        if not (isinstance(name_side, str) and name_side in bounded):
            continue
        if isinstance(num_side, bool) or not isinstance(num_side, (int, float)):
            continue
        if flip:
            cmp = {"<": ">", ">": "<", "<=": ">=", ">=": "<="}.get(cmp, cmp)
        if _fair_cmp_impossible(num_side, cmp):
            return cond
    return None


def fair_bounds(parts: dict[str, NodeIR]) -> list[VariantIR]:
    """conditions a 0..100 stat can never satisfy (design 4.10)"""
    sites = _fair_writes(parts)
    bounded = {
        name
        for name, writes in sites.items()
        if any(kind == "fair" for kind, _ in writes)
        and all(kind != "break" for kind, _ in writes)
    }
    if not bounded:
        return []
    nodes = []
    for path in parts.values():
        node_conds = [path.next_if] if path.next_if else []
        for part in path.variants:
            for cond in [*node_conds, *variant_conds(part)]:
                if not _cmp_reads(cond) & bounded:
                    continue
                if hit := _fair_impossible(cond, bounded):
                    debug(
                        f"{part.pathname}: never true on a 0..100 stat: "
                        + " ".join(
                            _fair_side(hit.get(key)) for key in ("lhs", "cmp", "rhs")
                        )
                    )
                    nodes.append(part)
                    break
    return nodes


def fair_mixed(parts: dict[str, NodeIR]) -> list[VariantIR]:
    """fairmath names a write outside 0..100 can still move (design 4.10)"""
    sites = _fair_writes(parts)
    mixed = {
        name
        for name, writes in sites.items()
        if any(kind == "fair" for kind, _ in writes)
        and any(kind == "break" for kind, _ in writes)
    }
    nodes: list[VariantIR] = []
    seen: set[int] = set()
    for name in sorted(mixed):
        for kind, part in sites[name]:
            if kind != "break" or id(part) in seen:
                continue
            seen.add(id(part))
            debug(f"{part.pathname}: {name} is also written outside 0..100")
            nodes.append(part)
    return nodes


def _list_sites(parts: dict[str, NodeIR]) -> dict[str, list[tuple[str, VariantIR]]]:
    """how every write site treats a name: "list" or "scalar" (design 4.11)

    `clear` is neutral - it deletes whatever the name held
    """
    sites: dict[str, list[tuple[str, VariantIR]]] = {}

    def take(effect: dict, part: VariantIR) -> None:
        if effect.get("op") == "roll":
            name = effect["var"]
        elif "name" in effect:
            name = effect["name"]
        else:
            return
        op = effect.get("op")
        if op == "clear":
            return
        kind = (
            "list"
            if op in {"append", "remove"}
            or (op == "assign" and isinstance(effect.get("val"), list))
            else "scalar"
        )
        sites.setdefault(name, []).append((kind, part))

    for path in parts.values():
        for part in path.variants:
            for effect in part.effects:
                take(effect, part)
            for choice in all_choices(part):
                for effect in choice.effects:
                    take(effect, part)
            for token in iter_fx(part.lines):
                take(token, part)
            for token in iter_inputs(part.lines):
                sites.setdefault(token["var"], []).append(("scalar", part))
    return sites


_LIST_CMP = {"==", "!=", "<", "<=", ">", ">="}
_LIST_READ = {"has", "hasnt"}


def _list_cond_hits(cond: dict | None, list_names: set[str]) -> list[tuple[str, str]]:
    """(name, kind) per list-flavoured read: "has"/"size"/"rel" (4.11)"""
    hits: list[tuple[str, str]] = []
    for node in walk_cond(cond):
        op = node.get("op")
        if op == "size":
            if name := node.get("name", ""):
                hits.append((name, "size"))
        elif op == "cmp":
            cmp = node.get("cmp")
            lhs, rhs = node.get("lhs"), node.get("rhs")
            if cmp in _LIST_READ:
                if isinstance(lhs, str) and lhs:
                    hits.append((lhs, "has"))
            elif cmp in _LIST_CMP:
                for side in (lhs, rhs):
                    if isinstance(side, str) and side in list_names:
                        hits.append((side, "rel"))
    return hits


def list_types(parts: dict[str, NodeIR]) -> list[VariantIR]:
    """list names mixed with scalars, compared, or read but never written
    as a list (design 4.11)"""
    sites = _list_sites(parts)
    written_lists = {
        name
        for name, writes in sites.items()
        if any(kind == "list" for kind, _ in writes)
    }
    mixed = {
        name
        for name, writes in sites.items()
        if any(kind == "list" for kind, _ in writes)
        and any(kind == "scalar" for kind, _ in writes)
    }
    part_kinds: dict[int, dict[str, set[str]]] = {}
    for name, writes in sites.items():
        for kind, part in writes:
            part_kinds.setdefault(id(part), {}).setdefault(name, set()).add(kind)

    # pass one: every name a list read touches, wherever it appears
    # (no list_names yet, so only has/size hits come back)
    read_lists: set[str] = set()
    for path in parts.values():
        node_conds = [path.next_if] if path.next_if else []
        for part in path.variants:
            for cond in [*node_conds, *variant_conds(part)]:
                read_lists |= {name for name, _ in _list_cond_hits(cond, set())}
    orphan_reads = read_lists - written_lists

    nodes: list[VariantIR] = []
    seen: set[int] = set()
    for path in parts.values():
        node_conds = [path.next_if] if path.next_if else []
        for part in path.variants:
            if id(part) in seen:
                continue
            problem = None
            here = part_kinds.get(id(part), {})
            if mixed_here := sorted(name for name in mixed if name in here):
                # first message that fits: mixed writes, then the reads
                problem = f"{mixed_here[0]} is written as both a list and a scalar"
            else:
                hits: list[tuple[str, str]] = []
                for cond in [*node_conds, *variant_conds(part)]:
                    hits += _list_cond_hits(cond, written_lists | read_lists)
                if rel := next((n for n, k in hits if k == "rel"), None):
                    problem = f"{rel} is a list but read through a comparison"
                elif orphan := next(
                    (n for n, k in hits if k != "rel" and n in orphan_reads), None
                ):
                    problem = f"{orphan} is read as a list but never written as one"
            if problem:
                seen.add(id(part))
                debug(f"{part.pathname}: {problem}")
                nodes.append(part)
    return nodes


_SCALAR_TYPES = ("bool", "number", "string")


def _scalar_write_type(effect: dict) -> str | None:
    """the scalar type one effect writes, or None for neutral/list/domain ops"""
    op = effect.get("op")
    if op in {"clear", "append", "remove"}:
        return None  # clear is neutral; list ops belong to list_types (4.11)
    if op in THREAD_EFFECT_OPS or op == "unlock":
        return None  # threads and achievements never touch vars (1.11, 4.3)
    if op == "set":
        return "bool"
    if op in {"add", "fair", "roll"}:
        return "number"
    if op == "assign":
        val = effect.get("val")
        if isinstance(val, dict):
            # an expression always writes a number (4.16)
            return "number" if val.get("op") == "math" else None
        if isinstance(val, bool):
            return "bool"
        if isinstance(val, (int, float)):
            return "number"
        if isinstance(val, str):
            return "string"
        return None  # a list assign is list_types' domain
    return None


def _scalar_writes(
    parts: dict[str, NodeIR],
) -> dict[str, dict[str, list[VariantIR]]]:
    """how every write site types a name: bool/number/string (design P14)"""
    sites: dict[str, dict[str, list[VariantIR]]] = {}

    def take(effect: dict, part: VariantIR) -> None:
        if (kind := _scalar_write_type(effect)) is None:
            return
        name = effect.get("var") if effect.get("op") == "roll" else effect.get("name")
        if name:
            sites.setdefault(name, {}).setdefault(kind, []).append(part)

    for path in parts.values():
        for part in path.variants:
            for effect in part.effects:
                take(effect, part)
            for choice in all_choices(part):
                for effect in choice.effects:
                    take(effect, part)
            for token in iter_fx(part.lines):
                take(token, part)
            # an /input line writes its var as the reader's text (design 4.6)
            for token in iter_inputs(part.lines):
                sites.setdefault(token["var"], {}).setdefault("string", []).append(part)
    return sites


def _cond_term_type(term: Any, single: dict[str, str]) -> str | None:
    """the type a comparison term reads as, given each name's single type"""
    if isinstance(term, bool):
        return "bool"
    if isinstance(term, (int, float)):
        return "number"
    if isinstance(term, str):
        return single.get(term)  # a bare name: None when unknown or conflicted
    if isinstance(term, dict):
        if "str" in term:
            return "string"
        if term.get("op") in {"visits", "size", "thread", "math"}:
            return "number"
        if term.get("op") == "thread_done":
            return "bool"
    return None  # a nested expression side: walked as its own node


def var_types(parts: dict[str, NodeIR]) -> list[VariantIR]:
    """one scalar type per name: strict equality and NaN compares (P14)

    `==`/`!=` are `===` and relational compares coerce through Number, so a
    type the runtime can never match fails the build at the writing and
    reading parts (design "Var type checking")
    """
    sites = _scalar_writes(parts)
    conflicted = {name for name, kinds in sites.items() if len(kinds) > 1}
    single = {
        name: next(iter(kinds)) for name, kinds in sites.items() if len(kinds) == 1
    }
    write_parts: dict[int, str] = {}
    for name in sorted(conflicted):
        kinds = sorted(sites[name])
        message = f"{name} is written as both a {kinds[0]} and a {kinds[1]}"
        for kind in kinds:
            for part in sites[name][kind]:
                write_parts.setdefault(id(part), message)

    def read_problems(cond: dict | None) -> list[str]:
        found: list[str] = []
        for node in walk_cond(cond):
            if node.get("op") != "cmp":
                continue
            cmp = node.get("cmp")
            lhs, rhs = node.get("lhs"), node["rhs"]
            if cmp in {"has", "hasnt"}:
                continue  # list membership: list_types owns it
            left = _cond_term_type(lhs, single)
            right = _cond_term_type(rhs, single)
            if left is None or right is None or left == right:
                continue
            lhs_name = isinstance(lhs, str)
            rhs_name = isinstance(rhs, str)
            if cmp in {"==", "!="}:
                # strict equality: a type the runtime can never match
                if lhs_name and rhs_name:
                    found.append(
                        f"{lhs} is {left} but {rhs} is {right}: {cmp} never matches"
                    )
                elif lhs_name or rhs_name:
                    name = lhs if lhs_name else rhs
                    mine, other = (left, right) if lhs_name else (right, left)
                    found.append(
                        f"{name} is {mine}, so {cmp} against a {other} never matches"
                    )
            elif {left, right} != {"bool", "number"} and (lhs_name or rhs_name):
                # JS relational needs number-ish vs number-ish or string vs
                # string; a string against a number reads NaN (bool coerces)
                name = lhs if lhs_name else rhs
                mine, other = (left, right) if lhs_name else (right, left)
                found.append(
                    f"{name} is {mine} but read relationally against a {other}"
                )
        return found

    nodes: list[VariantIR] = []
    seen: set[int] = set()
    for path in parts.values():
        node_conds = [path.next_if] if path.next_if else []
        for part in path.variants:
            if id(part) in seen:
                continue
            message = write_parts.get(id(part))
            if message is None:
                message = next(
                    (
                        hit
                        for cond in [*node_conds, *variant_conds(part)]
                        for hit in read_problems(cond)
                    ),
                    None,
                )
            if message:
                seen.add(id(part))
                debug(f"{part.pathname}: {message}")
                nodes.append(part)
    return nodes


def expression(parts: dict[str, NodeIR]) -> list[VariantIR]:
    """arithmetic on a name the story writes as a non-number (design 4.16)

    Shaped like var_types/list_types: a string or bool operand comes from the
    scalar write map, a never-scalar one from the list sites; conflicted
    writes stay with var_types, list/scalar mixes with list_types, and names
    nothing writes with unknown_names
    """
    sites = _scalar_writes(parts)
    single = {
        name: next(iter(kinds)) for name, kinds in sites.items() if len(kinds) == 1
    }
    lists = {
        name
        for name, writes in _list_sites(parts).items()
        if any(kind == "list" for kind, _ in writes)
    }

    def problem(cond: dict | None) -> str | None:
        for node in walk_cond(cond):
            if node.get("op") != "math":
                continue
            for side in (node.get("lhs"), node.get("rhs")):
                if not isinstance(side, str) or not side:
                    continue
                if side in lists and side not in single:
                    return f"{side} is a list but used in arithmetic"
                if (kind := single.get(side)) in {"string", "bool"}:
                    return f"{side} is a {kind} but used in arithmetic"
        return None

    nodes: list[VariantIR] = []
    for path in parts.values():
        node_conds = [path.next_if] if path.next_if else []
        if path.storylet and path.storylet.get("when"):
            node_conds.append(path.storylet["when"])
        for part in path.variants:
            conds = [*node_conds, *variant_conds(part)]
            hit = None
            for cond in conds:
                if hit := problem(cond):
                    break
            if hit is None:
                for effect in [
                    *part.effects,
                    *(e for c in all_choices(part) for e in c.effects),
                    *iter_fx(part.lines),
                ]:
                    val = effect.get("val")
                    if (
                        isinstance(val, dict)
                        and val.get("op") == "math"
                        and (hit := problem(val))
                    ):
                        break
            if hit:
                debug(f"{part.pathname}: {hit}")
                nodes.append(part)
    return nodes


def chance_only_exit(parts: dict[str, NodeIR]) -> list[VariantIR]:
    """chance on the only statically visible exit (design 4.1)"""
    nodes = []
    for path in parts.values():
        if path.is_end or (path.next and not path.next_if):
            continue  # endings and unconditional next never need a choice
        for part in path.variants:
            offered = all_choices(part)
            if not offered:
                continue
            cond_free = [choice for choice in offered if choice.cond is None]
            if (
                len(cond_free) == 1
                and cond_free[0].chance < 100
                and not any(choice.fallback for choice in offered)
            ):
                nodes.append(part)
                debug(
                    f"{part.pathname}: chance {cond_free[0].chance} on the only "
                    f"visible exit {cond_free[0].label!r}"
                )
    return nodes


def condition_syntax(parts: dict[str, NodeIR]) -> list[VariantIR]:
    """conditions that are not valid at their site (design 1.4)"""
    nodes = []
    for path in parts.values():
        node_conds = [path.next_if] if path.next_if else []
        for part in path.variants:
            for cond in [*node_conds, *variant_conds(part)]:
                bad = next((n for n in walk_cond(cond) if n.get("op") == "bad"), None)
                if bad:
                    nodes.append(part)
                    debug(
                        f"{part.pathname}: condition {bad.get('raw')!r}: "
                        f"{bad.get('why')}"
                    )
                    break
    return nodes


def conditional_blocks(parts: dict[str, NodeIR]) -> list[VariantIR]:
    """/if, /else and /endif must nest correctly within each part"""
    nodes = []
    for path in parts.values():
        for part in path.variants:
            if part.block_error:
                nodes.append(part)
                debug(f"{part.pathname}: {part.block_error}")
    return nodes


def continuing_ends(parts: dict[str, NodeIR]) -> list[VariantIR]:
    nodes = []
    for path in parts.values():
        if path.is_end:
            for part in path.variants:
                # an end with a next: is dead config the renderer ignores (1.9)
                if all_choices(part) or path.next:
                    nodes.append(part)
    return nodes


def revisit_variants(parts: dict[str, NodeIR]) -> list[VariantIR]:
    nodes = []
    for path in parts.values():
        for part in path.variants:
            if path.revisit and not part.revisit:
                nodes.append(part)
    return nodes


def noncontinuing_variants(parts: dict[str, NodeIR]) -> list[VariantIR]:
    nodes = []
    for path in parts.values():
        variant_choices = any(all_choices(part) for part in path.variants)
        for part in path.variants:
            if variant_choices and not all_choices(part):
                nodes.append(part)
    return nodes


def single_choice(parts: dict[str, NodeIR]) -> list[VariantIR]:
    nodes = []
    for path in parts.values():
        if not path.is_end:
            for part in path.variants:
                if len(all_choices(part)) == 1:
                    nodes.append(part)
    # a story where every continuing part has exactly one choice is a linear
    # narrative on purpose; warning about each chapter is just noise
    continuing = [
        part for path in parts.values() if not path.is_end for part in path.variants
    ]
    if continuing and len(nodes) == len(continuing):
        return []
    return nodes


def duplicate_choices(parts: dict[str, NodeIR]) -> list[VariantIR]:
    nodes = []
    for path in parts.values():
        if not path.is_end:
            for part in path.variants:
                # continue-flavor choices (no to:, not return) stay in the node,
                # so two of them are not duplicate paths (design 1.3); a clock
                # with its own timeoutTo is a different outcome (4.5); a menu
                # copy aimed at its own page always hides there, so it never
                # rivals an authored loop (1.2)
                offered = [
                    choice
                    for choice in all_choices(part)
                    if (choice.target or choice.return_)
                    and not (
                        getattr(choice, "menu", False) and choice.target == path.id
                    )
                ]
                # convergent routing under different conditions is
                # intentional (state-gated routes to one node), not
                # a duplicate path: only same target + same condition
                # (or unconditional) counts as offered twice
                routes = {
                    (
                        choice.target,
                        getattr(choice, "timeoutTo", None),
                        json.dumps(getattr(choice, "cond", None), sort_keys=True),
                    )
                    for choice in offered
                }
                if len(offered) != len(routes):
                    nodes.append(part)
    return nodes


def duplicate_timeout(parts: dict[str, NodeIR]) -> list[VariantIR]:
    """more than one clock in a part: which one owns the countdown (4.5)"""
    nodes = []
    for path in parts.values():
        for part in path.variants:
            timed = [choice for choice in part.choices if choice.timeout is not None]
            if len(timed) > 1:
                nodes.append(part)
    return nodes


def unreachable_nodes(parts: dict[str, NodeIR]) -> list[VariantIR]:
    stack = starting_nodes(parts)
    every_node = all_nodes(parts)
    if not stack:
        return every_node

    visited: set[str] = set()
    expanded: set[int] = set()
    while stack:
        node = stack.pop()
        visited.add(node.pathname)
        if id(node) in expanded:
            continue
        expanded.add(id(node))
        path = parts[node.pathname]
        if path.is_end:
            continue

        for choice in all_choices(node):
            for target in choice_edges(choice):
                if target in parts:
                    stack.extend(parts[target].variants)
        # next is a structural edge too (design 1.2): a node only reachable
        # through a continuation is still reachable
        if path.next and path.next in parts:
            stack.extend(parts[path.next].variants)
    return [node for node in every_node if node.pathname not in visited]


def alternative_chapters(parts: dict[str, NodeIR]) -> list[VariantIR]:
    """suffixed sibling chapters (ch-037b, ch-038-the-man-...) must
    fork from a shared predecessor with a same-number sibling in
    the same folder: alternatives are told from the split, never
    reached only through their sibling (4.1). With a base node
    present the shared predecessor must target the base; plain
    next:-only continuations are exempt. Endings are exits,
    exempt. A suffixed chapter with no same-number sibling is a
    plain descriptive chapter, not an alternative, and is exempt."""
    targets_of: dict[str, set[str]] = {}
    choice_targets: set[str] = set()
    for other in parts.values():
        targets: set[str] = set()
        for variant in other.variants:
            for choice in all_choices(variant):
                reached = choice_edges(choice)
                targets.update(reached)
                choice_targets.update(reached)
        if other.next:
            targets.add(other.next)
        targets_of[other.id] = targets
    bad: list[VariantIR] = []
    for path in parts.values():
        m = re.match(r"^ch-(\d+)([a-z]|-.*)$", path.id)
        if not m or path.is_end:
            continue
        number = m.group(1)
        folder = str(path.filepath).rsplit("/", 1)[0]
        siblings = {
            other.id
            for other in parts.values()
            if other.id != path.id
            and str(other.filepath).rsplit("/", 1)[0] == folder
            and (mm := re.match(r"^ch-(\d+)(?:[a-z]|-.*)?$", other.id))
            and mm.group(1) == number
        }
        base_id = f"ch-{number}"
        if m.group(2).isalpha() and base_id not in parts and not siblings:
            bad.extend(path.variants)
            continue
        if not siblings:
            continue
        # a plain continuation (reached only by next:, never by a
        # choice offering alternatives) is not an alternative chapter
        if path.id not in choice_targets and base_id not in parts:
            continue
        anchors = {base_id} if base_id in siblings else siblings
        shared = any(
            path.id in targets and anchors.intersection(targets)
            for targets in targets_of.values()
        )
        if not shared:
            bad.extend(path.variants)
    return bad


def shortest_paths(parts: dict[str, NodeIR]) -> dict[str, int]:
    """choice-hops from a start to every statically reachable node (4.2)

    The same edge set as `unreachable_nodes` (choices plus `next`,
    conditions ignored, ends never expanded), but breadth-first so each
    node's value is its shortest path; `--report` reads it as ending
    difficulty and for the reachability table's static column.
    """
    starts = starting_nodes(parts)
    if not starts:
        return {}

    distance: dict[str, int] = {}
    queue: deque[VariantIR] = deque()
    for variant in starts:
        if variant.pathname not in distance:
            distance[variant.pathname] = 0
            queue.append(variant)
    while queue:
        node = queue.popleft()
        path = parts[node.pathname]
        if path.is_end:
            continue
        step = distance[node.pathname] + 1
        targets = [
            target for choice in all_choices(node) for target in choice_edges(choice)
        ]
        if path.next:
            targets.append(path.next)
        for target in targets:
            if target in parts and target not in distance:
                distance[target] = step
                queue.extend(parts[target].variants)
    return distance


def looping_nodes(parts: dict[str, NodeIR]) -> list[list[VariantIR]]:
    """every distinct cycle a walk can make, in canonical rotation (4.1)

    Both loop checks filter this same list, so the walk runs once per build;
    the canonical forms are held in a set because a dense menu produces tens
    of thousands of cycles over a handful of parts.
    """
    cached = getattr(looping_nodes, "_cache", None)
    if cached is not None and cached[0] is parts:
        return cached[1]

    loops: list[list[VariantIR]] = []
    # dense menus make the walkable paths explode combinatorially; stop after
    # a generous budget so validation always finishes. The cap bounds the
    # work, not the answer: only a part this walk reaches before it runs out
    # can be reported, so a story big enough to exhaust it may under-report
    budget = 50_000

    def depth_search(node: VariantIR, ancestors: list[VariantIR] | None = None) -> None:
        nonlocal budget
        if budget <= 0:
            return
        budget -= 1
        ancestors = ancestors or []
        ancestor_names = [ancestor.pathname for ancestor in ancestors]
        if node.pathname in ancestor_names:
            loops.append(ancestors + [node])
            return

        if parts[node.pathname].is_end:
            return

        # we've visited too many nodes without looping, how?
        if len(ancestors) > 2 * len(parts):
            return

        for choice in all_choices(node):
            for target in choice_edges(choice):
                if target in parts:
                    # skip if we're not revisitin
                    if not parts[target].revisit and target in ancestor_names:
                        continue

                    for variant in parts[target].variants:
                        depth_search(variant, ancestors + [node])

    for node in starting_nodes(parts):
        depth_search(node)

    def canonical_looping(
        loop: list[VariantIR],
    ) -> tuple[list[VariantIR], tuple[str, ...]]:
        names = [part.pathname for part in loop]
        # the loop closes on itself, trim everything before the first repeat
        start = names.index(names[-1])

        loop = loop[start:]
        names = names[start:]

        # rotate so every entry point of the same loop collapses to one form
        rotations = [tuple(names[i:] + names[:i]) for i in range(len(names))]
        best = rotations.index(min(rotations))
        return loop[best:] + loop[:best], rotations[best]

    unique: list[list[VariantIR]] = []
    seen: set[tuple[str, ...]] = set()
    for loop in loops:
        this_loop, this_name = canonical_looping(loop)
        if this_name not in seen:
            seen.add(this_name)
            unique.append(this_loop)

    looping_nodes._cache = (parts, unique)
    return unique


def _nodes_reaching_end(parts: dict[str, NodeIR]) -> set[str]:
    """every node that can reach an ending, via one reverse breadth-first pass"""
    cached = getattr(_nodes_reaching_end, "_cache", None)
    if cached is not None and cached[0] is parts:
        return cached[1]

    reverse: dict[str, list[str]] = {name: [] for name in parts}
    for name, part in parts.items():
        for variant in part.variants:
            for choice in all_choices(variant):
                for target in choice_edges(choice):
                    if target in parts:
                        reverse[target].append(name)

    reachable = {name for name, part in parts.items() if part.is_end}
    stack = list(reachable)
    while stack:
        for pred in reverse[stack.pop()]:
            if pred not in reachable:
                reachable.add(pred)
                stack.append(pred)

    _nodes_reaching_end._cache = (parts, reachable)
    return reachable


def can_escape_loop(parts: dict[str, NodeIR], loop: list[VariantIR]) -> bool:
    """can the story reach an ending without going back around this loop"""
    # walking every path from every loop node re-exploded on dense graphs;
    # reachability is direction-independent, so one reverse pass answers all
    # of the loops at once
    reaching = _nodes_reaching_end(parts)
    return any(node.pathname in reaching for node in loop)


def escapable_looping_nodes(
    parts: dict[str, NodeIR],
) -> list[list[VariantIR]]:
    return [loop for loop in looping_nodes(parts) if can_escape_loop(parts, loop)]


def inescapable_looping_nodes(
    parts: dict[str, NodeIR],
) -> list[list[VariantIR]]:
    return [loop for loop in looping_nodes(parts) if not can_escape_loop(parts, loop)]


def abnormal_paths(parts: dict[str, NodeIR]) -> list[list[VariantIR]]:
    """every complete route more than one node off the average route (4.1)

    The prefix is carried down as a tuple so a visit appends one name rather
    than rebuilding them all, and a part's exits are resolved once per name
    rather than once per visit - both run tens of thousands of times on a
    dense story.
    """
    all_paths: list[list[VariantIR]] = []
    visited_paths: set[tuple[str, ...]] = set()
    # same budget idea as looping_nodes: generous enough that small stories
    # enumerate completely, finite so a dense graph cannot hang the build
    budget = 50_000

    exits: dict[str, list[str]] = {}
    endings: dict[str, bool] = {}

    def exits_from(name: str) -> list[str]:
        """every walkable target under this part, in variant then choice order"""
        if name not in exits:
            exits[name] = [
                target
                for variant in parts[name].variants
                for choice in all_choices(variant)
                for target in choice_edges(choice)
                if target in parts
            ]
        return exits[name]

    def can_finish(name: str) -> bool:
        """an ending, or a part whose choices all dangle - a route stops here"""
        if name not in endings:
            part = parts[name]
            endings[name] = part.is_end or not exits_from(name)
        return endings[name]

    def traverse(
        node: VariantIR,
        path: tuple[VariantIR, ...] = (),
        names: tuple[str, ...] = (),
    ) -> None:
        nonlocal budget
        if budget <= 0:
            return
        budget -= 1
        new_path = path + (node,)
        new_names = names + (node.pathname,)

        # the path found is way too long.
        if len(path) > 5 * len(parts):
            return

        if new_names in visited_paths:
            return
        visited_paths.add(new_names)

        if can_finish(node.pathname):
            all_paths.append(list(new_path))
            return

        for target in exits_from(node.pathname):
            # skip if we're not revisitin
            if target in new_names and not parts[target].revisit:
                continue

            for next_variant in parts[target].variants:
                traverse(next_variant, new_path, new_names)

    for start in starting_nodes(parts):
        traverse(start)

    if not all_paths:
        return []

    average_path = sum(len(path) for path in all_paths) / len(all_paths)
    return [path for path in all_paths if abs(len(path) - average_path) > 1]


def _located(part: VariantIR, index: int, line_no: int) -> str:
    """`story/x.md:12`, or the macro chain when the line was spliced in (1.8)

    The line numbers on `src` are the origin file's own, so a marker written
    inside a macro reports the macro's file and line plus the `{{...}}` line
    in the part that pulled it in.
    """
    origin = part.origins[index] if index < len(part.origins) else part.filepath
    via = part.vias[index] if index < len(part.vias) else None
    where = f"{origin}:{line_no}"
    if via and origin != part.filepath:
        where = f"{where} (via {via[0]}:{via[1]})"
    return where


def unknown_markers(parts: dict[str, NodeIR]) -> list[str]:
    """unknown markers, each with the line it sat on and its origin chain

    A marker written inside a macro belongs to the macro's file, so the row
    names that file plus the `{{...}}` line in the part that pulled it in
    (design 1.8); a part-level row would send the reader to the wrong page.
    """
    hits = []

    for path in parts.values():
        for part in path.variants:
            for index, (line_no, raw) in enumerate(part.src):
                stripped = raw.strip()
                if not stripped:
                    continue

                for regex in STRIPPABLE_MARKERS:
                    stripped = regex.sub("", stripped)

                markers = re.findall(r"(?:^|[^`\w])(/\w[\w.-]*)", stripped)
                if not markers:
                    continue

                where = _located(part, index, line_no)
                hits.append(f"{where}: unknown marker {', '.join(markers)}")
                debug(f"{where}: unknown marker {', '.join(markers)}")

    return hits


def command_metadata(
    parts: dict[str, NodeIR],
    regex: re.Pattern[str] = META_COLOUR_PATTERN,
    property: str = "colour",
) -> list[str]:
    hits = []

    for path in parts.values():
        for part in path.variants:
            match = getattr(part, property, None)
            if not match:
                continue
            if not isinstance(match, str) or not regex.match(match):
                where = f"{part.filepath}:{_frontmatter_line(part, property)}"
                hits.append(f"{where}: bad {property} metadata {match!r}")
                debug(f"{where}: has invalid metadata pattern")

    return hits


def commands_in_text(
    parts: dict[str, NodeIR],
    regex: re.Pattern[str] = META_COLOUR_PATTERN,
    allow_multiple: bool = False,
    only: bool = False,
) -> list[str]:
    hits = []

    for path in parts.values():
        for part in path.variants:
            for index, (line_no, raw) in enumerate(part.src):
                stripped = raw.strip()
                if not stripped:
                    continue

                markers = regex.findall(stripped)
                problem = None
                if not allow_multiple and len(markers) > 1:
                    problem = "more than one marker on a line"
                elif markers and not stripped.startswith("/"):
                    problem = "markers must start the line"
                elif markers and only and regex.sub("", stripped).strip():
                    problem = "other text on an exclusive marker line"
                if problem is None:
                    continue

                where = _located(part, index, line_no)
                hits.append(f"{where}: {problem}")
                debug(f"{where}: {problem}")
                break  # one row per part, at its first bad line

    return hits


def colour_metadata(parts: dict[str, NodeIR]) -> list[str]:
    return command_metadata(parts, META_COLOUR_PATTERN, "colour")


def colour_markers(parts: dict[str, NodeIR]) -> list[str]:
    return commands_in_text(parts, COLOUR_PATTERN)


def pace_metadata(parts: dict[str, NodeIR]) -> list[str]:
    return command_metadata(parts, META_PACE_PATTERN, "pace")


def pace_markers(parts: dict[str, NodeIR]) -> list[str]:
    return commands_in_text(parts, PACE_PATTERN)


def effect_metadata(parts: dict[str, NodeIR]) -> list[str]:
    return command_metadata(parts, META_EFFECT_PATTERN, "effect")


def effect_markers(parts: dict[str, NodeIR]) -> list[str]:
    return commands_in_text(parts, EFFECT_PATTERN, allow_multiple=True)


def pov_metadata(parts: dict[str, NodeIR]) -> list[str]:
    return command_metadata(parts, META_POV_PATTERN, "pov")


def pov_markers(parts: dict[str, NodeIR]) -> list[str]:
    return commands_in_text(parts, POV_PATTERN)


def message_metadata(parts: dict[str, NodeIR]) -> list[str]:
    return command_metadata(parts, META_MESSAGE_PATTERN, "messagepov")


def message_markers(parts: dict[str, NodeIR]) -> list[str]:
    return commands_in_text(parts, MESSAGE_PATTERN)


def message_title_metadata(parts: dict[str, NodeIR]) -> list[str]:
    return command_metadata(parts, META_MESSAGE_TITLE_PATTERN, "messagetitle")


def message_title_markers(parts: dict[str, NodeIR]) -> list[str]:
    return commands_in_text(parts, MESSAGE_TITLE_PATTERN, only=True)


def weather_metadata(parts: dict[str, NodeIR]) -> list[str]:
    return command_metadata(parts, META_WEATHER_PATTERN, "weather")


def weather_markers(parts: dict[str, NodeIR]) -> list[str]:
    return commands_in_text(parts, WEATHER_PATTERN, only=True)


def background_metadata(parts: dict[str, NodeIR]) -> list[str]:
    return command_metadata(parts, META_COLOUR_PATTERN, "background")


def background_markers(parts: dict[str, NodeIR]) -> list[str]:
    return commands_in_text(parts, BACKGROUND_COLOUR_PATTERN, only=True)


# ---------------------------------------------------------------------------
# contrast (design 4.1): WCAG AA over authored colour/background pairs
# ---------------------------------------------------------------------------


def _repo_config() -> dict:
    """root config deep-merged with the story overlay, mirroring
    generate_story.write_merged_config (dicts merge, null deletes)"""
    try:
        base = safe_load(Path("config.yaml").read_text()) or {}
    except OSError:
        base = {}

    def merge(b, o):
        out = dict(b)
        for key, value in o.items():
            if value is None:
                out.pop(key, None)
            elif isinstance(value, dict) and isinstance(out.get(key), dict):
                out[key] = merge(out[key], value)
            else:
                out[key] = value
        return out

    from . import load as _loader

    overlay_path = _loader.STORY_DIR / "config.yaml"
    if not overlay_path.is_file():
        return base
    try:
        overlay = safe_load(overlay_path.read_text()) or {}
    except OSError:
        return base
    return merge(base, overlay)


def _theme_colours() -> tuple[str, str, str]:
    """(textColour, darkTextColour, backgroundColour), the player's fallbacks"""
    config = _repo_config()
    theme = config.get("theme") or {}
    return (
        str(theme.get("textColour", "#e8e6e3")),
        str(theme.get("darkTextColour", "#1b1b1f")),
        str(theme.get("backgroundColour", "#0e0e12")),
    )


def _colour_rgb(value: str, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    """RGB of an authored colour; reset and unknown values take the fallback"""
    text = value.lower().strip()
    if text.startswith("colour "):  # the /colour #ef0 marker carries its prefix
        text = text[7:].strip()
    if re.fullmatch(HEX_COLOURS, text):
        if len(text) == 4:
            return (int(text[1] * 2, 16), int(text[2] * 2, 16), int(text[3] * 2, 16))
        return (
            int(text[1:3], 16),
            int(text[3:5], 16),
            int(text[5:7], 16),
        )
    return COLOUR_RGB.get(text, fallback)


def _brightness(rgb: tuple[int, int, int]) -> float:
    """the JS contrast() scale updateBackground() picks text colours with"""
    r, g, b = rgb
    return (r * 299 + g * 587 + b * 114) / 1000


def _luminance(rgb: tuple[int, int, int]) -> float:
    """WCAG 2.x relative luminance"""

    def channel(c: int) -> float:
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def _wcag_ratio(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    la, lb = _luminance(a), _luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def _visible_text(line: str) -> bool:
    """whether a source line renders any prose once every marker is stripped"""
    stripped = line
    for regex in STRIPPABLE_MARKERS:
        stripped = regex.sub("", stripped)
    return bool(stripped.strip())


def _variant_contrast(
    part: VariantIR,
    theme_text: tuple[int, int, int],
    theme_dark: tuple[int, int, int],
    theme_bg: tuple[int, int, int],
) -> list[str]:
    """walk the variant's source lines tracking background and colour state"""
    bg = _colour_rgb(part.background, theme_bg) if part.background else theme_bg
    bg_value = part.background or "theme background"
    bg_authored = bool(part.background)
    hits: list[str] = []
    seen: set[tuple[str, tuple[int, int, int]]] = set()

    for lineno, raw in part.src:
        line = raw.strip()
        if not line:
            continue

        # background markers are exclusive lines and take effect from the
        # next line onwards (design 4.1)
        if marker := BACKGROUND_COLOUR_PATTERN.match(line):
            bg = _colour_rgb(marker.group(1), theme_bg)
            bg_value = marker.group(1)
            bg_authored = True
            continue

        if not _visible_text(line):
            continue

        marker = COLOUR_PATTERN.search(line)
        if marker:
            text_value = marker.group(1).lower().removeprefix("colour ")
            text_rgb = _colour_rgb(text_value, theme_text)
        elif part.colour:
            text_value = part.colour
            text_rgb = _colour_rgb(part.colour, theme_text)
        elif bg_authored:
            # the renderer picks between the theme's two text colours by
            # brightness difference (JS contrast() > 60 keeps the light one)
            pick = (
                theme_text
                if abs(_brightness(theme_text) - _brightness(bg)) > 60
                else theme_dark
            )
            text_value = "theme text"
            text_rgb = pick
        else:
            continue  # the fixed theme pair, authored in config.yaml only

        if (text_value, text_rgb) in seen:
            continue
        seen.add((text_value, text_rgb))

        ratio = _wcag_ratio(text_rgb, bg)
        if ratio < 4.5:
            hits.append(
                f"{part.filepath}:{lineno}: "
                f"{text_value} on {bg_value} = {ratio:.2f}:1 (needs 4.5:1)"
            )
    return hits


def contrast(parts: dict[str, NodeIR]) -> list[str]:
    """authored colour/background pairs below WCAG AA (design 4.1)"""
    text_colour, dark_colour, bg_colour = _theme_colours()
    theme_text = _colour_rgb(text_colour, (232, 230, 227))
    theme_dark = _colour_rgb(dark_colour, (27, 27, 31))
    theme_bg = _colour_rgb(bg_colour, (14, 14, 18))

    hits: list[str] = []
    for path in parts.values():
        for part in path.variants:
            hits.extend(_variant_contrast(part, theme_text, theme_dark, theme_bg))
    return hits


def pause_markers(parts: dict[str, NodeIR]) -> list[str]:
    return commands_in_text(parts, PAUSE_PATTERN, only=True)


def background_effect_markers(parts: dict[str, NodeIR]) -> list[str]:
    return commands_in_text(parts, BACKGROUND_EFFECTS_PATTERN, only=True)


def sfx_markers(parts: dict[str, NodeIR]) -> list[str]:
    return commands_in_text(parts, SFX_PATTERN, only=True)


def _asset_missing(value: str | None, folder: str) -> bool:
    """a reference to a file that is not in the site folder"""
    if not value or value.lower() in CLEAR_VALUES:
        return False
    # refuse anything that escapes the site folder
    if "/" in value or "\\" in value or ".." in value:
        return True
    return not (Path("site") / folder / value).is_file()


def missing_images(parts: dict[str, NodeIR]) -> list[VariantIR | str]:
    """a frontmatter image, or an /image line, naming no file (design 4.39)"""
    hits: list[VariantIR | str] = [
        part
        for path in parts.values()
        for part in path.variants
        if _asset_missing(part.image, "images")
    ]
    for path in parts.values():
        for part in path.variants:
            for index, (line_no, raw) in enumerate(part.src):
                for name in IMAGE_PATTERN.findall(raw):
                    if _asset_missing(name, "images"):
                        where = _located(part, index, line_no)
                        hits.append(f"{where}: image {name!r} is not in site/images")
                        debug(f"{where}: image {name!r} is not in site/images")
                        break  # one row per line, at its first bad name
    return hits


def missing_music(parts: dict[str, NodeIR]) -> list[VariantIR]:
    return [
        part
        for path in parts.values()
        for part in path.variants
        if _asset_missing(part.music, "audio")
    ]


def missing_sfx(parts: dict[str, NodeIR]) -> list[VariantIR]:
    nodes = []
    for path in parts.values():
        for part in path.variants:
            for line in part.text.splitlines():
                for name in SFX_PATTERN.findall(line.strip()):
                    if _asset_missing(name, "audio"):
                        nodes.append(part)
                        break
    return nodes


def missing_voice(parts: dict[str, NodeIR]) -> list[VariantIR]:
    """a /voice naming no audio file behind it (design 4.8)"""
    nodes = []
    for path in parts.values():
        for part in path.variants:
            for line in part.text.splitlines():
                for name in VOICE_PATTERN.findall(line.strip()):
                    if _asset_missing(name, "audio"):
                        nodes.append(part)
                        break
    return nodes


def missing_ambience(parts: dict[str, NodeIR]) -> list[VariantIR]:
    """a /ambience naming no audio file behind it (design 4.24)"""
    nodes = []
    for path in parts.values():
        for part in path.variants:
            for line in part.text.splitlines():
                for name in AMBIENCE_PATTERN.findall(line.strip()):
                    if _asset_missing(name, "audio"):
                        nodes.append(part)
                        break
    return nodes


def missing_sprites(parts: dict[str, NodeIR]) -> list[VariantIR]:
    """a sprite name or expression with no file behind it (design 4.7)"""
    nodes = []
    for path in parts.values():
        for part in path.variants:
            for line in part.text.splitlines():
                stripped = line.strip()
                if match := SHOW_PATTERN.match(stripped):
                    found = sprite_file(match.group(1))
                elif match := EXPR_PATTERN.match(stripped):
                    found = sprite_file(match.group(1), match.group(2))
                else:
                    continue
                if found is None:
                    nodes.append(part)
                    break
    return nodes


def unknown_keys(parts: dict[str, NodeIR]) -> list[VariantIR]:
    """misspelled or not-yet-implemented frontmatter keys (design 4.1)"""
    nodes = []
    for path in parts.values():
        for part in path.variants:
            if part.unknown_keys:
                nodes.append(part)
                debug(f"{part.pathname}: " + ", ".join(part.unknown_keys))
    return nodes


def count_range(parts: dict[str, NodeIR]) -> list[VariantIR]:
    """level 3 counts must satisfy 0 <= N <= M <= len(entries) (design 1.4)"""
    nodes = []
    for path in parts.values():
        node_conds = [path.next_if] if path.next_if else []
        for part in path.variants:
            problem = None
            for cond in [*node_conds, *variant_conds(part)]:
                for node in walk_cond(cond):
                    if node.get("op") != "count":
                        continue
                    size = len(node.get("args", []))
                    low = node.get("min", 0)
                    high = node.get("max")
                    # max is null for unbounded groups (any/at_least): only
                    # the min side is checkable against the entry count
                    if low > size or (high is not None and (high > size or low > high)):
                        problem = f"count group {low}..{high} outside 0..{size} entries"
                        break
                if problem:
                    break
            if problem:
                nodes.append(part)
                debug(f"{part.pathname}: {problem}")
    return nodes


def _expansion_errors(parts: dict[str, NodeIR], kind: str) -> list[str]:
    return [
        message
        for path in parts.values()
        for part in path.variants
        for error_kind, message in part.expand_errors
        if error_kind == kind
    ]


def include_missing(parts: dict[str, NodeIR]) -> list[str]:
    """{{...}} pointing at a missing or non-'_' file (design 1.8)"""
    return _expansion_errors(parts, "include_missing")


def macro_params(parts: dict[str, NodeIR]) -> list[str]:
    """macro called with the wrong number of arguments (design 1.8)"""
    return _expansion_errors(parts, "macro_params")


def macro_recursion(parts: dict[str, NodeIR]) -> list[str]:
    """macro cycle or nesting past the depth limit (design 1.8)"""
    return _expansion_errors(parts, "macro_recursion")


def tunnel_no_end(parts: dict[str, NodeIR]) -> list[VariantIR]:
    """a call target the reader can get stuck inside (design 1.9)"""
    forward: dict[str, set[str]] = {name: set() for name in parts}
    for name, node in parts.items():
        if node.next and not node.is_end and node.next in parts:
            forward[name].add(node.next)
        for variant in node.variants:
            for choice in all_choices(variant):
                for target in choice_edges(choice):
                    if target in parts:
                        forward[name].add(target)

    # the tunnel pops at an end: node or at a return choice (design 1.9)
    can_pop = {
        name
        for name, node in parts.items()
        if node.is_end
        or any(
            choice.return_
            for variant in node.variants
            for choice in all_choices(variant)
        )
    }
    reverse: dict[str, set[str]] = {name: set() for name in parts}
    for name, targets in forward.items():
        for target in targets:
            reverse[target].add(name)
    stack = list(can_pop)
    while stack:
        name = stack.pop()
        for caller in reverse[name]:
            if caller not in can_pop:
                can_pop.add(caller)
                stack.append(caller)

    nodes = []
    for name, node in parts.items():
        stuck: set[str] = set()
        for variant in node.variants:
            for choice in all_choices(variant):
                if not choice.call or choice.target not in parts:
                    continue
                seen: set[str] = set()
                todo = [choice.target]
                while todo:
                    current = todo.pop()
                    if current in seen:
                        continue
                    seen.add(current)
                    if current not in can_pop:
                        stuck.add(current)
                    todo.extend(forward[current] - seen)
        if stuck:
            debug(f"{name}: call never pops, stuck at {sorted(stuck)}")
            nodes.extend(node.variants)
    return nodes


def orphan_return(parts: dict[str, NodeIR]) -> list[VariantIR]:
    """a return choice in a node no call targets (design 1.9)"""
    called = {
        choice.target
        for node in parts.values()
        for variant in node.variants
        for choice in all_choices(variant)
        if choice.call and choice.target
    }
    return [
        variant
        for name, node in parts.items()
        if name not in called
        for variant in node.variants
        if any(choice.return_ for choice in all_choices(variant))
    ]


def unlock_unknown(parts: dict[str, NodeIR]) -> list[VariantIR]:
    """unlock ids not declared in config achievements or unlocks (design 4.3)"""
    config = _repo_config()
    declared = set((config.get("achievements") or {}).keys()) | set(
        (config.get("unlocks") or {}).keys()
    )

    nodes = []
    for path in parts.values():
        for part in path.variants:
            granted = {
                effect["id"]
                for effect in [
                    *part.effects,
                    *(e for choice in all_choices(part) for e in choice.effects),
                    *iter_fx(part.lines),
                ]
                if effect.get("op") == "unlock"
            }
            if unknown := granted - declared:
                nodes.append(part)
                debug(f"{part.pathname}: undeclared unlock ids: {sorted(unknown)}")
    return nodes


def unlocked_unknown(parts: dict[str, NodeIR]) -> list[VariantIR]:
    """unlocked() ids not declared in config unlocks (design 4.3)

    The condition reads meta.unlocks only, so a badge id is not enough -
    gates live in their own registry.
    """
    config = _repo_config()
    declared = set((config.get("unlocks") or {}).keys())

    nodes = []
    for path in parts.values():
        for part in path.variants:
            reads: set[str] = set()
            for cond in [path.next_if, *variant_conds(part)]:
                reads |= unlock_reads(cond)
            if unknown := reads - declared:
                nodes.append(part)
                debug(f"{part.pathname}: undeclared unlock ids: {sorted(unknown)}")
    return nodes


def juice_config(parts: dict[str, NodeIR]) -> list[str]:
    """config.yaml juice settings (design 4.13)

    Returns one located message per bad value rather than parts: the problem
    lives in config.yaml, so the report line and the --github annotation point
    there instead of at an arbitrary node.
    """
    del parts  # the config file is the whole subject
    try:
        config = safe_load(Path("config.yaml").read_text()) or {}
        raw = Path("config.yaml").read_text().splitlines()
    except OSError:
        return []

    def line_of(key: str) -> int:
        return next(
            (i for i, text in enumerate(raw, 1) if text.strip().startswith(f"{key}:")),
            1,
        )

    problems = []
    flip = config.get("flip", "mirror")
    if str(flip).lower() not in ("mirror", "scale", "none"):
        problems.append(
            f"config.yaml:{line_of('flip')}: flip must be mirror, scale or none"
            f" (got {flip!r})"
        )
    scale = config.get("shakeScale", 9)
    if isinstance(scale, bool) or not isinstance(scale, (int, float)) or scale < 0:
        problems.append(
            f"config.yaml:{line_of('shakeScale')}: shakeScale must be a number"
            f" >= 0 (got {scale!r})"
        )
    for message in problems:
        debug(message)
    return problems


# a mood term is one atom or `atom op atom` (design 4.14); the runtime
# evaluates it, the build only proves it parses
_MOOD_ATOM = re.compile(r"[A-Za-z_]\w*|-?\d+(?:\.\d+)?")


def _mood_problem(term: str) -> str | None:
    """None when the term is `name`, `name op name` or `name op number`"""
    text = str(term).strip()
    if text.lower() in SCENE_CLEAR_WORDS:
        return None
    parts = text.split()
    if len(parts) == 1 and _MOOD_ATOM.fullmatch(parts[0]):
        return None
    if (
        len(parts) == 3
        and parts[1] in {"+", "-", "*", "/"}
        and all(_MOOD_ATOM.fullmatch(p) for p in (parts[0], parts[2]))
    ):
        return None
    return "mood must be `name`, `name op name` or `name op number`"


def _frontmatter_line(part: VariantIR, key: str) -> int:
    """the line a frontmatter key sits on, or the node's line as a fallback"""
    try:
        lines = Path(part.filepath).read_text().splitlines()
    except OSError:
        return part.line
    for index, raw in enumerate(lines[: part.line], 1):
        if raw.strip().startswith(f"{key}:"):
            return index
    return part.line


def scene_values(parts: dict[str, NodeIR]) -> list[str]:
    """atmosphere/accent moods, frontmatter colours and bars (design 4.14)

    One located message per problem (`story/<file>.md:<line>: ...`): a marker
    mood reports the line it sits on, a frontmatter value the line its key
    sits on - the shape contrast reports in, so both the report and the
    --github annotation point at the real line.
    """
    colour_ok = re.compile(
        rf"^(?:{'|'.join(NAMED_COLOURS)}|{HEX_COLOURS}|"
        f"{'|'.join(sorted(SCENE_CLEAR_WORDS))})$",
        re.IGNORECASE,
    )
    hits: list[str] = []
    for path in parts.values():
        for part in path.variants:
            for lineno, raw in part.src:
                for pattern in (ATMOSPHERE_MOOD_PATTERN, ACCENT_MOOD_PATTERN):
                    match = pattern.match(raw.strip())
                    if match and (problem := _mood_problem(match.group(1))):
                        hits.append(f"{part.filepath}:{lineno}: {problem}")
            for key, value in (
                ("atmosphere", part.atmosphere),
                ("accent", part.accent),
            ):
                # yaml reads a bare `off` as False, which the clear-word set
                # catches on its way through str() below
                if value is not None and not colour_ok.match(str(value)):
                    hits.append(
                        f"{part.filepath}:{_frontmatter_line(part, key)}:"
                        f" {key} must be a named colour, hex or a clear word"
                        f" (got {value!r})"
                    )
            for key, value in (
                ("atmosphere-mood", part.atmosphermood),
                ("accent-mood", part.accentmood),
            ):
                if value is not None and (problem := _mood_problem(value)):
                    hits.append(
                        f"{part.filepath}:{_frontmatter_line(part, key)}:"
                        f" {key}: {problem}"
                    )
            if part.bars is not None and not isinstance(part.bars, bool):
                hits.append(
                    f"{part.filepath}:{_frontmatter_line(part, 'bars')}:"
                    f" bars must be true or false (got {part.bars!r})"
                )
    for message in hits:
        debug(message)
    return hits


def delayed_effects(parts: dict[str, NodeIR]) -> list[str]:
    """a `/after` count or frontmatter `in:` below one turn (design 4.15)

    One located message per problem (`story/<file>.md:<line>: ...`): a marker
    reports the line it sits on, a frontmatter delay the line its `after:`
    key sits on - the shape scene_values reports in.
    """

    def turns_ok(value: Any) -> bool:
        # bool is an int in python; `in: true` is not a turn count
        return isinstance(value, int) and not isinstance(value, bool) and value >= 1

    hits: list[str] = []
    for path in parts.values():
        for part in path.variants:
            for lineno, raw in part.src:
                if (match := AFTER_PATTERN.match(raw.strip())) and not turns_ok(
                    int(match.group(1))
                ):
                    hits.append(
                        f"{part.filepath}:{lineno}: /after needs at least 1 turn"
                    )
            for effect in part.effects:
                if "after" in effect and not turns_ok(effect["after"]):
                    hits.append(
                        f"{part.filepath}:{_frontmatter_line(part, 'after')}:"
                        " after: needs an integer of at least 1 turn"
                        f" (got {effect['after']!r})"
                    )
    for message in hits:
        debug(message)
    return hits


def anchor_unknown(parts: dict[str, NodeIR]) -> list[VariantIR]:
    """a choice `at:` naming an anchor the target lacks, or `at:` with no `to:`"""
    nodes = []
    for path in parts.values():
        available = {
            name: {
                token["v"]
                for variant in node.variants
                for token in iter_anchor_tokens(variant.lines)
            }
            for name, node in parts.items()
        }
        for part in path.variants:
            bad = False
            for choice in all_choices(part):
                if not choice.at:
                    continue
                problem = None
                if not choice.target:
                    problem = f"choice {choice.label!r} has at: but no to:"
                elif choice.target in parts and choice.at not in available.get(
                    choice.target, set()
                ):
                    problem = (
                        f"choice {choice.label!r} at: {choice.at!r} not in "
                        f"{choice.target}"
                    )
                if problem:
                    nodes.append(part)
                    debug(f"{part.pathname}: {problem}")
                    bad = True
                    break
            # the at a /reply or /target names is a choice's at as far as
            # this check is concerned, against the same variant rather
            # than a jump's target (4.39), so a typo still fails the build
            if not bad:
                local = {token["v"] for token in iter_anchor_tokens(part.lines)}
                for token in _iter_event_tokens(part.lines):
                    if token["at"] not in local:
                        nodes.append(part)
                        debug(
                            f"{part.pathname}: {token['k']} at: "
                            f"{token['at']!r} not in this variant"
                        )
                        break
    return nodes


def anchor_duplicate(parts: dict[str, NodeIR]) -> list[VariantIR]:
    """two /anchor markers with the same name in one variant (design 1.3)"""
    nodes = []
    for path in parts.values():
        for part in path.variants:
            names = [token["v"] for token in iter_anchor_tokens(part.lines)]
            if len(names) != len(set(names)):
                dupes = sorted({name for name in names if names.count(name) > 1})
                nodes.append(part)
                debug(f"{part.pathname}: duplicate /anchor: {', '.join(dupes)}")
    return nodes


# ---------------------------------------------------------------------------
# the messaging lifecycle (design 4.39)
# ---------------------------------------------------------------------------

# a branch merge or /recap leaves an answer out of reach: events resolve
# against it but stay unflagged until a fresh message re-establishes it
_UNKNOWN = "unknown"


class _MsgState:
    """the thread one variant's walk carries (design 4.39)

    `msgs` is the chain of drawn bubbles as (state, author, has-draft);
    `nearest` and `target` address it by index, or hold None (nothing)
    or `_UNKNOWN`. `indicators` indexes outstanding typing indicators by
    case-folded name to (msg index, src index, line), `anchors` maps an
    `/anchor` to the message it named (None = it drew none) with
    `distrust` holding the names a branch split made unresolvable, and
    `maybe` holds indicator names a split might or might not have drawn.
    """

    def __init__(self) -> None:
        self.msgs: list[tuple[str, str, bool]] = []
        self.nearest: int | None | str = None
        self.target: int | None | str = None
        self.anchors: dict[str, int | None] = {}
        self.distrust: set[str] = set()
        self.indicators: dict[str, tuple[int, int, int]] = {}
        self.maybe: set[str] = set()
        self.read: bool | str = False

    def copy(self) -> _MsgState:
        other = _MsgState()
        other.msgs = list(self.msgs)
        other.nearest = self.nearest
        other.target = self.target
        other.anchors = dict(self.anchors)
        other.distrust = set(self.distrust)
        other.indicators = dict(self.indicators)
        other.maybe = set(self.maybe)
        other.read = self.read
        return other

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, _MsgState):
            return NotImplemented
        return (
            self.msgs == other.msgs
            and self.nearest == other.nearest
            and self.target == other.target
            and self.anchors == other.anchors
            and self.distrust == other.distrust
            and self.indicators == other.indicators
            and self.maybe == other.maybe
            and self.read == other.read
        )


def _pointer_agrees(
    x: int | None | str, y: int | None | str, a: _MsgState, b: _MsgState
) -> bool:
    """both branches point at the same message, in the same state"""
    if x != y:
        return False
    if isinstance(x, int):
        return x < len(a.msgs) and x < len(b.msgs) and a.msgs[x] == b.msgs[x]
    return True  # None or _UNKNOWN, agreed by equality


def _anchor_agrees(name: str, a: _MsgState, b: _MsgState) -> bool:
    """both branches had the anchor draw the same message in the same state"""
    if name not in a.anchors or name not in b.anchors:
        return False
    x, y = a.anchors[name], b.anchors[name]
    if x is None or y is None:
        return x is None and y is None
    return _pointer_agrees(x, y, a, b)


def _merge_states(a: _MsgState, b: _MsgState) -> _MsgState:
    """what both branches guarantee (design 4.39)

    Anything they disagree on - a message's state, which message a target
    or an anchor names - turns unknown or distrusted, so later events
    stay unflagged until a fresh message re-establishes the target.
    """
    if a == b:
        return a.copy()
    m = a.copy()
    if len(b.msgs) > len(a.msgs):
        m.msgs = list(b.msgs)  # keep the longer chain; the extra entries
        # sit past both branches' shared prefix and only a fresh message
        # puts the walk back on top of them
    for name in set(a.anchors) | set(b.anchors):
        if not _anchor_agrees(name, a, b):
            m.anchors.pop(name, None)
            m.distrust.add(name)
    if not _pointer_agrees(a.nearest, b.nearest, a, b):
        m.nearest = _UNKNOWN
    if not _pointer_agrees(a.target, b.target, a, b):
        m.target = _UNKNOWN
    if a.read != b.read:
        m.read = _UNKNOWN
    agreed: dict[str, tuple[int, int, int]] = {}
    for key, (index, *rest) in a.indicators.items():
        other = b.indicators.get(key)
        if (
            other is not None
            and other[0] == index
            and index < len(a.msgs)
            and index < len(b.msgs)
            and a.msgs[index] == b.msgs[index]
        ):
            agreed[key] = (index, *rest)
        else:
            m.maybe.add(key)
    for key in b.indicators:
        if key not in a.indicators:
            m.maybe.add(key)
    m.indicators = agreed
    m.maybe |= b.maybe
    m.distrust |= b.distrust
    return m


def _merge_all(states: list[_MsgState]) -> _MsgState:
    merged = states[0].copy()
    for other in states[1:]:
        merged = _merge_states(merged, other)
    return merged


def _event_idx(state: _MsgState) -> int | None | str:
    """the message an event acts on: the standing target, else the nearest"""
    idx = state.target if state.target is not None else state.nearest
    if idx == _UNKNOWN:
        return _UNKNOWN
    if isinstance(idx, int) and 0 <= idx < len(state.msgs):
        return idx
    return None


def _draw(state: _MsgState, msg: tuple[str, str, bool], prove: bool) -> None:
    """a fresh bubble re-centres every later event on itself (4.39)"""
    state.msgs.append(msg)
    state.nearest = len(state.msgs) - 1
    state.target = None
    if prove:
        state.read = True


def _vanish(state: _MsgState, index: int) -> None:
    """an unsent bubble deleted leaves the thread, taking its index with it"""
    state.msgs.pop(index)
    state.indicators = {
        key: (i - 1 if i > index else i, src, line)
        for key, (i, src, line) in state.indicators.items()
        if i != index
    }
    anchors: dict[str, int | None] = {}
    for name, value in state.anchors.items():
        if value is None:
            anchors[name] = None
        elif value == index:
            anchors[name] = None  # its message left the thread
        elif value > index:
            anchors[name] = value - 1
        else:
            anchors[name] = value
    state.anchors = anchors
    if state.nearest == index:
        state.nearest = index - 1 if index > 0 else None
    elif isinstance(state.nearest, int) and state.nearest > index:
        state.nearest -= 1
    if state.target == index:
        state.target = _UNKNOWN  # events on a bubble that left do nothing
    elif isinstance(state.target, int) and state.target > index:
        state.target -= 1


def _sent_event(state: _MsgState, where: str, hits: list[str], marker: str) -> None:
    """an /edit, /edited or /react takes only a sent message (4.39)"""
    idx = _event_idx(state)
    if idx == _UNKNOWN:
        return
    if idx is None:
        hits.append(f"{where}: {marker} with no message on screen")
        return
    kind = state.msgs[idx][0]
    if kind == "unsent":
        hits.append(f"{where}: {marker} on an unsent message")
    elif kind == "deleted":
        hits.append(f"{where}: {marker} on a deleted message")


def _span_leads(stripped: str) -> bool:
    """whether a line's first marker is a span, so a mid-line /image draws

    A whole-line marker (note, sfx, show ...) owns its line and keeps an
    /image in its payload as text, exactly as the lexer decides it.
    """
    first = stripped.split(" ", 1)[0]
    if not first.startswith("/"):
        return True
    return first[1:].lower() in {
        "pov",
        "colour",
        "pace",
        "bounce",
        "blink",
        "glow",
        "wave",
        "image",
        "edited",
    }


def _choice_thread_entries(
    block: list[tuple[int, int, str]], fallback: tuple[int, int]
) -> list[list[tuple[int, int, str]]]:
    """each `then` body of a /choices block, located in its source lines

    The block re-parses the YAML the lexer already accepted; a body line
    is found by sequential match inside the block, and a line a folded
    scalar rejoined falls back to the /choices line rather than dropping
    the events it carries.
    """
    text = "\n".join(raw for _, _, raw in block)
    try:
        loaded = safe_load(text)
    except YAMLError:  # the lexer parsed this same text first
        return []
    if not isinstance(loaded, list):
        return []
    bodies: list[list[tuple[int, int, str]]] = []
    cursor = 0
    for entry in loaded:
        if not isinstance(entry, dict) or entry.get("then") is None:
            continue
        then_raw = entry["then"]
        if isinstance(then_raw, list):
            then_text = "\n".join(str(item) for item in then_raw)
        else:
            then_text = str(then_raw)
        body: list[tuple[int, int, str]] = []
        for raw in then_text.splitlines():
            want = raw.strip()
            if not want:
                continue
            for probe in range(cursor, len(block)):
                if block[probe][2].strip() == want:
                    body.append(block[probe])
                    cursor = probe + 1
                    break
            else:
                body.append((fallback[0], fallback[1], raw))
        bodies.append(body)
    return bodies


def _walk_messages(
    entries: list[tuple[int, int, str]],
    state: _MsgState,
    part: VariantIR,
    hits: list[str],
    part_anchors: set[str],
    mine: str,
    top: bool,
) -> None:
    """one line list's messages in source order (design 4.39)

    `entries` are (src index, line no, raw) so every hit locates through
    `_located`; `top` marks the part's own body, where a bare indicator
    still outstanding fails the build. /if branches and /choices threads
    walk from their entry state and merge at their end.
    """
    frames: list[dict] = []
    cursor = 0
    while cursor < len(entries):
        src_index, line_no, raw = entries[cursor]
        cursor += 1
        stripped = raw.strip()
        if not stripped or stripped.startswith("//"):
            continue
        where = _located(part, src_index, line_no)
        if IF_PATTERN.match(stripped):
            frames.append({"entry": state.copy(), "then": None, "seen_else": False})
            continue
        if ELSE_PATTERN.match(stripped):
            if frames and not frames[-1]["seen_else"]:
                frames[-1]["then"] = state
                state = frames[-1]["entry"].copy()
                frames[-1]["seen_else"] = True
            continue
        if ENDIF_PATTERN.match(stripped):
            if frames:
                frame = frames.pop()
                branches = (
                    [frame["then"], state]
                    if frame["seen_else"]
                    else [state, frame["entry"]]
                )
                state = _merge_all(branches)
            continue
        if CHOICES_PATTERN.match(stripped):
            block: list[tuple[int, int, str]] = []
            depth = 0
            while cursor < len(entries):
                nested = entries[cursor][2].strip()
                if CHOICES_PATTERN.match(nested):
                    depth += 1
                elif ENDCHOICES_PATTERN.match(nested):
                    if depth == 0:
                        break
                    depth -= 1
                block.append(entries[cursor])
                cursor += 1
            if cursor >= len(entries):
                break  # never closed: the lexer already failed the build
            cursor += 1  # step past /endchoices
            branches = [state.copy()]  # a pick with no thread carries the entry on
            for body in _choice_thread_entries(block, (src_index, line_no)):
                branch = state.copy()
                _walk_messages(body, branch, part, hits, part_anchors, mine, top=False)
                branches.append(branch)
            state = _merge_all(branches)
            continue

        # messaging events (design 4.39): the line markers in the order
        # the lexer meets them, then the two spans
        if EDIT_PATTERN.match(stripped):
            _sent_event(state, where, hits, "an /edit")
            continue
        if match := DELETE_PATTERN.match(stripped):
            text = stripped[match.end() :].strip()
            idx = _event_idx(state)
            if idx == _UNKNOWN:
                continue
            if idx is None:
                hits.append(f"{where}: a /delete with nothing to delete")
            elif state.msgs[idx][0] == "deleted":
                hits.append(f"{where}: a /delete on a deleted message")
            elif state.msgs[idx][0] == "unsent":
                if text:
                    hits.append(f"{where}: a /delete with text on an unsent message")
                else:
                    _vanish(state, idx)
            else:
                state.msgs[idx] = ("deleted", state.msgs[idx][1], False)
            continue
        if match := MESSAGE_DELETED_PATTERN.match(stripped):
            _draw(state, ("deleted", match.group(1), False), False)
            continue
        if REACT_PATTERN.match(stripped):
            _sent_event(state, where, hits, "a /react")
            continue
        if match := REPLY_PATTERN.match(stripped):
            at = match.group(1)
            idx = _event_idx(state)
            if idx == _UNKNOWN:
                continue
            if idx is None:
                hits.append(f"{where}: a /reply with nothing earlier to quote")
                continue
            if at and at in state.distrust:
                continue  # the branch split owns the quote: unflagged
            quoted = bool(at) and state.anchors.get(at) is not None
            if not quoted and not (idx > 0):
                # no anchor drew a message, so the quote is the message
                # before this one - or there is nothing earlier at all
                hits.append(f"{where}: a /reply with nothing earlier to quote")
            continue
        if match := TARGET_PATTERN.match(stripped):
            at = match.group(1)
            if at in state.distrust:
                state.target = _UNKNOWN
            elif at in state.anchors:
                if state.anchors[at] is None:
                    hits.append(
                        f"{where}: a /target whose anchor {at!r} names no message"
                    )
                else:
                    state.target = state.anchors[at]
            elif at in part_anchors:
                # defined later in the walk: at this line it drew nothing
                hits.append(f"{where}: a /target whose anchor {at!r} names no message")
            # a name no variant carries is anchor_unknown's row
            continue
        if RECAP_PATTERN.match(stripped):
            # the session's saved thread samples from outside the walk
            state.nearest = _UNKNOWN
            state.target = _UNKNOWN
            state.read = _UNKNOWN
            continue
        if READ_PATTERN.match(stripped):
            if state.read is False:
                hits.append(f"{where}: a /read with nothing of yours on screen")
            continue
        if match := MESSAGE_UNSENT_PATTERN.match(stripped):
            name = match.group(0).split(" ", 1)[1]
            key = name.casefold()
            if key in state.indicators:
                hits.append(
                    f"{where}: a /message-unsent for {name!r} who is already typing"
                )
                continue
            state.maybe.discard(key)  # it draws either way now
            draft = bool(stripped[match.end() :].strip())
            _draw(state, ("unsent", name, draft), False)
            state.indicators[key] = (len(state.msgs) - 1, src_index, line_no)
            continue
        if match := MESSAGE_LINE_PATTERN.match(stripped):
            name = match.group(0).split(" ", 1)[1]
            key = name.casefold()
            text = stripped[match.end() :].strip()
            if key in state.indicators:
                # a send resolves its own indicator in place, wherever it
                # sits: the nearest pointer and a standing target stay put
                index = state.indicators.pop(key)[0]
                state.msgs[index] = ("sent", state.msgs[index][1], False)
                if key == mine:
                    state.read = True
            elif key in state.maybe:
                if not text:
                    continue  # it might have an indicator: unflagged
                state.maybe.discard(key)
                _draw(state, ("sent", name, False), key == mine)
            elif text:
                _draw(state, ("sent", name, False), key == mine)
            else:
                hits.append(f"{where}: a bare /message {name!r} with no draft to send")
            continue
        if match := ANCHOR_PATTERN.match(stripped):
            name = match.group(1)
            state.distrust.discard(name)
            if state.nearest == _UNKNOWN:
                state.anchors.pop(name, None)
                state.distrust.add(name)
            else:
                state.anchors[name] = state.nearest
            continue
        if IMAGE_PATTERN.search(stripped) and _span_leads(stripped):
            line_pov = POV_PATTERN.search(stripped)
            sender = (
                line_pov.group(1) if line_pov else (part.messagepov or part.pov or "")
            )
            _draw(
                state,
                ("sent", sender, False),
                bool(sender) and sender.casefold() == mine,
            )
            continue
        if (
            EDITED_PATTERN.search(stripped)
            and not EDITED_PATTERN.sub("", stripped).strip()
        ):
            _sent_event(state, where, hits, "an /edited")
            continue

    if top:
        # a draft may dangle - the scene cuts away mid-typing - but a
        # bare indicator outstanding at the end would never be sent
        for index, src_index, line_no in state.indicators.values():
            if index < len(state.msgs) and not state.msgs[index][2]:
                hits.append(
                    f"{_located(part, src_index, line_no)}: the typing indicator "
                    f"for {state.msgs[index][1]!r} has no draft and is never sent"
                )


def _iter_event_tokens(lines: list[list[dict]]) -> Iterator[dict]:
    """every /reply and /target token in a token line-list (design 4.39)

    descends through /if, alt and inline choice `then` blocks, the same
    sweep iter_anchor_tokens makes for /anchor
    """
    for line in lines:
        for token in line:
            if (
                token["t"] == "mk"
                and token.get("k") in {"reply", "target"}
                and token.get("at")
            ):
                yield token
            elif token["t"] == "if":
                yield from _iter_event_tokens(token["then"])
                yield from _iter_event_tokens(token["else"])
            elif token["t"] == "alt":
                for branch in token["branches"]:
                    yield from _iter_event_tokens(branch)
            elif token["t"] == "choices":
                for choice in token["choices"]:
                    if block := choice.get("then"):
                        yield from _iter_event_tokens(block)


def message_events(parts: dict[str, NodeIR]) -> list[str]:
    """every message event finds the message it acts on (design 4.39)

    One walk per variant over the source lines, keeping the chain of
    drawn bubbles beside the outstanding typing indicators and the
    standing /target; a name-keyed send resolves its own indicator
    wherever it sits, and an answer a branch split or /recap left
    unknown keeps later events unflagged until a fresh message lands.
    """
    hits: list[str] = []
    for path in parts.values():
        for part in path.variants:
            part_anchors = {token["v"] for token in iter_anchor_tokens(part.lines)}
            mine = (part.messagepov or part.pov or "").casefold()
            entries = [
                (index, line_no, raw) for index, (line_no, raw) in enumerate(part.src)
            ]
            before = len(hits)
            _walk_messages(
                entries, _MsgState(), part, hits, part_anchors, mine, top=True
            )
            for hit in hits[before:]:
                debug(hit)
    return hits


def storylet_pool(parts: dict[str, NodeIR]) -> list[VariantIR]:
    """pool entries must target nodes carrying a storylet: block (design 1.10)"""
    nodes = []
    for path in parts.values():
        for part in path.variants:
            bad = [
                target
                for target in part.storylets
                if target in parts and parts[target].storylet is None
            ]
            if bad:
                debug(
                    f"{part.pathname}: pools {', '.join(bad)} without a storylet block"
                )
                nodes.append(part)
    return nodes


def storylet_orphan(parts: dict[str, NodeIR]) -> list[VariantIR]:
    """storylet content no pool ever surfaces (design 1.10)"""
    pooled = {
        target
        for path in parts.values()
        for part in path.variants
        for target in part.storylets
    }
    nodes = []
    for path in parts.values():
        if path.storylet is None or path.id in pooled:
            continue
        for part in path.variants:
            debug(f"{part.pathname}: storylet is never pooled anywhere")
            nodes.append(part)
    return nodes
