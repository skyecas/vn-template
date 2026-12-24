"""The documented generator flags, run in a sandbox (design 4.2, 4.12).

Every flag in the README's command list gets one real invocation, but the
build runs against a copy of `story/`, `config.yaml` and `site/` so the
repo's own `story.json` and report artefacts are never touched. `--watch`
is a server and `--strict`/`--diagnostics` change the exit code or own
stdout, so those three (plus `--preview`'s deep link) get dedicated tests.
"""

from __future__ import annotations

import base64
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

import pytest

ROOT = Path(__file__).resolve().parent.parent

# everything the README lists except --watch (a server); the print switches
# get their own trace test below
ALL_FLAGS = [
    "--dot",
    "--report",
    "--github",
    "--sim",
    "5",
    "--translations",
    "--check-translations",
]


def make_sandbox(target: Path) -> Path:
    """the three inputs the generator reads, nothing else"""
    for name in ("story", "site", "config.yaml"):
        source = ROOT / name
        if source.is_dir():
            shutil.copytree(source, target / name)
        else:
            shutil.copy(source, target / name)
    for cache in target.rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)
    return target


def run(box: Path, *flags: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "tools/generate_story.py"), *flags],
        cwd=box,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture(scope="module")
def build(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str]:
    box = make_sandbox(tmp_path_factory.mktemp("cli"))
    proc = run(box, *ALL_FLAGS)
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr
    return box, proc.stdout


def test_sim_reports_its_walk_count_and_unreached_nodes(build) -> None:
    _, out = build
    assert "Simulated 5 walks (story seed = walk index, cap 300)" in out
    assert re.search(r"Unreached nodes \(\d+ of \d+\):", out)


def test_dot_writes_both_graph_forms(build) -> None:
    box, out = build
    assert "Wrote site/story.dot" in out
    assert "Wrote site/story.mmd" in out

    dot = (box / "site/story.dot").read_text(encoding="utf-8")
    assert dot.startswith("digraph story {")
    assert "return to caller" in dot  # shared return node
    assert "style=dashed" in dot  # next edges
    assert "style=bold" in dot  # calls
    assert "style=dotted" in dot  # returns
    assert "[shape=box]" in dot  # endings

    mmd = (box / "site/story.mmd").read_text(encoding="utf-8")
    assert mmd.startswith("flowchart LR")


def test_report_covers_every_section_it_advertises(build) -> None:
    box, out = build
    assert "Wrote site/report.html" in out
    page = (box / "site/report.html").read_text(encoding="utf-8")
    for heading in (
        "Problems",
        "Simulation",
        "Reachability",
        "Ending difficulty",
        "Branch heat",
        "Reading time",
        "Asset weight per route",
        "Locked conditions and example states",
        "Locked choices",
    ):
        assert heading in page, heading
    # the verdict leads: checks pass, warning hits, walk outcomes
    assert re.search(r"\d+/75 checks pass", page), "the verdict line is missing"
    assert "warning hits" in page and "hit a dead end" in page
    # every baseline check hit lands in Problems, contrast included
    assert "contrast" in page and "story/colour-test.md" in page
    # the example-state solver never gives up on a lockable condition (4.2)
    assert "(no static example)" not in page


def test_github_annotations_name_a_file_and_a_line(build) -> None:
    _, out = build
    marks = re.findall(
        r"^::warning file=([\w./-]+),line=(\d+)::(\w+):", out, re.MULTILINE
    )
    assert marks, "the menu's deliberate not-done link has to be annotated"
    assert all(name.endswith(".md") for name, _, _ in marks)
    assert all(int(line) > 0 for _, line, _ in marks)
    assert all(check.isidentifier() for _, _, check in marks)


def test_a_marker_failure_annotates_the_markers_own_line(tmp_path: Path) -> None:
    # a located message carries its own line, so the annotation is the line
    # the bad marker sat on rather than the node's first line (4.2)
    box = make_sandbox(tmp_path / "box")
    target = box / "story" / "colour-test.md"
    target.write_text(
        target.read_text(encoding="utf-8") + "\n/red /blue\n", encoding="utf-8"
    )
    marker_line = next(
        index
        for index, line in enumerate(target.read_text(encoding="utf-8").splitlines(), 1)
        if line.strip() == "/red /blue"
    )

    proc = run(box, "--github")
    assert proc.returncode != 0, proc.stdout[-2000:]
    assert (
        f"::error file=story/colour-test.md,line={marker_line}::colour_markers:"
        in proc.stdout
    )
    assert (
        f"story/colour-test.md:{marker_line}: more than one marker on a line"
        in proc.stdout
    )


def test_strict_turns_the_baseline_warnings_into_a_failure(build) -> None:
    box, _ = build
    assert run(box).returncode == 0  # warnings alone pass a normal build

    strict = run(box, "--strict")
    assert strict.returncode != 0, strict.stdout[-2000:]
    assert "⚠️" in strict.stdout  # it failed on the warnings, not a crash


def test_diagnostics_prints_hits_as_one_json_array(build) -> None:
    box, _ = build
    proc = run(box, "--diagnostics")
    assert proc.returncode == 0, proc.stderr[-2000:]

    # stdout is the array and nothing else: no listing, no traces
    records = json.loads(proc.stdout)
    assert isinstance(records, list) and records
    assert "✅" not in proc.stdout and "Searching" not in proc.stdout
    for record in records:
        assert set(record) == {"file", "line", "message", "severity", "check"}
    # the repo story's baseline is warnings only, so nothing is an error
    assert {record["severity"] for record in records} == {"warning"}
    located = [record for record in records if record["file"]]
    assert located, "the baseline warnings all name a file"
    assert all(isinstance(record["line"], int) for record in located)


def test_diagnostics_reports_a_fatal_error_as_a_record(tmp_path: Path) -> None:
    box = make_sandbox(tmp_path / "box")
    (box / "story" / "broken.md").write_text(
        '---\nstart: true\n---\n\n/set gold = "x" + 1\nEnd.\n', encoding="utf-8"
    )
    proc = run(box, "--diagnostics")
    assert proc.returncode != 0

    records = json.loads(proc.stdout)
    assert len(records) == 1
    record = records[0]
    assert record["check"] == "build"
    assert record["severity"] == "error"
    assert record["file"] == "story/broken.md"
    assert record["line"] == 5
    assert "cannot parse effect" in record["message"]


def test_preview_prints_a_deep_link_to_the_node(build) -> None:
    box, _ = build
    proc = run(box, "--preview", "include-test", "gold=5,seen=true")
    assert proc.returncode == 0, proc.stdout[-2000:]

    match = re.search(
        r"Preview: http://localhost:8000/index\.html\?state=(\S+)", proc.stdout
    )
    assert match, proc.stdout[-2000:]
    blob = json.loads(base64.b64decode(unquote(match.group(1))))
    assert blob["path"] == ["include-test"]
    assert blob["vars"] == {"gold": 5, "seen": True}

    missing = run(box, "--preview", "nowhere")
    assert missing.returncode != 0
    assert "no node named 'nowhere'" in missing.stdout


def test_graph_writes_an_interactive_html(build) -> None:
    box, _ = build
    proc = run(box, "--graph")
    assert proc.returncode == 0, proc.stdout[-2000:]
    assert "Wrote site/graph.html" in proc.stdout

    page = (box / "site" / "graph.html").read_text(encoding="utf-8")
    # self-contained: the page may not depend on a CDN (design 4.2)
    assert "<script src" not in page and "cdn" not in page

    match = re.search(r"const DATA = (\{.*?\});", page, re.DOTALL)
    assert match, "the graph carries its data inline"
    data = json.loads(match.group(1))
    ids = {node["id"] for node in data["nodes"]}
    assert {"colour-test", "__return__"} <= ids
    assert len(data["edges"]) > 0

    # a baseline warning rides along as a badge on the node its line covers
    badged = {node["id"]: node["records"] for node in data["nodes"]}
    assert badged["colour-test"], "colour-test's contrast pair must badge"
    assert any(hit["check"] == "contrast" for hit in badged["colour-test"])
    assert data["badges"] == sum(len(hits) for hits in badged.values())


def test_translations_write_a_pot_and_report_clean(build) -> None:
    box, out = build
    assert re.search(r"Wrote site/translations/messages\.pot \(\d+ messages\)", out)
    assert "No translation errors" in out

    pot = (box / "site/translations/messages.pot").read_text(encoding="utf-8")
    assert 'msgid "' in pot
    assert pot.count("msgid") > 100  # the whole story, not an empty pot


def test_diff_names_the_part_that_changed(build, tmp_path: Path) -> None:
    box, _ = build
    baseline = tmp_path / "old.json"
    shutil.copy(box / "site/story.json", baseline)

    # a sandbox of its own, so the shared build keeps its pristine story
    other = make_sandbox(tmp_path / "box")
    first = run(other)
    assert first.returncode == 0, first.stdout[-2000:]

    target = other / "story" / "expressions.md"
    target.write_text(
        target.read_text(encoding="utf-8").replace(
            "The toll gate opens only once", "The toll gate swings open only once", 1
        ),
        encoding="utf-8",
    )

    second = run(other, "--diff", str(baseline))
    assert second.returncode == 0, second.stdout[-2000:]
    assert f"Diff against {baseline}" in second.stdout
    assert re.search(r"~ expressions: text\b", second.stdout)


def test_stage_flags_narrow_the_trace_to_one_stage(build) -> None:
    # design 3.3: -lex traces tokens, -parse traces assembly, -check traces
    # the runner; -d traces all three, every line tagged with its stage
    box, _ = build

    lex = run(box, "-lex")
    assert lex.returncode == 0, lex.stdout[-2000:] + lex.stderr
    lines = [line for line in lex.stdout.splitlines() if line.startswith(" - ")]
    assert lines, "-lex has to print its trace"
    assert all(line.startswith(" - [lex] story/") for line in lines), lines[:3]
    assert re.search(r"\d+ lines, \d+ tokens", lines[0]), lines[0]
    assert "Testing" not in lex.stdout, "-lex leaked the check trace"
    assert "[parse]" not in lex.stdout, "-lex leaked the parse trace"

    wide = run(box, "-d")
    assert wide.returncode == 0, wide.stdout[-2000:] + wide.stderr
    for stage in ("lex", "parse", "check"):
        assert f" - [{stage}] " in wide.stdout, f"-d missed the {stage} trace"


def test_help_lists_every_flag(tmp_path: Path) -> None:
    # design 3.3: --help and -h print the flag list and exit 0
    box = make_sandbox(tmp_path)
    for flag in ("--help", "-h"):
        proc = run(box, flag)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "usage: python3 tools/generate_story.py" in proc.stdout
        for known in ("--sim", "--report", "--watch", "--strict", "-lex"):
            assert known in proc.stdout, f"{flag} omitted {known}"


def test_an_unknown_flag_fails_before_the_build(tmp_path: Path) -> None:
    # design 3.3: a typo never silently builds without its flag
    box = make_sandbox(tmp_path)

    typo = run(box, "--reprot")
    assert typo.returncode == 1
    assert "unknown flag: --reprot" in typo.stdout
    assert "Searching for story parts" not in typo.stdout, "the build ran anyway"

    stray = run(box, "story.md")
    assert stray.returncode == 1
    assert "unexpected argument: story.md" in stray.stdout

    # a value flag's argument is not a flag: these still parse clean
    for ok in (["--sim", "5"], ["-lex"]):
        proc = run(box, *ok)
        assert proc.returncode == 0, f"{ok}: {proc.stdout[-2000:]}"
        assert "unknown flag" not in proc.stdout


def test_bad_token_walks_flag_values() -> None:
    # the sequential walk (--watch is a server, so its parse is unit-tested)
    from generate_story import _bad_token

    for ok in (
        [],
        ["--sim", "200", "--strict"],
        ["--diff", "old.json", "--report"],
        ["--preview", "menu", "x=1", "--github"],
        ["--preview", "menu"],
        ["--story-dir", "chapters", "--report"],
        ["--watch", "9000"],
        ["--watch", "--strict"],
        ["-lex", "-parse"],
        ["-d", "--diagnostics"],
    ):
        assert _bad_token(ok) is None, ok
    assert _bad_token(["--reprot"]) == "unknown flag: --reprot"
    assert _bad_token(["--sim", "--strict"]) is None  # the flag's own error
    assert _bad_token(["stray"]) == "unexpected argument: stray"


def test_story_dir_builds_the_same_story_from_another_directory(
    tmp_path: Path,
) -> None:
    # design 4.2: --story-dir roots every read at DIR; same tree, same build
    box = make_sandbox(tmp_path)

    default = run(box)
    assert default.returncode == 0, default.stdout[-2000:]

    # only chapters/ is left, so a successful build proves the flag rooted
    # every read there
    shutil.move(str(box / "story"), str(box / "chapters"))
    other = run(box, "--story-dir", "chapters")
    assert other.returncode == 0, other.stdout[-2000:]

    def count(proc: subprocess.CompletedProcess[str]) -> str:
        match = re.search(r"Story contains (\d+) distinct parts", proc.stdout)
        assert match, proc.stdout[-2000:]
        return match.group(1)

    assert count(other) == count(default)

    missing = run(box, "--story-dir", "nope")
    assert missing.returncode == 1
    assert "no such directory: nope" in missing.stdout
    assert "Searching for story parts" not in missing.stdout

    novalue = run(box, "--story-dir")
    assert novalue.returncode == 1
    assert "--story-dir needs a directory" in novalue.stdout
