---
revisit: true
choices_from: _shared/menu
---

# Juice for the stage

Five markers give transitions weight, and all five are display commands like `/show`: Back, a reload and a shared link replay them from step zero

/move right

`/move` styles every `/show` that follows - this one slides guide in from the right edge while it fades up. `/move off`, the default, fades in place, and the style holds until the next `/move`

/show guide@right

`/flip` mirrors a sprite; `config.yaml` decides what the verb does. The default `mirror` toggles a persistent flip that survives a hide and a re-show, `scale` plays a zoom-pop instead, and `none` makes it a no-op

/flip guide

`/shake` rattles every layer of the page for a third of a second. The optional number is the amplitude in pixels, clamped to 60, and defaults to `shakeScale` in `config.yaml`

/shake 14

`/flash` drops a full-screen overlay in a colour - white when none is named - and fades it out over `fadeDuration`

/flash

Backgrounds gained a transition word too: the plain `/background` crossfades over `backgroundTransitionTime` as it always has, and `cut` hard-cuts the page the way a flashback should

/background black cut

The slide, the shake, the flash and the `scale` zoom all stand down when the reader asks for reduced motion or while skip-read runs; the mirror and the cut are state rather than motion, so they always apply. Every bad value - `/move sideways`, `/shake hard` - never matches its pattern and fails as an unknown marker instead of printing markup at the reader, and `juice_config` stops a build on a bad `flip` or `shakeScale` in `config.yaml`

## Back to the menu
