---
revisit: true
vars:
    pack: [rope, lantern]
choices:
    - label: Open the pack
      to: list-room
    - label: Count the contents (needs two items)
      to: list-full
      if: count(pack) >= 2
choices_from: _shared/menu
---

A list is an ordered set of items held in one variable: `vars: {pack: [rope, lantern]}` assigns the opening contents, so you are carrying {pack}

`count(pack)` reads how many items are in there as an ordinary number, and two items open the gated choice below from the very first moment

Membership is the other read: `pack has bread` and `pack hasnt bread` test one item, and `if: pack` is true only while the list holds something

The front matter runs on every arrival, so anything emptied elsewhere is seeded back to these two items right here

## Back to the menu
