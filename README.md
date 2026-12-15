# tutogen

Video tutorial generator from a screen recording (capstone project P17).

Run all commands from the root of the repository. Details: [backend](backend/README.md) · [frontend](frontend/README.md).

## Install

Requires uv, Node.js 22.20+, Docker with Compose, and ffmpeg (on macOS, `brew install ffmpeg`).

```bash
uv sync
npm --prefix frontend ci
cp -n backend/.env.example backend/.env   # keeps an existing .env
docker compose up -d --wait postgres      # starts PostgreSQL
uv run alembic upgrade head               # creates the tables
uv run pre-commit install                 # checks each commit (once per clone)
```

## Start

Choose one of the two ways. **Never run both at once:** they share the upload directory.

**In containers** (database, migrations, API, frontend and editing worker):

```bash
docker compose up -d --build --wait
```

**On the host:**

```bash
docker compose up -d --wait postgres           # PostgreSQL, in the background
uv run uvicorn backend.api.main:app --reload   # API, in a first terminal
npm --prefix frontend run dev                  # frontend, in a second terminal
```

Then open <http://localhost:5173> (not `127.0.0.1`).
For the full editing pilot, see [the 7-Zip setup](backend/README.md#local-7-zip-pilot).

To stop, run `docker compose stop` (and press `Ctrl+C` in the terminals on the host). The data is kept.

See [decision 0009](docs/decisions/0009-development-containers.md) for how the containers reach each other.

## After a `git pull`

```bash
uv sync
npm --prefix frontend ci
docker compose up -d --wait postgres
uv run alembic upgrade head
docker compose up -d --build -V --wait   # only if you use the containers
```

`-V` recreates the frontend container's `node_modules`, which would otherwise keep the old dependencies.

## Test

PostgreSQL must be running. The tests run on the host and never use the development database. Before running the browser tests for the first time, [install Chromium](frontend/README.md#browser-tests).

```bash
uv run pytest                      # backend
npm --prefix frontend run build    # frontend types and build
npm --prefix tests/frontend test   # browser tests
uv run pre-commit run --all-files  # lint, format and types (as in CI)
```

## Documentation

- [Architecture](docs/ARCHITECTURE.md), [decisions](docs/decisions/) and [open questions](docs/open_questions.md)
- [Scenario format](docs/scenario_format.md) and [evaluation protocol](docs/evaluation_protocol.md)
- [Project description](docs/fiche_description_initiale_fournie.md) (in French)
- [Data](data/README.md) and [POC](POC/README.md)
