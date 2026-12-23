---
choices_from: _shared/menu
---

Settings live behind the Settings button in the toolbar, and everything in them is remembered in localStorage, so they survive a refresh and come back next session

The Title button on the toolbar parks the run behind the title screen: nothing moves, the address bar still reopens this exact moment, and Continue puts you back on the same line; New story starts over

Every choice you make is autosaved too, so a fresh visit with no link in the address bar still offers Continue on the title screen

/pause 1s

The panel gives you story speed, font size, reduced motion, high contrast text, volume, mute, and a Reset row

The Presentation row is a kill-switch over the author's default: Auto leaves every page to its own front matter and config, while Book or Classic textbox pins the whole run to that mode until you choose Auto again

Transition speed scales the node entrances, fades, weather shifts and background changes together - at 100 the story's own timings run untouched, at 0 everything swaps instantly, and Reduce motion still outranks the slider

Reset reaches in stages: restarting the story or resetting the settings applies at once, while removing achievements, clearing saves, clearing personal stats or clearing the whole cache each ask in a confirmation first, because those four cannot be undone

New stories also start kinder than they used to - Auto reading on, story speed at 15ms a character, music at half volume, and every choice fading in as one group rather than one at a time

The story speed slider changes how fast the story text appears, and you can move it at any time, even mid-page

The font size slider scales the story text itself from 80% to 160% in steps of 5, while the toolbar and panels keep their own sizes

While a choice is on screen the story waits for you, so a slow setting never rushes you past anything

/sfx confirm.wav

The look of the story itself, fonts and colours, is the author's side of settings and lives in config.yaml rather than this panel

---

# Reader settings

Story speed, font size, reduced motion, high contrast, volume, mute and the reset row, all persisted per reader

## Author settings

The `theme:` block of config.yaml sets fonts, colours, the accent colour, corner radius and the POV style before a reader ever touches anything

Its chrome keys rebase the frosted surfaces - panels and the title screen, toolbar and bottom bar, the achievement toast - while choice buttons take their own colour, and `custom:` sets any other CSS variable the engine does not name

## Back to the menu
