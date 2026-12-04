# 0005 — Recording upload

- Date: 2026-12-01
- Status: proposed

## Context

Recordings can be large and come from untrusted clients. The frontend can check them, but anyone can call the API directly. The first version ran locally, without accounts, a database or a worker. The database was added later (see [0006](0006-database.md)).

With FastAPI's `UploadFile`, the whole form is received and saved to disk before the route runs. In a test with a 105 MB limit and a 524 MB file, `UploadFile` received the whole file before rejecting it. Reading the request as a stream stopped at 105 MB.

## Decision

- **Request:** `POST /api/recordings` receives the video as the raw request body, with `Content-Type: video/mp4`. It returns the recording and project IDs, size, SHA-256 and duration. Each error has a stable code, which the frontend turns into a message. The context prompt will be sent later, in a separate JSON request that refers to the recording ID.
- **Limits:** the API applies the limits below. The frontend only checks the file extension and size, to avoid useless uploads. Each limit can be changed with a `TUTOGEN_…` environment variable (see `RecordingConfig`).

  | Limit | Default |
  |---|---|
  | File size | 1 GB |
  | Duration | 5 minutes |
  | Uploads at the same time | 2 |
  | Total storage | 10 GB |
  | Free disk space to keep | 2 GB |
  | Time without receiving data | 30 seconds |
  | Total upload time | 30 minutes |
  | ffprobe check | 10 seconds |
  | Each database operation | 10 seconds |

- **Space reservation:** before reading the body, the API checks the database, then each upload reserves an upload slot and the space for a file of the maximum size. There must be no `await` between the checks and the reservation, or concurrent uploads could exceed the quota.
- **Video check:** ffprobe checks that the file is an MP4 (not a MOV), has a video and an audio track, and is not too long. It may only read local files and use the MP4/MOV demuxer. It does not decode the video, so a truncated file can pass. The worker will have to decode the whole video before using it.
- **Storage:** the server generates the file name and never uses the original name. It writes the video to `<id>.part`, syncs it to disk, checks it, then renames it to `<id>.mp4`. Both names are in the same directory, so the rename is atomic: other processes see either no `.mp4` or the complete file. The directory is synced, then the recording and its project are saved in the database before the API responds ([0006](0006-database.md) describes what happens if this fails).
- **Interrupted uploads:** the partial file is deleted. After a crash, partial files are deleted when the API restarts. Uploads cannot be resumed; the user can retry from the beginning.
- **Origin:** the API returns 403 to browser requests from unknown origins, without reading the body. Allowed origins are set in `TUTOGEN_ALLOWED_ORIGINS`. CORS only controls what browsers allow; it does not make the API reject requests. Vite's CORS support is turned off because it let other local services reach the API through the development proxy.
- **ffmpeg:** the API image and CI use the same files, copied from a Docker image whose digest is set in the `Dockerfile`. CI does not use apt, because its speed depends on the package server.
- **Code:** routes are in `backend/api/routes/`, and logic independent of HTTP is in `backend/services/`.
- **Progress bar:** it shows `progress^1.5`. It speeds up towards the end, which should feel faster, and is never ahead of the real progress. It stays visible after a successful upload.

## Consequences

- Only one API process can use an upload directory. Limits are tracked in memory, and each process deletes all partial files when it starts. The worker must only read `.mp4` files.
- Each upload reserves 1 GB, even for a small file, so uploads can be rejected before the quota is reached.
- When the quota is full, files must be deleted manually.
- If the connection is lost after the recording is saved but before the response, retrying creates a duplicate. The SHA-256 can help find it.
- Development machines need their own ffmpeg, which includes ffprobe. Its version can differ from the one used by the API image and CI.
- The ffmpeg image is maintained by a third party. Changing its version requires a new digest. The API image includes no fonts; rendering titles will require adding one with a fixed version.
- The origin check does not stop clients such as curl, which can leave out or fake `Origin`. Only authentication can. The requirements for deployment are in [`open_questions.md`](../open_questions.md).
