"""v2 compiler: story/*.md -> IR -> validated story.json (version 2).

Thin entry: argv, the check registry, and the runner. The pipeline itself
lives in tools/compiler/, one module per docs/design.md section.
"""

from __future__ import annotations

import sys
from base64 import b64encode
from json import dumps, loads
from pathlib import Path
from urllib.parse import quote

from yaml import dump as yaml_dump
from yaml import safe_load

from compiler.checks import (
    abnormal_paths,
    alternative_chapters,
    anchor_duplicate,
    anchor_unknown,
    background_effect_markers,
    background_markers,
    background_metadata,
    chance_only_exit,
    colour_markers,
    colour_metadata,
    condition_syntax,
    conditional_blocks,
    continuing_ends,
    contrast,
    count_range,
    dead_ends,
    delayed_effects,
    duplicate_choices,
    duplicate_nodes,
    duplicate_timeout,
    effect_markers,
    effect_metadata,
    empty_nodes,
    ending_nodes,
    escapable_looping_nodes,
    expression,
    fair_bounds,
    fair_mixed,
    fully_conditional,
    include_missing,
    inescapable_looping_nodes,
    invalid_links,
    juice_config,
    line_effect_divergence,
    list_types,
    macro_params,
    macro_recursion,
    message_events,
    message_markers,
    message_metadata,
    message_title_markers,
    message_title_metadata,
    missing_ambience,
    missing_images,
    missing_music,
    missing_sfx,
    missing_sprites,
    missing_voice,
    noncontinuing_variants,
    orphan_return,
    pace_markers,
    pace_metadata,
    pause_markers,
    pov_markers,
    pov_metadata,
    prose_lint,
    revisit_variants,
    satisfiability,
    scene_values,
    set_but_never_read,
    sfx_markers,
    single_choice,
    start_end_nodes,
    starting_nodes,
    storylet_orphan,
    storylet_pool,
    tunnel_no_end,
    unknown_keys,
    unknown_markers,
    unknown_names,
    unlock_unknown,
    unlocked_unknown,
    unreachable_nodes,
    var_types,
    weather_markers,
    weather_metadata,
)
from compiler.emit import generate_json
from compiler.ir import all_nodes
from compiler.load import SUPPRESSIONS, find_parts, set_story_dir
from compiler.report import (
    STAGE_FLAGS,
    WIDE_FLAGS,
    StoryCheck,
    annotate_github,
    apply_suppressions,
    build_error_record,
    debug,
    diagnostic_records,
    failure,
    pretty_print_paths,
    success,
    warning,
)
from compiler.tools import (
    diff_stories,
    run_watch,
    write_graph_html,
    write_graphs,
    write_report,
)
from compiler.translate import (
    build_i18n,
    collect_messages,
    report_translations,
    translation_errors,
    write_pot,
)


def _parse_assignments(text: str) -> dict[str, object]:
    """`gold=5,seen=true,who=Ash` -> vars for --preview's state blob (4.2)"""
    vars: dict[str, object] = {}
    for pair in text.split(","):
        name, sep, raw = pair.partition("=")
        name, value = name.strip(), raw.strip()
        if not sep or not name:
            raise ValueError(f"bad assignment {pair!r} (want name=value)")
        if value in ("true", "false"):
            vars[name] = value == "true"
        else:
            try:
                vars[name] = int(value)
            except ValueError:
                try:
                    vars[name] = float(value)
                except ValueError:
                    vars[name] = value
    return vars


# --help and unknown flags (design 3.3): one sequential pass over argv so a
# typo fails before the build instead of silently building without its flag
USAGE = """usage: python3 tools/generate_story.py [flags]

build:
  (none)                check story/ and write site/story.json
  --story-dir DIR       read story markdown from DIR instead of story/
  --strict              warnings fail the build too
  --github              ::error/::warning annotations for CI
  --diagnostics         one JSON array of hits for editors
  --translations        write site/translations/messages.pot
  --check-translations  per-language report over site/translations/*.po

analysis:
  --sim N               seeded random walks over the story
  --report              write site/report.html (runs a 200-walk sim)
  --dot                 write site/story.dot and site/story.mmd
  --graph               interactive story graph (site/graph.html)
  --diff PATH           report changes since an older story.json
  --preview NODE [k=v]  print a deep link that boots at NODE
  --watch [PORT]        rebuild + live-reload dev server (default 8000)

trace:
  -lex -parse -check    narrow the trace to one build stage
  -d -debug -DEBUG      wide trace
"""

_BOOL_FLAGS = {
    "--github",
    "--dot",
    "--graph",
    "--report",
    "--translations",
    "--check-translations",
    "--strict",
    "--diagnostics",
}


def _bad_token(argv: list[str]) -> str | None:
    """the first token argv cannot parse, or None when it parses clean

    Sequential, because a value flag's argument is not a flag: the walk
    consumes values as it goes, so `--sim 200 --strict` reads clean while
    `--reprot` and a bare stray word both fail fast. A value that starts
    with `-` is left for the flag's own handler, which reports the missing
    value with its own message.
    """
    index = 0
    while index < len(argv):
        arg = argv[index]
        index += 1
        if arg in _BOOL_FLAGS or arg in STAGE_FLAGS or arg in WIDE_FLAGS:
            continue
        if arg in ("--sim", "--diff", "--preview", "--story-dir"):
            if index < len(argv) and not argv[index].startswith("-"):
                index += 1
            if (
                arg == "--preview"
                and index < len(argv)
                and not argv[index].startswith("-")
            ):
                index += 1  # optional k=v assignments
            continue
        if arg == "--watch":
            if index < len(argv) and argv[index].isdigit():
                index += 1  # optional port
            continue
        if arg.startswith("-"):
            return f"unknown flag: {arg}"
        return f"unexpected argument: {arg}"
    return None


def _merge_config(base: dict, overlay: dict) -> dict:
    """deep-merge a story overlay over the repo config: dicts merge
    key-wise (so a story can add mood emotions or relationship statuses
    without restating the rest), everything else replaces, and an
    explicit null deletes the base key (dropping demo leftovers)."""
    merged = dict(base)
    for key, value in overlay.items():
        if value is None:
            merged.pop(key, None)
        elif isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge_config(merged[key], value)
        else:
            merged[key] = value
    return merged


def write_merged_config(story_dir: Path) -> None:
    """emit the effective config beside story.json: repo config.yaml
    deep-merged with <story-dir>/config.yaml when the story carries an
    overlay. The browser reads site/config.yaml first, so stories get
    their vocabulary (custom moods/statuses/gates) without forking the
    shared config. Always emitted (base alone when no overlay) so a
    stale overlay from another story's build can never leak in."""
    base = safe_load(Path("config.yaml").read_text()) or {}
    overlay_path = story_dir / "config.yaml"
    if overlay_path.is_file():
        overlay = safe_load(overlay_path.read_text()) or {}
        base = _merge_config(base, overlay)
    Path("site/config.yaml").write_text(yaml_dump(base, allow_unicode=True))


def main() -> int:
    if "--help" in sys.argv or "-h" in sys.argv:
        print(USAGE)
        return 0
    if bad := _bad_token(sys.argv[1:]):
        failure(bad)
        print("run with --help for the flag list")
        return 1
    # the story root every load resolves under (design 3.1); set before any
    # read, and before --watch returns into its serve loop
    story_dir = Path("story")
    if "--story-dir" in sys.argv:
        position = sys.argv.index("--story-dir")
        after = sys.argv[position + 1] if position + 1 < len(sys.argv) else ""
        if not after or after.startswith("-"):
            failure("--story-dir needs a directory, e.g. --story-dir chapters")
            return 1
        story_dir = Path(after)
        if not story_dir.is_dir():
            failure(f"--story-dir: no such directory: {story_dir}")
            return 1
        set_story_dir(story_dir)
    sim_walks = 0
    github = "--github" in sys.argv
    dot = "--dot" in sys.argv
    graph = "--graph" in sys.argv
    report = "--report" in sys.argv
    translations = "--translations" in sys.argv
    check_translations = "--check-translations" in sys.argv
    strict = "--strict" in sys.argv
    diagnostics = "--diagnostics" in sys.argv
    preview_node: str | None = None
    preview_vars: dict[str, object] = {}
    if "--preview" in sys.argv:
        position = sys.argv.index("--preview")
        after = sys.argv[position + 1] if position + 1 < len(sys.argv) else ""
        if not after or after.startswith("--"):
            failure("--preview needs a node id, e.g. --preview menu")
            return 1
        preview_node = after
        seed = sys.argv[position + 2] if position + 2 < len(sys.argv) else ""
        if seed and not seed.startswith("--"):
            try:
                preview_vars = _parse_assignments(seed)
            except ValueError as e:
                failure(f"--preview {e}")
                return 1
    if "--watch" in sys.argv:
        # the watcher owns the build: it runs this same argv minus --watch
        # as a subprocess, so a failing build still serves with an overlay
        position = sys.argv.index("--watch")
        after = sys.argv[position + 1] if position + 1 < len(sys.argv) else ""
        rest = list(sys.argv[1:position])
        if after.isdigit():
            run_watch(
                int(after),
                [sys.executable, sys.argv[0], *rest, *sys.argv[position + 2 :]],
                story_dir,
            )
            return 0
        run_watch(
            8000,
            [sys.executable, sys.argv[0], *rest, *sys.argv[position + 1 :]],
            story_dir,
        )
        return 0
    if "--sim" in sys.argv:
        position = sys.argv.index("--sim")
        try:
            sim_walks = int(sys.argv[position + 1])
        except (IndexError, ValueError):
            failure("--sim needs a walk count, e.g. --sim 200")
            return 1
        if sim_walks < 1:
            failure("--sim needs a walk count of at least 1")
            return 1
    # the baseline is loaded before the build so a bad path fails fast (4.2)
    diff_pair: tuple[dict, str] | None = None
    if "--diff" in sys.argv:
        position = sys.argv.index("--diff")
        if position + 1 >= len(sys.argv):
            failure("--diff needs a path to an older story.json")
            return 1
        diff_path = Path(sys.argv[position + 1])
        try:
            old_story = loads(diff_path.read_text())
        except OSError as e:
            failure(f"--diff could not read {diff_path}: {e}")
            return 1
        except ValueError as e:
            failure(f"--diff {diff_path} is not valid JSON: {e}")
            return 1
        if not isinstance(old_story, dict) or old_story.get("version") != 2:
            failure(f"--diff {diff_path} is not a v2 story.json")
            return 1
        diff_pair = (old_story, str(diff_path))

    if not diagnostics:
        print("Searching for story parts")
    try:
        parts = find_parts()
    except ValueError as e:
        if diagnostics:
            print(dumps([build_error_record(str(e))]))
        else:
            failure(str(e))
        return 1

    if not parts:
        message = "Could not locate any story parts"
        if diagnostics:
            print(dumps([build_error_record(message)]))
        else:
            failure(message)
        return 1
    elif not diagnostics:
        print(
            f"Story contains {len(parts)} distinct parts with "
            f"{len(all_nodes(parts))} total variations"
        )

    if preview_node is not None and preview_node not in parts:
        failure(f"--preview: no node named {preview_node!r}")
        return 1

    if not diagnostics:
        print("Validating story pathways\n")

    # the extract every build needs for story.json.i18n; a line too clever to
    # translate fails here, before any check runs (design 4.9)
    try:
        messages = collect_messages(parts)
    except ValueError as e:
        if diagnostics:
            print(dumps([build_error_record(str(e))]))
        else:
            failure(str(e))
        return 1

    if translations and not diagnostics:
        print(f"Wrote {write_pot(messages)} ({len(messages)} messages)\n")

    translation_rc = 0
    if check_translations and not diagnostics:
        translation_rc = report_translations(parts)

    checks = [
        StoryCheck(starting_nodes, "at least one starting part", raise_on_empty=True),
        StoryCheck(ending_nodes, "at least one ending part", raise_on_empty=True),
        StoryCheck(start_end_nodes, "parts that are both start and end points"),
        StoryCheck(empty_nodes, "parts without text"),
        StoryCheck(duplicate_nodes, "parts with duplicate text"),
        StoryCheck(invalid_links, "parts with missing or invalid links", False),
        StoryCheck(dead_ends, "parts with no choices"),
        StoryCheck(fully_conditional, "parts where every choice needs a flag", False),
        StoryCheck(unknown_names, "parts reading a name nothing sets", False),
        StoryCheck(set_but_never_read, "parts setting a name nothing reads", False),
        StoryCheck(
            line_effect_divergence,
            "parts where a later line effect can flip an /if",
            False,
        ),
        StoryCheck(satisfiability, "parts with never-true conditions"),
        StoryCheck(
            chance_only_exit, "parts whose only visible exit rolls chance", False
        ),
        StoryCheck(condition_syntax, "parts with unparseable conditions"),
        StoryCheck(conditional_blocks, "parts with unbalanced /if blocks"),
        StoryCheck(continuing_ends, "ending parts with choices or next"),
        StoryCheck(noncontinuing_variants, "parts with choices on only some variants"),
        StoryCheck(revisit_variants, "parts are revisitable while others aren't"),
        StoryCheck(single_choice, "parts with a single choice", False),
        StoryCheck(duplicate_choices, "parts with duplicate choice paths", False),
        StoryCheck(duplicate_timeout, "parts with more than one timed choice"),
        StoryCheck(unreachable_nodes, "parts that cannot be reached"),
        StoryCheck(
            alternative_chapters,
            "parts whose suffixed alternative has no shared fork",
            False,
        ),
        StoryCheck(escapable_looping_nodes, "parts with looping choices", False),
        StoryCheck(
            inescapable_looping_nodes, "parts with inescapable looping choices", True
        ),
        StoryCheck(abnormal_paths, "parts with very short comparable paths", False),
        StoryCheck(unknown_markers, "parts with unknown markers applied", True),
        StoryCheck(colour_metadata, "parts with valid colour options", True),
        StoryCheck(colour_markers, "parts with valid colour markers", True),
        StoryCheck(contrast, "parts with colour pairs below WCAG AA", False),
        StoryCheck(pace_metadata, "parts with valid pace options", True),
        StoryCheck(pace_markers, "parts with valid pace markers", True),
        StoryCheck(effect_metadata, "parts with valid effect options", True),
        StoryCheck(effect_markers, "parts with valid effect markers", True),
        StoryCheck(unlock_unknown, "parts granting undeclared ids", True),
        StoryCheck(unlocked_unknown, "conditions reading undeclared unlock ids", True),
        StoryCheck(anchor_unknown, "parts anchoring at a missing target anchor", True),
        StoryCheck(anchor_duplicate, "parts with a duplicate /anchor name", True),
        StoryCheck(pov_metadata, "parts with valid pov options", True),
        StoryCheck(pov_markers, "parts with valid pov markers", True),
        StoryCheck(message_metadata, "parts with valid message-pov options", True),
        StoryCheck(message_markers, "parts with valid message markers", True),
        StoryCheck(
            message_title_metadata, "parts with valid message-title options", True
        ),
        StoryCheck(
            message_title_markers, "parts with valid message title markers", True
        ),
        StoryCheck(message_events, "message events out of order", True),
        StoryCheck(weather_metadata, "parts with valid weather options", True),
        StoryCheck(weather_markers, "parts with valid weather markers", True),
        StoryCheck(background_metadata, "parts with valid background options", True),
        StoryCheck(background_markers, "parts with valid background markers", True),
        StoryCheck(pause_markers, "parts with valid pause markers", True),
        StoryCheck(
            background_effect_markers,
            "parts with valid background effect markers",
            True,
        ),
        StoryCheck(sfx_markers, "parts with valid sfx markers", True),
        StoryCheck(missing_sfx, "parts referencing a missing sound file", True),
        StoryCheck(missing_images, "parts referencing a missing image", True),
        StoryCheck(missing_music, "parts referencing a missing music track", True),
        StoryCheck(missing_sprites, "parts referencing a missing sprite", True),
        StoryCheck(missing_voice, "parts referencing a missing voice file", True),
        StoryCheck(missing_ambience, "parts referencing a missing ambience file", True),
        StoryCheck(unknown_keys, "parts with unknown frontmatter keys"),
        StoryCheck(count_range, "parts with count groups out of range"),
        StoryCheck(include_missing, "parts including a missing or non-'_' file"),
        StoryCheck(macro_params, "parts calling a macro with the wrong arguments"),
        StoryCheck(macro_recursion, "parts with a macro cycle or deep nesting"),
        StoryCheck(tunnel_no_end, "parts calling a tunnel that can never pop"),
        StoryCheck(orphan_return, "parts with a return no call reaches", False),
        StoryCheck(translation_errors, "translations with errors", True),
        StoryCheck(
            fair_bounds, "parts with conditions a bounded stat can never satisfy"
        ),
        StoryCheck(
            fair_mixed, "fairmath names a write outside 0..100 also moves", False
        ),
        StoryCheck(list_types, "parts mixing list and scalar uses of a name"),
        StoryCheck(
            storylet_pool, "storylet pools pointing at nodes with no storylet block"
        ),
        StoryCheck(storylet_orphan, "storylet content no pool surfaces", False),
        StoryCheck(var_types, "parts with conflicting scalar types for a name"),
        StoryCheck(juice_config, "config.yaml with a bad flip or shakeScale"),
        StoryCheck(scene_values, "a bad atmosphere, accent or bars value"),
        StoryCheck(delayed_effects, "a /after or after: delay below one turn"),
        StoryCheck(expression, "parts with a non-number name in arithmetic"),
        StoryCheck(prose_lint, "repeated words and double spaces in prose"),
    ]

    func_pad = 0
    for check in checks:
        if (thislen := len(check.function.__name__)) and thislen > func_pad:
            func_pad = thislen

    # a // lint: ignore naming no registry check is a typo, not a silence (4.1)
    known = {check.function.__name__ for check in checks}
    for suppression in SUPPRESSIONS:
        if suppression.check not in known:
            message = (
                f"{suppression.file}:{suppression.line}: unknown check "
                f"{suppression.check!r} in lint: ignore"
            )
            if diagnostics:
                print(dumps([build_error_record(message)]))
            else:
                failure(message)
            return 1

    failures = 0
    warnings = 0
    check_count = len(checks)
    checkpad = len(str(check_count))
    records: list[dict[str, object]] = []
    fired: set[int] = set()
    for i, check in enumerate(checks):
        debug(
            msg=str(i + 1).rjust(checkpad)
            + f"/{check_count} Testing {check.function.__name__}"
        )

        text = (
            str(i + 1).rjust(checkpad)
            + f"/{check_count} "
            + check.function.__name__.capitalize().ljust(func_pad)
            + f" - {check.check_type}"
        )
        value = check.function(parts)
        value, silenced = apply_suppressions(
            check.function.__name__, value, parts, SUPPRESSIONS
        )
        fired |= silenced
        failing = (not value and check.raise_on_empty) or (
            value and not check.raise_on_empty
        )
        if failing:
            if check.required:
                failures += 1
            else:
                warnings += 1
            if diagnostics or graph or report:
                # records feed --diagnostics' JSON, --graph's badges and
                # --report's Problems table
                if value:
                    records.extend(diagnostic_records(check, value, parts))
                else:
                    records.append(
                        {
                            "file": "",
                            "line": None,
                            "message": f"{check.function.__name__}: "
                            + check.check_type,
                            "severity": "error" if check.required else "warning",
                            "check": check.function.__name__,
                        }
                    )
            if not diagnostics:
                if check.required:
                    failure(text)
                else:
                    warning(text)
                if value:
                    pretty_print_paths(value, 4 + checkpad * 2)
                    if github:
                        annotate_github(check, value, parts)
        elif not diagnostics:
            success(text)

    if diagnostics:
        print(dumps(records))

    if failures or translation_rc or (strict and warnings):
        return 1

    if not diagnostics:
        print("\nStory has passed all required steps")

    json = generate_json(parts, build_i18n(parts))
    story_path = Path("site/story.json")
    story_path.write_text(dumps(json, indent=2))
    write_merged_config(story_dir)
    if preview_node is not None and not diagnostics:
        # the blob is what ?state= already accepts (design 4.2), so the link
        # is a normal player boot parked on that node
        from simulator import empty_state

        blob = empty_state()
        blob["path"] = [preview_node]
        blob["vars"] = preview_vars
        token = quote(b64encode(dumps(blob).encode()).decode())
        print(f"Preview: http://localhost:8000/index.html?state={token}")
        print("  serve it with --watch, then open the link")
    if diff_pair:
        print(diff_stories(diff_pair[0], json, diff_pair[1]))
    if dot:
        for written in write_graphs(parts):
            print(f"Wrote {written}")
    if graph:
        written = write_graph_html(parts, records)
        print(f"Wrote {written}")
    if sim_walks or report:
        from simulator import load_artifact, print_sim, run_sim, simulate

        load_artifact(story_path)
        if report:
            result = simulate(sim_walks or 200)
            if sim_walks:
                print_sim(result)
            written = write_report(
                parts,
                result,
                records,
                check_count,
                suppressions=[
                    (suppression, index in fired)
                    for index, suppression in enumerate(SUPPRESSIONS)
                ],
            )
            print(f"Wrote {written}")
        elif sim_walks:
            run_sim(sim_walks)
    return 0


if __name__ == "__main__":
    code = main()
    # --diagnostics owns stdout for its one JSON array (design 4.2)
    if code and "--diagnostics" not in sys.argv:
        print("---")
        failure("Could not generate story, fix and rerun")
    sys.exit(code)
