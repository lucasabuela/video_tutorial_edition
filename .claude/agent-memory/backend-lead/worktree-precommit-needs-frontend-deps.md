---
name: worktree-precommit-needs-frontend-deps
description: In a fresh worktree, pre-commit --all-files fails on biome/tsc until `npm --prefix frontend ci` is run
metadata:
  type: project
---

In a fresh agent worktree, `uv run pre-commit run --all-files` fails on the `biome check` hook ("npx canceled due to missing packages") and on `tsc` ("tsc: command not found"). The cause is that `frontend/node_modules` is missing, not a problem in the code.

**Why:** worktrees do not share `node_modules`. `uv` creates its `.venv` by itself, but npm does not install the frontend dependencies.

**How to apply:** run `npm --prefix frontend ci` (about 1 min) before the first pre-commit run in a new worktree. After that, all 11 hooks pass. Seen on 2026-12-16.
