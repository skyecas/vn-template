"""The artifact contract's machine-readable half (design 2.5).

`schema/story.schema.json` describes every key the emitter can write;
these tests keep both halves honest: the schema must be a valid schema
itself, the built `site/story.json` must satisfy it, and mutations the
runtime would choke on (a wrong `version`, an unknown token `t`, a
stray node key) must be rejected - a schema that validates everything
is decoration.
"""

from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = json.loads((ROOT / "schema" / "story.schema.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def artifact() -> dict[str, Any]:
    if not (ROOT / "site/story.json").exists():
        proc = subprocess.run(
            [sys.executable, "tools/generate_story.py"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr
    return json.loads((ROOT / "site/story.json").read_text(encoding="utf-8"))


def first_line(data: dict[str, Any]) -> list[dict[str, Any]]:
    node = next(iter(data["nodes"].values()))
    return node["variants"][0]["lines"][0]


def test_schema_is_itself_a_valid_schema() -> None:
    validator = jsonschema.validators.validator_for(SCHEMA)
    validator.check_schema(SCHEMA)


def test_story_json_matches_the_schema(artifact: dict[str, Any]) -> None:
    jsonschema.validate(artifact, SCHEMA)


def test_the_schema_rejects_a_wrong_version(artifact: dict[str, Any]) -> None:
    broken = copy.deepcopy(artifact)
    broken["version"] = 3
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(broken, SCHEMA)


def test_the_schema_rejects_an_unknown_token(artifact: dict[str, Any]) -> None:
    broken = copy.deepcopy(artifact)
    first_line(broken).append({"t": "nonsense"})
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(broken, SCHEMA)


def test_the_schema_rejects_a_stray_node_key(artifact: dict[str, Any]) -> None:
    broken = copy.deepcopy(artifact)
    next(iter(broken["nodes"].values()))["revisitMaybe"] = True
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(broken, SCHEMA)


def test_the_schema_rejects_a_menu_clock_on_an_inline_choice(
    artifact: dict[str, Any],
) -> None:
    # inline choices never carry menu/timeout/timeoutTo (design 1.3, 4.5);
    # finding one on a token-stream choice means the emit split regressed
    broken = copy.deepcopy(artifact)
    inline = next(
        token
        for node in broken["nodes"].values()
        for variant in node["variants"]
        for line in variant["lines"]
        for token in line
        if token.get("t") == "choices"
    )
    inline["choices"][0]["timeout"] = 5
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(broken, SCHEMA)


def test_the_schema_accepts_a_heading_entry(artifact: dict[str, Any]) -> None:
    # design 4.19: a heading entry is only its header text
    with_heading = copy.deepcopy(artifact)
    variant = next(iter(with_heading["nodes"].values()))["variants"][0]
    variant["choices"].insert(0, {"heading": "Section"})
    jsonschema.validate(with_heading, SCHEMA)


def test_the_schema_rejects_a_labelled_heading(artifact: dict[str, Any]) -> None:
    # heading and choice keys on one entry match neither oneOf branch
    broken = copy.deepcopy(artifact)
    variant = next(iter(broken["nodes"].values()))["variants"][0]
    variant["choices"].insert(0, {"heading": "Section", "label": "Go"})
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(broken, SCHEMA)


def test_the_schema_accepts_a_presentation_mode(artifact: dict[str, Any]) -> None:
    # design 4.21: the optional enum carries either closed value
    with_mode = copy.deepcopy(artifact)
    next(iter(with_mode["nodes"].values()))["presentation"] = "textbox"
    jsonschema.validate(with_mode, SCHEMA)


def test_the_schema_rejects_an_unknown_presentation_mode(
    artifact: dict[str, Any],
) -> None:
    broken = copy.deepcopy(artifact)
    next(iter(broken["nodes"].values()))["presentation"] = "bok"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(broken, SCHEMA)


def test_the_schema_accepts_a_transition_style(artifact: dict[str, Any]) -> None:
    # design 4.29: the optional enum carries the five closed values
    with_style = copy.deepcopy(artifact)
    next(iter(with_style["nodes"].values()))["transition"] = "drop"
    jsonschema.validate(with_style, SCHEMA)


def test_the_schema_rejects_an_unknown_transition_style(
    artifact: dict[str, Any],
) -> None:
    broken = copy.deepcopy(artifact)
    next(iter(broken["nodes"].values()))["transition"] = "dropp"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(broken, SCHEMA)
