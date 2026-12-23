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
`/atmosphere` swaps the wash colour where the frontmatter set it - the page eases over 900 ms and the wash covers the story, the stage and the vignette but never the toolbar or the status bar
/atmosphere-mood dusk * 0.5
/accent crimson
`/atmosphere-mood` scales that wash over vars the state holds, `0` clears it and `1` is the natural full - `dusk` here, halved; `/accent` retints every highlighted edge the UI wears, choice borders, links, focus rings and the status bar's marks, and the sprites on stage pick it up as a soft glow
/accent-mood 0.5
`/accent-mood` scales the glow with the same grammar, `0` fades the highlight out and `1` is the full colour, and the clear words (`off`, `none`, `reset`, `clear`) send the accent back to `theme.accentColour`
/bars off
`/bars off` drops the letterbox frame over the top and bottom of the page, under the status bar and the toolbar so the controls stay reachable
/bars
Bare `/bars` (or `/bars on`) slides the frame back; the wash and the bars ease through CSS transitions, which the reduced-motion setting flattens to instant
/atmosphere off
/accent off
The clear words hand every dial back: `/atmosphere off` washes the page to its default light and `/accent off` returns the highlight to the theme, with `/bars off` below dropping the frame again
/bars off

## Back to the menu
