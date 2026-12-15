---
name: reflect
description: At the end of a working session, turn its mistakes, corrections and discoveries into guards, documentation or memory, each in the right place. Use when the user says "reflect" or wraps up a session.
disable-model-invocation: true
---

Adapted from Lauren Tan's `reflect` skill. Principle: `docs/decisions/0012-review-agents.md`.

## 1. Collect

Go through the conversation and list, one line each:

- mistakes made, and corrections from the user;
- tests, checks or reviews that failed, and why;
- facts learned about the code, the tools or the libraries that were not written anywhere;
- decisions taken and their reason;
- steps done by hand more than once.

Drop what is trivial or already written in `CLAUDE.md`, `docs/` or the tests.

## 2. Route each lesson

Ask first: can it be made impossible or loud by code? If yes, it is a guard, and no text is
written for it.

| Lesson | Destination |
|--------|-------------|
| Can be checked by code | A guard, layers 1 to 5 of `.claude/skills/pr-review/references/guards.md` |
| A fact about the project that every contributor needs | `CLAUDE.md` (Invariants, Conventions or Commands) or the right `README.md` |
| A design choice (model, threshold, format, storage…) | A file in `docs/decisions/`, from its template |
| How the user likes to work | Claude's memory, not the repository |
| Work that cannot be done now | Listed for the user, who decides where it goes |

## 3. Propose, then apply

Show the list with each destination and the exact change, and wait for the user's go.
Then apply it: a guard is written and checked to fail without the thing it protects; a
recorded lesson with nothing applied is not done.

## 4. Summary

```
Guards: <file — what it catches>
Docs: <file — one line>
Decisions: <file — one line>
Memory: <one line>
For later: <items>
```
