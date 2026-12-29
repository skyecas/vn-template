"""Token lexer: body lines -> token lines (design 1.6 / 2.1)."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from yaml import YAMLError, safe_load

from .conditions import CondError, parse_condition, parse_condition_str
from .effects import EffectError, parse_effect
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
    COLOUR_PATTERN,
    DAY_PATTERN,
    DELETE_PATTERN,
    EDIT_PATTERN,
    EDITED_PATTERN,
    EFFECT_LINE_PREFIXES,
    EFFECT_PATTERN,
    ELSE_PATTERN,
    ENDCHOICES_PATTERN,
    ENDIF_PATTERN,
    EXPR_PATTERN,
    FLASH_PATTERN,
    FLIP_PATTERN,
    HANDWRITING_PATTERN,
    HIDE_PATTERN,
    IF_PATTERN,
    IMAGE_PATTERN,
    INPUT_PATTERN,
    JOURNAL_PATTERN,
    LETTER_PATTERN,
    MESSAGE_DELETED_PATTERN,
    MESSAGE_LINE_PATTERN,
    MESSAGE_TITLE_PATTERN,
    MESSAGE_UNSENT_PATTERN,
    MOVE_PATTERN,
    NOTE_PATTERN,
    PACE_PATTERN,
    PAUSE_PATTERN,
    POV_PATTERN,
    READ_PATTERN,
    RECAP_PATTERN,
    REPLY_PATTERN,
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

# ---------------------------------------------------------------------------
# token lexer: body lines -> token lines (design 1.6 / 2.1)
# ---------------------------------------------------------------------------


@dataclass
class LexResult:
    lines: list[list[dict]]
    block_error: str | None = None
    unknown: list[str] | None = None  # inline choice keys outside CHOICE_KEYS
    block_count: int = 0  # /choices blocks lexed, threads included (design 1.3)


def _mk(kind: str, value: str) -> dict:
    return {"t": "mk", "k": kind, "v": value}


def _find_spans(
    text: str, pattern: re.Pattern[str], kind: str, group: int | None = None
) -> list[tuple[int, int, dict]]:
    spans = []
    for match in pattern.finditer(text):
        start, end = match.span()
        value = match.group(group) if group is not None else match.group(0).lstrip("/")
        spans.append((start, end, _mk(kind, value)))
    return spans


def lex_content(text: str) -> list[dict]:
    """split a line's text into lit / var / if / alt tokens (design 1.6)"""
    tokens: list[dict] = []
    scan = 0  # where the next construct is looked for
    emitted = 0  # text before this point has been emitted already
    while True:
        open_at = text.find("{", scan)
        if open_at == -1:
            break
        close_at = text.find("}", open_at + 1)
        if close_at == -1:
            break
        inner = text[open_at + 1 : close_at]
        parsed = _lex_brace(inner)
        if parsed is None:
            # not a construct we know: literal brace, keep scanning past it
            # (the text before it is still pending, design 1.6)
            scan = open_at + 1
            continue
        if text[emitted:open_at]:
            tokens.append({"t": "lit", "v": text[emitted:open_at]})
        tokens.append(parsed)
        emitted = scan = close_at + 1
    if text[emitted:]:
        tokens.append({"t": "lit", "v": text[emitted:]})
    return tokens


def _lex_brace(inner: str) -> dict | None:
    """{name} var, {cond: a|b} inline if, {a|b} seq, {&a|b} cycle, {~a|b} shuffle"""
    if not inner:
        return None
    if re.fullmatch(r"\w+", inner):
        return {"t": "var", "name": inner}
    if inner[0] in {"&", "~"}:
        mode = "cycle" if inner[0] == "&" else "shuffle"
        branches = inner[1:].split("|")
        if len(branches) < 2:
            return None
        return {
            "t": "alt",
            "mode": mode,
            "branches": [[lex_content(b)] for b in branches],
        }
    colon = inner.find(":")
    pipe = inner.find("|")
    if colon != -1 and pipe != -1 and colon < pipe:
        # inline if: colon before a pipe (design 1.6)
        head, tail = inner[:colon], inner[colon + 1 :]
        branches = tail.split("|")
        try:
            cond = parse_condition_str(head)
            if len(branches) > 2:
                cond = {
                    "op": "bad",
                    "raw": head,
                    "why": "inline if takes at most then|else",
                }
        except CondError as e:
            cond = {"op": "bad", "raw": head, "why": str(e)}
        then = [lex_content(branches[0])] if branches[0] else []
        els = [lex_content(branches[1])] if len(branches) > 1 and branches[1] else []
        return {"t": "if", "cond": cond, "then": then, "else": els}
    if "|" in inner:
        branches = inner.split("|")
        if len(branches) >= 2:
            return {
                "t": "alt",
                "mode": "seq",
                "branches": [[lex_content(b)] for b in branches],
            }
    return None


def _parse_reaction(line: str) -> dict:
    """`/react [<name>]<emoji>` -> the react token (design 4.39)

    One field is the emoji and the reactor defaults to the part's pov at
    runtime; two fields are a `[\\w-]+` reactor then the emoji. Anything
    else - a lone name, a name after the emoji, a third field - fails at
    lex with its line, the way a malformed effect does.
    """
    fields = line.split()[1:]
    if len(fields) == 1 and not re.fullmatch(r"[\w-]+", fields[0]):
        return {"t": "mk", "k": "react", "v": fields[0]}
    if len(fields) == 2 and re.fullmatch(r"[\w-]+", fields[0]):
        return {"t": "mk", "k": "react", "v": fields[1], "who": fields[0]}
    raise ValueError("a reaction is /react <emoji> or /react <name> <emoji>")


def lex_line(text: str) -> list[dict] | None:
    """one source line -> tokens; None for an empty line"""
    stripped = text.strip()
    if not stripped:
        return None

    # the choice-response echo (design 4.4): the whole line is the token,
    # anywhere else `[...]` stays literal text
    if stripped == "[...]":
        return [{"t": "echo"}]

    # exclusive line markers (design 1.6): the whole line is the marker
    if match := PAUSE_PATTERN.match(stripped):
        return [_mk("pause", match.group(0)[1:].split(" ", 1)[1])]
    if match := BACKGROUND_EFFECTS_PATTERN.match(stripped):
        body = match.group(0)[1:]
        return [
            _mk(
                "focus" if body.lower().startswith("focus") else "effectReset",
                body.split(" ", 1)[1],
            )
        ]
    if match := BACKGROUND_COLOUR_PATTERN.match(stripped):
        token = _mk("background", match.group(1))
        token["m"] = (match.group(2) or "fade").lower()  # design 4.13
        return [token]
    if match := WEATHER_PATTERN.match(stripped):
        return [_mk("weather", match.group(1))]
    if match := SFX_PATTERN.match(stripped):
        return [_mk("sfx", match.group(1))]
    if match := VOICE_PATTERN.match(stripped):
        # design 4.8: display state, the reader's current typewriter blip
        return [_mk("voice", match.group(1))]
    if match := AMBIENCE_PATTERN.match(stripped):
        # design 4.24: the sound bed that outlives the node it started in
        return [_mk("ambience", match.group(1))]
    if match := MESSAGE_TITLE_PATTERN.match(stripped):
        return [_mk("messageTitle", match.group(1))]
    # messaging lifecycle (design 4.39): a prose payload rides beside the mk
    # as literal tokens (the /note rule), and a malformed react or a missing
    # required field fails here at lex, the way a malformed effect does
    if match := DAY_PATTERN.match(stripped):
        payload = stripped[match.end() :].strip()
        if not payload:
            raise ValueError("a /day needs a label")
        return [{"t": "mk", "k": "day"}, *lex_content(payload)]
    if match := TIME_PATTERN.match(stripped):
        payload = stripped[match.end() :].strip()
        if not payload:
            raise ValueError("a /time needs a label")
        return [{"t": "mk", "k": "time"}, *lex_content(payload)]
    if match := EDIT_PATTERN.match(stripped):
        payload = stripped[match.end() :].strip()
        if not payload:
            raise ValueError("an /edit needs text")
        return [{"t": "mk", "k": "edit"}, *lex_content(payload)]
    if match := DELETE_PATTERN.match(stripped):
        return [
            {"t": "mk", "k": "delete"},
            *lex_content(stripped[match.end() :].strip()),
        ]
    if match := MESSAGE_DELETED_PATTERN.match(stripped):
        return [
            {"t": "mk", "k": "messageDeleted", "v": match.group(1)},
            *lex_content(stripped[match.end() :].strip()),
        ]
    if re.match(r"^/message-deleted\b", stripped, re.IGNORECASE):
        raise ValueError("a /message-deleted needs a name")
    if re.match(r"^/react\b", stripped, re.IGNORECASE):
        return [_parse_reaction(stripped)]
    if match := REPLY_PATTERN.match(stripped):
        token: dict = {"t": "mk", "k": "reply"}
        if match.group(1):
            token["at"] = match.group(1)
        return [token]
    if re.match(r"^/reply\b", stripped, re.IGNORECASE):
        raise ValueError("a /reply takes at most one anchor")
    if match := TARGET_PATTERN.match(stripped):
        return [{"t": "mk", "k": "target", "at": match.group(1)}]
    if re.match(r"^/target\b", stripped, re.IGNORECASE):
        raise ValueError("a /target needs an anchor")
    if match := RECAP_PATTERN.match(stripped):
        # the count always rides v, defaulted here so the schema can require it
        return [{"t": "mk", "k": "recap", "v": int(match.group(1) or 2)}]
    if re.match(r"^/recap\b", stripped, re.IGNORECASE):
        raise ValueError("a /recap takes a count")
    if READ_PATTERN.match(stripped):
        return [{"t": "mk", "k": "read"}]
    if re.match(r"^/read\b", stripped, re.IGNORECASE):
        raise ValueError("a /read takes no text")
    # letters, handwriting and the annotations (design 4.23 / 4.26): the
    # marker opens the block and the rest of the line lexes as the prose
    if match := LETTER_PATTERN.match(stripped):
        return [{"t": "mk", "k": "letter"}, *lex_content(match.group(1))]
    if match := HANDWRITING_PATTERN.match(stripped):
        return [{"t": "mk", "k": "handwriting"}, *lex_content(match.group(1))]
    if match := NOTE_PATTERN.match(stripped):
        return [{"t": "mk", "k": "note"}, *lex_content(match.group(1))]
    if match := ASIDE_PATTERN.match(stripped):
        return [{"t": "mk", "k": "aside"}, *lex_content(match.group(1))]
    if match := JOURNAL_PATTERN.match(stripped):
        return [{"t": "mk", "k": "journal"}, *lex_content(match.group(1))]
    if match := ANCHOR_PATTERN.match(stripped):
        # invisible landing point for a choice's `at` (design 1.3/1.6)
        return [_mk("anchor", match.group(1))]
    if match := INPUT_PATTERN.match(stripped):
        # inline text entry: its own token type, not a marker (design 4.6)
        return [{"t": "input", "var": match.group(1)}]
    if match := SHOW_PATTERN.match(stripped):
        # design 4.7: the build resolves the file, the runtime only draws it
        return [
            {
                "t": "mk",
                "k": "show",
                "v": match.group(1),
                "pos": match.group(2) or "center",
                "file": sprite_file(match.group(1)),
            }
        ]
    if match := EXPR_PATTERN.match(stripped):
        return [
            {
                "t": "mk",
                "k": "expr",
                "v": match.group(1),
                "file": sprite_file(match.group(1), match.group(2)),
            }
        ]
    if match := HIDE_PATTERN.match(stripped):
        return [_mk("hide", match.group(1))]
    if match := MOVE_PATTERN.match(stripped):
        # design 4.13: the entry style every later /show inherits
        return [_mk("move", (match.group(1) or "off").lower())]
    if match := FLIP_PATTERN.match(stripped):
        return [_mk("flip", match.group(1))]
    if match := SHAKE_PATTERN.match(stripped):
        # amplitude in px, null = the shakeScale default; JSON keeps it numeric
        value: float | None = float(match.group(1)) if match.group(1) else None
        return [{"t": "mk", "k": "shake", "v": value}]
    if match := FLASH_PATTERN.match(stripped):
        return [_mk("flash", match.group(1) or "white")]
    if match := ATMOSPHERE_PATTERN.match(stripped):
        # design 4.14: the lighting wash and the accent retint are display
        # state, and the mood terms are validated by scene_values
        return [_mk("atmosphere", match.group(1))]
    if match := ATMOSPHERE_MOOD_PATTERN.match(stripped):
        return [_mk("atmosphereMood", match.group(1).strip())]
    if match := ACCENT_PATTERN.match(stripped):
        return [_mk("accent", match.group(1))]
    if match := ACCENT_MOOD_PATTERN.match(stripped):
        return [_mk("accentMood", match.group(1).strip())]
    if match := BARS_PATTERN.match(stripped):
        return [_mk("bars", (match.group(1) or "on").lower())]

    # delayed effects (design 4.15): everything after the count can only be
    # an effect, so it takes the 1.5 grammar verbatim and a bad one fails at
    # lex time; the delay rides the effect and the runtime queues it instead
    if match := AFTER_PATTERN.match(stripped):
        delay = int(match.group(1))
        try:
            effect = parse_effect(match.group(2))
        except EffectError as e:
            raise ValueError(str(e)) from e
        return [{"t": "fx", **effect, "after": delay}]
    if match := AFTER_CLEAR_PATTERN.match(stripped):
        return [{"t": "fx", "op": "later_clear"}]

    # effect lines (design 1.6): /set, /clear and /roll run at entry
    for prefix in EFFECT_LINE_PREFIXES:
        if stripped.lower().startswith(prefix):
            if prefix == "/set ":
                body = stripped[len(prefix) :]
            else:
                body = f"{prefix[1:]}{stripped[len(prefix) :]}"
            try:
                effect = parse_effect(body)
            except EffectError as e:
                raise ValueError(str(e)) from e
            return [{"t": "fx", **effect}]

    # text lines: known markers anywhere (placement is the checks' business)
    spans: list[tuple[int, int, dict]] = []
    spans += _find_spans(stripped, COLOUR_PATTERN, "colour")
    spans += _find_spans(stripped, PACE_PATTERN, "pace")
    spans += _find_spans(stripped, EFFECT_PATTERN, "effect")
    spans += _find_spans(stripped, POV_PATTERN, "pov", group=1)
    spans += _find_spans(stripped, MESSAGE_UNSENT_PATTERN, "messageUnsent", group=0)
    spans += _find_spans(stripped, MESSAGE_LINE_PATTERN, "message", group=0)
    spans += _find_spans(stripped, IMAGE_PATTERN, "image", group=1)
    spans += _find_spans(stripped, EDITED_PATTERN, "edited")
    spans.sort(key=lambda span: span[0])

    # drop overlapping spans (later categories win only if they start later
    # and do not overlap an accepted span; the categories do not overlap)
    accepted: list[tuple[int, int, dict]] = []
    cursor = -1
    for span in spans:
        if span[0] >= cursor:
            accepted.append(span)
            cursor = span[1]

    tokens: list[dict] = []
    cursor = 0
    for start, end, token in accepted:
        if start > cursor:
            tokens += lex_content(stripped[cursor:start])
        # markers keep the shape the renderer expects (value minus leading /)
        if token["k"] in {"message", "messageUnsent"}:
            token["v"] = token["v"].split(" ", 1)[1]
        tokens.append(token)
        cursor = end
    if cursor < len(stripped):
        tokens += lex_content(stripped[cursor:])
    return tokens or None


# keys an inline choice may carry (design 1.3): the frontmatter set plus `at`
# and the inline-only `then` thread body
INLINE_CHOICE_KEYS = {
    "label",
    "to",
    "at",
    "if",
    "lock",
    "effects",
    "once",
    "chance",
    "fallback",
    "call",
    "return",
    "then",
}


def _parse_inline_choices(
    block_lines: list[tuple[int, str]],
    block_line: int,
    unknown: list[str],
    lex_thread: Callable[[str, int], list[list[dict]]],
) -> list[dict]:
    """YAML choice list between /choices and /endchoices -> emitted dicts

    Same grammar as frontmatter choices (design 1.3) but `to` may be omitted
    (continue flavor) and `then` lexes a thread body through `lex_thread`;
    every error names the /choices line it came from.
    """
    text = "\n".join(raw for _, raw in block_lines)
    try:
        loaded = safe_load(text)
    except YAMLError as e:
        raise ValueError(
            f"line {block_line}: /choices block is not valid YAML: {e}"
        ) from e
    if loaded is None:
        return []
    if not isinstance(loaded, list):
        raise TypeError(
            f"line {block_line}: /choices block must be a YAML list of "
            "'- label: ...' entries"
        )

    choices = []
    for i, entry in enumerate(loaded):
        if not isinstance(entry, dict):
            raise TypeError(f"line {block_line}: choice {i + 1} must be a mapping")
        label = entry.get("label")
        target = entry.get("to")
        at = entry.get("at")
        call = bool(entry.get("call", False))
        returns = bool(entry.get("return", False))
        if not label:
            raise ValueError(f"line {block_line}: choice {i + 1} needs a label")
        if call and returns:
            raise ValueError(
                f"line {block_line}: choice {i + 1} cannot be both call and return"
            )
        if call and not target:
            raise ValueError(f"line {block_line}: choice {i + 1} call needs a to")
        then_raw = entry.get("then")
        if then_raw is not None and (at or call or returns):
            # a plain `to` exit renders its thread, then the gather stops
            # and the transition enters the target; `at` (an anchor
            # landing), `call` (stack push) and `return` (stack pop)
            # still cannot know which thread ran (design 1.3, amended)
            raise ValueError(
                f"line {block_line}: choice {i + 1} `then` needs a plain "
                "continue or a plain `to` (no at, call or return)"
            )
        for key in entry:
            if key not in INLINE_CHOICE_KEYS:
                unknown.append(f"inline choice {i + 1} key {key!r}")

        effects_raw = entry.get("effects") or []
        if isinstance(effects_raw, str):
            effects_raw = [effects_raw]
        if not isinstance(effects_raw, list):
            raise TypeError(f"line {block_line}: choice {i + 1} effects must be a list")
        effects = []
        for effect_text in effects_raw:
            if not isinstance(effect_text, str):
                raise TypeError(
                    f"line {block_line}: choice {i + 1} effect entries must be strings"
                )
            try:
                effects.append(parse_effect(effect_text))
            except EffectError as e:
                raise ValueError(f"line {block_line}: choice {i + 1} {e}") from e

        chance = entry.get("chance", 100)
        if (
            not isinstance(chance, int)
            or isinstance(chance, bool)
            or not 0 <= chance <= 100
        ):
            raise ValueError(
                f"line {block_line}: choice {i + 1} chance must be an int 0-100"
            )

        # locked-visible choices (design 4.4): the reason pairs with `if`
        lock = entry.get("lock")
        if lock is not None:
            if not isinstance(lock, str) or not lock.strip():
                raise ValueError(
                    f"line {block_line}: choice {i + 1} lock must be a "
                    "non-empty string reason"
                )
            if entry.get("if") is None:
                raise ValueError(f"line {block_line}: choice {i + 1} lock needs if")

        choice = {
            "label": str(label),
            "to": str(target) if target else None,
            "once": bool(entry.get("once", False)),
            "chance": chance,
            "fallback": bool(entry.get("fallback", False)),
            "call": call,
            "return": returns,
        }
        cond = parse_condition(entry.get("if"))
        if cond:
            choice["if"] = cond
        if lock is not None:
            choice["lock"] = str(lock)
        if effects:
            choice["effects"] = effects
        if at:
            choice["at"] = str(at)
        if then_raw is not None:
            if isinstance(then_raw, list):
                then_text = "\n".join(str(item) for item in then_raw)
            elif isinstance(then_raw, str):
                then_text = then_raw
            else:
                raise TypeError(
                    f"line {block_line}: choice {i + 1} then must be text "
                    "or a list of lines"
                )
            for raw in then_text.splitlines():
                if ANCHOR_PATTERN.match(raw.strip()):
                    # the landing cannot know which thread ran (design 1.3)
                    raise ValueError(
                        f"line {block_line}: choice {i + 1} /anchor cannot "
                        "appear inside a then body"
                    )
            thread = lex_thread(then_text, block_line)
            if thread:
                choice["then"] = thread
        choices.append(choice)

    labels = [c["label"] for c in choices]
    if len(labels) != len(set(labels)):
        raise ValueError(f"line {block_line}: inline choices must have unique labels")
    return choices


def iter_inline_choices(lines: list[list[dict]]) -> Iterator[dict]:
    """every inline choice dict in a token line-list (design 1.3)

    descends through /if and alt branches, so a block behind a condition is
    still visible to the checks, and into `then` threads for nested blocks
    """
    for line in lines:
        for token in line:
            if token["t"] == "choices":
                yield from token["choices"]
                for choice in token["choices"]:
                    if choice.get("then"):
                        yield from iter_inline_choices(choice["then"])
            elif token["t"] == "if":
                yield from iter_inline_choices(token["then"])
                yield from iter_inline_choices(token["else"])
            elif token["t"] == "alt":
                for branch in token["branches"]:
                    yield from iter_inline_choices(branch)


def iter_anchor_tokens(lines: list[list[dict]]) -> Iterator[dict]:
    """every /anchor marker token in a token line-list (design 1.3/1.6)"""
    for line in lines:
        for token in line:
            if token["t"] == "mk" and token.get("k") == "anchor":
                yield token
            elif token["t"] == "if":
                yield from iter_anchor_tokens(token["then"])
                yield from iter_anchor_tokens(token["else"])
            elif token["t"] == "alt":
                for branch in token["branches"]:
                    yield from iter_anchor_tokens(branch)


def lex_body(
    body_lines: list[tuple[int, str]],
    node_file: Path | None = None,
    origins: list[Path] | None = None,
    block_count: int = 0,
    root: bool = True,
    vias: list[tuple[Path, int] | None] | None = None,
) -> LexResult:
    """whole body: /if blocks nest into if tokens, everything else in order

    line numbers are the origin lines of whichever file each line came from
    (design 1.8), so a bad line inside an include names that file and the
    `{{...}}` line that pulled it in; `block_count` carries the /choices
    numbering across `then` threads (1.3); `root` marks the part's own body,
    the one the `-lex` trace reports (3.3)
    """
    lines: list[list[dict]] = []
    stack: list[dict] = []
    error: str | None = None
    unknown: list[str] = []

    def current() -> list[list[dict]]:
        return (
            stack[-1]["else"]
            if stack and stack[-1]["seen_else"]
            else (stack[-1]["then"] if stack else lines)
        )

    def lex_thread(text: str, at_line: int) -> list[list[dict]]:
        """one choice's `then` body: same grammar, shared block counter (1.3)

        thread lines report the /choices line they hang on; structural errors
        fold into this body's block_error so they keep their check
        """
        nonlocal block_count, error
        thread = [(at_line, raw) for raw in text.splitlines()]
        result = lex_body(
            thread, node_file=node_file, block_count=block_count, root=False
        )
        block_count = result.block_count
        if result.block_error:
            error = error or f"line {at_line}: {result.block_error}"
        unknown.extend(result.unknown or [])
        return result.lines

    index = 0
    while index < len(body_lines):
        line_no, raw = body_lines[index]
        stripped = raw.strip()
        if match := IF_PATTERN.match(stripped):
            try:
                cond = parse_condition_str(match.group(1))
            except CondError as e:
                cond = {"op": "bad", "raw": match.group(1), "why": str(e)}
            stack.append(
                {
                    "cond": cond,
                    "then": [],
                    "else": [],
                    "seen_else": False,
                    "line": line_no,
                }
            )
            index += 1
            continue
        if ELSE_PATTERN.match(stripped):
            if not stack:
                error = error or f"/else on line {line_no} with no open /if"
            elif stack[-1]["seen_else"]:
                error = error or f"second /else on line {line_no}"
            else:
                stack[-1]["seen_else"] = True
            index += 1
            continue
        if ENDIF_PATTERN.match(stripped):
            if not stack:
                error = error or f"/endif on line {line_no} with no open /if"
            else:
                frame = stack.pop()
                token = {
                    "t": "if",
                    "cond": frame["cond"],
                    "then": frame["then"],
                    "else": frame["else"],
                }
                current().append([token])
            index += 1
            continue
        if CHOICES_PATTERN.match(stripped):
            # an inline choice block: the YAML between the markers is one token
            # at this text position (design 1.3); a `then` thread may nest its
            # own block, so the collection counts depth to its real close
            block: list[tuple[int, str]] = []
            cursor = index + 1
            closed = False
            depth = 0
            while cursor < len(body_lines):
                nested = body_lines[cursor][1].strip()
                if CHOICES_PATTERN.match(nested):
                    depth += 1
                elif ENDCHOICES_PATTERN.match(nested):
                    if depth == 0:
                        closed = True
                        break
                    depth -= 1
                block.append(body_lines[cursor])
                cursor += 1
            if not closed:
                error = error or (
                    f"/choices on line {line_no} is never closed with /endchoices"
                )
                index = len(body_lines)  # swallow the rest; block_error fails it
                continue
            # the block takes its position first, so a thread's nested blocks
            # number after it in source order (design 1.3)
            position = block_count
            block_count += 1
            choices = _parse_inline_choices(block, line_no, unknown, lex_thread)
            current().append([{"t": "choices", "b": position, "choices": choices}])
            index = cursor + 1
            continue
        try:
            tokens = lex_line(raw)
        except ValueError as e:
            origin = origins[index] if origins else None
            if node_file and origin and origin != node_file:
                # the line was spliced in from elsewhere: name the real file
                # and line, and the `{{...}}` line it arrived through (1.8)
                via = vias[index] if vias and index < len(vias) else None
                chain = f" (via {via[0]}:{via[1]})" if via else f" (via {node_file})"
                raise ValueError(f"{origin}:{line_no}{chain}: {e}") from e
            raise ValueError(f"line {line_no}: {e}") from e
        if tokens:
            current().append(tokens)
        index += 1

    while stack:
        error = error or "an /if is never closed with /endif"
        frame = stack.pop()
        token = {
            "t": "if",
            "cond": frame["cond"],
            "then": frame["then"],
            "else": frame["else"],
        }
        current().append([token])

    if root:
        token_count = sum(len(line) for line in lines)
        detail = f", {error}" if error else ""
        debug(
            f"{node_file or 'story'}: {len(lines)} lines, {token_count} tokens{detail}",
            "lex",
        )
    return LexResult(
        lines=lines,
        block_error=error,
        unknown=unknown,
        block_count=block_count,
    )
