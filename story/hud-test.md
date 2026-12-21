---
vars:
    coins: 12
choices:
    - label: Fill the bar to the stop
      to: hud-2
choices_from: _shared/menu
---

# Stat bars

The bottom bar has been drawing `score` as text since the story set it; `coins` takes the other form - `hud_bars: {coins: 50}` in config.yaml turns it into a bar, sitting after the text entries in config order

Each bar is a label, a track, a fill and a value: the fill covers the value over the max, clamped at both ends, and the value reads `12/50` in the same x/y shape the stats panel counts in. Set to zero the track draws empty - the slot is there, only the magnitude is nothing - and a var nobody has set leaves the slot out entirely, exactly like a `hud:` entry

Numbers only: a boolean or string would leave its slot out too, because a bar measures magnitude, and an entry whose max is not a positive number draws nothing at all - the engine guards its own config rather than failing the build over it

Pick the choice below and the next page sets fifty-two coins, which the bar reads back as `50/50`
