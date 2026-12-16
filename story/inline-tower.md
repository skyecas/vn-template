---
revisit: true
title: The tower
choices:
    - label: Descend to the hall
      to: inline-hall
---

You climb the tower stair

/anchor tower-mid

The stair levels onto a landing. A window looks out over the road you came by

/choices
- label: Keep climbing
  effects:
    - climbed_on
- label: Head back to the corridor
  to: inline-test
  at: corridor-bend
/endchoices
