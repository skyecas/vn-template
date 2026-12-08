---
title: The hall
revisit: true
choices:
    - label: Offer them the **last coin**
      to: gating-test
      effects:
        - warmth +3
---

[...]

The hall echoes the pick that led here, then offers an inline block below: a smile warms them (`warmth +1`) and stays in the node, the lantern choice stays locked until you take the lantern, and taking it plays a thread that echoes its own pick

Labels format like prose here too - `**last coin**` renders bold on the door at the end, which is worth `warmth +3` and carries you back to the hub where the gated ask may have opened

/choices
- label: Greet them with a smile
  effects:
    - warmth +1
- label: Show them the **lantern**
  if: took_lantern
  lock: Take the lantern from the hook first
- label: Take the lantern from the hook
  effects:
    - took_lantern
  then: |
    You lift the lantern off the hook.
    [...]
/endchoices
