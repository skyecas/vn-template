---
title: The cold case
revisit: true
choices_from: _shared/menu
---

Detective Marsh slides the file across the desk: three statements, one
inconsistency, and a witness nobody has gone looking for.

Opening the case starts a plot thread. Threads are their own state: they
open, take beats, and complete, and each stage gates what you can do next.
`thread mystery` opens it the moment the choice fires, the presence gate
`not thread(mystery)` takes that choice off the list again, and beats stack
behind count gates: the first clue needs only presence, the second lead
needs `thread(mystery) >= 1` and moves it by two, and the witness stays
out of reach until ten beats exist. `thread mystery done` is terminal.

/if thread(mystery)
The mystery thread is live; the gates below read its beat count
/else
No thread yet: the choice to open the case is waiting below
/endif

/choices
- label: Open the case file
  if: "not thread(mystery)"
  effects:
    - thread mystery
/endchoices

Marsh turns the first page.

/if thread(mystery)
The case is open, no beats recorded yet
/endif

/choices
- label: Follow the first clue
  if: "thread(mystery)"
  effects:
    - thread mystery +1
/endchoices

The first lead is a phone log entry: one number, two districts.

/if thread(mystery) >= 1
The trail has footsteps now
/endif

/choices
- label: Chase the second lead
  if: "thread(mystery) >= 1"
  effects:
    - thread mystery +2
/endchoices

Two names in the same cab, twenty minutes apart.

/if thread(mystery) >= 3
Three beats banked: the close choice is offered below
/endif

/choices
- label: Interrogate the witness
  if: "thread(mystery) >= 10"
- label: Close the case
  if: "thread(mystery) >= 3"
  effects:
    - thread mystery done
  to: thread-after
/endchoices

## Back to the menu
