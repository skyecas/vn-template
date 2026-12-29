"""Build-time expansion: {{includes}}/{{macros}} and // comments (design 1.8)."""

from __future__ import annotations

import re
import shlex
from pathlib import Path

from .frontmatter import body_start_line, parse_markdown

# ---------------------------------------------------------------------------
# includes and macros (design 1.8): {{path}} splices at build, // strips
# ---------------------------------------------------------------------------

INCLUDE_PATTERN = re.compile(r"^\{\{\s*([^\s}]+)(.*?)\}\}$")
MACRO_DEPTH_LIMIT = 16

# /message-typing is authoring sugar (design 4.39): one line expands to the
# unsent/send pair, optionally holding the send behind a /pause. No new
# semantics: the expanded lines lex and check exactly like the hand-written
# pair, so interleaving, dangling drafts and deletes keep their meanings
# through the explicit forms.
MESSAGE_TYPING_PATTERN = re.compile(
    r"^/message-typing\s+(?:(\d+(?:ms|s))\s+)?(\w+)\s+(.+)$", re.IGNORECASE
)


def expand_body(
    body_lines: list[tuple[int, str]],
    filepath: Path,
    *,
    story_dir: Path,
    stack: tuple[Path, ...] = (),
    depth: int = 0,
    via: tuple[Path, int] | None = None,
) -> tuple[
    list[tuple[int, str]],
    list[Path],
    list[tuple[Path, int] | None],
    list[tuple[str, str]],
]:
    """splice {{include/macro}} lines and drop // comments (design 1.6, 1.8)

    Returns (origin lines, one origin file per line, the call site that
    pulled each line in, expansion errors as (kind, message) pairs). A
    failed line stays literal so later checks still see text to report on;
    the error itself fails the build. `via` is the outermost `{{...}}` line
    for a spliced body, so a diagnostic can name both ends of the chain
    (design 1.8). `story_dir` roots every include/macro target (--story-dir).
    """
    out_lines: list[tuple[int, str]] = []
    out_origins: list[Path] = []
    out_vias: list[tuple[Path, int] | None] = []
    errors: list[tuple[str, str]] = []

    for line_no, raw in body_lines:
        if raw.strip().startswith("//"):
            continue  # comments never reach story.json (design 1.6)
        if typing := MESSAGE_TYPING_PATTERN.match(raw.strip()):
            indent = raw[: len(raw) - len(raw.lstrip())]
            delay, name, text = typing.group(1), typing.group(2), typing.group(3)
            expanded = [f"/message-unsent {name} {text}"]
            if delay:
                expanded.append(f"/pause {delay}")
            expanded.append(f"/message {name}")
            for line in expanded:
                out_lines.append((line_no, indent + line))
                out_origins.append(filepath)
                out_vias.append(via)
            continue
        match = INCLUDE_PATTERN.match(raw.strip())
        if not match:
            out_lines.append((line_no, raw))
            out_origins.append(filepath)
            out_vias.append(via)
            continue

        ref, args_text = match.group(1), match.group(2).strip()
        where = f"{filepath}:{line_no}"
        shown = raw.strip()
        target = story_dir / (ref if ref.endswith(".md") else f"{ref}.md")
        if not ref.startswith("_") or not target.is_file():
            errors.append(
                (
                    "include_missing",
                    f"{where}: {shown} is not an existing '_' file under {story_dir}/",
                )
            )
            out_lines.append((line_no, raw))
            out_origins.append(filepath)
            out_vias.append(via)
            continue
        if target in stack:
            errors.append(("macro_recursion", f"{where}: {shown} expands in a cycle"))
            out_lines.append((line_no, raw))
            out_origins.append(filepath)
            out_vias.append(via)
            continue
        if depth >= MACRO_DEPTH_LIMIT:
            errors.append(
                (
                    "macro_recursion",
                    f"{where}: {shown} nests past depth {MACRO_DEPTH_LIMIT}",
                )
            )
            out_lines.append((line_no, raw))
            out_origins.append(filepath)
            out_vias.append(via)
            continue

        try:
            inc_content = target.read_text("utf-8")
            metadata, inc_body = parse_markdown(inc_content)
        except (ValueError, OSError) as e:
            errors.append(("include_missing", f"{where}: {target}: {e}"))
            out_lines.append((line_no, raw))
            out_origins.append(filepath)
            out_vias.append(via)
            continue

        params = metadata.get("params") or []
        if not isinstance(params, list):
            params = [params]
        params = [str(param) for param in params]
        try:
            args = shlex.split(args_text) if args_text else []
        except ValueError as e:
            errors.append(("macro_params", f"{where}: {shown}: {e}"))
            args = []
        if len(args) != len(params):
            errors.append(
                (
                    "macro_params",
                    f"{where}: {shown} takes {len(params)} argument(s), got {len(args)}",
                )
            )

        # bind declared params, then expand whatever the body still points at
        text = inc_body
        for name, value in zip(params, args, strict=False):
            text = text.replace("{" + name + "}", value)
        # the outermost call site wins: a nested macro still points back at
        # the line in the part that pulled the whole chain in (1.8)
        inner, inner_origins, inner_vias, inner_errors = expand_body(
            list(enumerate(text.splitlines(), body_start_line(inc_content))),
            target,
            story_dir=story_dir,
            stack=stack + (target,),
            depth=depth + 1,
            via=via or (filepath, line_no),
        )
        out_lines += inner
        out_origins += inner_origins
        out_vias += inner_vias
        errors += inner_errors

    return out_lines, out_origins, out_vias, errors
