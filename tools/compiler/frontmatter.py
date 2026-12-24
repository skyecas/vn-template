"""Frontmatter split: --- delimited yaml -> (metadata, body) (design 1.2)."""

from __future__ import annotations

import re
from typing import Any

from yaml import YAMLError, safe_load

# the opening frontmatter block, exactly as parse_markdown splits it
FRONTMATTER_HEAD = re.compile(r"---[ \t]*\n.*?\n---[ \t]*(?:\n|$)", re.DOTALL)


def body_start_line(content: str) -> int:
    """1-based file line of the body's first line (design 3.2)

    Mirrors parse_markdown: the split eats the frontmatter and the leading
    blank lines body.strip() would drop, so IR line numbers point at real
    file lines.
    """
    match = FRONTMATTER_HEAD.match(content.strip("\n"))
    if not match:
        return 1
    rest = content.strip("\n")[match.end() :]
    leading = len(rest) - len(rest.lstrip("\n"))
    return match.group(0).count("\n") + leading + 1


def parse_markdown(content: str) -> tuple[dict[str, Any], str]:
    content = content.strip()
    if not content.startswith("---"):
        return {}, content
    parts = content.split("---", 2)
    if len(parts) < 3:
        raise ValueError("unterminated frontmatter, missing the closing '---'")
    _, meta, body = parts
    try:
        loaded = safe_load(meta)
    except YAMLError as e:
        # meta keeps the file's line numbering (its first line is the blank
        # after the opening ---), so the mark points at the real line
        mark = getattr(e, "problem_mark", None)
        where = (
            f"line {mark.line + 1}, column {mark.column + 1}"
            if mark
            else "unknown line"
        )
        problem = getattr(e, "problem", None) or str(e)
        raise ValueError(f"frontmatter {where}: {problem}") from e
    if loaded is None:
        loaded = {}
    if not isinstance(loaded, dict):
        # the parsed value's shape is wrong, not the argument's type; every
        # layer above catches ValueError to name the file (design 1.1)
        raise ValueError(  # noqa: TRY004
            f"frontmatter must be a key table, not {type(loaded).__name__}"
        )
    return loaded, body.strip().replace("\\", "/")
