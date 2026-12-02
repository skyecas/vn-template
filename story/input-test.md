---
revisit: true
choices_from: _shared/menu
---

# Asking the reader

A line holding nothing but `/input <var>` stops the reveal and drops a single-line field into the page; Enter or Confirm answers it and the story carries straight on

/input name

Welcome aboard, {name} - the answer is ordinary state, so `{name}` substitutions, `/if` conditions and the HUD all read it from there

/if name
Your answer came through as {name}: trimmed, capped at 64 characters, and stored in the save the moment you confirmed it
/else
You confirmed an empty answer, which is allowed: the var simply holds an empty string now
/endif

A replay never asks twice - Back, a refresh and a shared link all carry your answer in the save, so they print it as plain text instead of prompting again

Skip stops at a field it has no answer for, and Auto reading waits at one exactly the way it waits at a branching point

## Back to the menu
