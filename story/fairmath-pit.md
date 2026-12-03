---
revisit: true
choices:
    - label: Get back up to the line (trust +10)
      to: fairmath-room
      effects:
          - trust %+ 10
    - label: Stay down a while (trust -40)
      to: fairmath-pit
      effects:
          - trust %- 40
choices_from: _shared/menu
---

The floor is down here: `%-` cannot take a stat below 0, so `trust %- 40` from 20 lands on 0 rather than -20

{trust} is where you left it - press Stay down again and it holds at 0, because a clamped stat has nowhere lower to go

A condition can never read a negative trust either, which is what makes the floor worth checking: the bound rules it out before the story runs

## Back to the menu
