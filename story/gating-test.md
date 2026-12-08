---
revisit: true
vars:
    favour: "the last coin"
choices:
    - label: Step into the hall
      to: gating-hall
    - label: Ask for {favour} in return
      to: gating-deal
      if: warmth >= 2
      lock: Come back when you have earned more **warmth**
choices_from: _shared/menu
---

/if not warmth
/set warmth = 0
/endif

[...]

That line is the choice-response echo: `[...]` draws the label of the pick that brought you here, in brackets, formatted like any other label. With no pick yet - which only happens on the story's very first page - it draws nothing at all: no text, no history entry, no rollback target

`warmth` is seeded to 0 by the `/if not warmth` block above on your first arrival, and the guard leaves a total already in motion alone when you loop back

Your favour is {favour}; the same front matter var fills into prose and into a choice label, so the ask below reads "Ask for {favour} in return"

The ask needs `warmth >= 2`. Below that it stays on screen as a disabled button with its reason under the label instead of vanishing; earn warmth in the hall and it opens

## Back to the menu
