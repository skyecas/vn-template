---
chapter: Structure and data
sets:
    - push-demo-seen
    - push-route
choices:
    - label: Slip into the side passage
      to: push-2
      effects:
          - clear push-route
choices_from: _shared/menu
---

A pushed choice is defined once and rides along: `story/_shared/pushes.md` carries `push: true`, and while its gate passes the compiler appends its choices to every page's list, even pages that never mention them

Entering this page raised `push-demo-seen`, so "Use the brass pass" sits right here and on every page after it - this list, the hub, anywhere you wander - and taking it anywhere spends it everywhere at once

The second carried choice rides on `push-route`, which this page raised too; the authored choice below clears that flag through its own effects, so the carried choice is invalidated on every page without the pushed one ever being picked

Take the pass now to see it vanish from the whole story, or slip into the side passage first and watch the other carried choice disappear instead

Pick one below
