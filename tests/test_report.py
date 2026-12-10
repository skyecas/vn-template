"""The report's locked-condition table (design 4.2)."""

from __future__ import annotations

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
