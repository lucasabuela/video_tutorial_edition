# tutogen

Capstone project P17: generate a video tutorial from a screen recording. The recording is analysed and segmented into steps; a multimodal model writes a scenario; the user reviews and corrects it; ffmpeg edits the video according to the scenario. Reference: `docs/fiche_description_initiale_fournie.md` (in French).

## Commands

- `uv sync` and `npm --prefix frontend ci`: install the dependencies.
- `uv run pytest`: run the Python tests.
- `npm --prefix frontend run build`: check types and build the frontend.
- `uv run uvicorn backend.api.main:app --reload`: run the API.
- `npm --prefix frontend run dev`: run the frontend.
- `uv run python scripts/try_agent.py [recording dir] [context]`: run the agent with the real model on a POC recording (needs `ARISTOTE_API_KEY` in `.env`; see `agent/README.md`).
- `uv add <package>` (`--dev` for tools) or `npm --prefix frontend install <package>`: add a dependency.

## Architecture

Diagrams: `docs/ARCHITECTURE.md` and `docs/architecture.excalidraw` (update both together). Decisions: `docs/decisions/`.

- `frontend/`: React, TypeScript and Vite. Accesses everything through the API.
- `backend/`: `api/` (FastAPI); later `worker/` and `rendering/` (ffmpeg). Will define the scenario format.
- `agent/`: agent code, to be called by the worker.

Dependency rules, checked by `tests/test_architecture.py`:

- `agent` does not import `backend`.
- `backend/api` imports neither `agent`, `backend.worker` nor `backend.rendering`.

When `backend/rendering/` is added, add a rule that it does not import `agent`, `backend.api` or `backend.worker`.

## Invariants

- The system never invents a step that was not filmed: each step is anchored to a real interval of the recording.
- Rendering depends only on the recording and a saved scenario version; it can be re-run without the agent. Final rendering requires an approved version.
- Rendering is reproducible.
- No video is versioned (see `data/README.md`).

## Conventions

- Everything in English: identifiers, docstrings, comments, documentation.
- Tests mirror the layout of `backend/` and `agent/` (`tests/backend/test_….py`); short test recordings go in `tests/fixtures/`.
- Every design decision (model, metric, threshold, storage…) is recorded in `docs/decisions/`.
