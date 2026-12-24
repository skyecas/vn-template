"""Mirror parity: script.js vs simulator.py over the same recorded walks.

`simulate(..., record=True)` decides a seeded walk in Python and logs every
action; the runner replays that log through the real script.js in a vm
sandbox, and both runtimes' state blobs must match at every step (design
roadmap P14).
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from simulator import (
    apply_transition,
    compute_step_states,
    empty_state,
    load_artifact,
    parse_color,
    simulate,
    story,
)

ROOT = Path(__file__).resolve().parent.parent
WALKS, MAX_STEPS = 12, 100


def engine() -> list[str] | None:
    if node := shutil.which("node"):
        return [node]
    if deno := shutil.which("deno"):
        return [deno, "run", "--quiet", "--allow-read", "--allow-write"]
    return None


def input_vars() -> set[str]:
    """names written by `/input` lines (design 4.6): the simulator writes its
    fixed `traveller` placeholder at walk time while the live runtime asks
    the reader mid-reveal, so these vars are a designed asymmetry the parity
    comparison excludes on both sides"""
    names: set[str] = set()

    def scan(lines: Any) -> None:
        for line in lines:
            for token in line:
                if token.get("t") == "input":
                    names.add(token["var"])
                elif token.get("t") == "if":
                    scan(token["then"])
                    scan(token["else"])
                elif token.get("t") == "alt":
                    for branch in token["branches"]:
                        scan(branch)

    for node in story["nodes"].values():
        for variant in node["variants"]:
            scan(variant["lines"])
    return names


def strip_input(state: dict[str, Any], names: set[str]) -> dict[str, Any]:
    state = json.loads(json.dumps(state))
    for name in names:
        state["vars"].pop(name, None)
    return state


def same(a: Any, b: Any) -> bool:
    """JSON-space equality that never lets True == 1 (mirror fidelity)"""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[key], b[key]) for key in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return a == b


def divergence(a: Any, b: Any) -> list[str]:
    """the top-level keys where two states differ"""
    if isinstance(a, dict) and isinstance(b, dict):
        return sorted(
            key for key in set(a) | set(b) if not same(a.get(key), b.get(key))
        )
    return ["<not a dict>"]


@pytest.mark.skipif(engine() is None, reason="node or deno not found")
def test_apply_transition_matches_script_js(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(ROOT)
    load_artifact()
    inputs = input_vars()
    actions = simulate(WALKS, MAX_STEPS, record=True)["log"]
    assert len(actions) == WALKS

    config_path = tmp_path / "config.json"
    config = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    config_path.write_text(json.dumps(config), encoding="utf-8")
    colors_path = tmp_path / "colors.json"
    color_names = [
        line.lower()
        for line in (ROOT / "site/named_colours")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]
    colors_path.write_text(
        json.dumps({name: parse_color(name) for name in color_names}),
        encoding="utf-8",
    )
    actions_path = tmp_path / "actions.json"
    actions_path.write_text(json.dumps(actions), encoding="utf-8")
    out_path = tmp_path / "js.json"

    runner = engine()
    assert runner is not None
    proc = subprocess.run(
        [
            *runner,
            str(ROOT / "tests/js/parity_run.mjs"),
            str(ROOT / "site/script.js"),
            str(ROOT / "site/story.json"),
            str(config_path),
            str(colors_path),
            str(actions_path),
            str(out_path),
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=300,
        cwd=ROOT,
    )
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    js = json.loads(out_path.read_text(encoding="utf-8"))
    assert len(js["states"]) == WALKS

    # the walks must exercise the graph, not stall at the menu
    reached: set[str] = set()
    for walk, (log, js_states) in enumerate(zip(actions, js["states"])):
        states = _replay_python(log)
        assert len(states) == len(js_states), f"walk {walk}: step count diverged"
        for step, (py_state, js_state) in enumerate(zip(states, js_states)):
            if state_path := py_state["path"]:
                reached.add(state_path[-1])
            py_cmp = strip_input(py_state, inputs)
            js_cmp = strip_input(js_state, inputs)
            if not same(py_cmp, js_cmp):
                keys = divergence(py_cmp, js_cmp)
                detail = {key: (py_cmp.get(key), js_cmp.get(key)) for key in keys}
                pytest.fail(
                    f"walk {walk} step {step} action {log[step]} diverges in "
                    f"{keys}: {detail}"
                )
    assert len(reached) >= 25, f"walks only reached {len(reached)} nodes"

    # the shared-link rebuild over each final blob (design 2.2)
    for walk, log in enumerate(actions):
        final = _replay_python(log)[-1]
        py_replay = [
            strip_input(state, inputs)
            for state in json.loads(json.dumps(compute_step_states(final)))
        ]
        js_replay = [
            strip_input(state, inputs)
            for state in json.loads(json.dumps(js["replay"][walk]))
        ]
        if not same(py_replay, js_replay):
            index = next(
                (
                    i
                    for i, pair in enumerate(zip(py_replay, js_replay))
                    if not same(*pair)
                ),
                min(len(py_replay), len(js_replay)),
            )
            pytest.fail(
                f"walk {walk} replay diverges at state {index} "
                f"(python {len(py_replay)} vs js {len(js_replay)})"
            )


def _replay_python(log: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """the walk's states through simulator.apply_transition, JSON-normalised"""
    state = empty_state()
    states: list[dict[str, Any]] = []
    for action in log:
        state, _steps = apply_transition(state, action)
        states.append(json.loads(json.dumps(state)))
    return states
