"""Typed IR: every node carries (file, line) (design 3.2)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

# ---------------------------------------------------------------------------
# IR (design 3.2): every IR node carries (file, line)
# ---------------------------------------------------------------------------


class Suppression(NamedTuple):
    """one `// lint: ignore <check>: <reason>` (design 4.1)"""

    file: str
    line: int
    check: str
    reason: str


@dataclass
class ChoiceIR:
    label: str
    target: str | None
    file: Path
    line: int = 1
    cond: dict | None = None
    effects: list[dict] = field(default_factory=list)
    then: list[list[dict]] | None = None  # frontmatter thread body (1.3 ext)
    once: bool = False
    chance: int = 100
    fallback: bool = False
    call: bool = False
    return_: bool = False
    at: str | None = None  # anchor name to land at in the target (design 1.3)
    lock: str | None = None  # reason shown when `if` fails, choice stays visible (4.4)
    timeout: float | None = None  # seconds until this choice auto-fires (4.5)
    timeoutTo: str | None = None  # expiry target when it should not take the choice
    # section header instead of a choice (4.19): only key allowed on the
    # entry, label carries the header text so label rules still apply
    heading: str | None = None
    # copied in by choices_from: hides its target once visited, whatever the
    # target's revisit says - the shared menu is an index, not a story edge
    menu: bool = False
    # forward pushing (1.12): "<origin>#<i>" rides every copy of a choice
    # declared in a `push: true` file; consumption prefers this global key
    # over the per-node triple, so one pick hides the choice everywhere
    push: str | None = None


@dataclass
class VariantIR:
    """one story file; the unit every check reports on"""

    filepath: Path
    pathname: str
    line: int
    src: list[tuple[int, str]]  # expanded body lines, for the regex-based checks
    origins: list[Path] = field(default_factory=list)  # the file each line came from
    # the {{...}} line that pulled each line in, for the origin chain (1.8)
    vias: list[tuple[Path, int] | None] = field(default_factory=list)
    lines: list[list[dict]] = field(default_factory=list)  # lexed token lines
    block_error: str | None = None
    choices: list[ChoiceIR] = field(default_factory=list)
    effects: list[dict] = field(default_factory=list)
    storylets: list[str] = field(default_factory=list)  # pooled ids (1.10)
    unknown_keys: list[str] = field(default_factory=list)
    expand_errors: list[tuple[str, str]] = field(default_factory=list)
    revisit: bool = False  # opt-in loops only (design 1.2)
    pace: str | None = None
    colour: str | None = None
    effect: str | None = None
    pov: str | None = None
    messagepov: str | None = None
    messagetitle: str | None = None
    background: str | None = None
    weather: str | None = None
    image: str | None = None
    music: str | None = None
    atmosphere: str | None = None
    atmosphermood: str | float | None = None
    accent: str | None = None
    accentmood: str | float | None = None
    bars: bool | None = None
    history: str | None = None
    # origin-keyed variant: renders only when entered from one of these
    # nodes; None = default pool (design 1.12 extension, from:)
    from_nodes: list[str] | None = None

    @property
    def text(self) -> str:
        """the raw body, exactly what the old regex checks walked"""
        return "\n".join(text for _, text in self.src)


@dataclass
class NodeIR:
    id: str
    filepath: Path
    line: int = 1
    variants: list[VariantIR] = field(default_factory=list)
    is_start: bool = False
    is_end: bool = False
    title: str | None = None
    chapter: str | None = None
    next: str | None = None
    next_if: dict | None = None
    # book (default) or textbox: display only, never state (design 4.21)
    presentation: str | None = None
    # entrance style for the draw: rise/fade/drop/zoom/none (design 4.29)
    transition: str | None = None
    # how this node offers itself: {when, weight, label} or None (design 1.10)
    storylet: dict | None = None

    @property
    def revisit(self) -> bool:
        return all(variant.revisit for variant in self.variants)


# frontmatter key -> emitted variant attribute (v1 names kept for the renderer)
PRESENTATION_KEYS = {
    "pace": "pace",
    "colour": "colour",
    "effect": "effect",
    "pov": "pov",
    "message-pov": "messagepov",
    "message-title": "messagetitle",
    "background": "background",
    "weather": "weather",
    "image": "image",
    "music": "music",
    "atmosphere": "atmosphere",
    "atmosphere-mood": "atmosphermood",
    "accent": "accent",
    "accent-mood": "accentmood",
    "bars": "bars",
    "history": "history",
}

# scene dials whose falsy value is still a real setting (design 4.14):
# `atmosphere-mood: 0` and `bars: false` must reach the renderer
SCENE_KEYS = {"atmosphermood", "accentmood", "bars"}


def all_nodes(parts: dict[str, NodeIR]) -> list[VariantIR]:
    nodes = []
    for path in parts.values():
        nodes.extend(path.variants)
    return nodes
