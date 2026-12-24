"""Driver-only story fixtures and generated media (docs/design.md 4.12).

These pages exist only in the scratch build, never in the production
`story/`; the drivers navigate the crash cases they set up.
"""

from __future__ import annotations

FIXTURES = {
    "story/aaa.md": """---
start: true
chapter: Menus
choices:
    - label: Message without pov metadata
      to: msg-nopov
    - label: Title from metadata
      to: title-meta
    - label: Pov without part metadata
      to: pov-nopov
    - label: Letter sheet
      to: sheet-letter
    - label: Handwriting sheet
      to: sheet-hand
    - label: Annotations demo
      to: annotations-test
    - label: Colours
      to: colour-test
    - label: Flags demo
      to: flags-start
    - label: Media demo
      to: media-demo
    - label: P3B demo
      to: p3b-hub
    - label: P3C demo
      to: p3c-hub
    - label: P3D demo
      to: p3d-input
    - label: Sprites demo
      to: sprites-test
    - label: Scene demo
      to: scene-atmosphere
    - label: After demo
      to: delayed-effects
    - label: Math demo
      to: expressions-start
    - label: Voice demo
      to: voice-test
    - label: Translations demo
      to: translations-test
    - label: Fairmath demo
      to: fairmath-test
    - label: Lists demo
      to: list-test
    - label: Storylets demo
      to: storylet-hub
      effects:
          - gold = 20
    - label: Weave demo
      to: weave-test
    - label: Threads demo
      to: thread-test
    - label: Rollback demo
      to: rollback-test
    - label: Gating demo
      to: gating-test
    - label: Unlocks demo
      to: unlock-test
---

pick a scenario
""",
    "story/msg-nopov.md": """---
choices:
    - label: Back
      to: colour-test
---

/message Bob this used to crash the renderer
""",
    "story/title-meta.md": """---
message-title: Meta Title
choices:
    - label: Back
      to: colour-test
---

/message You does the metadata title show?
""",
    "story/pov-nopov.md": """---
choices:
    - label: Back
      to: colour-test
---

/pov narrator pov marker with no pov metadata
a plain line in between
/pov narrator a second pov line
""",
    "story/sheet-letter.md": """---
choices:
    - label: Back
      to: colour-test
---

/letter The kettle is on and the door is bolted.

/letter Nothing else moves tonight.

the plain line that closes the sheet
""",
    "story/sheet-hand.md": """---
choices:
    - label: Back
      to: colour-test
---

/handwriting remember the milk

/handwriting and the blue coat
""",
    # relocated demo pages (4.38's further cuts): the battery still walks
    # each one, but the shipped story no longer offers it from the menu
    "story/sprites-test.md": """---
revisit: true
choices_from: _shared/menu
choices:
    - label: Run the sprites demo again
      to: sprites-test
---

# Who is on stage

A sprite is a named picture in `site/sprites/`; `/show` drops one into a slot and the stage holds it while the prose talks

/show guide@left

`/expr` changes the face without needing a second page: the picture on stage is whatever the last picture-bearing marker named

/expr guide@happy

Another `/show` fills another slot, so two characters can share the scene

/show rival@right

`/hide` takes one sprite off the stage, leaving the rest where they stand

/hide rival

With no value, `/expr` puts the sprite back to its default face

/expr guide

And `/hide` empties the stage again before the page ends

/hide guide

All six are display commands, not state: Back, a reload and a shared link replay them from step zero and land on the same picture. The build stops on a name with no file behind it (`missing_sprites`), and a slot that is not `left`, `center` or `right` never matches a pattern, so a typo fails as an unknown marker instead of blanking the stage

## Back to the menu
""",
    "story/voice-test.md": """---
choices_from: _shared/menu
---

# Typewriter and voice

With `typewriter: true` in `config.yaml` this line arrives one character at a time, inside the window the old line fade used

/voice blip.wav

`/voice` names the blip later lines tap while they type, at most once per `blipInterval`, and the build fails on a file that is not there

/pov rival My lines tap it too - the voice stays set until a marker clears it

/voice none

`/voice none` turns the blip off again, and every node that draws enters with a short fade and rise

## Back to the menu
""",
    "story/annotations-test.md": """---
choices_from: _shared/menu
---

# Notes, asides and the journal

`/note` pins a sticky card to the page: the marker starts the line, and the text after it is ordinary prose

/note the ledger copy goes in the blue box

/note sign it before the archive closes

Plain prose between them closes the note, exactly the rule that ends a sheet

`/aside` steps out of the scene instead of onto it: centred, italic and set in the UI font, it reads as the director's voice

/aside the rain was always meant to fall here

/aside the lamp has been broken since the first chapter

Another plain line closes the aside the same way

`/journal` files the line away without drawing anything on the page

/journal counted the shelf twice and the ledger once

/journal the blue box was empty after all

Nothing above draws those two lines, so open the `⋯` menu and pick Journal to read them back

## Back to the menu
""",
    "story/storylet-hub.md": """---
title: Market square
revisit: true
choices_from: _shared/menu
storylets:
    - storylet-vendor
    - storylet-guard
    - storylet-sky
---

Stalls crowd the square: apples stacked in a pyramid, a gate in the west
wall, a watchtower above the roofs. The guard by the gate watches your
purse more closely than the road.

You have time for one thing before you move on.
""",
    "story/storylet-sky.md": """---
title: The watchtower
storylet:
    when: saw_guard
    weight: 50
    label: Climb the watchtower
next: storylet-hub
---

The watchtower stair is a dare. From the top the whole square fits into
one glance: the gate you slipped through, the stall you skipped, the road
out of town.

The guard waves you down from below. You have now been seen twice today.
""",
    "story/storylet-guard.md": """---
title: The side gate
storylet:
    when: gold >= 5
    weight: 30
    label: Bribe the guard
next: storylet-hub
sets: saw_guard
vars:
    gold: "-15"
---

The guard at the side gate inspects your purse with professional boredom.
A coin changes hands; the gate swings open just wide enough.

You slip through, and the guard remembers your face.
""",
    "story/storylet-vendor.md": """---
title: The apple stall
storylet:
    when: gold >= 10
    weight: 10
    label: Buy an apple
next: storylet-hub
---

The vendor weighs an apple like a judge. "Ten," she says, which is more
than the apple is worth and less than the gate costs.

You buy it anyway; it is a good apple.
""",
}

# a1x1 png and two tiny silent wavs, so image/music/sfx references resolve
PNG_1PX = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
    "890000000d4944415478da63f8cf00000301010018dd8db00000000049454e44"
    "ae426082"
)


def silent_wav(seconds: float = 0.2) -> bytes:
    import io
    import wave

    rate = 8000
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(rate * seconds))
    return buf.getvalue()


# image background, looping music and an inline sfx marker
MEDIA_FIXTURES = {
    "story/media-demo.md": """---
revisit: true
image: room.png
music: theme.wav
choices:
    - label: Look closer
      to: media-zoom
    - label: Step out
      to: media-porch
    - label: Leave
      to: media-out
---

You step into the room.
/sfx door.wav
/ambience demo-loop.wav
/rain
""",
    "story/media-zoom.md": """---
revisit: false
image: none
music: none
choices:
    - label: Back
      to: media-demo
---

A faded photograph sits on the desk.
""",
    "story/media-porch.md": """---
revisit: false
choices:
    - label: Back inside
      to: media-demo
---

You step onto the porch and let the room go quiet.
/ambience none
""",
    "story/media-out.md": """---
end: true
---

You leave the room.
""",
}

# list-form choices with flag gating, used by the flags driver mode
FLAG_FIXTURES = {
    "story/flags-start.md": """---
revisit: false
choices:
    - label: Search for a key
      to: flags-key
    - label: Head straight to the door
      to: flags-door
---

A guard stands beside a locked door.
""",
    "story/flags-key.md": """---
revisit: false
sets: [got_key]
choices:
    - label: Go to the door
      to: flags-door
---

You find a key under the mat.
""",
    "story/flags-door.md": """---
revisit: false
choices:
    - label: Unlock with the key
      to: flags-end
      if: got_key
    - label: Walk away
      to: flags-end
---

The door is locked.
""",
    "story/flags-end.md": """---
end: true
---

The door swings open.
""",
}

# the P3-B playground: read marking, the skip stop rule, jump-to-step and the
# quicksave hotkeys (design 4.4); entered from the aaa.md menu
P3B_FIXTURES = {
    "story/p3b-hub.md": """---
title: The hall
choices:
    - label: Read the notice
      to: p3b-note
    - label: Take the side door
      to: p3b-inline
---

A noticeboard hangs in the hall.
""",
    "story/p3b-note.md": """---
title: The notice
choices:
    - label: Back to the hall
      to: p3b-hub
    - label: Take the side door
      to: p3b-inline
---

A yellowed notice reads "mind the step".
""",
    "story/p3b-inline.md": """---
title: The side door
choices:
    - label: Back to the hall
      to: p3b-hub
    - label: Read the notice
      to: p3b-note
---

The lamp over the side door flickers.

/choices
- label: Slip through
  to: p3b-after
/endchoices

The rest of this line never shows.
""",
    "story/p3b-after.md": """---
title: Behind the door
end: true
---

The side door closes behind you.
""",
}

# the P3-C playground: countdown pause and kill-switch, auto reading, the
# share permalink, the HUD and the route-aware recap (design 4.5)
P3C_FIXTURES = {
    "story/p3c-hub.md": """---
chapter: Alpha
title: The hub
revisit: true
choices:
    - label: Take the slow path
      to: p3c-slow
    - label: Dash across
      to: p3c-dash
      timeout: 3
      timeoutTo: p3c-late
    - label: Read a note
      to: p3c-note
    - label: Start the chain
      to: p3c-chain1
---

A courtyard with four ways out.
""",
    "story/p3c-dash.md": """---
title: Dashed
end: true
---

You dash across while there is time.
""",
    "story/p3c-slow.md": """---
title: Scenic route
end: true
---

You take the long way round.
""",
    "story/p3c-late.md": """---
title: Too late
choices:
    - label: Try again
      to: p3c-hub
---

The gate slams shut before you move.
""",
    "story/p3c-note.md": """---
title: The note
vars:
    score: 3
choices:
    - label: Back to the hub
      to: p3c-hub
---

A note pinned to the wall: score three.
""",
    "story/p3c-chain1.md": """---
chapter: Beta
choices:
    - label: Keep reading
      to: p3c-chain2
---

First page of the chain.
""",
    "story/p3c-chain2.md": """---
choices:
    - label: Keep reading
      to: p3c-chain3
---

Second page of the chain.
""",
    "story/p3c-chain3.md": """---
title: Chain end
end: true
---

The chain ends here.
""",
}


# the P3-D playground: an /input line that asks once and keeps its answer
# across a transition, a replay and a jump (design 4.6)
P3D_FIXTURES = {
    "story/p3d-input.md": """---
revisit: true
title: The first field
choices:
    - label: Carry the answer on
      to: p3d-echo
---

Two fields, one save: each `/input` line asks in turn and keeps what you type

/input name

Welcome aboard, {name} - the answer is ordinary state from here on

/input nick

And you would like to be called {nick}

/if nick
The second field held something too
/else
The second field was left empty
/endif
""",
    "story/p3d-echo.md": """---
revisit: true
title: The second page
choices:
    - label: Read the first page again
      to: p3d-input
    - label: Back to the start
      to: aaa
---

A later page reads both vars out of the save: {name}, called {nick}
""",
}
