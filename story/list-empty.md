---
revisit: true
choices:
    - label: Look inside (needs something in it)
      to: list-full
      if: pack
    - label: Go back to the room
      to: list-room
choices_from: _shared/menu
---

Everything came out, and the pack holds {pack}

That is the empty-list rule: a list that is set but holds nothing prints `nothing` instead of vanishing, because the variable is still there and still a list

`if: pack` above reads the same rule from the other side - an empty list is false, so the choice gated on it stays hidden until something is back in there

`clear pack` is the other way out and it is not the same thing: clearing deletes the variable, so a line would keep its own placeholder rather than printing nothing

## Back to the menu
