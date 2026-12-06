---
title: The lighthouse
revisit: true
choices_from: _shared/menu
---

The lamp room smells of kerosene and salt.

Three wicks wait on the ledge, each frayed differently.

Below, the ferry horn sounds twice: someone is waiting on the jetty.

/choices
- label: Trim the wick
  effects:
    - wick_trimmed
  then: |
    You shear the frayed end; the flame catches and holds.
- label: Leave it burning
/endchoices

/if wick_trimmed
The steadied flame paints the glass in slow circles.
/else
The flame gutters whenever the wind finds the vent.
/endif

## Back to the menu
