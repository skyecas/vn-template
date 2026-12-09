---
title: Counting house
revisit: true
choices:
    - label: Earn ten more (gold += 10)
      to: expressions
      effects:
          - gold += 10
    - label: Pay the toll (needs gold + 5 >= 20)
      to: expressions-gate
      if: gold + 5 >= 20
choices_from: _shared/menu
---

/set score = base * 2 + 1

The clerk re-stamps the ledger every time you return: that line effect runs on
entry, so {score} is always twice {base} plus one no matter how often this page
is revisited

`gold` sits at {gold}. The first choice adds ten with the compound assignment
`gold += 10`, sugar for `gold = gold + 10` - one assign whose value reads the
old gold before overwriting it

The toll gate opens only once the arithmetic clears: `if: gold + 5 >= 20` is
false at {gold} now, and the reader can watch it flip after earning enough

## Back to the menu
