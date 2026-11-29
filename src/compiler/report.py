"""Reporting helpers shared by the pipeline and the check runner (design 4.1)."""

from __future__ import annotations

import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .ir import NodeIR, VariantIR

DEBUG = {"-d", "-debug", "-DEBUG"}.intersection(sys.argv)

# a check message that already names its own file and line, e.g. contrast
# and the include errors: story/gate.md:14: message
LOCATED = re.compile(r"^((?:[\w.-]+/)*[\w.-]+):(\d+): (.*)$", re.DOTALL)


def debug(msg: str) -> None:
    if DEBUG:
        print(f" - {msg}")


# ---------------------------------------------------------------------------
# reporting: same output shape as the v1 generator
# ---------------------------------------------------------------------------


def pretty_print_paths(
    value: Any, indent: int = 0, separators: list[str] | None = None, limit: int = 8
):
    """
    Nicely prints VariantIR(s) or nested paths with custom separators per depth.
    """
    if separators is None:
        separators = [", ", "; ", " - "]

    def format_paths(val: Any, depth: int = 0) -> str:
        sep = separators[depth] if depth < len(separators) else separators[-1]

        if isinstance(val, VariantIR):
            return val.filepath.name
        elif isinstance(val, list):
            return sep.join(sorted({format_paths(v, depth + 1) for v in val}))
        else:
            return str(val)

    # a check can return hundreds of hits; printing them all produced a single
    # multi-thousand character line that was impossible to read
    extra = 0
    if isinstance(value, list) and len(value) > limit:
        extra = len(value) - limit
        value = value[:limit]

    formatted = format_paths(value)
    if extra:
        formatted += f", ... and {extra} more"
    print(" " * indent + f" - {formatted}")


def success(text: str) -> None:
    print(f"✅ {text}")


def warning(text: str) -> None:
    print(f"⚠️  {text}")


def failure(text: str) -> None:
    print(f"❌ {text}")


def _flatten(value: list) -> list:
    """checks return flat lists of parts or nested lists of loop paths"""
    flat: list = []
    for entry in value:
        flat.extend(_flatten(entry) if isinstance(entry, list) else [entry])
    return flat


def annotate_github(
    check: StoryCheck, value: list[Any], parts: dict[str, NodeIR]
) -> None:
    """one ::error/::warning annotation per failing part (design 4.2)"""
    level = "error" if check.required else "warning"
    name = check.function.__name__

    seen: set[tuple[str, str]] = set()
    for entry in _flatten(value):
        if isinstance(entry, VariantIR):
            where = f"file={entry.filepath},line={entry.line}"
            message = f"{name}: {entry.pathname}"
            key = (str(entry.filepath), entry.pathname)
        elif match := LOCATED.match(str(entry)):
            where = f"file={match.group(1)},line={match.group(2)}"
            message = f"{name}: {match.group(3)}"
            key = (match.group(1), match.group(3))
        else:
            # plain node ids (or id: message) resolve through their node
            node = parts.get(str(entry).split(":", 1)[0].strip())
            where = f"file={node.filepath},line={node.line}" if node else ""
            message = f"{name}: {entry}"
            key = ("", str(entry))
        if key in seen:
            continue
        seen.add(key)
        head = f"::{level}" + (f" {where}" if where else "")
        print(f"{head}::{message}".replace("\n", "%0A"))


@dataclass
class StoryCheck:
    function: Callable[[dict[str, NodeIR]], list[Any]]
    check_type: str
    required: bool = True
    raise_on_empty: bool = False
