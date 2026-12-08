"""Shared fixtures: build story parts from markdown strings (design 3.1)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from compiler.load import find_parts


@pytest.fixture
def build_parts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Callable[[dict[str, str]], dict[str, Any]]:
    """write files under a temp `story/` and load them like the generator"""

    def build(files: dict[str, str]) -> dict[str, Any]:
        for name, content in files.items():
            target = tmp_path / "story" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        return find_parts()

    return build
