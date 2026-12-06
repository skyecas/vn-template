---
title: Case closed
revisit: true
threads: [epilogue]
choices_from: _shared/menu
---

Marsh nods once and the file drops into the drawer marked solved.

/if thread_done(mystery)
The mystery thread reads done: beats are frozen and the close choice is gone for good
/else
The mystery is still live - you reached this page without completing it
/endif

/if thread(epilogue)
The epilogue thread opened itself on entry from frontmatter `threads: [epilogue]`, with zero beats so far
/endif

/if visited(thread-test)
You came from the case file page: bare `visited(id)` parses at last, so this line rendered
/endif

## Back to the menu
