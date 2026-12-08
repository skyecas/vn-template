---
revisit: true
choices:
    - label: Follow the road to the tollhouse
      to: delayed-toll
choices_from: _shared/menu
---

One turn has passed, so the queue ticked as this page landed: `late_gift` counted from five down to four, and the one-turn entry fired before this node's own text was written

/if warned

`warned` landed on the way in: a delayed set writes the var exactly like a plain `/set`, so conditions read it from here on

/endif

`toll_paid` is still queued with one turn left, so it lands at the tollhouse. Queued entries hold the order they were made, and a node's own entry effects run after the tick, which means what a page writes on arrival wins over what the world did on the way in

## Back to the menu
