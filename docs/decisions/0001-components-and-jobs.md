# 0001 — Components and jobs

- Date: 2026-12-01
- Status: partly superseded by 0011

## Context

Agent work and rendering can take several minutes, so they cannot run inside a web request. Diagrams: [`ARCHITECTURE.md`](../ARCHITECTURE.md); the same diagrams in Excalidraw: [`architecture.excalidraw`](../architecture.excalidraw). Update both together.

## Decision

- The repository has three main directories: `frontend/` (React, TypeScript, Vite), `backend/` (FastAPI, worker, rendering) and `agent/`.
- The frontend accesses everything through the API, which checks every request.
- The API adds jobs to a PostgreSQL queue and responds immediately. The worker runs them. The API and the worker never call each other.
- Agent, preview and final rendering are separate jobs. No job stays open while waiting for the user.
- Each project can have only one active job. It is read-only from job creation until the preview is ready after agent work or a direct edit, or until final rendering ends. The API enforces this.
- If a job fails, the user sees the error, the project is unlocked and the job can be restarted manually. The latest saved version is kept.
- The frontend polls the API for job status.
- The agent runs in the worker container, without direct access to PostgreSQL. `backend` may import `agent`, never the reverse. The worker passes the scenario format and tools to the agent. `backend/api` imports neither the agent, the worker nor rendering.
- Code manages job stages, permissions, limits and errors. It records LLM and tool calls, renderings and costs. The agent cannot choose what is recorded.
- Deployment uses one address (`/` and `/api`) and one machine, with Docker Compose and four containers: web server, API, worker and PostgreSQL.

## Consequences

- A change and the job it triggers can be saved in one transaction. The chosen queue library must support this.
- Agent permissions are enforced by code, not by a separate container.
- If the worker stops abruptly, the project can stay locked. This must be solved before production (see [`open_questions.md`](../open_questions.md)).
