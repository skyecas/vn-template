---
title: The loop's far side
chapter: Story state
revisit: true
choices:
    - label: Come back to the start
      return: true
---

The path behind you already holds this run's picks, so the start page counts as revisited: a choice back to a visited node hides unless the target declares `revisit: true`, and the start page does

This edge is a `return`, so it pops the call rather than picking a new step - the pop records no pick of its own, which is why the badge never lands on it

Step back and the mark is waiting on the choice you took, with its sibling still perfectly live
