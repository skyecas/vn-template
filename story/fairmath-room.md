---
revisit: true
choices:
    - label: Hold the line (trust +10)
      to: fairmath-room
      effects:
          - trust %+ 10
    - label: Take the blow (trust -40)
      to: fairmath-pit
      effects:
          - trust %- 40
    - label: Ask the keeper for help (needs trust 80)
      to: fairmath-help
      if: trust >= 80
choices_from: _shared/menu
---

This room sets nothing on entry, so {trust} is whatever the last choice left it at - the stat moves and then stays moved

`effects:` on a choice is the second spelling of the same grammar, so `trust %+ 10` here works exactly like it does in the front matter

`%+` cannot go above 100: keep holding the line and watch {trust} stop climbing at the ceiling

At 80 or more the keeper offers a way out, gated on `if: trust >= 80`

## Back to the menu
