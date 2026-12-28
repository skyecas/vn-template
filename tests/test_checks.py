"""Spot checks over the migrated registry (design 4.1)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from compiler.checks import (
    abnormal_paths,
    anchor_unknown,
    duplicate_choices,
    escapable_looping_nodes,
    inescapable_looping_nodes,
    line_effect_divergence,
    list_types,
    looping_nodes,
    message_events,
    missing_images,
    satisfiability,
    single_choice,
    unknown_names,
    unlock_unknown,
    unlocked_unknown,
)
from compiler.report import pretty_print_paths


def flagged(check: Any, parts: dict[str, Any]) -> list[str]:
    return sorted(part.pathname for part in check(parts))


def test_duplicate_choices(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
choices:
    - label: One
      to: beta
    - label: Two
      to: beta
---

Nothing.
""",
            "beta.md": """---
end: true
---

End.
""",
        }
    )
    assert flagged(duplicate_choices, parts) == ["alpha"]


def test_distinct_targets_pass(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
choices:
    - label: One
      to: beta
    - label: Two
      to: gamma
---

Nothing.
""",
            "beta.md": """---
end: true
---

End.
""",
            "gamma.md": """---
end: true
---

End.
""",
        }
    )
    assert flagged(duplicate_choices, parts) == []


def test_menu_copy_to_its_own_page_is_not_a_duplicate(build_parts) -> None:
    # the copy hides while that page is on screen (1.2), so an authored
    # loop beside it is the only route ever offered
    parts = build_parts(
        {
            "_shared/menu.md": """---
choices:
    - label: Alpha entry
      to: alpha
---
""",
            "alpha.md": """---
revisit: true
choices_from: _shared/menu
choices:
    - label: Read alpha again
      to: alpha
---

Nothing.
""",
        }
    )
    assert flagged(duplicate_choices, parts) == []


def test_menu_copy_to_another_page_still_duplicates(build_parts) -> None:
    parts = build_parts(
        {
            "_shared/menu.md": """---
choices:
    - label: Beta entry
      to: beta
---
""",
            "alpha.md": """---
choices_from: _shared/menu
choices:
    - label: One
      to: beta
---

Nothing.
""",
            "beta.md": """---
end: true
---

End.
""",
        }
    )
    assert flagged(duplicate_choices, parts) == ["alpha"]


def test_list_mixed_with_scalar(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    pack: [rope]
---

/set pack + 2
Nothing.
"""
        }
    )
    assert flagged(list_types, parts) == ["alpha"]


def test_unknown_names(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    gold: 5
---

/if silver >= 5
Nothing.
/endif
"""
        }
    )
    assert flagged(unknown_names, parts) == ["alpha"]


def test_known_names_pass(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    gold: 5
---

/if gold >= 5
{gold}
/endif
"""
        }
    )
    assert flagged(unknown_names, parts) == []


def test_divergence_later_fx(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    gold: 15
---

/if gold >= 20
The gate swings open.
/else
The guard blocks your way.
/endif

/set gold = 30
"""
        }
    )
    assert flagged(line_effect_divergence, parts) == ["alpha"]


def test_divergence_fx_first_passes(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    gold: 15
---

/set gold = 30

/if gold >= 20
The gate swings open.
/endif
"""
        }
    )
    assert flagged(line_effect_divergence, parts) == []


def test_divergence_lazy_init_passes(build_parts) -> None:
    # the fx-only idiom (1.7): display may pick the other branch, but an
    # empty subtree draws nothing and entry already settled the state
    parts = build_parts(
        {
            "alpha.md": """---
---

/if not coins
/set coins = 0
/endif

Your coin count: {coins}.
"""
        }
    )
    assert flagged(line_effect_divergence, parts) == []


def test_divergence_other_var_passes(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    gold: 15
---

/if gold >= 20
The gate swings open.
/endif

/set toll = 3
"""
        }
    )
    assert flagged(line_effect_divergence, parts) == []


def test_divergence_own_branch_builds(build_parts) -> None:
    # the consuming-branch case: entry runs the fx, display re-reads the
    # var and can hide the very branch that ran it
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    seen: 0
---

/if seen == 0
You see it for the first time.
/set seen = 1
/endif
"""
        }
    )
    assert flagged(line_effect_divergence, parts) == ["alpha"]


def test_divergence_delayed_fx_passes(build_parts) -> None:
    # a queued effect (4.15) never mutates during this node's entry
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    gold: 15
---

/if gold >= 20
The gate swings open.
/endif

/after 2 gold = 30
"""
        }
    )
    assert flagged(line_effect_divergence, parts) == []


def test_divergence_inline_if(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    gold: 15
---

{gold: The purse is heavy.|The purse is light.}

/set gold = 30
"""
        }
    )
    assert flagged(line_effect_divergence, parts) == ["alpha"]


def test_divergence_choice_block_domain(build_parts) -> None:
    # inside one choice's then block the pair counts...
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    warmth: 0
---

Room text.

/choices
- label: Warm up
  then: |
    /if warmth >= 3
    Toasty.
    /endif
    /set warmth = 5
/endchoices
"""
        }
    )
    assert flagged(line_effect_divergence, parts) == ["alpha"]


def test_divergence_domains_stay_separate(build_parts) -> None:
    # ...but a node /if never pairs with an fx a later pick runs (1.7)
    parts = build_parts(
        {
            "alpha.md": """---
vars:
    warmth: 0
---

/if warmth >= 3
Toasty.
/endif

/choices
- label: Warm up
  then: |
    The fire catches.
    /set warmth = 5
/endchoices
"""
        }
    )
    assert flagged(line_effect_divergence, parts) == []


def write_config(text: str) -> None:
    Path("config.yaml").write_text(text, encoding="utf-8")


GATED = """---
choices:
    - label: Slip through
      to: alpha
      if: unlocked(secret-door)
---

The door.
"""


def test_unlocked_unknown_fires_when_undeclared(build_parts) -> None:
    parts = build_parts({"alpha.md": GATED})
    assert flagged(unlocked_unknown, parts) == ["alpha"]


def test_unlocked_unknown_silent_when_declared(build_parts) -> None:
    parts = build_parts({"alpha.md": GATED})
    write_config('unlocks:\n  secret-door: "The secret door"\n')
    assert flagged(unlocked_unknown, parts) == []


def test_unlocked_unknown_never_reads_the_badge_registry(build_parts) -> None:
    # the condition reads meta.unlocks only: a badge id is the wrong map,
    # however the effect side would have accepted it
    parts = build_parts({"alpha.md": GATED})
    write_config('achievements:\n  secret-door: "Secret"\n')
    assert flagged(unlocked_unknown, parts) == ["alpha"]


def test_unlocked_unknown_covers_text_sites(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
---

/if unlocked(secret-door)
The door swings wide.
/endif

{unlocked(secret-door): open|shut}
"""
        }
    )
    assert flagged(unlocked_unknown, parts) == ["alpha"]


def test_unlock_effect_accepts_either_registry(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
choices:
    - label: Claim
      to: alpha
      effects:
        - unlock secret-door
---

Text.
"""
        }
    )
    assert flagged(unlock_unknown, parts) == ["alpha"]  # no config at all
    write_config('unlocks:\n  secret-door: "The secret door"\n')
    assert flagged(unlock_unknown, parts) == []
    write_config('achievements:\n  secret-door: "Secret"\n')
    assert flagged(unlock_unknown, parts) == []


def test_unlocked_gate_never_trips_satisfiability(build_parts) -> None:
    # the solver cannot see meta (4.3): an unlocked() half must never make
    # an otherwise reachable condition look never-true
    parts = build_parts(
        {
            "alpha.md": """---
---

/set warmth = 1

/choices
- label: Warm the room
  to: alpha
  if: unlocked(secret-door) and warmth
/endchoices
"""
        }
    )
    assert flagged(satisfiability, parts) == []


def test_negated_unlock_gate_is_searched_not_assumed(build_parts) -> None:
    # a negated half opens by leaving the gate shut, so the solver searches
    # unlocked() rather than reading it as always-true (4.3)
    parts = build_parts(
        {
            "alpha.md": """---
---

/set warmth = 1

/choices
- label: Keep the draught
  to: alpha
  if: not unlocked(secret-door) and warmth
/endchoices
"""
        }
    )
    assert flagged(satisfiability, parts) == []


def test_thread_guard_still_lets_its_flag_stay_settable(build_parts) -> None:
    # _settable_names runs without the thread bail: a flag written only
    # behind a negated thread gate has to stay in the domain, or the flag
    # gated on it reads never-true (1.11, 4.3)
    parts = build_parts(
        {
            "alpha.md": """---
---

/choices
- label: Warm the room
  if: not thread(mystery)
  then: |
    The fire catches.
    /set warmth
- label: Sit in the cold
  to: alpha
  if: warmth
/endchoices

Brr.
"""
        }
    )
    assert flagged(satisfiability, parts) == []


def test_gate_contradicting_itself_is_still_never_true(build_parts) -> None:
    # the searched domain is not a blind pass: one gate read both ways in a
    # single condition can never hold, and that stays an error (4.3)
    parts = build_parts(
        {
            "alpha.md": """---
---

/set warmth = 1

/choices
- label: Impossible
  to: alpha
  if: warmth and unlocked(secret-door) and not unlocked(secret-door)
/endchoices
"""
        }
    )
    assert flagged(satisfiability, parts) == ["alpha"]


def test_detail_line_counts_names_rather_than_hits(capsys) -> None:
    # a loop check returns whole paths, so the raw hits outnumber the parts
    # a reader can act on: the "more" must not claim more than the story has
    loops = [["a.md", "b.md"], ["b.md", "a.md"], ["a.md", "b.md"]] * 4
    pretty_print_paths(loops, 4)
    assert capsys.readouterr().out == "     - a.md, b.md\n"

    pretty_print_paths([[f"{index}.md"] for index in range(10)])
    assert capsys.readouterr().out == (
        " - 0.md, 1.md, 2.md, 3.md, 4.md, 5.md, 6.md, 7.md, ... and 2 more\n"
    )


def test_loop_walk_is_shared_by_the_two_loop_checks(build_parts) -> None:
    # one walk per parts dict rather than one per check: the pair filters the
    # same canonical cycles, and a cycle only one side can leave is a real
    # split (4.1)
    parts = build_parts(
        {
            "alpha.md": """---
start: true
revisit: true
choices:
    - label: Around
      to: beta
    - label: Done
      to: end
---

Alpha.
""",
            "beta.md": """---
revisit: true
choices:
    - label: Back
      to: alpha
---

Beta.
""",
            "end.md": """---
end: true
---

End.
""",
            "delta.md": """---
start: true
revisit: true
choices:
    - label: Around
      to: epsilon
---

Delta.
""",
            "epsilon.md": """---
revisit: true
choices:
    - label: Back
      to: delta
---

Epsilon.
""",
        }
    )
    loops = looping_nodes(parts)
    assert loops, "both cycles have to be found"
    assert looping_nodes(parts) is loops

    escapable = escapable_looping_nodes(parts)
    inescapable = inescapable_looping_nodes(parts)
    assert len(escapable) + len(inescapable) == len(loops)
    assert {part.pathname for loop in escapable for part in loop} == {"alpha", "beta"}
    assert {part.pathname for loop in inescapable for part in loop} == {
        "delta",
        "epsilon",
    }


def test_abnormal_paths_drops_the_routes_near_the_average(build_parts) -> None:
    # every complete route is enumerated, the average length taken over them,
    # and only the routes more than one node away come back (4.1)
    parts = build_parts(
        {
            "start.md": """---
start: true
choices:
    - label: Short
      to: end
    - label: Long
      to: l1
    - label: Middle
      to: m1
---

Go.
""",
            "l1.md": """---
choices:
    - label: On
      to: l2
---

One.
""",
            "l2.md": """---
choices:
    - label: On
      to: l2b
---

Two.
""",
            "l2b.md": """---
choices:
    - label: On
      to: end
---

Three.
""",
            "m1.md": """---
choices:
    - label: On
      to: m2
---

Mid one.
""",
            "m2.md": """---
choices:
    - label: On
      to: end
---

Mid two.
""",
            "end.md": """---
end: true
---

Done.
""",
        }
    )
    # lengths 2, 4 and 5 average 3.67, so only the 4-node middle route sits
    # within one node of that average and gets dropped
    assert [[p.pathname for p in path] for path in abnormal_paths(parts)] == [
        ["start", "end"],
        ["start", "l1", "l2", "l2b", "end"],
    ]


def test_headings_parse_but_do_not_count_as_choices(build_parts) -> None:
    # design 4.19: a heading is only a header - parsed, never an exit, and
    # invisible to single_choice's count
    parts = build_parts(
        {
            "alpha.md": """---
start: true
choices:
    - heading: Basics
    - label: Go
      to: beta
---

Nothing.
""",
            "gamma.md": """---
choices:
    - label: One
      to: beta
    - label: Two
      to: beta
---

More.
""",
            "beta.md": """---
end: true
---

End.
""",
        }
    )
    alpha = next(part for part in parts.values() if part.id == "alpha")
    choices = alpha.variants[0].choices
    assert [choice.heading for choice in choices] == ["Basics", None]
    assert choices[0].target is None
    # gamma keeps two real choices, so the baseline suppression does not hide
    # alpha's single exit - the header must not have counted as a second one
    assert flagged(single_choice, parts) == ["alpha"]


def _lifecycle_body() -> str:
    """a full valid thread: sends, a resolution, events, dividers, /read"""
    return """---
start: true
pov: me
---

/message Alice hi
/anchor first
/message me hi
/read
/message-unsent Bob typing draft
/message Bob hello
/edit hello there
/react 👍
/reply first
/delete
/message-unsent Carol draft here
/day Tuesday
/time 5:00 PM
/recap 2
"""


def test_message_events_valid_lifecycle_passes(build_parts) -> None:
    parts = build_parts({"alpha.md": _lifecycle_body(), "beta.md": END_NODE})
    assert message_events(parts) == []


def test_message_events_bare_send_with_no_indicator(build_parts) -> None:
    parts = build_parts(
        {"alpha.md": "---\nstart: true\n---\n\n/message Alice\n", "beta.md": END_NODE}
    )
    (hit,) = message_events(parts)
    assert "bare /message 'Alice' with no draft to send" in hit


def test_message_events_send_resolves_by_name_out_of_order(build_parts) -> None:
    # two indicators, resolved in the opposite order: name-keyed sends
    # land on their own bubble and leave the nearest pointer alone
    parts = build_parts(
        {
            "alpha.md": """---
start: true
---

/message-unsent Alice draft one
/message-unsent Bob draft two
/message Bob hi
/message Alice hi
""",
            "beta.md": END_NODE,
        }
    )
    assert message_events(parts) == []


def test_message_events_second_indicator_for_a_typing_name(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
start: true
---

/message-unsent Alice draft
/message-unsent Alice again
""",
            "beta.md": END_NODE,
        }
    )
    (hit,) = message_events(parts)
    assert "'Alice' who is already typing" in hit


def test_message_events_bare_indicator_never_sent(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": "---\nstart: true\n---\n\n/message-unsent Alice\n",
            "beta.md": END_NODE,
        }
    )
    (hit,) = message_events(parts)
    assert "has no draft and is never sent" in hit


def test_message_events_draft_indicator_may_dangle(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": "---\nstart: true\n---\n\n/message-unsent Alice draft\n",
            "beta.md": END_NODE,
        }
    )
    assert message_events(parts) == []


def test_message_events_edit_and_react_need_a_sent_message(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
start: true
---

/edit text
/message-unsent Alice draft
/react 👍
""",
            "beta.md": END_NODE,
        }
    )
    hits = message_events(parts)
    assert len(hits) == 2
    assert "an /edit with no message on screen" in hits[0]
    assert "a /react on an unsent message" in hits[1]


def test_message_events_delete_rules(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
start: true
---

/delete
/message Alice hi
/delete
/delete again
""",
            "beta.md": END_NODE,
        }
    )
    hits = message_events(parts)
    assert "a /delete with nothing to delete" in hits[0]
    assert "a /delete on a deleted message" in hits[1]


def test_message_events_delete_text_on_an_unsent_message(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
start: true
---

/message-unsent Alice draft
/delete custom tombstone
""",
            "beta.md": END_NODE,
        }
    )
    (hit,) = message_events(parts)
    assert "a /delete with text on an unsent message" in hit


def test_message_events_vanished_indicator_leaves_no_residue(build_parts) -> None:
    # the unsent bubble leaves the thread on /delete: a later send for the
    # same name draws fresh rather than resolving a bubble that is gone
    parts = build_parts(
        {
            "alpha.md": """---
start: true
---

/message-unsent Alice draft
/delete
/message Alice hi
""",
            "beta.md": END_NODE,
        }
    )
    assert message_events(parts) == []


def test_message_events_reply_with_nothing_earlier(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": "---\nstart: true\n---\n\n/message Alice hi\n/reply\n",
            "beta.md": END_NODE,
        }
    )
    (hit,) = message_events(parts)
    assert "a /reply with nothing earlier to quote" in hit


def test_message_events_target_naming_no_message(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
start: true
---

/anchor empty
/target empty
""",
            "beta.md": END_NODE,
        }
    )
    (hit,) = message_events(parts)
    assert "a /target whose anchor 'empty' names no message" in hit


def test_message_events_target_before_the_anchor_line(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
start: true
---

/message Alice hi
/target later
/anchor later
""",
            "beta.md": END_NODE,
        }
    )
    (hit,) = message_events(parts)
    assert "a /target whose anchor 'later' names no message" in hit


def test_message_events_target_reaches_back(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
start: true
---

/message Alice hi
/anchor first
/message Bob yo
/target first
/edit changed
""",
            "beta.md": END_NODE,
        }
    )
    assert message_events(parts) == []


def test_message_events_read_needs_a_message_of_yours(build_parts) -> None:
    parts = build_parts(
        {"alpha.md": "---\nstart: true\npov: me\n---\n\n/read\n", "beta.md": END_NODE}
    )
    (hit,) = message_events(parts)
    assert "a /read with nothing of yours on screen" in hit


def test_message_events_read_passes_on_unknown_after_a_recap(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": "---\nstart: true\npov: me\n---\n\n/message me hi\n/recap\n/read\n",
            "beta.md": END_NODE,
        }
    )
    assert message_events(parts) == []


def test_message_events_branch_disagreement_stays_unflagged(build_parts) -> None:
    # one branch draws and the other does not, so the nearest message is
    # unknown after the merge and the /edit below stays unflagged
    parts = build_parts(
        {
            "alpha.md": """---
start: true
---

/if flag
/message Alice hi
/endif
/edit text
""",
            "beta.md": END_NODE,
        }
    )
    assert message_events(parts) == []


def test_message_events_agreed_branches_still_check(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
start: true
---

/if flag
/message Alice hi
/else
/message Alice hi
/endif
/edit text
""",
            "beta.md": END_NODE,
        }
    )
    assert message_events(parts) == []


def test_message_events_choice_thread_merges_into_the_walk(build_parts) -> None:
    # the thread draws, the gather path does not: the state after the
    # block is unknown, so the /edit below is unflagged either way
    parts = build_parts(
        {
            "alpha.md": """---
start: true
---

/choices
- label: Stay
  then: |
    /message Alice hi
- label: Leave
  to: beta
/endchoices
/edit text
""",
            "beta.md": END_NODE,
        }
    )
    assert message_events(parts) == []


def test_anchor_unknown_covers_reply_and_target_at(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
start: true
---

/message Alice hi
/anchor real
/reply typo
""",
            "beta.md": END_NODE,
        }
    )
    assert flagged(anchor_unknown, parts) == ["alpha"]


def test_anchor_unknown_accepts_a_local_reply_anchor(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": """---
start: true
---

/message Alice hi
/anchor real
/message Bob hi
/reply real
""",
            "beta.md": END_NODE,
        }
    )
    assert flagged(anchor_unknown, parts) == []


def test_missing_images_flags_an_image_line(build_parts) -> None:
    parts = build_parts(
        {
            "alpha.md": "---\nstart: true\n---\n\n/image no-such-file.png caption\n",
            "beta.md": END_NODE,
        }
    )
    hits = missing_images(parts)
    assert any("no-such-file.png" in hit for hit in hits)


END_NODE = """---
end: true
---

End.
"""
