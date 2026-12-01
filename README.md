# tutogen

Video tutorial generator from a screen recording (capstone project P17).

## Installation

Requires uv, Node.js 22.20+ and ffmpeg (on macOS, `brew install ffmpeg`).

```bash
uv sync
npm --prefix frontend ci
```

## Usage

Start the API and the frontend in two terminals, then open <http://localhost:5173>:

```bash
uv run uvicorn backend.api.main:app --reload
npm --prefix frontend run dev
```

Use `localhost`, not `127.0.0.1`: the API rejects other origins. If port 5173 is already in use, Vite stops instead of using another port.

Uploaded videos are stored in `data/uploads/`, which git ignores. Run only one API process per upload directory: partial uploads are deleted when the API starts. Settings are listed in `RecordingConfig` (`backend/services/recording_service.py`); for example, `TUTOGEN_UPLOAD_DIR` changes the directory.

## Tests

```bash
uv run pytest
npm --prefix frontend run build
npm --prefix tests/frontend test
```

Before running the browser tests (`tests/frontend`) for the first time, install their dependencies and Chromium:

```bash
cd tests/frontend && npm ci && npx playwright install chromium
```

These tests build the frontend and start their own servers on ports 8001, 5174 and 5175. They can run alongside the development servers.

## API container

```bash
docker build -t tutogen .
docker run --rm -p 127.0.0.1:8000:8000 -v tutogen-uploads:/app/data/uploads tutogen
```

There is no authentication yet. `127.0.0.1` makes the API available only on this computer; without it, other machines may be able to reach it. The volume keeps the videos when the container is removed.

## Documentation

- [`POC/README.md`](POC/README.md): POC tools installation.
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md): architecture diagrams (Excalidraw version: `docs/architecture.excalidraw`).
- `docs/fiche_description_initiale_fournie.md`: project description (in French).
- `docs/scenario_format.md`: scenario format.
- `docs/evaluation_protocol.md`: evaluation protocol.
- `docs/decisions/`: design decisions.
- `docs/open_questions.md`: open questions.
