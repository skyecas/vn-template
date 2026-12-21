---
vars:
    coins: 52
choices_from: _shared/menu
---

# Fifty and no further

This page's front matter set `coins: 52` the moment it appeared, and the bar reads `50/50`: the fill cannot cover more than the track and the value clamps with it, so past the max the bar simply stops

Everything about the bar is config: `hud_bars` names the vars and the numbers that fill them, `hud:` keeps the plain `name: value` text entries, and a var named in both lists draws as its bar - one slot, not two

Pick from the menu below to go somewhere else - every other page draws the bar the same way
