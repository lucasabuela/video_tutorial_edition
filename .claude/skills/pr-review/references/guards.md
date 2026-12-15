# Guards

A guard makes a bug impossible to write again, or makes it fail loudly at once. Choose the
first layer that can catch the bug; a later layer is only for what the earlier ones cannot
express. See `docs/decisions/0012-review-agents.md`.

| Layer | Catches | Where | Example |
|-------|---------|-------|---------|
| 1. Regression test | One behaviour that was wrong | `tests/…`, mirroring the code | A test that fails with the old code: the worker survives a database error |
| 2. Structural test | A rule about the code's shape: imports, names, layout | `tests/test_architecture.py` or a new `tests/test_<rule>.py` that parses the code | `backend/rendering` does not import `agent` |
| 3. Lint or type rule | A pattern in any file | Ruff rule in `pyproject.toml`, Biome rule in `frontend/biome.json`, stricter types | Enable a Ruff rule family; a `NewType` for a time interval |
| 4. Pre-commit or CI check | A rule on files rather than code | `.pre-commit-config.yaml`, `.github/workflows/` | Tests outside `testpaths` fail the build |
| 5. Claude Code hook | An agent action, not code | `.claude/settings.json`, `PreToolUse` hook | Refuse `alembic` commands that modify a merged migration |
| 6. Written rule | Only what needs judgement | `CLAUDE.md`, with an example of the failure | Last resort: textual rules are the ones that get ignored |

Rules:

- The guard must fail on the old, buggy code. Check it before the fix: run the new test or
  check, see it fail, then fix.
- A guard that cannot be written as code (layer 6) says so and why.
- A guard must not slow the checks much: a structural test reads files, it does not start
  services.
