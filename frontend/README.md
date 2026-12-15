# Frontend

React, TypeScript and Vite. To install and start the project, see the [main README](../README.md). Run all commands from the root of the repository.

The look and the component rules are in [DESIGN.md](DESIGN.md).

| Action | Command |
|---|---|
| Install the dependencies | `npm --prefix frontend ci` |
| Start the development server | `npm --prefix frontend run dev` |
| Check types and build | `npm --prefix frontend run build` |
| Check types only | `npm --prefix frontend run typecheck` |
| Lint and check formatting (Biome) | `npm --prefix frontend run lint` |
| Fix lint and formatting | `npm --prefix frontend run format` |
| Add a dependency | `npm --prefix frontend install <package>` |

- Open <http://localhost:5173>, not `127.0.0.1`: the API rejects other origins.
- If port 5173 is already in use, Vite stops instead of using another port.
- Vite forwards `/api` to `http://127.0.0.1:8000`. To use another address, set the `TUTOGEN_API_URL` environment variable when starting Vite. `backend/.env` does not apply to Vite.

## Container

`compose.yaml` can also run Vite in a container, built from [`Dockerfile`](Dockerfile) (for development only), with `frontend/` mounted from the host. There, `TUTOGEN_API_URL` is `http://backend:8000`: inside the container, `127.0.0.1` is the container itself. See [decision 0009](../docs/decisions/0009-development-containers.md).

- The container has its own `node_modules`, with Linux binaries. After changing the dependencies, rebuild it and renew that volume: `docker compose up -d --build -V --wait frontend`.
- Lint, format and type checks still run on the host.

## Browser tests

The Playwright tests are in `tests/frontend/`. Before running them for the first time, install their dependencies and Chromium:

```bash
(cd tests/frontend && npm ci && npx playwright install chromium)
```

Then run them, with PostgreSQL started:

```bash
npm --prefix tests/frontend test
```

They build the frontend and start their own servers on ports 8001, 5174 and 5175, with their own database and upload directory. They can run alongside the development servers, but not twice at the same time.
