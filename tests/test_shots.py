"""The gallery screenshot helper (design 4.2, 4.12).

`shots.py` only runs by hand before a gallery change, so the parts that rot
silently - the seeded `?state=` blob and the browser lookup - are covered
here without ever launching a browser.
"""

from __future__ import annotations

import base64
import json
import sys
import urllib.parse
from pathlib import Path

import pytest

import shots
from simulator import empty_state


def decode(blob: str) -> dict:
    """the payload the page's ?state= handler would base64-decode"""
    return json.loads(base64.b64decode(urllib.parse.unquote(blob)))


def fake_story(src: Path, endings: list[dict] | None) -> None:
    """a minimal story.json under a scratch src/, for main()'s early exits"""
    src.mkdir(parents=True, exist_ok=True)
    (src / "story.json").write_text(
        json.dumps({"meta": {"endings": endings or []}}), encoding="utf-8"
    )


def test_the_seeded_blob_is_the_simulator_state_for_that_ending() -> None:
    # same schema as a fresh run, pointed at the ending: a key added to
    # empty_state() has to reach the capture too (design 4.2)
    assert decode(shots.state_blob("timed-safe")) == {
        **empty_state(),
        "path": ["timed-safe"],
        "variants": [0],
        "rng": {"seed": 1, "n": 0},
    }


def test_the_blob_is_url_quoted() -> None:
    blob = shots.state_blob("end")
    # a raw "+" in the query decodes to a space and corrupts the base64
    assert not any(ch in blob for ch in "+/="), blob
    assert decode(blob)["path"] == ["end"]


def test_the_chrome_override_wins_when_it_exists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CHROME", sys.executable)
    assert shots.find_browser() == sys.executable


def test_a_broken_override_is_no_browser_at_all(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CHROME", "/definitely/not/a/browser")
    assert shots.find_browser() is None


def test_main_says_run_the_generator_first(
    tmp_path: Path, monkeypatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(shots, "SRC", tmp_path)
    assert shots.main() == 1
    assert "run the generator first" in capsys.readouterr().out


def test_main_reports_an_empty_endings_catalogue(
    tmp_path: Path, monkeypatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_story(tmp_path / "src", [])
    monkeypatch.setattr(shots, "SRC", tmp_path / "src")
    assert shots.main() == 1
    assert "no catalogue endings" in capsys.readouterr().out


def test_main_refuses_without_a_browser(
    tmp_path: Path, monkeypatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_story(tmp_path / "src", [{"id": "end"}])
    monkeypatch.setattr(shots, "SRC", tmp_path / "src")
    monkeypatch.setenv("CHROME", "/definitely/not/a/browser")
    assert shots.main() == 1
    assert "set CHROME=" in capsys.readouterr().out
