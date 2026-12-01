---
chapter: Timed choices
title: The collapsing bridge
revisit: true
choices:
    - label: Run for the far side
      to: timed-safe
    - label: Grab the chest
      to: timed-loot
      timeout: 5
      timeoutTo: timed-loss
---

The bridge is coming down and the chest sits at its middle; the thin bar above the choices is your five seconds

Click "Grab the chest" while the bar still has time in it and the loot is yours - let it run out and the bridge comes down on you instead

The Timed choices switch in Settings is the kill-switch: turn it off and no clock starts, the page just waits for your click
