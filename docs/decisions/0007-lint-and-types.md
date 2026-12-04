# 0007 — Lint, formatting and type checks

- Date: 2026-12-04
- Status: proposed

## Context

Only the frontend types were checked (`tsc` in `npm run build`). Python had no linter, formatter or type checker, so style and some bugs were left to reviews. The frontend uses TypeScript 7, whose compiler is a native binary without the JavaScript API that typescript-eslint needs.

## Decision

- **Python lint and format:** Ruff, configured in `pyproject.toml`, replaces flake8, isort, pyupgrade and Black with one tool. Rule families: `E`/`W` (pycodestyle), `F` (Pyflakes), `I` (import order), `B` (bugbear: likely bugs), `UP` (syntax for Python 3.13), `SIM` (simplifications), `ASYNC` (blocking calls in async code, relevant to the upload code) and `RUF`. Default line length (88).
- **Python types:** mypy with `strict = true` on `backend`, `agent` and `tests`. SQLAlchemy 2 is typed natively (`Mapped[...]`), so no plugin is used. Tests are also strict: fixing them needed few changes, and a test with wrong types can hide a wrong call. Pyright is stricter on inference and faster, but mypy is the reference checker and its strict mode is well documented; Pylance (pyright) remains available in editors.
- **Frontend lint and format:** Biome, configured in `frontend/biome.json` (recommended rules, plus the React hook rules as errors). typescript-eslint cannot run with TypeScript 7. Biome needs neither the TypeScript API nor plugins, and formats in the same pass. It does not check types: `tsc` still does (`npm run typecheck`). The formatter keeps the existing style (double quotes, semicolons, 90 columns). Markdown files are not formatted, as in the rest of the repository. `tests/frontend/` is not checked by Biome: its four files are checked by `tsc` when the Playwright tests run.
- **Running the checks:** the `pre-commit` framework, with `.pre-commit-config.yaml`. Ruff, mypy, Biome and `tsc` are local hooks run through `uv run` and `npm`, so their versions come from `uv.lock` and `frontend/package-lock.json`, the same as in editors. The official hook repositories would have a second version to update, and mypy would run in an environment without the project's dependencies, where FastAPI or SQLAlchemy types become `Any`. Generic checks (YAML, TOML, end of files, merge conflicts, files over 1 MB, since no video is versioned) come from `pre-commit/pre-commit-hooks`.
- **Whole project for type checkers:** mypy and `tsc` ignore the list of changed files (`pass_filenames: false`): a changed signature can break a file that was not changed.
- **CI:** the `lint` job runs `pre-commit run --all-files`. Hooks can be skipped locally (`git commit --no-verify`) or not installed, so CI is the real check. Both use the same configuration, so they cannot disagree.

## Consequences

- Each developer runs `uv run pre-commit install` once per clone. Commits that break a check are stopped, and fixable problems are fixed in place (the files must then be added again).
- A commit that touches Python runs mypy on the whole project, which takes a few seconds.
- Ignoring a rule requires a targeted comment with its reason (`# noqa: RULE` or `biome-ignore`), never a global exclusion.
- `blocking-path-method-in-async-function` (`ASYNC240`) is ignored once, in `RecordingService._save_rows`: the video is deleted synchronously because that handler also runs when the request is cancelled, and an `await` there could be cancelled before the deletion.
- The `POC/` folder is excluded from every check.
