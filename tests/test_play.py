"""The terminal player over the compiled artifact (design 4.2, 4.12).

One scripted session drives every command the docstring promises - a pick,
`back`, `state`, `save`/`load` and two bad inputs - because the player is
interactive and the only honest way to cover it is to answer its prompt.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def session(tmp_path_factory: pytest.TempPathFactory) -> tuple[str, Path]:
    """a full run: pick, back, state, save, load, two bad inputs, quit"""
    if not (ROOT / "site/story.json").exists():
        built = subprocess.run(
            [sys.executable, "tools/generate_story.py"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        assert built.returncode == 0, built.stdout[-2000:] + built.stderr

    slot = tmp_path_factory.mktemp("play") / "slot.json"
    commands = [
        "1",
        "back",
        "state",
        f"save {slot}",
        f"load {slot}",
        "99",
        "abc",
        "quit",
    ]
    proc = subprocess.run(
        [sys.executable, "tools/play.py", "--seed", "1"],
        cwd=ROOT,
        input="\n".join(commands) + "\n",
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr
    return proc.stdout, slot


def nodes_in(output: str) -> list[str]:
    """every node header the player rendered, in order"""
    return re.findall(r"^\[(.+)\]$", output, re.MULTILINE)


def test_a_pick_moves_on_and_back_returns(session) -> None:
    out, _ = session
    nodes = nodes_in(out)
    assert len(nodes) >= 3, nodes
    assert nodes[0] != nodes[1], "picking a choice has to leave the start node"
    assert nodes[2] == nodes[0], "`back` has to return to the node it came from"


def test_save_then_load_restores_the_same_node(session) -> None:
    out, _ = session
    nodes = nodes_in(out)
    assert "saved to" in out and "loaded" in out
    assert nodes[3] == nodes[0], "`load` has to replay back to the saved node"


def test_state_prints_the_blob_a_share_link_carries(session) -> None:
    out, _ = session
    assert '"v": 2' in out
    assert '"path"' in out
    assert '"visits"' in out


def test_the_saved_slot_is_a_v2_state(session) -> None:
    _, slot = session
    blob = json.loads(slot.read_text(encoding="utf-8"))
    assert blob["v"] == 2
    assert blob["path"], "a slot with no node has nothing to load"


def test_bad_input_is_answered_rather_than_crashing(session) -> None:
    out, _ = session
    assert re.search(r"\(pick 1-\d+\)", out), "an out-of-range pick is reprompted"
    assert "(unknown command: abc; try" in out
    assert nodes_in(out), "the player keeps rendering after both mistakes"
