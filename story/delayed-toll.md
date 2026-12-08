---
revisit: true
choices:
    - label: Pay the toll and reach the crossroads
      to: delayed-clear
choices_from: _shared/menu
---

The two-turn frontmatter entry reached zero here and fired before this node's own effects ran

/if toll_paid

The toll is paid: `toll_paid` was queued two nodes ago and lands now, in the order it was queued

/endif

Only `late_gift` is left in the queue, counting down from four to three; the next page wipes it before it ever fires

## Back to the menu
