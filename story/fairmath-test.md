---
revisit: true
vars:
    trust: 50
    grit: "%+30"
choices:
    - label: Step into the trial
      to: fairmath-room
choices_from: _shared/menu
---

Fairmath keeps a stat inside `0..100`, the way ChoiceScript does: `trust %+ 10` moves it up, `trust %- 25` moves it down, and neither can push it past the ends

Your trust starts at {trust}, because a plain number in `vars:` assigns the opening value - the front matter runs every time you arrive

`grit` opens with the fairmath spelling instead: `vars: {grit: "%+30"}` adds 30 to a stat nothing has set, so it reads {grit} now and climbs by 30 each time you come back, until the clamp holds it at 100

The next room moves trust through a choice's `effects:` - up to the ceiling, down into the pit that floors it - and the keeper beyond adds a `/set` bonus on the way in

Clamped, a stat is an ordinary variable: it substitutes into a line like any other var, `if: trust >= 80` gates a choice in the room, and `hud: [trust]` in `config.yaml` would carry it to the bottom bar

## Back to the menu
