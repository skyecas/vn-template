"""Reporting helpers shared by the pipeline and the check runner (design 4.1)."""

from __future__ import annotations

import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .ir import NodeIR, VariantIR

# stage traces (design 3.3): a stage flag narrows the trace to that stage
# of the build, the -d family turns on every stage
STAGE_FLAGS = {"-lex": "lex", "-parse": "parse", "-check": "check"}
WIDE_FLAGS = {"-d", "-debug", "-DEBUG"}

# a check message that already names its own file and line, e.g. contrast
# and the include errors: story/gate.md:14: message
LOCATED = re.compile(r"^((?:[\w.-]+/)*[\w.-]+):(\d+): (.*)$", re.DOTALL)


def traces(stage: str, argv: list[str] | None = None) -> bool:
    """should `stage`'s trace lines print? (design 3.3)

    `--diagnostics` owns stdout for one JSON array, so no trace may mix in.
    """
    args = sys.argv if argv is None else argv
    if "--diagnostics" in args:
        return False
    return bool(WIDE_FLAGS.intersection(args)) or any(
        STAGE_FLAGS.get(arg) == stage for arg in args
    )


def debug(msg: str, stage: str = "check") -> None:
    if traces(stage):
        print(f" - [{stage}] {msg}")


# ---------------------------------------------------------------------------
# reporting: same output shape as the v1 generator
# ---------------------------------------------------------------------------


def pretty_print_paths(value: Any, indent: int = 0, limit: int = 8) -> None:
    """one indented detail line: the first `limit` names, then the count

    Checks return hits, and some return paths rather than parts - a loop
    check hands back whole cycles, so a single part can sit in thousands of
    them. The cap and the count both run over the distinct names a reader
    can act on (design 4.1), or the "more" claims more problems than the
    story has nodes.
    """
    hits = value if isinstance(value, list) else [value]
    names = sorted(
        {
            item.filepath.name if isinstance(item, VariantIR) else str(item)
            for item in _flatten(hits)
        }
    )
    extra = len(names) - limit
    line = ", ".join(names[:limit])
    if extra > 0:
        line += f", ... and {extra} more"
    print(" " * indent + f" - {line}")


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


def diagnostic_records(
    check: StoryCheck, value: list[Any], parts: dict[str, NodeIR]
) -> list[dict[str, Any]]:
    """one record per failing hit: file, line, message, severity, check (4.2)

    The single mapping from a check's hits to a located record; `--github`
    annotates from it and `--diagnostics` serialises it, so the two can
    never disagree about where a problem is.
    """
    level = "error" if check.required else "warning"
    name = check.function.__name__

    records: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for entry in _flatten(value):
        if isinstance(entry, VariantIR):
            where = (str(entry.filepath), entry.line)
            message = f"{name}: {entry.pathname}"
            key = (str(entry.filepath), entry.pathname)
        elif match := LOCATED.match(str(entry)):
            where = (match.group(1), int(match.group(2)))
            message = f"{name}: {match.group(3)}"
            key = (match.group(1), match.group(3))
        else:
            # plain node ids (or id: message) resolve through their node
            node = parts.get(str(entry).split(":", 1)[0].strip())
            where = (str(node.filepath), node.line) if node else ("", 0)
            message = f"{name}: {entry}"
            key = ("", str(entry))
        if key in seen:
            continue
        seen.add(key)
        records.append(
            {
                "file": where[0],
                "line": where[1] or None,
                "message": message,
                "severity": level,
                "check": name,
            }
        )
    return records


def annotate_github(
    check: StoryCheck, value: list[Any], parts: dict[str, NodeIR]
) -> None:
    """one ::error/::warning annotation per failing part or located line (4.2)"""
    level = "error" if check.required else "warning"
    for record in diagnostic_records(check, value, parts):
        where = f"file={record['file']},line={record['line']}" if record["file"] else ""
        head = f"::{level}" + (f" {where}" if where else "")
        print(f"{head}::{record['message']}".replace("\n", "%0A"))


def build_error_record(message: str) -> dict[str, Any]:
    """one `--diagnostics` record for a fatal build error (design 4.2)"""
    match = LOCATED.match(message)
    return {
        "file": match.group(1) if match else "",
        "line": int(match.group(2)) if match else None,
        "message": message,
        "severity": "error",
        "check": "build",
    }


@dataclass
class StoryCheck:
    function: Callable[[dict[str, NodeIR]], list[Any]]
    check_type: str
    required: bool = True
    raise_on_empty: bool = False
