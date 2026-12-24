"""Loader: story files -> IR (design 3.1)."""

from __future__ import annotations

import re
from copy import copy
from pathlib import Path
from typing import Any

from .conditions import parse_condition
from .effects import EffectError, parse_effect
from .emit import node_title
from .expand import expand_body
from .frontmatter import body_start_line, parse_markdown
from .ir import PRESENTATION_KEYS, ChoiceIR, NodeIR, Suppression, VariantIR
from .lexer import iter_inline_choices, lex_body
from .report import debug

# a lexer diagnostic carries its own line (`line 12: ...`); find_parts turns
# it into `story/x.md:12: ...` so every build error reads file:line: message
LINE_DIAGNOSTIC = re.compile(r"^line (\d+): (.*)$", re.DOTALL)

# `// lint: ignore <check>: <reason>` - a suppression, collected before the
# comment is stripped (design 4.1); reason is mandatory
LINT_IGNORE = re.compile(r"^//\s*lint:\s*ignore\s+(\w+)\s*:\s*(\S.*?)\s*$")

# every suppression the last find_parts() saw, node files and macros alike
SUPPRESSIONS: list[Suppression] = []

# the story root every load resolves under; `--story-dir` moves it (design 3.1)
STORY_DIR = Path("story")


def set_story_dir(directory: Path) -> None:
    """root every story read at `directory` instead of story/ (--story-dir)"""
    global STORY_DIR
    STORY_DIR = directory


def collect_suppressions(base: Path) -> None:
    """all `// lint: ignore` lines in the story tree, with their own file:line (4.1)"""
    SUPPRESSIONS.clear()
    for f in sorted(base.glob("**/*.md")):
        try:
            lines = f.read_text("utf-8").splitlines()
        except OSError:
            continue
        for line_no, raw in enumerate(lines, 1):
            if match := LINT_IGNORE.match(raw.strip()):
                SUPPRESSIONS.append(
                    Suppression(str(f), line_no, match.group(1), match.group(2))
                )


# frontmatter keys, per docs/design.md 1.2/1.3; keys outside these lists are
# the unknown_keys build error. P1/P2 features add theirs when they land.
NODE_KEYS = {
    "start",
    "end",
    "revisit",
    "title",
    "chapter",
    "sets",
    "clear",
    "vars",
    "threads",
    "next",
    "if",
    "pace",
    "colour",
    "effect",
    "pov",
    "message-pov",
    "message-title",
    "background",
    "weather",
    "image",
    "music",
    "atmosphere",
    "atmosphere-mood",
    "accent",
    "accent-mood",
    "bars",
    "after",
    "presentation",
    "transition",
    "choices",
    "choices_from",
    "storylets",
    "storylet",
    "push",
}
CHOICE_KEYS = {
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
    "timeout",
    "timeoutTo",
    "heading",
}


def push_origin(filepath: Path) -> str:
    """the push key's origin: the path under the story root minus .md (1.12)"""
    try:
        rel = filepath.relative_to(STORY_DIR)
    except ValueError:
        rel = Path(filepath.name)
    return str(rel.with_suffix("")).replace("\\", "/")


def parse_choices(
    raw: Any, filepath: Path, unknown: list[str], push: bool = False
) -> list[ChoiceIR]:
    """choices is a list of {label, to, if, lock, effects, once, chance, fallback, call, return, timeout, timeoutTo} entries or {heading} section headers (4.19)

    push=True marks the file's own choices as forward pushers (1.12): each
    gains its "<origin>#<i>" key and `once` defaults true.
    """
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise TypeError(
            "choices must be a list of '- label: ... / to: ...' entries, "
            "not a label: target mapping"
        )

    choices = []
    for i, entry in enumerate(raw):
        if not isinstance(entry, dict):
            raise TypeError(f"choice {i + 1} must be a mapping with label and to")

        # section header (4.19): only key allowed, no target, never clickable
        if "heading" in entry:
            if len(entry) != 1:
                raise ValueError(f"choice {i + 1} heading cannot carry other keys")
            header = entry["heading"]
            if not isinstance(header, str) or not header.strip():
                raise ValueError(f"choice {i + 1} heading must be a non-empty string")
            choices.append(
                ChoiceIR(label=header, target=None, file=filepath, heading=header)
            )
            continue

        label = entry.get("label")
        target = entry.get("to")
        call = bool(entry.get("call", False))
        returns = bool(entry.get("return", False))
        if not label:
            raise ValueError(f"choice {i + 1} needs a label")
        if call and returns:
            raise ValueError(f"choice {i + 1} cannot be both call and return")
        if call and not target:
            raise ValueError(f"choice {i + 1} call needs a to")
        if not target and not returns:
            raise ValueError(f"choice {i + 1} needs both a label and a to")
        for key in entry:
            if key not in CHOICE_KEYS:
                unknown.append(f"choice {i + 1} key {key!r}")

        effects_raw = entry.get("effects") or []
        if isinstance(effects_raw, str):
            effects_raw = [effects_raw]
        if not isinstance(effects_raw, list):
            raise TypeError(f"choice {i + 1} effects must be a list")
        effects = []
        for effect_text in effects_raw:
            if not isinstance(effect_text, str):
                raise TypeError(f"choice {i + 1} effect entries must be strings")
            try:
                effects.append(parse_effect(effect_text))
            except EffectError as e:
                raise ValueError(f"{filepath}: choice {i + 1} {e}") from e

        chance = entry.get("chance", 100)
        if (
            not isinstance(chance, int)
            or isinstance(chance, bool)
            or not 0 <= chance <= 100
        ):
            raise ValueError(f"choice {i + 1} chance must be an int 0-100")

        # locked-visible choices (design 4.4): the reason pairs with `if`
        lock = entry.get("lock")
        if lock is not None:
            if not isinstance(lock, str) or not lock.strip():
                raise ValueError(
                    f"choice {i + 1} lock must be a non-empty string reason"
                )
            if entry.get("if") is None:
                raise ValueError(f"choice {i + 1} lock needs if")

        # clocks (design 4.5): frontmatter choices only, one shape per choice
        timeout = entry.get("timeout")
        if timeout is not None:
            if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
                raise ValueError(f"choice {i + 1} timeout must be a number of seconds")
            if timeout <= 0:
                raise ValueError(f"choice {i + 1} timeout must be greater than 0")
            timeout = float(timeout)
        timeout_to = entry.get("timeoutTo")
        if timeout_to is not None and timeout is None:
            raise ValueError(f"choice {i + 1} timeoutTo needs timeout")
        if timeout_to is not None and (call or returns):
            raise ValueError(
                f"choice {i + 1} timeoutTo cannot combine with call or return"
            )
        if timeout_to is not None and entry.get("at"):
            raise ValueError(f"choice {i + 1} timeoutTo cannot combine with at")
        if timeout is not None and chance != 100:
            raise ValueError(f"choice {i + 1} timeout cannot combine with chance")

        choices.append(
            ChoiceIR(
                label=str(label),
                target=str(target) if target else None,
                file=filepath,
                cond=parse_condition(entry.get("if")),
                effects=effects,
                # a pushed choice is once-only unless the author says otherwise (1.12)
                once=bool(entry.get("once", True))
                if push
                else bool(entry.get("once", False)),
                chance=chance,
                fallback=bool(entry.get("fallback", False)),
                call=call,
                return_=returns,
                at=str(entry.get("at")) if entry.get("at") else None,
                lock=str(lock) if lock is not None else None,
                timeout=timeout,
                timeoutTo=str(timeout_to) if timeout_to else None,
                push=f"{push_origin(filepath)}#{i}" if push else None,
            )
        )

    labels = [choice.label for choice in choices]
    if len(labels) != len(set(labels)):
        raise ValueError("choices must have unique labels")

    return choices


def load_choices_from(
    ref: str,
    filepath: Path,
    unknown: list[str],
    seen: frozenset[str] = frozenset(),
) -> list[ChoiceIR]:
    """merge a shared file's frontmatter choices (design 1.8)"""
    if ref in seen:
        raise ValueError(f"{filepath}: choices_from cycle via {ref}")
    if not ref.startswith("_"):
        raise ValueError(
            f"{filepath}: choices_from must point at a '_' file, got {ref!r}"
        )
    target = STORY_DIR / f"{ref}.md"
    if not target.is_file():
        raise ValueError(f"{filepath}: choices_from file not found: {ref}")

    try:
        metadata, _body = parse_markdown(target.read_text("utf-8"))
    except ValueError as e:
        raise ValueError(f"{target}: {e}") from e
    if metadata.get("choices") is None:
        raise ValueError(f"{filepath}: choices_from file has no choices: {ref}")

    merged = parse_choices(metadata.get("choices"), target, unknown)
    chained = metadata.get("choices_from")
    if chained is not None:
        merged += load_choices_from(str(chained), target, unknown, seen | {ref})
    # every choice leaving this function is a copy: it rides along as a menu
    # entry and hides once its target has been read (design 1.8)
    for choice in merged:
        choice.menu = True
    return merged


STORYLET_KEYS = {"when", "weight", "label"}


def parse_storylet(raw: Any, unknown: list[str]) -> dict | None:
    """the storylet: block - how this node offers itself (design 1.10)"""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise TypeError("storylet must be a mapping with when/weight/label")
    for key in raw:
        if key not in STORYLET_KEYS:
            unknown.append(f"storylet key {key!r}")
    weight = raw.get("weight", 10)
    if not isinstance(weight, int) or isinstance(weight, bool):
        raise TypeError("storylet weight must be an integer")
    label = raw.get("label")
    if label is not None and not isinstance(label, str):
        raise ValueError("storylet label must be a string")
    return {
        "when": parse_condition(raw.get("when")),
        "weight": weight,
        "label": label,
    }


def parse_storylets(raw: Any) -> list[str]:
    """the storylets: pool on a node (design 1.10)"""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise TypeError("storylets must be a list of node ids")
    ids = []
    for i, entry in enumerate(raw):
        if not isinstance(entry, str) or not entry:
            raise ValueError(f"storylet {i + 1} must be a node id string")
        ids.append(entry)
    return ids


def expand_storylets(parts: dict[str, NodeIR]) -> None:
    """pools become generated choices, weight-sorted at the front (design 1.10)

    Compile-time so story.json, the renderer and the simulator only ever see
    ordinary choices: cond = the block's when, once = consumed after picking.
    """
    for node in parts.values():
        pool: list[str] = []
        for variant in node.variants:
            for target in variant.storylets:
                if target not in pool:
                    pool.append(target)
        if not pool:
            continue
        # a missing id stays ungenerated; invalid_links reports the pool entry
        known = [target for target in pool if target in parts]
        # stable sort: descending weight, ties keep pool order
        ordered = sorted(
            known,
            key=lambda target: (parts[target].storylet or {}).get("weight", 10),
            reverse=True,
        )
        debug(
            f"{node.id}: pulled {len(ordered)}/{len(pool)} storylets into its choices",
            "parse",
        )
        for variant in node.variants:
            generated = []
            for target in ordered:
                block = parts[target].storylet or {}
                label = block.get("label") or node_title(parts[target]) or target
                generated.append(
                    ChoiceIR(
                        label=label,
                        target=target,
                        file=variant.filepath,
                        line=variant.line,
                        cond=block.get("when"),
                        once=True,
                    )
                )
            labels = [choice.label for choice in variant.choices] + [
                entry["label"] for entry in iter_inline_choices(variant.lines)
            ]
            for choice in generated:
                if choice.label in labels:
                    raise ValueError(
                        f"{variant.filepath}: storylet label {choice.label!r} "
                        "duplicates an existing choice label"
                    )
                labels.append(choice.label)
            variant.choices = generated + variant.choices


def expand_pushes(
    parts: dict[str, NodeIR],
    node_origins: list[tuple[str | None, Path, list[ChoiceIR]]],
) -> None:
    """a push file's choices ride every node's list (design 1.12)

    Compile-time like storylets: each copy lands after the node's own
    choices and before the choices_from menu (full order: storylets,
    authored, pushed, menu), skipping the origin node - its copies are
    already there, marked - `end:` terminators and nodes falling through
    an unconditional `next:`. Every copy carries push: "<origin>#<i>";
    once already defaulted true at parse time.
    """
    origins = list(node_origins)
    # '_' shared files are not nodes: they were never parsed, so the
    # natural home for a push declares itself here
    base = STORY_DIR
    for f in sorted(base.glob("**/*.md")):
        rel = f.relative_to(base)
        if not any(name.startswith("_") for name in rel.parts):
            continue  # node files validated during find_parts
        try:
            metadata, _body = parse_markdown(f.read_text("utf-8"))
        except ValueError as e:
            raise ValueError(f"{f}: {e}") from e
        if metadata.get("push") is None:
            continue
        if not isinstance(metadata["push"], bool):
            raise TypeError(f"{f}: push must be a bool")
        if metadata.get("choices") is None:
            raise ValueError(f"{f}: push file has no choices")
        origins.append(
            (None, f, parse_choices(metadata.get("choices"), f, [], push=True))
        )
    if not origins:
        return

    # every label every node offers, before the copies land: a pushed label
    # colliding with any of them fails the build (the merge family's label
    # clash extended to pushes, 1.12)
    sites: dict[str, list[Path]] = {}

    def note(label: str, where: Path) -> None:
        sites.setdefault(label, []).append(where)

    for node in parts.values():
        for variant in node.variants:
            for choice in variant.choices:
                if not choice.heading:
                    note(choice.label, variant.filepath)
            for entry in iter_inline_choices(variant.lines):
                note(entry["label"], variant.filepath)
    for _skip, origin_file, choices in origins:
        for choice in choices:
            if not choice.heading:
                note(choice.label, origin_file)
    for _skip, origin_file, choices in origins:
        for choice in choices:
            if choice.heading:
                continue
            for where in sites[choice.label]:
                if where != origin_file:
                    raise ValueError(
                        f"{origin_file}: pushed label {choice.label!r} "
                        f"clashes with {where}"
                    )

    for skip_id, origin_file, choices in origins:
        riders = [choice for choice in choices if not choice.heading]
        if not riders:
            continue
        for node in parts.values():
            if skip_id is not None and node.id == skip_id:
                continue  # the origin node wears the marked originals
            if node.is_end:
                continue  # an ending never stops for choices (1.9)
            if node.next and not node.next_if:
                continue  # falls through unconditionally: no choice list
            for variant in node.variants:
                at = next(
                    (i for i, c in enumerate(variant.choices) if c.menu),
                    len(variant.choices),
                )
                for offset, choice in enumerate(riders):
                    variant.choices.insert(at + offset, copy(choice))
                debug(
                    f"{node.id}: pushed {len(riders)} choice(s) from {origin_file}",
                    "parse",
                )


def parse_front_effects(metadata: dict[str, Any], filepath: Path) -> list[dict]:
    """sets/clear/vars/threads/after frontmatter -> one effects list (1.2/1.5)"""
    effects: list[dict] = []

    raw_sets = metadata.get("sets") or []
    if isinstance(raw_sets, str):
        raw_sets = [raw_sets]
    if not isinstance(raw_sets, list) or not all(
        isinstance(flag, str) for flag in raw_sets
    ):
        raise ValueError(f"{filepath}: sets must be a name or list of names")
    for name in raw_sets:
        try:
            effects.append(parse_effect(name))
        except EffectError as e:
            raise ValueError(f"{filepath}: sets: {e}") from e

    raw_clear = metadata.get("clear") or []
    if isinstance(raw_clear, str):
        raw_clear = [raw_clear]
    if not isinstance(raw_clear, list) or not all(
        isinstance(flag, str) for flag in raw_clear
    ):
        raise ValueError(f"{filepath}: clear must be a name or list of names")
    for name in raw_clear:
        try:
            effects.append(parse_effect(f"clear {name}"))
        except EffectError as e:
            raise ValueError(f"{filepath}: clear: {e}") from e

    raw_vars = metadata.get("vars") or {}
    if not isinstance(raw_vars, dict) or not all(isinstance(k, str) for k in raw_vars):
        raise ValueError(f"{filepath}: vars must be a mapping of name: value")
    for vname, vvalue in raw_vars.items():
        if isinstance(vvalue, list):
            # a list assigns the opening items; atoms are strings, numbers
            # become their text (design 4.11)
            items: list[str] = []
            for item in vvalue:
                if isinstance(item, bool) or not isinstance(item, (str, int, float)):
                    raise TypeError(
                        f"{filepath}: vars.{vname} list items must be strings "
                        f"or numbers"
                    )
                items.append(str(item))
            effects.append({"op": "assign", "name": vname, "val": items})
            continue
        if isinstance(vvalue, bool) or not isinstance(vvalue, (int, float, str)):
            raise TypeError(
                f"{filepath}: vars.{vname} must be a number, a string, a list "
                f'or a "+n"/"-n" string'
            )
        if isinstance(vvalue, (int, float)):
            effects.append({"op": "assign", "name": vname, "val": vvalue})
        elif re.fullmatch(r"[+-]\s*\d+(?:\.\d+)?", vvalue.strip()):
            val = float(vvalue.replace(" ", ""))
            effects.append(
                {
                    "op": "add",
                    "name": vname,
                    "val": int(val) if val.is_integer() else val,
                }
            )
        elif re.fullmatch(r"%\s*[+-]\s*\d+(?:\.\d+)?", vvalue.strip()):
            # fairmath sugar over the effect grammar (design 4.10); the guard
            # matches what parse_effect accepts, so it cannot fail here
            effects.append(parse_effect(f"{vname} {vvalue}"))
        else:
            effects.append({"op": "assign", "name": vname, "val": vvalue})

    raw_threads = metadata.get("threads") or []
    if isinstance(raw_threads, str):
        raw_threads = [raw_threads]
    if not isinstance(raw_threads, list) or not all(
        isinstance(name, str) for name in raw_threads
    ):
        raise ValueError(f"{filepath}: threads must be a name or list of names")
    for name in raw_threads:
        if not re.fullmatch(r"[\w-]+", name):
            raise ValueError(f"{filepath}: threads: bad thread name {name!r}")
        effects.append({"op": "thread_open", "name": name})

    # delayed effects (design 4.15): queued when the node is entered, so the
    # effects carry their delay like any other `after` field; the shape is
    # this list's business, the numbers are delayed_effects'
    raw_after = metadata.get("after")
    if raw_after is not None:
        if not isinstance(raw_after, list):
            raise ValueError(
                f"{filepath}: after must be a list of '- in: N / effects: ...'"
            )
        for i, entry in enumerate(raw_after):
            if not isinstance(entry, dict):
                raise TypeError(
                    f"{filepath}: after entry {i + 1} must be a mapping"
                    " with in: and effects:"
                )
            if "in" not in entry:
                raise ValueError(f"{filepath}: after entry {i + 1} needs in: (turns)")
            raw_fx = entry.get("effects")
            if isinstance(raw_fx, str):
                raw_fx = [raw_fx]
            if not isinstance(raw_fx, list) or not raw_fx:
                raise ValueError(
                    f"{filepath}: after entry {i + 1} effects must be a non-empty list"
                )
            for effect_text in raw_fx:
                if not isinstance(effect_text, str):
                    raise TypeError(
                        f"{filepath}: after entry {i + 1} effect entries"
                        " must be strings"
                    )
                try:
                    effect = parse_effect(effect_text)
                except EffectError as e:
                    raise ValueError(f"{filepath}: after entry {i + 1} {e}") from e
                effects.append({**effect, "after": entry["in"]})
    return effects


def find_parts() -> dict[str, NodeIR]:
    collect_suppressions(STORY_DIR)
    parts: dict[str, NodeIR] = {}
    # every push origin found while loading: (node id to skip, file, the
    # file's own choices) - '_' shared files join from expand_pushes (1.12)
    push_origins: list[tuple[str | None, Path, list[ChoiceIR]]] = []
    base = STORY_DIR
    for f in base.glob("**/*.md"):
        rel = f.relative_to(base)
        if any(name.startswith("_") for name in rel.parts):
            continue  # shared macro/include files are not nodes (design 1.1)
        pathname = rel.parts[-2] if len(rel.parts) > 1 else f.stem

        try:
            content = f.read_text("utf-8")
            metadata, body = parse_markdown(content)
        except ValueError as e:
            raise ValueError(f"{f}: {e}") from e

        unknown = [f"node key {key!r}" for key in metadata if key not in NODE_KEYS]
        try:
            push = metadata.get("push")
            if push is not None and not isinstance(push, bool):
                raise TypeError("push must be a bool")
            if push and metadata.get("choices") is None:
                raise ValueError("push file has no choices")
            choices = parse_choices(
                metadata.get("choices"), f, unknown, push=bool(push)
            )
            # the file's own list before the merge: only it pushes (1.12)
            own = list(choices)
            if metadata.get("choices_from") is not None:
                choices += load_choices_from(str(metadata["choices_from"]), f, unknown)
                labels = [choice.label for choice in choices]
                if len(labels) != len(set(labels)):
                    raise ValueError(
                        "choices must have unique labels (incl. choices_from)"
                    )
            effects = parse_front_effects(metadata, f)
            storylet = parse_storylet(metadata.get("storylet"), unknown)
            storylets = parse_storylets(metadata.get("storylets"))
        except (ValueError, TypeError) as e:
            raise ValueError(f"{f}: {e}") from e
        if push:
            push_origins.append((pathname, f, own))

        body_lines = list(enumerate(body.splitlines(), body_start_line(content)))
        expanded, origins, vias, expand_errors = expand_body(
            body_lines, f, story_dir=STORY_DIR
        )
        try:
            lexed = lex_body(expanded, node_file=f, origins=origins, vias=vias)
        except (ValueError, TypeError) as e:
            message = str(e)
            if match := LINE_DIAGNOSTIC.match(message):
                message = f"{f}:{match.group(1)}: {match.group(2)}"
            elif not message.startswith(f"{STORY_DIR}/"):
                message = f"{f}: {message}"
            raise ValueError(message) from e
        unknown.extend(lexed.unknown or [])

        # labels stay unique across frontmatter, choices_from and every inline
        # block in the node (design 1.3)
        labels = [choice.label for choice in choices] + [
            entry["label"] for entry in iter_inline_choices(lexed.lines)
        ]
        if len(labels) != len(set(labels)):
            dupes = sorted({label for label in labels if labels.count(label) > 1})
            raise ValueError(
                f"{f}: choices must have unique labels (incl. inline): "
                + ", ".join(dupes)
            )

        variant = VariantIR(
            filepath=f,
            pathname=pathname,
            line=body_start_line(content),
            src=expanded,
            origins=origins,
            vias=vias,
            lines=lexed.lines,
            block_error=lexed.block_error,
            choices=choices,
            effects=effects,
            storylets=storylets,
            unknown_keys=unknown,
            expand_errors=expand_errors,
            revisit=bool(metadata.get("revisit", False)),
        )
        for key, attr in PRESENTATION_KEYS.items():
            setattr(variant, attr, metadata.get(key))

        node = parts.get(pathname)
        if node is None:
            node = NodeIR(id=pathname, filepath=f)
            parts[pathname] = node
        node.variants.append(variant)
        node.is_start = node.is_start or bool(metadata.get("start", False))
        node.is_end = node.is_end or bool(metadata.get("end", False))
        if node.title is None and metadata.get("title"):
            node.title = str(metadata["title"])
        if node.chapter is None and metadata.get("chapter"):
            node.chapter = str(metadata["chapter"])
        if node.next is None and metadata.get("next"):
            node.next = str(metadata["next"])
        if node.next_if is None and metadata.get("if") is not None:
            node.next_if = parse_condition(metadata.get("if"))
        # design 4.21: presentation is display only, but the value is closed -
        # a typo must fail the build, not silently render as book
        if metadata.get("presentation") is not None:
            presentation = metadata["presentation"]
            if presentation not in ("book", "textbox"):
                raise ValueError(
                    f"{f}: presentation must be 'book' or 'textbox', "
                    f"got {presentation!r}"
                )
            if node.presentation is None:
                node.presentation = presentation
        # design 4.29: transition is display only, but the value is closed -
        # a typo must fail the build, not silently draw the default entrance
        if metadata.get("transition") is not None:
            transition = metadata["transition"]
            if transition not in ("rise", "fade", "drop", "zoom", "none"):
                raise ValueError(
                    f"{f}: transition must be 'rise', 'fade', 'drop', 'zoom' "
                    f"or 'none', got {transition!r}"
                )
            if node.transition is None:
                node.transition = transition
        if storylet is not None and node.storylet is None:
            node.storylet = storylet  # first declaration wins across variants (1.10)
        debug(f"added {f.name} to {pathname}", "parse")

    expand_storylets(parts)
    expand_pushes(parts, push_origins)
    return parts
