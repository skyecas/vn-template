---
revisit: true
choices_from: _shared/menu
choices:
    - label: Run the sprites demo again
      to: sprites-test
---

# Who is on stage

A sprite is a named picture in `src/sprites/`; `/show` drops one into a slot and the stage holds it while the prose talks

/show guide@left

`/expr` changes the face without needing a second page: the picture on stage is whatever the last picture-bearing marker named

/expr guide@happy

Another `/show` fills another slot, so two characters can share the scene

/show rival@right

`/hide` takes one sprite off the stage, leaving the rest where they stand

/hide rival

With no value, `/expr` puts the sprite back to its default face

/expr guide

And `/hide` empties the stage again before the page ends

/hide guide

All six are display commands, not state: Back, a reload and a shared link replay them from step zero and land on the same picture. The build stops on a name with no file behind it (`missing_sprites`), and a slot that is not `left`, `center` or `right` never matches a pattern, so a typo fails as an unknown marker instead of blanking the stage

## Back to the menu
