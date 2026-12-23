---
sets: flags-demo-seen
choices:
    - label: How do I remove a flag I raised
      to: clear-test
    - label: How do choices carry their own effects
      to: effects-test
    - label: Go back to the continuation page
      to: next-test-2
choices_from: _shared/menu
---

Flags let a story remember what the reader has done, without forcing them down one path

The moment this page appeared, `sets: flags-demo-seen` in the front matter raised a flag of that name

Flags survive Back, saving and loading, and they live in the URL too, so a link you send someone carries the story state with it

They do nothing on their own, they only gate choices: `if:` reads them on a choice, on a menu entry or on a continuation, and this page's flag opens the conditioned exit waiting on the continuation page

If you had gone straight to any other page first, that exit would not have been there at all

/pause 1s
/sfx success.wav

Pick a door below, walk back to the continuation page, or choose anything else from the menu

---

# The flag

You raised `flags-demo-seen` on the way here

The flag rides the URL with the rest of the state, so the conditioned exit on the continuation page reads it from any page you open next

---

# The choice

Gated choices take `if:` with a single flag or a list of flags, and every flag in the list has to be set before the choice appears

## Back to the menu
