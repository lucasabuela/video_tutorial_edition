---
name: pr-artifact-tied-to-head
description: gh pr-artifact list is empty after a push; fetch the previous guide with --commit all and view --json body
metadata:
  type: reference
---

`gh pr-artifact list <pr>` only shows versions for the PR's current head commit, so it prints nothing right after a push, as if the review guide never existed.

- `gh pr-artifact list <pr> --commit all` shows it, with its number.
- `gh pr-artifact view <pr> <number> --json body --jq .body > guide.html` gets the HTML to update (`view` takes a number, not the name).
- Republish with `gh pr-artifact publish <pr> guide.html#'Guide de relecture'` after the last push (including a memory commit), so the version matches the head.
