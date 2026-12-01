# tutogen

Video tutorial generator from a screen recording (capstone project P17).

## Installation

Requires uv, Node.js 22.20+, Docker with Compose, and ffmpeg (on macOS, `brew install ffmpeg`).

```bash
uv sync
npm --prefix frontend ci
cp -n backend/.env.example backend/.env
docker compose up -d --wait
uv run alembic upgrade head
```

`cp -n` keeps an existing `backend/.env`. Git ignores this file: never commit secrets. If one is pushed, revoke and replace it, because deleting it in a new commit does not remove it from the history.

## Usage

Start PostgreSQL if it is not running, with `docker compose up -d --wait`. Then start the API and the frontend in two terminals, then open <http://localhost:5173>:

```bash
uv run uvicorn backend.api.main:app --reload
npm --prefix frontend run dev
```

Use `localhost`, not `127.0.0.1`: the API rejects other origins. If port 5173 is already in use, Vite stops instead of using another port.

Uploaded videos are stored in `data/uploads/`, which git ignores. Run only one API process per upload directory: partial uploads are deleted when the API starts. Settings are listed in `RecordingConfig` (`backend/services/recording_service.py`); for example, `TUTOGEN_UPLOAD_DIR` changes the directory.

## Database

Each developer has their own database, in a Docker volume. The tables are defined in `backend/database/models.py`.

| Action | Command |
|---|---|
| Run new migrations (after a `git pull`, for example) | `uv run alembic upgrade head` |
| Create a migration, after changing the models | `uv run alembic revision --autogenerate -m "add title"` |
| Compare the models with the database | `uv run alembic check` |
| Show the SQL for all migrations, without running it | `uv run alembic upgrade head --sql` |
| Open the database | `docker compose exec postgres psql -U tutogen` |
| Stop PostgreSQL and keep the data | `docker compose stop` |

- Run existing migrations before creating one: Alembic compares the models with your database. Always review the result. Alembic does not detect every change and can mistake a renamed column for a deleted one, **which would lose its data**. Never modify a merged migration.
- If `upgrade head` reports several heads, two branches each added a migration. If yours has not been merged, set its `down_revision` to the other one. Otherwise, run `uv run alembic merge heads`. If your database already ran the migration you are moving, first go back to the revision before it with `uv run alembic downgrade <revision>`: this can delete data.
- To recreate the development database, run `docker compose down -v`, `docker compose up -d --wait`, then `uv run alembic upgrade head`. **`-v` deletes all its data**, but not the videos. The API will then report them as unknown.
- If port 5432 is already in use, change the first `5432` of the port setting in `compose.yaml` and the port in `backend/.env`. The tests always use port 5432.

## Tests

PostgreSQL must be running. The tests recreate their own databases and never use the development one. Do not run the same test suite twice at the same time.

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
docker compose up -d --wait
uv run alembic upgrade head
docker build -t tutogen .
docker run --rm --network tutogen_default \
  -e TUTOGEN_DATABASE_URL=postgresql+psycopg://tutogen:tutogen@postgres:5432/tutogen \
  -p 127.0.0.1:8000:8000 -v tutogen-uploads:/app/data/uploads tutogen
```

Inside a container, `localhost` is the container itself. On the Compose network, PostgreSQL is called `postgres`. The image does not include `backend/.env`.

There is no authentication yet. `127.0.0.1` makes the API available only on this computer; without it, other machines may be able to reach it. The volume keeps the videos when the container is removed.

## Documentation

- [`POC/README.md`](POC/README.md): POC tools installation.
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md): architecture diagrams (Excalidraw version: `docs/architecture.excalidraw`).
- `docs/fiche_description_initiale_fournie.md`: project description (in French).
- `docs/scenario_format.md`: scenario format.
- `docs/evaluation_protocol.md`: evaluation protocol.
- `docs/decisions/`: design decisions.
- `docs/open_questions.md`: open questions.
