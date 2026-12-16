---
revisit: true
title: Inline choices and anchors
choices_from: _shared/menu
choices:
    - label: Climb back to the tower's middle
      to: inline-tower
      at: tower-mid
    - label: Read from the top
      to: inline-test
---

A corridor splits around a stone pillar. A lantern hangs just within reach

/choices
- label: Take the lantern
  effects:
    - took_lantern
- label: Press on without it
  to: inline-hall
/endchoices

/if took_lantern
The lantern throws your shadow long against the stones
/else
You move by memory, counting doorways in the dark
/endif

/anchor corridor-bend

The corridor bends toward a distant draft

/if climbed_on
Footsteps above tell you the climb is not over
/endif
