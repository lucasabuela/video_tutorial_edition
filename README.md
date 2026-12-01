# tutogen

Video tutorial generator from a screen recording (capstone project P17).

## Installation

Requires uv and Node.js 22.20+.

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

## Tests

```bash
uv run pytest
npm --prefix frontend run build
```

## API container

```bash
docker build -t tutogen .
docker run --rm -p 8000:8000 tutogen
```

## Documentation

- [`POC/README.md`](POC/README.md): POC tools installation.
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md): architecture diagrams (Excalidraw version: `docs/architecture.excalidraw`).
- `docs/fiche_description_initiale_fournie.md`: project description (in French).
- `docs/scenario_format.md`: scenario format.
- `docs/evaluation_protocol.md`: evaluation protocol.
- `docs/decisions/`: design decisions.
- `docs/open_questions.md`: open questions.
