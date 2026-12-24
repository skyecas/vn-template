"""Marker and metadata checks report located messages (design 1.8, 4.1).

Each problem carries the file and line it sat on, and a line that arrived
through a macro carries the `{{...}}` chain too - the shape `contrast`,
`scene_values` and `juice_config` already report in, so the report line and
the `--github` annotation point at the real line.
"""

from __future__ import annotations

from compiler.checks import (
    background_effect_markers,
    colour_markers,
    colour_metadata,
    missing_ambience,
    pause_markers,
    sfx_markers,
    weather_markers,
)

PART = "---\nstart: true\n---\n\n{}\nEnd.\n"


def test_two_markers_on_one_line_name_the_line(build_parts) -> None:
    parts = build_parts({"alpha.md": PART.format("/red /blue")})
    assert colour_markers(parts) == ["story/alpha.md:5: more than one marker on a line"]


def test_a_marker_must_start_its_line(build_parts) -> None:
    parts = build_parts({"alpha.md": PART.format("look at /red here")})
    assert colour_markers(parts) == ["story/alpha.md:5: markers must start the line"]


def test_an_exclusive_line_takes_no_other_text(build_parts) -> None:
    parts = build_parts({"alpha.md": PART.format("/effect reset now")})
    assert background_effect_markers(parts) == [
        "story/alpha.md:5: other text on an exclusive marker line"
    ]


def test_bad_frontmatter_metadata_names_the_key_line(build_parts) -> None:
    parts = build_parts(
        {"alpha.md": "---\nstart: true\ncolour: chartreus\n---\n\nText.\n"}
    )
    assert colour_metadata(parts) == [
        "story/alpha.md:3: bad colour metadata 'chartreus'"
    ]


def test_a_marker_in_a_macro_carries_the_chain(build_parts) -> None:
    parts = build_parts(
        {
            "_shared/two.md": "/red /blue\n",
            "alpha.md": PART.format("{{_shared/two}}"),
        }
    )
    # the macro's own line, then the {{...}} line in the part that included it
    assert colour_markers(parts) == [
        "story/_shared/two.md:1 (via story/alpha.md:5): more than one marker on a line"
    ]


def test_valid_markers_report_nothing(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": (
                "---\nstart: true\ncolour: red\n---\n\n"
                "/green there\n/rain\n/pause 1s\n/sfx blip.wav\nEnd.\n"
            )
        }
    )
    for check in (
        colour_metadata,
        colour_markers,
        weather_markers,
        pause_markers,
        sfx_markers,
    ):
        assert check(parts) == [], check.__name__


def test_missing_ambience_names_the_file(build_parts, tmp_path) -> None:
    audio = tmp_path / "site" / "audio"
    audio.mkdir(parents=True)
    (audio / "here.wav").write_bytes(b"")
    parts = build_parts(
        {
            "alpha.md": PART.format("/ambience here.wav\n/ambience none"),
            "beta.md": "---\nrevisit: false\n---\n\n/ambience nope.wav\nEnd.\n",
        }
    )
    # the present file and the stop word pass; only the absent one is flagged
    assert [hit.pathname for hit in missing_ambience(parts)] == ["beta"]


def test_the_chain_is_dropped_when_the_line_is_the_parts_own(build_parts) -> None:
    parts = build_parts({"alpha.md": PART.format("/red /blue")})
    # no `via` on a part's own line, whatever the file layout looks like
    assert colour_markers(parts) == ["story/alpha.md:5: more than one marker on a line"]
    assert all("(via" not in hit for hit in colour_markers(parts))
