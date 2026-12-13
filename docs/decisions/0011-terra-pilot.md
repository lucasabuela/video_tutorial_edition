# 0011 — Local Terra editing pilot

- Date: 2026-12-13
- Status: proposed

## Scope

Try the full tutorial workflow on the approved, blurred 7-Zip fixture. This
pilot uses Terra through the OpenAI API, Pocket TTS for French narration and
HyperFrames for overlays and video rendering. Broader product decisions on
synthetic voice, arbitrary uploads and terminal access remain subject to team
review.

## Workflow

- The React app polls the FastAPI run endpoint. The API records jobs in
  PostgreSQL. A separate worker claims jobs, renews their leases and records
  stages and tool names. A single job is active per project. No job is held
  while a user reviews a plan.
- A completed planning job saves the scenario for approval. An edit job
  saves the approved scenario, verifies generated voice, assembles the base,
  and asks Terra for the HyperFrames project in a network-disabled container.
- Save the entire project and render result. Revisions read the previous
  successful project's artifacts, keep its base and audio, and write a new
  artifact directory. Editing an approved plan starts a new edit.
- Rendering an existing project does not call the model. A preview is
  published after the render and voice checks pass. User-facing events
  contain progress codes rather than model text, shell commands or raw errors.
- Only the known digest of the blurred fixture is accepted by the pilot.
  The worker sends frames derived from that fixture and sandbox assets, with
  call, token and elapsed-time limits.

See [the architecture diagram](../architecture.excalidraw) and
[local startup instructions](../../backend/README.md#local-7-zip-pilot).
