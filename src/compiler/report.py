"""Reporting helpers shared by the pipeline and the check runner (design 4.1)."""

from __future__ import annotations

import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .ir import NodeIR, Suppression, VariantIR

# stage traces (design 3.3): a stage flag narrows the trace to that stage
# of the build, the -d family turns on every stage
STAGE_FLAGS = {"-lex": "lex", "-parse": "parse", "-check": "check"}
WIDE_FLAGS = {"-d", "-debug", "-DEBUG"}

# a check message that already names its own file and line, e.g. contrast
# and the include errors: story/gate.md:14: message
LOCATED = re.compile(r"^((?:[\w.-]+/)*[\w.-]+):(\d+): (.*)$", re.DOTALL)
# the origin chain a spliced line carries after its own file:line (1.8)
VIA_CHAIN = re.compile(r" \(via [^)]*\)")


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


def _locate(entry: Any, parts: dict[str, NodeIR]) -> tuple[str, int]:
    """the (file, line) a hit names: a variant, a located string, its node

    One resolution for every consumer - `--github`, `--diagnostics`,
    `--graph` badges and suppression matching all read the same answer.
    """
    if isinstance(entry, VariantIR):
        return str(entry.filepath), entry.line
    if match := LOCATED.match(VIA_CHAIN.sub("", str(entry))):
        return match.group(1), int(match.group(2))
    # plain node ids (or id: message) resolve through their node
    node = parts.get(str(entry).split(":", 1)[0].strip())
    return (str(node.filepath), node.line) if node else ("", 0)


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
        # never str() a VariantIR: its repr walks the whole variant, and
        # loop checks hand back hundreds of thousands of them
        if isinstance(entry, VariantIR):
            file, line = str(entry.filepath), entry.line
            message = f"{name}: {entry.pathname}"
            key = (file, entry.pathname)
        else:
            file, line = _locate(entry, parts)
            text = str(entry)
            if match := LOCATED.match(VIA_CHAIN.sub("", text)):
                message = f"{name}: {match.group(3)}"
                if via := VIA_CHAIN.search(text):
                    # the chain rides along in the message; file/line is the
                    # origin the chain names, so an editor opens the macro
                    message += f" {via.group(0).strip()}"
                key = (match.group(1), match.group(3))
            else:
                message = f"{name}: {text}"
                key = ("", text)
        if key in seen:
            continue
        seen.add(key)
        records.append(
            {
                "file": file,
                "line": line or None,
                "message": message,
                "severity": level,
                "check": name,
            }
        )
    return records


def apply_suppressions(
    check: str,
    value: list[Any],
    parts: dict[str, NodeIR],
    suppressions: list[Suppression],
) -> tuple[list[Any], set[int]]:
    """drop the hits a `// lint: ignore` covers; leftovers plus fired indexes (4.1)

    A comment at file:L silences the check on L and L+1 in that file: a
    node-level hit reports at the body's start, so a comment on the first
    body line covers it, and a line-level hit is covered by a comment on
    the line above. The check's own pass/fail counts what is left.
    """
    if not value or not suppressions:
        return value, set()
    fired: set[int] = set()
    kept: list[Any] = []
    for entry in _flatten(value):
        file, line = _locate(entry, parts)
        silenced = None
        if file:
            for index, suppression in enumerate(suppressions):
                if (
                    suppression.check == check
                    and suppression.file == file
                    and line in (suppression.line, suppression.line + 1)
                ):
                    silenced = index
                    break
        if silenced is None:
            kept.append(entry)
        else:
            fired.add(silenced)
    return kept, fired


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
