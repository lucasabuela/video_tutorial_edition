# 0012 — Review agents and lessons encoded in structure

- Date: 2026-12-15
- Status: proposed

## Context

Most of the code is written with coding agents and reviewed by agents. Reviews of the pilot PRs found real bugs (a worker that stops for good after one database error, regression tests that never run), but nothing stopped the same kind of bug from being written again. A single reviewer mixes kinds of problems and ranks them together, so a convention issue can hide a broken behaviour. A review comment written by a model can also be wrong, and checking each one by hand is slow.

The number 0012 follows 0010 and 0011, which are in open pull requests.

## Decision

- **Review along separate axes.** `/pr-review <n>` (`.claude/skills/pr-review/`) starts one `code-reviewer` agent per axis, in parallel and each with a fresh context: correctness, standards, spec, security, and minimalist for large diffs. The axes are reported separately and never re-ranked together. The split comes from Matt Pocock's `code-review` skill (Standards and Spec); the correctness and minimalist briefs come from the reviewer lenses of Lauren Tan's `adversarial-review` skill. The security axis uses Cloudflare's `security-audit` skill, installed by each developer in `~/.claude/skills/` (or `~/.codex/skills/`).
- **Reviewers.** `code-reviewer` runs on Sonnet with high effort, in its own temporary worktree, with read-only tools: it cannot edit, start agents, run tests or post to GitHub. Tests are not run during a review because reviewers run in parallel and would share the test database, which the tests empty, and `data/`.
- **Every finding is checked.** One `review-checker` on Haiku per finding and per existing review comment answers VALID, PARTIAL, INVALID or UNSURE from the code at the reviewed commit, trying to refute the claim first. Haiku is cheap enough to check each comment separately but weaker on concurrency and state, so it may answer UNSURE, and the main session re-reads every UNSURE and PARTIAL. `--cross` runs the correctness axis with Codex, so that a different model reviews code mostly written by Claude.
- **Encode lessons in structure** (Lauren Tan's principle). A fixed bug comes with a guard that fails on the old code: a regression test, then if the kind of bug can recur, a structural test, a lint rule, a pre-commit or CI check, or a Claude Code hook. A line in `CLAUDE.md` is the last resort, because written rules are the ones that get ignored. `/fix-finding` applies this, test first. A bug is agent-written when the commit that introduced it has a `Co-Authored-By: Claude` trailer; a mistake in how the agent works, rather than in the code, is guarded by a hook.
- **Reflect at the end of a session.** `/reflect` routes each lesson to a guard, `CLAUDE.md`, `docs/decisions/` or Claude's memory, after the user approves.
- The three skills run only when a user types them (`disable-model-invocation`).

## Consequences

- A full review costs several Sonnet runs plus one Haiku run per finding, and takes minutes. Small diffs run fewer axes.
- Reviews report; nothing is posted to GitHub without the user.
- `/pr-review` is not called `/code-review`, which is a built-in command.
- The security axis needs the `security-audit` skill to be installed locally; without it, the reviewer says so.
- The guards will grow the test suite and the lint configuration; each must stay fast.
