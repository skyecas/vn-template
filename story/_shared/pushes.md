---
push: true
choices:
    - label: Use the brass pass
      to: push-gate
      if: push-demo-seen
    - label: Take the side route
      to: push-side
      if: push-route
---
