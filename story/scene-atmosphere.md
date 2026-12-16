---
revisit: true
choices_from: _shared/menu
choices:
    - label: Light the scene again
      to: scene-atmosphere
vars:
    dusk: 0.6
atmosphere: midnightblue
atmosphere-mood: dusk
accent: gold
accent-mood: 1
bars: true
---

# Light the scene

This node came in already lit: its frontmatter laid a `midnightblue` wash scaled by `atmosphere-mood: dusk`, retinted the highlight `gold` at `accent-mood: 1` and slid the letterbox bars up with `bars: true`. All five dials are display state, so Back, a reload and a shared link rebuild them from step zero

/atmosphere black

`/atmosphere` swaps the wash colour where the frontmatter set it - the page eases over 900 ms and the wash covers the story, the stage and the vignette but never the toolbar or the status bar. Its natural strength is a 45% cap, so the light changes while the theme's colours still read through it

/atmosphere-mood dusk * 0.5

`/atmosphere-mood` scales that wash: `0` clears it, `1` is the natural full, and the term is `name`, `name op name` or `name op number` over vars the state holds - `dusk` here, halved. The term is read when the marker runs, so a later `/set` repaints on the next marker or node rather than live

/accent crimson

`/accent` retints every highlighted edge the UI wears - choice borders, links, focus rings, the status bar's marks - and the sprites on stage pick it up as a soft glow that grows with the mood. The clear words (`off`, `none`, `reset`, `clear`) send it back to `theme.accentColour`

/accent-mood 0.5

`/accent-mood` scales the accent with the same grammar: `0` fades the highlight out, `1` is the full colour it started as

/bars off

`/bars off` drops the letterbox frame; bare `/bars` (or `/bars on`) slides it back over the top and bottom of the page, under the status bar and the toolbar so the controls stay reachable

/bars

The frame is back. The wash and the bars ease through CSS transitions, which the reduced-motion setting flattens to instant - the same settlement the background crossfade relies on

/atmosphere off

`/atmosphere off` (with `none`, `reset` or `clear`) washes the page back to its default light

/accent off

`/accent off` hands the highlight back to the theme, and the menu below reads in the default colours again

/bars off

## Back to the menu
