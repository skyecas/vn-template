---
title: The loop
chapter: Story state
revisit: true
choices:
    - label: Walk the short loop
      call: true
      to: marker-loop
    - label: Turn another lap
      to: marker-test
choices_from: _shared/menu
---

A choice the run has already taken wears a mark when it is offered again: revisit loops and hub returns stop feeling like Groundhog Day

The mark derives from what the state already records - for every step where a pick sits, the renderer keys it as the leaving node, its variant and the pick index, exactly the triple the echo reads, and stamps a badge on any live choice whose key matches

It is not a consumption: `once` still hides, `menu:` copies still hide on visit, and a mark can sit on a choice that is perfectly live - it says "you took this before", it does not stop you taking it again

Take the loop below and come back the other side, or turn another lap in place; either way the second visit shows the choice you took badged while its sibling stays live
