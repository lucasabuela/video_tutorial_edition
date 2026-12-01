# Open questions

## Before production

- **Abrupt worker shutdown:** how to detect an interrupted job and unlock its project.
- **Upload access:** authentication, CSRF protection and limits per user are required before any deployment (see [0005](decisions/0005-recording-upload.md)). `TUTOGEN_ALLOWED_ORIGINS` must contain the public address.
- **Web server:** it must limit the request size and must not save the whole body before sending it to the API (with nginx, `proxy_request_buffering off`).
- **Several API processes:** they would need shared upload limits and a safe way to delete partial files.
- **Logo:** permission to use the CentraleSupélec logo.

## Uploads

- MOV files, which macOS screen recordings often use.
- Resumable uploads, if uploads often fail on the real network.
- Deleting recordings that are never linked to a project, and detecting duplicates.
- Default limits, to be adjusted with real recordings.

## Jobs

- Automatic retries, possibly with jitter; limits and job cancellation.
- Job status polling interval (about 3 seconds was suggested).
- PostgreSQL queue library. It must support Python 3.13 and save a change and its job in one transaction.

## Accounts and data

- Connection to school accounts.
- Start of the 14-day retention period, what is deleted and manual deletion. The school must confirm this period.
- Backups, data kept by the LLM provider, and a possible move to S3-compatible storage.

## Agent and scenario

- Model, framework or custom loop, limits, stopping conditions and recovery after a restart.
- A separate container for the agent, especially if it can run arbitrary code.
- Scenario schema and review screen details.
- Kinocut compared with ffmpeg for rendering. Kinocut could instead be used only as an agent tool.

## Infrastructure and evaluation

- Hosting, GPU and deployed URL.
- Raw development recordings, a separate frozen evaluation set, main metric, threshold and protocol.

## To confirm with Margot Roussat

- Pilot procedures, rights to the recorded interfaces, GPU booking and the definition of a "sovereign" model.
