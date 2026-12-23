---
title: The cold case
choices_from: _shared/menu
---

Detective Marsh slides the file across the desk: three statements, one inconsistency, and a witness nobody has gone looking for. Opening the case starts a plot thread - threads are their own state that opens, takes beats and completes, each stage gating what you can do next: `thread mystery` opens it the moment the choice fires, the presence gate `not thread(mystery)` takes that choice off the list again, and beats stack behind count gates - the first clue needs only presence, the second lead needs `thread(mystery) >= 1` and moves it by two, and the witness stays out of reach until ten beats exist. `thread mystery done` is terminal.

{not thread(mystery): No thread yet: the choice to open the case is waiting below|}

/choices
- {label: Open the case file, if: "not thread(mystery)", effects: [thread mystery]}
/endchoices

{thread(mystery): The case is open, no beats recorded yet|}

/choices
- {label: Follow the first clue, if: "thread(mystery)", effects: [thread mystery +1]}
/endchoices

The first lead is a phone log entry: one number, two districts.

/choices
- {label: Chase the second lead, if: "thread(mystery) >= 1", effects: [thread mystery +2]}
/endchoices

{thread(mystery) >= 3: Three beats banked: the close choice is offered below|}

/choices
- {label: Interrogate the witness, if: "thread(mystery) >= 10"}
- {label: Close the case, if: "thread(mystery) >= 3", effects: [thread mystery done], to: thread-after}
/endchoices

## Back to the menu
