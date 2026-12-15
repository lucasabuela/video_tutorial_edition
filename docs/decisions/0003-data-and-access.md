# 0003 — Data and access

- Date: 2026-12-01
- Status: partly superseded by 0011

## Context

Recordings may show sensitive data, and the application will have a deployed URL.

## Decision

- PostgreSQL stores accounts, sessions, projects, jobs and scenario versions. Each version is stored as JSON, and `(project, version)` is unique. `scenario.json` is only an exchange and export format.
- Videos are stored on a disk shared by the API and the worker. The database stores their hash and owner. A recording's location is deduced from its ID (see [0006](0006-database.md)); the location of rendered videos will be decided with rendering. The frontend uploads and downloads them through the API.
- There is no `storage/` directory in the repository. Environment variables say where to find the database and videos. In development, they can be set in `backend/.env`, which is not versioned. Once deployed, data is stored in Docker volumes.
- Users must log in and can only access their own projects. The API checks this on every request, including video downloads.
- For now, the backend manages email and password login with an established library and a password hashing algorithm such as Argon2id. Login attempts are limited. School accounts will be discussed later.
- For now, an administrator creates accounts and provides single-use, time-limited links to set or reset passwords. Each user has an internal ID that does not depend on their email. A matching email is not enough to link a school account.
- Sessions are stored in PostgreSQL. The browser receives an `HttpOnly`, `Secure` and `SameSite` cookie. Requests that change data are protected against CSRF.
- Videos are kept for 14 days. Details will be decided later.

## Consequences

- Managing passwords adds security work until school accounts are available.
- Docker volumes are kept when containers are recreated, but they are not backups.
- A script injected through XSS could not read the session cookie, but could still act as the user while the page is open.
- Logs, recordings and agent files may contain sensitive data. Access and retention rules must cover all of them.
