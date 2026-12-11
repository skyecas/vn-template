"""The report's locked-condition table and the stage trace switch (design 3.3, 4.2)."""

from __future__ import annotations

from compiler.report import STAGE_FLAGS, traces
from compiler.tools import _locked_rows

ARITHMETIC = """---
choices:
    - label: Pay the toll
      to: alpha
      if: gold + 5 >= 20
    - label: Count the contents
      to: alpha
      if: count(pack) >= 2
---

The toll gate.
"""

UNLOCKED = """---
choices:
    - label: Slip through
      to: alpha
      if: unlocked(secret-door)
---

The door.
"""


def test_arithmetic_and_length_gates_show_how_they_open(build_parts) -> None:
    rows = _locked_rows(build_parts({"alpha.md": ARITHMETIC}))
    assert [row[2] for row in rows] == ["{'gold': 15}", "{'pack': ['item', 'item']}"]


def test_unlock_gate_shows_the_unlocks_it_reads(build_parts) -> None:
    rows = _locked_rows(build_parts({"alpha.md": UNLOCKED}))
    assert [row[1] for row in rows] == ["unlocked(secret-door)"]
    assert rows[0][2] == "{'unlocks': {'secret-door': True}}"


def test_a_stage_flag_traces_only_its_own_stage() -> None:
    # design 3.3: -lex / -parse / -check each narrow the trace to one stage
    argv = ["generate_story.py"]
    for flag, stage in STAGE_FLAGS.items():
        assert traces(stage, [*argv, flag]), flag
        for other in set(STAGE_FLAGS.values()) - {stage}:
            assert not traces(other, [*argv, flag]), f"{flag} leaked into {other}"


def test_the_wide_flags_trace_every_stage() -> None:
    for flag in ("-d", "-debug", "-DEBUG"):
        for stage in STAGE_FLAGS.values():
            assert traces(stage, ["generate_story.py", flag]), f"{flag} missed {stage}"


def test_a_plain_build_traces_nothing() -> None:
    for stage in STAGE_FLAGS.values():
        assert not traces(stage, ["generate_story.py", "--report"])
