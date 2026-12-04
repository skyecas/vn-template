---
revisit: true
choices:
    - label: Carry it back to the room
      to: list-room
choices_from: _shared/menu
---

Both gates pay off here: the counter upstairs wants two items and the room wants bread, so {pack} is what you walked in with

One variable reads three ways across those two conditions - `count(pack)` for the size, `pack has bread` for membership, `pack` alone for whether it holds anything - and a list is never compared with `==` or `>`, which the `list_types` check rejects at build time

## Back to the menu
