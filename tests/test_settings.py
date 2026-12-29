"""Reader-settings defaults in script.js (design 4.25, bench at 4.32).

The `settings` object is the whole contract for what a reader's choice
persists into `settings.v2`: the keys, their defaults and the null =
follow-the-story's-config rule the bench rows keep.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _settings_defaults() -> dict[str, str]:
    src = (ROOT / "site/script.js").read_text(encoding="utf-8")
    block = re.search(r"const settings = \{(.*?)\n\};", src, re.DOTALL)
    assert block, "settings object not found in script.js"
    # value up to the first comma or comment, whatever sits after it
    pairs = re.findall(r"^\s*(\w+): ([^,\n/]+)", block.group(1), re.MULTILINE)
    return {key: value.strip() for key, value in pairs}


def test_reader_settings_keys_and_defaults() -> None:
    defaults = _settings_defaults()
    assert set(defaults) == {
        # the pre-bench rows (4.6, 4.9, 4.22, 4.25)
        "textSpeed",
        "reduceMotion",
        "highContrast",
        "volume",
        "muted",
        "autoRead",
        "timedChoices",
        "fontSize",
        "lang",
        "compactChoices",
        "wideChoices",
        # the author debug overlay toggle (off by default)
        "debugView",
        # the bench (4.32): null follows the story's config everywhere
        "presentation",
        "typewriter",
        "autosave",
        "chapterAnnouncements",
        "transitionSpeed",
        "blipVolume",
        "accentColour",
        "storyFont",
    }, sorted(defaults)
    # the shipped defaults: on unless asked otherwise, null = follow
    assert defaults["autoRead"] == "true"
    assert defaults["timedChoices"] == "true"
    assert defaults["chapterAnnouncements"] == "true"
    assert defaults["volume"] == "0.5"
    assert defaults["fontSize"] == "100"
    assert defaults["blipVolume"] == "100"
    for follow in (
        "textSpeed",
        "lang",
        "presentation",
        "typewriter",
        "autosave",
        "transitionSpeed",
        "accentColour",
        "storyFont",
    ):
        assert defaults[follow] == "null", follow
    for off in (
        "reduceMotion",
        "highContrast",
        "muted",
        "compactChoices",
        "wideChoices",
        "debugView",
    ):
        assert defaults[off] == "false", off
