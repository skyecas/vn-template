---
revisit: true
choices:
    - label: Eat the bread (needs it in the pack)
      to: list-full
      if: pack has bread
    - label: Tip out everything
      to: list-empty
      effects:
          - pack - rope
          - pack - lantern
          - pack - bread
    - label: Leave the pack at the door
      to: list-room
      effects:
          - clear pack
    - label: Back to the list page
      to: list-test
---

/set pack + bread

Bread joins the pack on entry: `/set pack + bread` appends one item, and appending is idempotent, so the same item never lands twice - you are carrying {pack}

`pack - rope` is the matching remove: it takes every occurrence of one item out, and a sign before an atom is a list op where a sign before a number would stay a numeric delta

The gated choice above reads `pack has bread`, which is true the moment you walk in because the entry line put it there

Clearing is the last spell: `clear pack` deletes the variable outright, so the only thing waiting on the way back in is the bread the entry line adds again
