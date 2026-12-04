# Backend

FastAPI and PostgreSQL. To install and start the project, see the [main README](../README.md). Run all commands from the root of the repository.

| Directory | Content |
|---|---|
| `api/` | HTTP API, with one module per resource in `routes/` |
| `services/` | Logic independent of HTTP, including transactions |
| `database/` | Tables, connections and migrations |

## Settings

Settings are environment variables. In development, they can be set in `backend/.env`, which does not replace variables that are already set.

| Variable | Use |
|---|---|
| `TUTOGEN_DATABASE_URL` | PostgreSQL address (required) |
| `TUTOGEN_ALLOWED_ORIGINS` | Website addresses allowed to call the API, separated by commas |
| `TUTOGEN_UPLOAD_DIR` | Video directory (`data/uploads/` by default, ignored by git) |

Upload limits can also be changed: see `RecordingConfig` in [`recording_service.py`](services/recording_service.py).

- **Never commit secrets.** Git ignores `.env` files, except `.env.example`. If a secret is pushed, revoke and replace it: deleting it in a new commit does not remove it from the history.
- **Run only one API process per upload directory.** Partial uploads are deleted when the API starts.

## Database

Docker Compose runs PostgreSQL, separately from the API. Each developer has their own database, and its data is kept in a Docker volume. Videos stay on disk.

| Action | Command |
|---|---|
| Start PostgreSQL | `docker compose up -d --wait` |
| Check that it is running | `docker compose ps` |
| Open the database | `docker compose exec postgres psql -U tutogen` |
| Stop PostgreSQL and keep the data | `docker compose stop` |

PostgreSQL does not restart on its own after the computer or Docker restarts.

### Migrations

| Action | Command |
|---|---|
| Run new migrations | `uv run alembic upgrade head` |
| Create a migration | `uv run alembic revision --autogenerate -m "add title"` |
| Compare the models with the database | `uv run alembic check` |
| Show the SQL for all migrations, without running it | `uv run alembic upgrade head --sql` |

To change the tables:

1. Run existing migrations: Alembic compares the models with your database.
2. Change the table's module in [`models/`](database/models/) (a new table also goes in [`models/__init__.py`](database/models/__init__.py)), then create a migration.
3. **Review it.** Alembic does not detect every change and can mistake a renamed column for a deleted one, which would lose its data.
4. Run it, test it, then commit it with the models.

Never modify a merged migration: create a new one.

### Common problems

- **The API does not start:** the end of the error explains what to do.
- **Alembic reports several heads:** two branches each added a migration.
  - If yours is not merged, set its `down_revision` to the other migration. If your database already ran yours, first go back to the revision before it with `uv run alembic downgrade <revision>`. **This can delete data.**
  - If both are merged, run `uv run alembic merge heads`.
- **Port 5432 is already in use:** change the first `5432` of the port setting in `compose.yaml` and the port in `backend/.env`. The tests always use port 5432.
- **You need a new, empty database:** run the commands below. **`-v` deletes all the data in PostgreSQL.** Videos are kept, but the API will report them as unknown.

  ```bash
  docker compose down -v
  docker compose up -d --wait
  uv run alembic upgrade head
  ```

## Tests

```bash
uv run pytest
```

PostgreSQL must be running. The tests recreate their own databases, whose names end with `_test`. Do not run pytest twice at the same time.

## Lint and types

```bash
uv run ruff check --fix   # lint (rules in pyproject.toml)
uv run ruff format        # format
uv run mypy               # types, in strict mode
```

The pre-commit hooks run them on each commit, and CI runs them on every file (see [decision 0007](../docs/decisions/0007-lint-and-types.md)).

## Docker image

Stop the development API first, because it also uses port 8000.

```bash
docker compose up -d --wait
uv run alembic upgrade head
docker build -t tutogen .
docker run --rm --network tutogen_default \
  -e TUTOGEN_DATABASE_URL=postgresql+psycopg://tutogen:tutogen@postgres:5432/tutogen \
  -p 127.0.0.1:8000:8000 -v tutogen-uploads:/app/data/uploads tutogen
```

- Inside a container, `localhost` is the container itself. On the Compose network, PostgreSQL is called `postgres`.
- The image does not include `backend/.env`. The `tutogen-uploads` volume keeps the videos when the container is removed.
- **There is no authentication yet.** Keep `127.0.0.1` in the port setting: without it, other machines may be able to reach the API.
- This container uses the same database as the development API, but a different video directory: each one only has the videos it received.
