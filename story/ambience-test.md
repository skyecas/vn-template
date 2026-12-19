---
choices_from: _shared/menu
---

/ambience demo-loop.wav

That marker is alone on its line and names a file in `src/audio/`, so a second loop now runs under the page

The bed is line state like `/weather`: it carries across nodes until another `/ambience` changes it, and it shares the volume slider and mute with everything else

/ambience none

`none` stops the bed - `reset` and `clear` are the same stop words `/voice` uses

The bed dies with the view, so a reload or a shared link starts silent and the replayed markers rebuild it, exactly like the weather

---

# Sound beds

`/ambience` loops a file as a second layer under the node's music; the marker owns the whole line and `none` takes it off again

## Back to the menu
