---
transition: drop
choices:
    - label: Land in the next style
      to: transitions-2
choices_from: _shared/menu
---

# Node transitions

This page fell into place from just above: `transition: drop` on the front matter names the entrance, and the node drew with it the moment it appeared

Five styles are on offer: `rise` (the default fade-and-rise every page behind you used), `fade` (the same without the move), `drop`, `zoom` (a scale-up beat) and `none` (no entrance at all) - one duration, one curve, only the shape of the move changes

The guards outrank the style: reduced motion, Skip and a `nodeTransitionTime` of zero all draw instantly whatever the front matter asks for, because the class never lands

Pick the choice below to land in another style, or take the menu anywhere else
