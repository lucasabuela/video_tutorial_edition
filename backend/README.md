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

Docker Compose runs PostgreSQL, in its own container. Each developer has their own database, and its data is kept in a Docker volume. Videos stay on disk.

| Action | Command |
|---|---|
| Start PostgreSQL only | `docker compose up -d --wait postgres` |
| Check that it is running | `docker compose ps` |
| Open the database | `docker compose exec postgres psql -U tutogen` |
| Stop PostgreSQL and keep the data | `docker compose stop` |

PostgreSQL does not restart on its own after the computer or Docker restarts.

### Migrations

| Action | Command |
|---|---|
| Run new migrations | `uv run alembic upgrade head` |
| Run them without uv on the host | `docker compose run --rm backend uv run --no-sync alembic upgrade head` |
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
  docker compose up -d --wait postgres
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

The [`Dockerfile`](../Dockerfile) builds the API image. In development, the `backend` service of `compose.yaml` uses it with the code mounted from the host and automatic reload (see the [main README](../README.md#start) and [decision 0009](../docs/decisions/0009-development-containers.md)).

| Action | Command |
|---|---|
| Rebuild after changing `uv.lock` | `docker compose up -d --build --wait backend` |
| Follow the logs | `docker compose logs -f backend` |
| Open a shell in the container | `docker compose exec backend bash` |

- Inside a container, `localhost` is the container itself. On the Compose network, PostgreSQL is called `postgres`; `compose.yaml` sets `TUTOGEN_DATABASE_URL` accordingly, which takes priority over `backend/.env`.
- The image does not include `backend/.env`. Videos are written to `data/` on the host, the same directory as an API run with uv: **never run both at once.**
- **There is no authentication yet.** Keep `127.0.0.1` in the port settings: without it, other machines may be able to reach the API.

## Local pilot

Set `OPENAI_API_KEY` in the repository-root `.env`, then start the stack:

```sh
docker compose up -d --build --wait
```

Upload `data/runs/7zip/source.mp4` at <http://localhost:5173>. Follow runs with
`docker compose logs -f worker`. The worker uses the local Docker socket to
start offline editing containers. Set `TUTOGEN_DOCKER_SOCKET` if Docker Desktop
does not expose `/var/run/docker.sock`.

By default, the pilot accepts only that blurred 7-Zip recording. To try other
recordings, set `TUTOGEN_PILOT_ACCEPT_ANY_RECORDING=true` in `backend/.env`,
then restart the API and the worker (`docker compose restart backend worker`).
Their frames and narration go to OpenAI: upload only recordings whose authors
agreed to it, and never set it on a shared instance. Their original sound is
replaced by the synthetic voice. See
[decision 0013](../docs/decisions/0013-pilot-test-recordings.md).
