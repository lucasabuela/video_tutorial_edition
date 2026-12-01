# tutogen

Capstone project P17: generate a video tutorial from a screen recording. The recording is analysed and segmented into steps; a multimodal model writes a scenario; the user reviews and corrects it; ffmpeg edits the video according to the scenario. Reference: `docs/fiche_description_initiale_fournie.md` (in French).

## Commands

- `uv sync` and `npm --prefix frontend ci`: install the dependencies (ffmpeg is also required).
- `uv run pytest`: run the Python tests.
- `npm --prefix frontend run build`: check types and build the frontend.
- `npm --prefix tests/frontend test`: run the Playwright tests. They use their own servers and upload directory. First run: `cd tests/frontend && npm ci && npx playwright install chromium`.
- `uv run uvicorn backend.api.main:app --reload`: run the API.
- `npm --prefix frontend run dev`: run the frontend.
- `uv add <package>` (`--dev` for tools) or `npm --prefix frontend install <package>`: add a dependency.

## Architecture

Diagrams: `docs/ARCHITECTURE.md` and `docs/architecture.excalidraw` (update both together). Decisions: `docs/decisions/`.

- `frontend/`: React, TypeScript and Vite. Accesses everything through the API.
- `backend/`: `api/` (FastAPI, with one module per resource in `api/routes/`) and `services/` (logic independent of HTTP); later `worker/` and `rendering/` (ffmpeg). Will define the scenario format.
- `agent/`: agent code, to be called by the worker.

Dependency rules, checked by `tests/test_architecture.py`:

- `agent` does not import `backend`.
- `backend/api` imports neither `agent`, `backend.worker` nor `backend.rendering`.
- `backend/services` imports neither `backend.api`, `fastapi` nor `starlette`.

When `backend/rendering/` is added, add a rule that it does not import `agent`, `backend.api` or `backend.worker`.

## Invariants

- The system never invents a step that was not filmed: each step is anchored to a real interval of the recording.
- Rendering depends only on the recording and a saved scenario version; it can be re-run without the agent. Final rendering requires an approved version.
- Rendering is reproducible.
- No video is versioned (see `data/README.md`).
- Upload limits are enforced by the API while it receives the file, never only by the frontend. There is no `await` between checking the limits and reserving the space.
- A recording only gets its `.mp4` name once it is complete and checked. Only one API process can use an upload directory (see `docs/decisions/0005-recording-upload.md`).

## Conventions

- Everything in English: identifiers, docstrings, comments, documentation. Only the text shown to users is in French.
- Tests mirror the layout of `backend/` and `agent/` (`tests/backend/test_….py`); short test videos are generated with ffmpeg. Playwright tests are in `tests/frontend/`, with their own `package.json`.
- Every design decision (model, metric, threshold, storage…) is recorded in `docs/decisions/`.
