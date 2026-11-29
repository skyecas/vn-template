---
title: Achievements and the endings gallery
revisit: true
choices:
    - label: Claim the demo badge
      to: achievements-badge
      call: true
      once: true
      effects:
        - unlock demo-badge
choices_from: _shared/menu
---

Achievements are persistent badges that outlive a run, and the endings gallery counts how many of the story's endings you have found. Both live in your browser's local storage rather than in the save, so they survive restarting the story and even opening a link someone else sent you

The choice above runs `unlock demo-badge` the moment you click it and a toast slides into the corner; it is marked `once`, so the offer does not come back. The page it leads to is a tunnel: advancing pops you straight back here with the claim already spent

Open **Extras** on the title screen for the gallery itself - unreached endings show as `???`, found ones by their title, and granted achievements ticked with their names. The title screen also greets a returning reader with a recap of their last run and the counts so far

/pause 1s
/sfx success.wav
