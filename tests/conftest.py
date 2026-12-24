"""Shared fixtures: build story parts from markdown strings (design 3.1)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from compiler import load
from compiler.load import find_parts


@pytest.fixture
def build_parts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Callable[[dict[str, str]], dict[str, Any]]:
    """write files under a temp story root and load them like the generator"""

    def build(files: dict[str, str], story: str = "story") -> dict[str, Any]:
        # reset whatever an earlier test rooted the loader at: these files
        # live under `story` (or the fixture's own alias) and load from there
        monkeypatch.setattr(load, "STORY_DIR", Path(story))
        for name, content in files.items():
            target = tmp_path / story / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        return find_parts()

    return build
