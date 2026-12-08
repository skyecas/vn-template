---
revisit: true
after:
    - in: 2
      effects:
          - toll_paid
choices:
    - label: Walk through the gate
      to: delayed-gate
choices_from: _shared/menu
---

An effect can be written to land later instead of now. The `after:` block in the frontmatter above queues `toll_paid` for `in: 2` turns: it is pushed when this node is entered, alongside the node's other entry effects, and every node the reader enters from here counts it down by one

/after 1 warned

`/after 1 warned` queues from a text line: the count comes first and everything after it is the effect grammar verbatim, so `warned` is a plain set that fires at the next node the reader enters

/after 5 late_gift

A third entry with a longer count, still pending. The queue lives in the state blob, so Back, a reload and a shared link all rebuild it exactly, and `delayed_effects` stops a build on a delay below one turn

Nothing has fired on this page: the turn tick ran before this node's own effects, so the countdown starts at the next node rather than the last one

## Back to the menu
