"""Seeded fuzz over the parser front door (design 4.12).

The contract: a failure may only leave through ValueError/TypeError - the
grammar errors subclass ValueError - never IndexError, KeyError, a
RecursionError, or a hang. SEED is fixed so every failure reproduces, and
the offending input prints with the assertion. Random text stands in for
random bytes: real files are read as strict utf-8, so undecodable bytes
become replacement characters before the parser ever sees them.
"""

from __future__ import annotations

import random
import signal
import string
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from compiler.conditions import parse_condition_str
from compiler.effects import parse_effect
from compiler.expand import expand_body
from compiler.frontmatter import parse_markdown
from compiler.lexer import iter_inline_choices, lex_body
from compiler.load import find_parts

SEED = 20261215
ROOT = Path(__file__).resolve().parent.parent
ALLOWED = (ValueError, TypeError)

# story-shaped fragments: what a real file carries, plus the punctuation
# the lexer has to survive in any position
VOCAB = [
    "---",
    "start: true",
    "end: true",
    "revisit: false",
    "title: A node",
    "next: missing_node",
    "if: gold > 3",
    "vars: {n: 1}",
    "sets: flag",
    "choices:",
    "- label: Go on",
    "  to: nowhere",
    "  chance: 40",
    "choices_from: _shared/menu",
    "choices_from: nowhere",
    "storylet: {when: seen, weight: 2}",
    "after: [{in: 1, effects: [gold +1]}]",
    "/if",
    "/else",
    "/endif",
    "/choices",
    "/endchoices",
    "/message You two words",
    "/bounce",
    "/set gold +1",
    "{{_macros/greet Ada}}",
    "{{missing_file}}",
    "{{fuzz}}",
    "{{",
    "}}",
    "// comment",
    "// lint: ignore prose_lint: fuzz",
    "{&first.|second.}",
    "{~one|two}",
    "{He nods.|She shrugs.}",
    "if gold > 3 and not seen",
    "gold +1",
    "- in: 1",
    "params: [name]",
    "",
    " ",
    "\t",
    "plain prose, no markers",
    "label: x",
    "to: y",
    "effects:",
    "- warmth +1",
    "lock: if seen",
    "once: true",
    "call: true",
    "return: true",
    "fallback: true",
]
CHARSET = string.printable + "éü🚀—«»"


class CaseTimeout(Exception):
    """a fuzz case that outlived its alarm - a hang, which fails the test"""


@contextmanager
def alarm(seconds: float = 5.0) -> Any:
    """five seconds per case; a hang is a contract violation, not a wait"""
    if not hasattr(signal, "setitimer"):
        yield
        return

    def fire(signum: int, frame: Any) -> None:
        raise CaseTimeout(f"case exceeded {seconds}s")

    old = signal.signal(signal.SIGALRM, fire)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)


def controlled(fn: Callable[..., Any], *args: Any, what: str, case: str) -> Any:
    """run fn; only ValueError/TypeError may escape, never anything else"""
    with alarm():
        try:
            return fn(*args)
        except ALLOWED:
            return None
        except Exception as e:
            raise AssertionError(
                f"{what} raised uncontrolled {type(e).__name__}: {e}\ncase: {case!r}"
            ) from e


def random_string(rng: random.Random) -> str:
    return "".join(rng.choice(CHARSET) for _ in range(rng.randint(0, 40)))


def random_document(rng: random.Random) -> str:
    lines = [
        rng.choice(VOCAB) if rng.random() < 0.6 else random_string(rng)
        for _ in range(rng.randint(1, 15))
    ]
    if rng.random() < 0.5:
        cut = rng.randint(0, len(lines))
        lines = ["---", *lines[:cut], "---", *lines]
    if rng.random() < 0.1:
        return rng.randbytes(rng.randint(0, 60)).decode("utf-8", "replace")
    return "\n".join(lines)


def front_door(text: str) -> bool:
    """parse_markdown -> expand_body -> lex_body, the path every file takes"""
    _, body = parse_markdown(text)
    body_lines = list(enumerate(body.splitlines(), 1))
    expanded, origins, vias, _ = expand_body(
        body_lines, Path("story/fuzz.md"), story_dir=Path("story")
    )
    lexed = lex_body(
        expanded, node_file=Path("story/fuzz.md"), origins=origins, vias=vias
    )
    list(iter_inline_choices(lexed.lines))
    return True


def mutate(rng: random.Random, text: str) -> str:
    lines = text.splitlines()
    for _ in range(rng.randint(1, 3)):
        if not lines:
            break
        op = rng.choice(("del", "dup", "insert", "swap", "trunc", "edit"))
        i = rng.randrange(len(lines))
        if op == "del":
            del lines[i]
        elif op == "dup":
            lines.insert(i, lines[i])
        elif op == "insert":
            lines.insert(i, rng.choice(VOCAB))
        elif op == "swap" and len(lines) > 1:
            j = rng.randrange(len(lines))
            lines[i], lines[j] = lines[j], lines[i]
        elif op == "trunc":
            lines = lines[:i]
        else:
            line = lines[i]
            if line:
                j = rng.randrange(len(line))
                lines[i] = line[: j + 1] + rng.choice(CHARSET) + line[j + 1 :]
    return "\n".join(lines) + "\n"


def test_random_documents_through_the_front_door() -> None:
    rng = random.Random(SEED)
    successes = 0
    for i in range(300):
        text = random_document(rng)
        if controlled(front_door, text, what="front door", case=f"#{i} {text!r}"):
            successes += 1
    assert successes, "every case failed to parse; the corpus is malformed"


EDGES = [
    "---",
    "---\nstart: true",
    "---\nnot: [valid\n---\nbody",
    "---\n- list\n---\nbody",
    "---\n42\n---\nbody",
    "/if\nno endif",
    "/choices\n- label: x",
    "{{",
    "{{}}",
    "{{fuzz}}",
    "{{_macros/loop}}",
    "{",
    "}",
    "{&",
    "{~",
    "/message",
    "\x00\x01\x02",
    "\U0001f680" * 100,
    "/if\n" * 100 + "/endif\n" * 100,
]


def test_edge_documents_stay_in_channel() -> None:
    for text in EDGES:
        controlled(front_door, text, what="front door", case=repr(text))


def test_random_effect_strings_stay_in_channel() -> None:
    assert isinstance(parse_effect("gold +1"), dict)  # sanity, not vacuous
    rng = random.Random(SEED + 1)
    for i in range(400):
        text = rng.choice(VOCAB) if rng.random() < 0.5 else random_string(rng)
        controlled(parse_effect, text, what="parse_effect", case=f"#{i} {text!r}")


def test_random_condition_strings_stay_in_channel() -> None:
    assert parse_condition_str("gold > 3")["op"] == "cmp"  # sanity
    rng = random.Random(SEED + 2)
    for i in range(400):
        text = rng.choice(VOCAB) if rng.random() < 0.5 else random_string(rng)
        controlled(
            parse_condition_str,
            text,
            what="parse_condition_str",
            case=f"#{i} {text!r}",
        )


def test_mutated_story_files_stay_in_channel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rng = random.Random(SEED + 3)
    sources = sorted((ROOT / "story").glob("*.md"))
    assert sources, "the fuzz needs real story files to mutate"
    story_dir = tmp_path / "story"
    story_dir.mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    target = story_dir / "fuzz.md"

    pristine = sources[0].read_text("utf-8")
    target.write_text(pristine, encoding="utf-8")
    find_parts()  # sanity: the unmutated file loads, so we test mutations

    for i in range(40):
        text = mutate(rng, sources[i % len(sources)].read_text("utf-8"))
        target.write_text(text, encoding="utf-8")
        controlled(
            find_parts,
            what="find_parts",
            case=f"mutation {i} seed {SEED + 3}: {text[:200]!r}",
        )
