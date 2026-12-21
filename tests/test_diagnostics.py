"""Build-error shapes (design 1.8, 3.3).

Three shapes, and the tests below hold each one: a lex error names its file
and line, an error or an unknown marker that arrived through a macro keeps
the origin chain down to the `{{...}}` line, and a frontmatter error that
cannot pin a line still names the file.
"""

from __future__ import annotations

import re

import pytest

from compiler.checks import unknown_keys, unknown_markers

BROKEN_EFFECT = '/set gold = "x" + 1\nEnd.\n'


def test_a_lex_error_names_its_file_and_line(build_parts) -> None:
    with pytest.raises(ValueError) as err:
        build_parts(
            {
                "alpha.md": "---\nstart: true\n---\n\n" + BROKEN_EFFECT,
            }
        )
    assert str(err.value).startswith("story/alpha.md:5: cannot parse effect")


def test_a_macro_error_keeps_the_origin_chain(build_parts) -> None:
    with pytest.raises(ValueError) as err:
        build_parts(
            {
                "_shared/bad.md": BROKEN_EFFECT,
                "alpha.md": "---\nstart: true\n---\n\n{{_shared/bad}}\n",
            }
        )
    # the file the line was written in, then the {{...}} line that pulled it in
    assert str(err.value).startswith(
        "story/_shared/bad.md:1 (via story/alpha.md:5): cannot parse effect"
    )


def test_an_unknown_marker_in_a_macro_names_the_macro_line(build_parts) -> None:
    parts = build_parts(
        {
            "_macros/greet.md": "---\nparams: [who]\n---\n/pv {who} Well met.\n",
            "alpha.md": "---\nstart: true\n---\n\n{{_macros/greet Alice}}\n",
        }
    )
    # design 1.8: the row points at the macro, not at the page including it
    assert unknown_markers(parts) == [
        "story/_macros/greet.md:4 (via story/alpha.md:5): unknown marker /pv"
    ]


def test_an_inline_choice_error_names_its_line(build_parts) -> None:
    with pytest.raises(ValueError) as err:
        build_parts(
            {
                "alpha.md": (
                    "---\nstart: true\n---\n\n/choices\n- to: nowhere\n/endchoices\n"
                ),
            }
        )
    assert re.match(r"story/alpha\.md:5: choice 1 needs a label", str(err.value))


def test_a_frontmatter_error_names_the_file_it_came_from(build_parts) -> None:
    with pytest.raises(ValueError) as err:
        build_parts(
            {
                "alpha.md": "---\nstart: true\n to: nowhere\n---\n\nText.\n",
            }
        )
    assert str(err.value).startswith("story/alpha.md: frontmatter line")


def test_a_heading_cannot_carry_other_keys(build_parts) -> None:
    # design 4.19: a heading entry is only its header text
    with pytest.raises(ValueError) as err:
        build_parts(
            {
                "alpha.md": (
                    "---\nstart: true\nchoices:\n"
                    "    - heading: Basics\n      label: Go\n      to: beta\n"
                    "---\n\nText.\n"
                ),
            }
        )
    assert "choice 1 heading cannot carry other keys" in str(err.value)


def test_a_heading_must_be_a_non_empty_string(build_parts) -> None:
    with pytest.raises(ValueError) as err:
        build_parts(
            {
                "alpha.md": (
                    "---\nstart: true\nchoices:\n    - heading: ''\n---\n\nText.\n"
                ),
            }
        )
    assert "choice 1 heading must be a non-empty string" in str(err.value)


def test_an_inline_heading_is_an_unknown_key(build_parts) -> None:
    # inline blocks are short sequences, not menus: the key never lands there
    parts = build_parts(
        {
            "alpha.md": (
                "---\nstart: true\n---\n\n/choices\n"
                "- heading: Basics\n  label: Go\n/endchoices\n"
            ),
        }
    )
    flagged = unknown_keys(parts)
    assert len(flagged) == 1
    assert "inline choice 1 key 'heading'" in flagged[0].unknown_keys


def test_an_invalid_presentation_value_fails_the_build(build_parts) -> None:
    # design 4.21: the value is closed, so a typo cannot silently read as book
    with pytest.raises(ValueError) as err:
        build_parts({"alpha.md": "---\nstart: true\npresentation: bok\n---\n\nText.\n"})
    assert "presentation must be 'book' or 'textbox'" in str(err.value)
    assert str(err.value).startswith("story/alpha.md:")


def test_a_valid_presentation_value_lands_on_the_node(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": "---\nstart: true\npresentation: textbox\n---\n\nText.\n",
            "beta.md": "---\nend: true\n---\n\nDone.\n",
        }
    )
    assert parts["alpha"].presentation == "textbox"
    # absent means the config default, never an explicit "book"
    assert parts["beta"].presentation is None


def test_an_invalid_transition_value_fails_the_build(build_parts) -> None:
    # design 4.29: the value is closed, so a typo cannot silently draw rise
    with pytest.raises(ValueError) as err:
        build_parts({"alpha.md": "---\nstart: true\ntransition: ris\n---\n\nText.\n"})
    assert "transition must be 'rise', 'fade', 'drop', 'zoom' or 'none'" in str(
        err.value
    )
    assert str(err.value).startswith("story/alpha.md:")


def test_a_valid_transition_value_lands_on_the_node(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": "---\nstart: true\ntransition: drop\n---\n\nText.\n",
            "beta.md": "---\nend: true\n---\n\nDone.\n",
        }
    )
    assert parts["alpha"].transition == "drop"
    # absent means the default entrance, never an explicit "rise"
    assert parts["beta"].transition is None
