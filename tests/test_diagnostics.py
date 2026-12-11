"""Build-error shapes (design 3.3).

Three shapes, and the tests below hold each one: a lex error names its file
and line, an error that arrived through a macro keeps the origin chain, and
a frontmatter error that cannot pin a line still names the file.
"""

from __future__ import annotations

import re

import pytest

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
    # the file the line was written in, then the part that pulled it in
    assert str(err.value).startswith(
        "story/_shared/bad.md:1 (via story/alpha.md): cannot parse effect"
    )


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
