# tutogen

Capstone project P17: generate a video tutorial from a screen recording. The recording is analysed and segmented into steps; a multimodal model writes a scenario; the user reviews and corrects it; ffmpeg edits the video according to the scenario. Reference: `docs/fiche_description_initiale_fournie.md` (in French).

## Commands

- `uv sync`: install the environment.
- `uv run pytest`: run the tests.
- `uv run tutogen`: run the application.
- `uv add <package>` (`--dev` for tools): add a dependency.

## Architecture (`src/tutogen/`)

- `scenario/`: schema, validation and serialisation of the scenario; contract between analysis and editing (`docs/scenario_format.md`).
- `analysis/`: sampling, scene changes, interface events, segmentation, hierarchical summary.
- `generation/`: multimodal model client, prompts, scenario production.
- `editing/`: ffmpeg pipeline driven by the scenario.
- `pipeline/`: orchestration and per-job artefacts in `data/runs/<job_id>/`.
- `interface/`: upload, scenario review, preview, re-run, export.
- `evaluation/`: metrics and LLM judge (`docs/evaluation_protocol.md`).

Dependency rules, checked by `tests/test_architecture.py`:

- `scenario` imports no other tutogen package.
- `analysis` imports neither `generation`, `editing`, `pipeline` nor `interface`.
- `generation` imports neither `editing`, `pipeline` nor `interface`.
- `editing` imports only `scenario` (and `config`).

## Invariants

- The system never invents a step that was not filmed: each step is anchored to a real interval of the recording.
- Editing depends only on the recording and the reviewed scenario; it can be re-run without redoing the analysis.
- Rendering is reproducible.
- No video is versioned (see `data/README.md`).

## Conventions

- Everything in English: identifiers, docstrings, comments, documentation.
- Tests mirror the layout of `src/tutogen/` (`tests/analysis/test_….py`); short test recordings go in `tests/fixtures/`.
- Every design decision (model, metric, threshold, storage…) is recorded in `docs/decisions/`.
