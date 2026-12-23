---
revisit: true
sets: conditions-demo-seen
choices:
    - label: "Level 1 if: a list of terms"
      to: condition-level-1
      if:
        - flags-demo-seen
        - conditions-demo-seen
    - label: "Level 2 if: a list of expressions"
      to: condition-level-2
      if:
        - flags-demo-seen
        - score >= 0 or not flags-demo-seen
    - label: "Level 3 if: grouped counts"
      to: condition-level-3
      if:
        any:
          - flags-demo-seen
          - score >= 9999
choices_from: _shared/menu
---

Conditional text shows or hides whole lines based on what the reader has done, so one file can carry several versions of a scene: wrap the lines in `/if`, an optional `/else` and `/endif`, the markers themselves are stripped, only the matching lines render

Blocks nest, and `/if` takes one full level 4 expression - comparisons, `and`/`or`/`not`, parentheses and visit counters all combine in a single line; the three level entries below spell `if:` at the other levels, all: and any: and none: grouped under count keys, and mid-sentence braces pick a fragment instead of a whole line: you are reading the {conditions-demo-seen: flag-raised|flag-cleared} branch inline

/if conditions-demo-seen
This line rendered because this page raised `conditions-demo-seen` in its front matter the moment it appeared
/else
You will not see this: the flag above is already set
/endif

/if not conditions-demo-seen
Hidden: the flag is set, so this never shows
/else
This `/else` branch rendered because the condition was false
/endif

/if score >= 3 and conditions-demo-seen
This line needs a score of 3 or more from the numbers page and this page's own flag; both hold right now, so it rendered
/else
This line stays hidden until you have visited "How do I track a score or number"
/endif

## Back to the menu
