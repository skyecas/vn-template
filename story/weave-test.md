---
title: The guard's post
revisit: true
choices_from: _shared/menu
choices:
    - label: Read the guard's post again
      to: weave-test
---

A guard dozes beside a brazier at the mouth of the pass; his purse hangs loose and his attention does not

/choices
- label: Slip past him
  effects: [sneaked_past]
  then: |
    You ease around the sleeping guard without a sound
    /set slipped_by
    /choices
    - {label: Pocket his dropped coin, effects: [gold = 5], then: The coin warms in your palm}
    /endchoices
- {label: Wake him, to: weave-after}
- label: Hold your breath and walk on
/endchoices

The brazier crackles at your back: the gather picks up here for every path{slipped_by: - you slipped past while the ember died | - nobody has passed yet}

/if sneaked_past
The road ahead lies quiet while the guard sleeps on; you are past the post before the ember dies
/else
The guard stirs as you pass, then settles again
/endif
