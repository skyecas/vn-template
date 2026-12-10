---
revisit: true
vars:
    gold: 15
    score: 0
choices_from: _shared/menu
---

This page is the live demo of design 1.7 and the `line_effect_divergence`
warning: the `/set` line below runs at entry in source order, but the `/if`
draws against the state entry left behind, so the branch that *ran* and the
branch that *shows* can be two different ones.

/if gold >= 20
    /set score += 50
    The ledger credits you: the toll is covered, and score climbs to {score}.
/else
    /set score += 5
    The clerk takes a token from your purse, and score trickles to {score}.
/endif

/set gold += 10

Your gold reads {gold} now. You arrived with fifteen, so entry took the
*else* branch - the clerk's five - yet the branch you just read was the *if*
one, because display re-read gold after the `/set` landed it on twenty-five.
The sentence even shows the mismatch: it claims the toll is covered while
{score} only holds what the other branch granted.

The safe shape every other demo uses: put the `/set` *above* the `/if` that
reads it, and entry and display will always agree.

## Back to the menu
