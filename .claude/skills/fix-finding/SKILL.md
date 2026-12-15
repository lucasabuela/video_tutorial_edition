---
name: fix-finding
description: Fix one verified review finding test-first, and add the guard that stops the same bug from being written again. Use after /pr-review, when the user picks a finding to fix.
disable-model-invocation: true
argument-hint: "<finding: PR number and #, comment URL, or description>"
---

Fix the finding `$ARGUMENTS`. Principle: `docs/decisions/0012-review-agents.md`
(encode lessons in structure). Guard layers: `.claude/skills/pr-review/references/guards.md`.

## 1. Restate and locate

State the claim in one sentence and the branch it belongs to. In a stack of PRs, fix on the
branch that introduced the code (find it with `git blame` and `git branch --contains`), then
rebase the branches above it; ask the user before rebasing or force-pushing anything.
If the finding is not VALID yet, verify it first: no fix for an unverified claim.

## 2. Prove it fails

Write the smallest regression test that reproduces the bug, run it, and show that it fails
for the reason in the claim, not for another one (import error, fixture, database not up).
If the bug cannot be reproduced by a test, say why before going on.

## 3. Fix

Make the smallest change that makes the test pass and respects the invariants of `CLAUDE.md`.
Run the test, then the relevant checks (`uv run pytest`, `uv run pre-commit run --all-files`,
`npm --prefix frontend run build` for frontend code).

## 4. Guard the bug class

Ask: is this one bug, or a kind of bug that can come back elsewhere? Find the other places
with `grep` or a structural search. Then choose the first layer of `guards.md` that catches
the whole kind, not only this instance:

- The regression test of step 2 is layer 1 and is always kept.
- If the kind can recur, add a guard at layer 2 to 5 as well, and check that it fails on the
  old code (`git stash` the fix, run the guard, `git stash pop`).
- If the bug was agent-written (`Co-Authored-By: Claude` in the blamed commit) and comes from
  how the agent works rather than from the code (a command it ran, a step it skipped),
  prefer a layer 5 hook.
- Use layer 6 (a line in `CLAUDE.md`) only when nothing else can express it, with an example
  of the failure.

## 5. Report

```
Finding: <claim>
Test: <file::test> — failed before, passes now
Fix: <files>
Guard: <layer, file> — fails on the old code: yes/no
Other instances found: <list or none>
Checks run: <commands and results>
```

Do not commit or push unless the user asks. If they do, one commit per finding: the test, the
fix and the guard together, with the finding in the message.
