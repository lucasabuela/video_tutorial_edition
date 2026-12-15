# tutogen

Capstone project P17: generate a video tutorial from a screen recording. The recording is analysed and segmented into steps; a multimodal model writes a scenario; the user reviews and corrects it; ffmpeg edits the video according to the scenario. Reference: `docs/fiche_description_initiale_fournie.md` (in French).

## Commands

- `uv sync` and `npm --prefix frontend ci`: install the dependencies (ffmpeg and Docker are also required).
- `uv run pre-commit install`: once per clone, so each commit runs the checks below on its files.
- `cp -n backend/.env.example backend/.env`: create the development settings, without replacing existing ones.
- `docker compose up -d --wait postgres`: start PostgreSQL only, required by the API and the tests.
- `docker compose up -d --build --wait`: run PostgreSQL, the API and the frontend in containers, with the code mounted and automatic reload (`-V` after a dependency change). Never at the same time as the API run with uv: they share `data/`.
- `uv run alembic upgrade head`: run the migrations. `uv run alembic revision --autogenerate -m "…"`: create one after changing the models, then review it.
- `uv run pytest`: run the Python tests.
- `npm --prefix frontend run build`: check types and build the frontend.
- `uv run pre-commit run --all-files`: run every lint, format and type check, as CI does.
- `uv run ruff check --fix` and `uv run ruff format`: lint and format Python. `uv run mypy`: check Python types (strict).
- `npm --prefix frontend run lint` (`run format` to fix): lint and format the frontend with Biome.
- `npm --prefix tests/frontend test`: run the Playwright tests. They use their own servers, database and upload directory. First run: `cd tests/frontend && npm ci && npx playwright install chromium`.
- `uv run uvicorn backend.api.main:app --reload`: run the API on the host.
- `npm --prefix frontend run dev`: run the frontend on the host.
- `uv run python scripts/try_agent.py [recording dir] [context]`: run the agent with the real model on a POC recording (needs `ARISTOTE_API_KEY` in `.env`; see `agent/README.md`).
- `uv add <package>` (`--dev` for tools) or `npm --prefix frontend install <package>`: add a dependency.

## Architecture

Diagrams: `docs/ARCHITECTURE.md` and `docs/architecture.excalidraw` (update both together). Decisions: `docs/decisions/`.

- `frontend/`: React, TypeScript and Vite. Accesses everything through the API.
- `backend/`: `api/` (FastAPI, with one module per resource in `api/routes/`), `services/` (logic independent of HTTP, including transactions) and `database/` (tables, connections and Alembic migrations); later `worker/` and `rendering/` (ffmpeg). Will define the scenario format.
- `agent/`: agent code, to be called by the worker.

Dependency rules, checked by `tests/test_architecture.py`:

- `agent` does not import `backend`.
- `backend/api` imports neither `agent`, `backend.worker` nor `backend.rendering`.
- `backend/api/routes` imports neither `backend.database` nor `sqlalchemy`: routes use services.
- `backend/database` imports neither `agent`, `fastapi`, `starlette` nor the other parts of the backend (`api`, `services`, `worker`, `rendering`).
- `backend/services` imports neither `backend.api`, `fastapi` nor `starlette`.

When `backend/rendering/` is added, add a rule that it does not import `agent`, `backend.api` or `backend.worker`.

## Invariants

- The system never invents a step that was not filmed: each step is anchored to a real interval of the recording.
- Rendering depends only on the recording and a saved project (in the pilot, the HyperFrames project written by the agent); it can be re-run without the model. An edit requires an approved plan (see `docs/decisions/0011-terra-pilot.md`).
- Rendering is reproducible.
- No video is versioned (see `data/README.md`).
- Upload limits are enforced by the API while it receives the file, never only by the frontend. There is no `await` between checking the limits and reserving the space.
- A project has exactly one recording, which is never replaced.
- The database never refers to a missing video, unless its deletion was requested. Create: rename the video, then `COMMIT`. Delete: confirmed `COMMIT`, then delete the video. If the result of `COMMIT` is unknown, keep the video (see `docs/decisions/0006-database.md`).
- No database connection is held while receiving a video. Each operation opens its own `AsyncSession`, which tasks never share.
- The API never runs migrations, and merged migrations are never modified.
- Tests only empty databases whose name ends with `_test`. Only entry points load `backend/.env`, and tests never do.
- A recording only gets its `.mp4` name once it is complete and checked. Only one API process can use an upload directory (see `docs/decisions/0005-recording-upload.md`).

## Conventions

- Everything in English: identifiers, docstrings, comments, documentation. Only the text shown to users is in French.
- Tests mirror the layout of `backend/` and `agent/` (`tests/backend/test_….py`); short test videos are generated with ffmpeg. Playwright tests are in `tests/frontend/`, with their own `package.json`.
- Every design decision (model, metric, threshold, storage…) is recorded in `docs/decisions/`.
