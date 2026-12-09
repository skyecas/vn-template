---
title: Toll gate
revisit: true
choices:
    - label: Slip back to the counting house
      to: expressions
choices_from: _shared/menu
---

/set gold -= 5

The toll is debited on entry: `gold -= 5` desugars to `gold = gold - 5`, the
same self-referencing assign the hub's `+=` used. You pay {gold} after the toll

/set score = gold * 2 + 1

`score = gold * 2 + 1` recomputes from the new gold: {score} tracks the
arithmetic, `*` binding tighter than `+` so it reads `(gold * 2) + 1`

/set half = gold / 2
/set doubled = half * 2

Division is true division, so `gold / 2` of an odd gold keeps the decimal:
{half} doubles straight back to {doubled} through `*`

/set doubled *= 2
/set half /= 2

The compounds work the same way: `*=` and `/=` read the target's old value
before writing, so {doubled} climbed again while {half} dropped again

/after 2 gold += 5

The last line queues `gold += 5` two turns out: the expression evaluates
against the state as it stands when the queue fires it, not the one that
queued it

## Back to the menu
