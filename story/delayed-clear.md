---
revisit: true
choices_from: _shared/menu
---

This page entered with `late_gift` still pending at two turns left, then wiped the queue on the way in

/after clear

`/after clear` (with `none`, `reset` or `off`) empties everything still queued, so nothing from the earlier pages will ever land; the var it would have written stays unset

/if late_gift

The gift lands after all

/else

The gift never lands, because the queue was wiped before its count ran out

/endif

## Back to the menu
