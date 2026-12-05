# 0009 — Development containers

- Date: 2026-12-05
- Status: proposed

## Context

`compose.yaml` only ran PostgreSQL. The API and the frontend ran on the host with uv and npm, so each developer needed Python 3.13, Node.js and ffmpeg in the right versions. The API image ([`Dockerfile`](../../Dockerfile)) already exists, but it contains a copy of the code and must be rebuilt after each change.

## Decision

- **Services:** `compose.yaml` runs `postgres`, `backend` (the API image, with uvicorn's `--reload`) and `frontend` (Vite, from `frontend/Dockerfile`, a development image only). Running the API and the frontend on the host stays possible; then only `postgres` is started.
- **Bind mounts:** only the code and the data are mounted: `backend/`, `agent/` and `alembic.ini` in the API, `data/` for the videos, and `frontend/` in the frontend. Mounting the whole repository would hide the image's `.venv` behind the host's, whose binaries are built for macOS. For the same reason, an anonymous volume keeps the image's `/app/node_modules` in front of the host's.
- **Network:** Compose puts the services on the `tutogen_default` network, where Docker's DNS resolves each service name. Inside a container, `localhost` is the container itself, so the API uses `postgres:5432` and the Vite proxy `http://backend:8000`. `TUTOGEN_DATABASE_URL` is set in `compose.yaml`, which takes priority over `backend/.env`, written for an API run on the host.
- **Listening address:** uvicorn and Vite listen on `0.0.0.0` in their containers, because published ports reach the container's network interface, not its loopback. The ports are only published on `127.0.0.1` of the host, since there is no authentication.
- **Browser:** it runs on the host, outside the Docker network. It only uses <http://localhost:5173>; Vite forwards `/api` to the API and keeps the `Origin` header, so the API's origin check is unchanged.
- **Reload:** uvicorn polls only `backend/` and `agent/` (`StatReload`, since `watchfiles` is not installed), not the image's `.venv`. Vite receives file events through the bind mount with Docker Desktop on macOS; no polling is needed.
- **Migrations:** still an explicit command, run in a one-off container. The API never runs them.
- **Videos:** they stay on disk, in `data/`, as decided in [0003](0003-data-and-access.md) and [0005](0005-recording-upload.md). Object storage (MinIO or another S3-compatible server) was not chosen: S3 has no atomic rename, ffmpeg needs local files, and the free space limits read the disk. It will be reconsidered if the API and the worker run on different machines.

## Consequences

- The API in a container and an API run on the host use the same upload directory. Only one of them may run at a time (see [0005](0005-recording-upload.md)).
- After a change to `uv.lock` or `package-lock.json`, the images must be rebuilt, and the anonymous `node_modules` volume renewed: `docker compose up -d --build -V`.
- The tests still run on the host, with their own servers. PostgreSQL's port stays published for them.
- Production will need its own frontend image (built files served by a web server, see [0001](0001-components-and-jobs.md)); `frontend/Dockerfile` is only for development.
