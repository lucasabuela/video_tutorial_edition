# 0013 — S3-compatible object storage

- Date: 2026-12-17
- Status: proposed

## Context

Decisions [0003](0003-data-and-access.md), [0005](0005-recording-upload.md) and [0011](0011-terra-pilot.md) assumed that the FastAPI server and the worker shared a local `data/` directory. That ties both processes to one machine, prevents running the GPU/editing worker separately from the web API, and leaves 14-day retention unimplemented.

## Decision

- **ObjectStore abstraction.** `backend/storage/` defines an `ObjectStore` protocol with two explicit implementations selected by `TUTOGEN_STORAGE_BACKEND`:
  - `local` (`LocalObjectStore`, default when running tests or on the host without S3): preserves local disk storage under `TUTOGEN_UPLOAD_DIR` and `TUTOGEN_ARTIFACT_DIR`.
  - `s3` (`S3ObjectStore`, default in `compose.yaml` with MinIO): requires `TUTOGEN_S3_ENDPOINT`, `TUTOGEN_S3_BUCKET`, `TUTOGEN_S3_ACCESS_KEY` and `TUTOGEN_S3_SECRET_KEY`, and refuses to start if any are missing.
- **Stored objects.** Uploaded recordings live under `uploads/<recording_id>.mp4`. Completed job artifacts (including `plan.json`, `final.mp4` and the `project/` directory needed for revisions) live under `artifacts/<job_id>/<attempt>/...`.
- **Upload and worker scratch.** Uploads still stream to a local `.part` file for size, SHA-256 and `ffprobe` validation before `put_file` pushes the validated recording to S3 and deletes the local staging file. The worker downloads source recordings and parent revision directories to a temporary attempt directory while `ffmpeg`/Docker run, uploads successful job outputs to S3, and removes the temporary directory afterwards.
- **Video playback.** FastAPI streams video bytes from S3 with HTTP `Range` (`200`, `206`, `416`) support so browser seeking works without exposing S3 credentials, public endpoints or CORS configuration, keeping future authentication checks in the API.
- **Local dev and retention.** `compose.yaml` runs a local MinIO service (`cgr.dev/chainguard/minio`, `127.0.0.1:9000` API, `127.0.0.1:9001` web console). `S3ObjectStore.prepare()` ensures the bucket exists and configures a lifecycle expiration rule of `TUTOGEN_S3_RETENTION_DAYS` (default `14`).

## Supersedes

- **0003 Data and access:** "Videos are stored on a disk shared by the API and the worker" is replaced by S3-compatible object storage (with an explicit local disk mode for host tests).
- **0005 Recording upload:** completed recordings are moved to `ObjectStore` (`uploads/<id>.mp4`) rather than staying permanently in `upload_dir`.
- **0011 Local Terra pilot, "Storage":** `artifact_dir/<job>/<attempt>/` is synced to S3 (`artifacts/<job>/<attempt>/`) and cleaned from worker scratch once finished when using S3.

## Consequences

- API and worker containers no longer need a shared filesystem in production.
- Existing unit tests and browser tests keep passing without a running MinIO instance, while dedicated unit and Compose tests cover `S3ObjectStore` and Range streaming.
- Docker Compose starts one extra service (`minio`), persisted in the `minio-data` volume.
