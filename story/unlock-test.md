---
revisit: true
choices:
    - label: Wedge the door open
      to: unlock-wedge
      once: true
      effects:
        - unlock secret-door
    - label: Slip through to the other side
      to: unlock-bonus
      if: unlocked(secret-door)
      lock: The door only yields for a session that has already **wedged** it open
choices_from: _shared/menu
---

This page is the live demo of design 4.3's persistent unlocks: `config.yaml`
declares `secret-door` under `unlocks:`, the `unlock secret-door` effect on
the wedge pick grants it, and the `unlocked(secret-door)` condition reads it
back - in the block below and on the gated pick.

/if unlocked(secret-door)
The door stands open: the grant lives in `localStorage`, so reload, restart
or come back tomorrow and it is still open. The Extras panel lists
`secret-door` by its full title now, no longer behind `???`.
/else
The door is shut. Its lock answers only to a session that has already
**wedged** it open - take the wedge pick below and this branch swaps over
on the way back.
/endif

The gated pick never vanishes: while `unlocked(secret-door)` is false it
sits disabled with its `lock:` reason printed under the label, and the
moment the grant lands it goes live - the same visibility rules as any
other `if:`, backed by state that outlives the run. Wedge the door and the
grant pops an `Unlocked: The secret door` toast; walk back, then reload
the page: the door stays open because the grant wrote `meta.unlocks`, not
the run's save. A shared link replays its own run's gates like any other
flag but never writes your meta - finish a session with the door open and
every later session of yours starts with it open too.

## Back to the menu
