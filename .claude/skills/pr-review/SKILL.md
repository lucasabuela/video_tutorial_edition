---
name: pr-review
description: Review a pull request along separate axes (correctness, standards, spec, security, minimalist) with parallel code-reviewer agents, then verify each finding, and each existing review comment, with a review-checker agent. Use when the user asks to review PR <n> or to check review comments.
disable-model-invocation: true
argument-hint: "<PR number> [--cross] [--comments-only]"
---

Review pull request `$ARGUMENTS`. Report only: never post to GitHub, never edit code.
The design is in `docs/decisions/0012-review-agents.md`.

## 1. Pin the target

```bash
gh pr view <n> --json number,title,body,baseRefName,headRefName,headRefOid,closingIssuesReferences
git fetch origin "pull/<n>/head" "<baseRefName>"
git diff --stat "origin/<baseRefName>...<headRefOid>"
```

Stop here if the PR, the SHA or the diff is missing or empty. For a stacked PR, the base is
the previous branch of the stack, not `main`: review only this PR's own commits.

Create one read-only checkout for the checkers:
`git worktree add --detach "$SCRATCH/pr-<n>-<short sha>" <headRefOid>`, where `$SCRATCH` is
the session's scratchpad directory.

If the PR is part of a stack (another open PR has this PR's head branch as its base), find
the top of the stack by following `gh pr list --base <head branch>` up, and create a second
checkout at its head: `$SCRATCH/stack-top-<short sha>`. Reviewers of a stack often describe
code that only lands in a later PR. Remove every checkout at the end (`git worktree remove`).

## 2. Choose the axes

Count changed lines, without lock files and generated files:

| Size | Axes |
|------|------|
| under 50 lines | correctness |
| 50 to 200 lines | correctness, standards, spec |
| over 200 lines | correctness, standards, spec, minimalist |

Add security whenever the diff touches `backend/api/`, uploads, authentication, settings,
`.env*`, Dockerfiles, CI, or dependencies (`pyproject.toml`, `uv.lock`, `package*.json`).
`--comments-only`: skip to step 4 with the existing review comments only.

## 3. Run the axes in parallel

Start one `code-reviewer` per axis, all in the same message. Each prompt contains:

- the axis and its brief, pasted from `references/axes.md`;
- the head SHA, the base ref and the diff command;
- the sources for that axis, pasted or as paths (the agent has no other context):
  - correctness: the `## Invariants` section of `CLAUDE.md`;
  - standards: `CLAUDE.md`, the paths of `docs/decisions/*.md`, `tests/test_architecture.py`,
    and `references/smells.md` pasted in full;
  - spec: the PR body, the linked issues (`gh issue view`), and
    `docs/fiche_description_initiale_fournie.md`;
  - security: nothing more, the agent loads the `security-audit` skill;
  - minimalist: the PR body (the intent to preserve).

`--cross`: run the correctness axis with Codex instead, so that a different model reviews
code mostly written by Claude:
`codex exec --sandbox read-only -C "$SCRATCH/pr-<n>-<short sha>" "<same prompt>"`.
If Codex fails, say so in the report and run the `code-reviewer` instead.

## 4. Verify every finding

Collect the findings of step 3 and the existing review comments:

```bash
gh api "repos/{owner}/{repo}/pulls/<n>/comments" --paginate
gh api "repos/{owner}/{repo}/pulls/<n>/reviews"
```

Skip replies (`in_reply_to_id`) and comments that ask a question rather than claim a defect:
list those for the user to answer. A long comment that makes several independent claims
(one per decision file, for example) is split into one check per claim. Start one
`review-checker` per finding, all in the same message, with the finding, the path of the
checkout of step 1 and, for a stack, the path of the stack-top checkout. Do not pass `model`:
the agent file sets it.

Re-read yourself, in the code, every UNSURE and PARTIAL, every case where the checker
contradicts the reviewer, and every "does not exist" (grep the whole checkout and the stack
top). Give your own verdict and say it is yours. A claim true only in a later PR of the stack
is reported as "valid in #<m>", not as wrong.

## 5. Find the author of each valid finding

For each VALID or PARTIAL finding, run `git blame -L <line>,<line> <headRefOid> -- <file>`,
then `git show -s --format=%B <commit>`. The bug is agent-written when the commit message has
a `Co-Authored-By: Claude` trailer. Then suggest the guard that would have stopped it,
choosing the first layer that fits in `references/guards.md`.

## 6. Report

```
## PR #<n>: <title> (<short sha>, <lines> lines, axes: …)

### Correctness | Standards | Spec | Security | Minimalist   (one section per axis run)
| # | Location | Finding | Verdict | Severity | Agent-written | Suggested guard |

### Existing review comments
| Comment | Location | Verdict | Reasoning |

### Questions for the author      (comments that are not defect claims)
### Rejected                      (INVALID findings, one line each with the reason)
### Summary                       (count per axis and the worst finding within each axis)
```

Never merge or re-rank findings across axes: a change can pass one and fail another, and a
single ranking hides that. Then ask the user which findings to fix with `/fix-finding`.
