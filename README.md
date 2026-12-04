# tutogen

Video tutorial generator from a screen recording (capstone project P17).

Run all commands from the root of the repository. Details: [backend](backend/README.md) · [frontend](frontend/README.md).

## Install

Requires uv, Node.js 22.20+, Docker with Compose, and ffmpeg (on macOS, `brew install ffmpeg`).

```bash
uv sync
npm --prefix frontend ci
cp -n backend/.env.example backend/.env   # keeps an existing .env
docker compose up -d --wait               # starts PostgreSQL
uv run alembic upgrade head               # creates the tables
uv run pre-commit install                 # checks each commit (once per clone)
```

## Start

```bash
docker compose up -d --wait                    # PostgreSQL, in the background
uv run uvicorn backend.api.main:app --reload   # API, in a first terminal
npm --prefix frontend run dev                  # frontend, in a second terminal
```

Then open <http://localhost:5173> (not `127.0.0.1`).

To stop, press `Ctrl+C` in both terminals, then run `docker compose stop`. The data is kept.

## After a `git pull`

```bash
uv sync
npm --prefix frontend ci
docker compose up -d --wait
uv run alembic upgrade head
```

## Test

PostgreSQL must be running. The tests never use the development database. Before running the browser tests for the first time, [install Chromium](frontend/README.md#browser-tests).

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
