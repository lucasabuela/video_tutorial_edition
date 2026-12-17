"""Durable queue. Transactions never span agent or rendering work."""

import asyncio
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select

from backend.database.engine import Sessions
from backend.database.models import JobRow, ProjectRow, RecordingRow
from backend.pilot_fixture import APPROVED_SHA256
from backend.storage import (
    LocalObjectStore,
    ObjectNotFound,
    ObjectStore,
    StorageError,
    StoredObject,
)


class JobRejected(Exception):
    def __init__(self, code: str, status: int = 409) -> None:
        self.code = code
        self.status = status


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    status: str
    elapsed_ms: int | None


@dataclass(frozen=True)
class ClaimedJob:
    id: UUID
    project_id: UUID
    kind: str
    scenario: dict[str, Any] | None
    instruction: str | None
    source_path: Path
    source_sha256: str
    parent_artifact_path: Path | None
    lease_token: UUID
    source_key: str = ""
    parent_artifact_key: str | None = None


def _view(row: JobRow) -> dict[str, Any]:
    return dict(
        id=str(row.id),
        kind=row.kind,
        status=row.status,
        stage=row.stage,
        events=row.events,
        scenario=row.scenario,
        error=row.error,
        parent_id=str(row.parent_id) if row.parent_id else None,
        estimated_dollars=row.estimated_dollars,
        video_url=f"/api/projects/{row.project_id}/runs/{row.id}/video"
        if row.status == "succeeded" and row.kind != "plan"
        else None,
    )


class JobService:
    def __init__(
        self,
        sessions: Sessions,
        upload_dir: Path,
        artifact_dir: Path,
        store: ObjectStore | None = None,
    ) -> None:
        self._sessions = sessions
        self.upload_dir = upload_dir.resolve()
        self.artifact_dir = artifact_dir.resolve()
        self.store: ObjectStore = store or LocalObjectStore(
            self.upload_dir, self.artifact_dir
        )

    async def source_video(self, project_id: UUID) -> StoredObject:
        # Browser seeking uses this endpoint; only the approved pilot file is served.
        async with self._sessions() as session:
            recording_id = await session.scalar(
                select(RecordingRow.id)
                .join(ProjectRow, ProjectRow.recording_id == RecordingRow.id)
                .where(
                    ProjectRow.id == project_id, RecordingRow.sha256 == APPROVED_SHA256
                )
            )
        if recording_id is None:
            raise JobRejected("video_not_found", 404)
        key = f"uploads/{recording_id}.mp4"
        try:
            return await asyncio.to_thread(self.store.head, key)
        except ObjectNotFound:
            raise JobRejected("video_not_found", 404) from None
        except StorageError:
            raise JobRejected("storage_error", 500) from None

    async def source_video_path(self, project_id: UUID) -> Path:
        # Browser seeking uses this endpoint; only the approved pilot file is served.
        async with self._sessions() as session:
            recording_id = await session.scalar(
                select(RecordingRow.id)
                .join(ProjectRow, ProjectRow.recording_id == RecordingRow.id)
                .where(
                    ProjectRow.id == project_id, RecordingRow.sha256 == APPROVED_SHA256
                )
            )
        if recording_id is None:
            raise JobRejected("video_not_found", 404)
        path = await asyncio.to_thread(
            (self.upload_dir / f"{recording_id}.mp4").resolve
        )
        if not path.is_relative_to(self.upload_dir) or not path.is_file():
            raise JobRejected("video_not_found", 404)
        return path

    async def list_runs(self, project_id: UUID) -> list[dict[str, Any]]:
        async with self._sessions() as session:
            if await session.get(ProjectRow, project_id) is None:
                raise JobRejected("project_not_found", 404)
            rows = await session.scalars(
                select(JobRow)
                .where(JobRow.project_id == project_id)
                .order_by(JobRow.created_at.desc(), JobRow.id.desc())
            )
            return [_view(row) for row in rows]

    async def enqueue(
        self,
        project_id: UUID,
        kind: str,
        parent_id: UUID | None,
        scenario: dict[str, Any] | None,
        instruction: str | None,
    ) -> dict[str, Any]:
        async with self._sessions() as session, session.begin():
            project = await session.scalar(
                select(ProjectRow).where(ProjectRow.id == project_id).with_for_update()
            )
            if project is None:
                raise JobRejected("project_not_found", 404)
            active = await session.scalar(
                select(JobRow.id).where(
                    JobRow.project_id == project_id,
                    JobRow.status.in_(["queued", "running"]),
                )
            )
            if active:
                raise JobRejected("job_already_active")
            if kind != "plan":
                parent = await session.get(JobRow, parent_id) if parent_id else None
                if (
                    parent is None
                    or parent.project_id != project_id
                    or parent.status != "succeeded"
                    or not parent.artifact_path
                ):
                    raise JobRejected("successful_parent_required", 422)
                if kind == "edit" and parent.kind != "plan":
                    raise JobRejected("plan_parent_required", 422)
                if kind == "revise":
                    if parent.kind not in {"edit", "revise"}:
                        raise JobRejected("edit_parent_required", 422)
                    scenario = parent.scenario
                if scenario is None:
                    raise JobRejected("scenario_required", 422)
                if not scenario:
                    raise JobRejected("invalid_scenario", 422)
                if kind == "revise" and not instruction:
                    raise JobRejected("instruction_required", 422)
            elif parent_id is not None:
                raise JobRejected("plan_has_no_parent", 422)
            row = JobRow(
                id=uuid4(),
                project_id=project_id,
                parent_id=parent_id,
                kind=kind,
                status="queued",
                stage="queued",
                events=[],
                scenario=scenario,
                instruction=instruction,
            )
            session.add(row)
            await session.flush()
            return _view(row)

    async def claim_next(self) -> ClaimedJob | None:
        async with self._sessions() as session, session.begin():
            row = await session.scalar(
                select(JobRow)
                .where(JobRow.status == "queued")
                .order_by(JobRow.created_at)
                .with_for_update(skip_locked=True)
                .limit(1)
            )
            if row is None:
                return None
            project = await session.get(ProjectRow, row.project_id)
            assert project is not None
            recording = await session.get(RecordingRow, project.recording_id)
            assert recording is not None
            parent = await session.get(JobRow, row.parent_id) if row.parent_id else None
            row.status, row.stage = "running", "starting"
            row.lease_token, row.heartbeat_at = uuid4(), datetime.now(UTC)
            return ClaimedJob(
                row.id,
                row.project_id,
                row.kind,
                row.scenario,
                row.instruction,
                self.upload_dir / f"{recording.id}.mp4",
                recording.sha256,
                self.artifact_dir / parent.artifact_path
                if parent and parent.artifact_path
                else None,
                row.lease_token,
                source_key=f"uploads/{recording.id}.mp4",
                parent_artifact_key=f"artifacts/{parent.artifact_path}"
                if parent and parent.artifact_path
                else None,
            )

    async def _change(self, claim: ClaimedJob, **values: Any) -> None:
        async with self._sessions() as session, session.begin():
            row = await session.scalar(
                select(JobRow).where(JobRow.id == claim.id).with_for_update()
            )
            if (
                row is None
                or row.status != "running"
                or row.lease_token != claim.lease_token
            ):
                raise JobRejected("lease_lost")
            for key, value in values.items():
                setattr(row, key, value)
            row.heartbeat_at = datetime.now(UTC)

    async def heartbeat(self, claim: ClaimedJob) -> None:
        await self._change(claim)

    async def milestone(
        self, claim: ClaimedJob, stage: str, message: str, tool: ToolCall | None = None
    ) -> None:
        # Only structured, bounded text is persisted; never raw model/tool output.
        stage = re.sub(r"[^a-z0-9_-]", "", stage.lower())[:64] or "working"
        message = " ".join(message.split())[:300]
        async with self._sessions() as session, session.begin():
            row = await session.scalar(
                select(JobRow).where(JobRow.id == claim.id).with_for_update()
            )
            if (
                row is None
                or row.status != "running"
                or row.lease_token != claim.lease_token
            ):
                raise JobRejected("lease_lost")
            event: dict[str, Any] = {
                "stage": stage,
                "message": message,
                "at": datetime.now(UTC).isoformat(),
            }
            if tool is not None:
                event["tool"] = {
                    "id": tool.id,
                    "name": tool.name,
                    "status": tool.status,
                    "elapsed_ms": tool.elapsed_ms,
                }
                # Replace the pending entry so a finished tool is one row in history.
                events = [
                    entry
                    for entry in row.events
                    if entry.get("tool", {}).get("id") != tool.id
                ]
            else:
                row.stage = stage
                events = row.events
            row.events = [*events[-199:], event]
            row.heartbeat_at = datetime.now(UTC)

    async def succeed(
        self,
        claim: ClaimedJob,
        scenario: dict[str, Any],
        artifact_path: Path,
        estimated_dollars: float | None = None,
    ) -> None:
        path = await asyncio.to_thread(artifact_path.resolve)
        if not path.is_relative_to(self.artifact_dir) or not path.is_dir():
            raise ValueError("artifact must exist inside artifact directory")
        expected = "plan.json" if claim.kind == "plan" else "final.mp4"
        if not (path / expected).is_file():
            raise ValueError("artifact is incomplete")
        rel = path.relative_to(self.artifact_dir).as_posix()
        if not isinstance(self.store, LocalObjectStore):
            await asyncio.to_thread(self.store.put_directory, f"artifacts/{rel}", path)
        await self._change(
            claim,
            status="succeeded",
            stage="completed",
            scenario=scenario,
            artifact_path=rel,
            estimated_dollars=estimated_dollars,
        )

    async def fail(self, claim: ClaimedJob, error: str = "generation_failed") -> None:
        # Exceptions can contain credentials; expose stable codes only.
        code = (
            error
            if error
            in {
                "generation_failed",
                "demo_recording_required",
                "worker_interrupted",
                "unsupported_pilot_recording",
                "pilot_source_unavailable",
                "invalid_scenario",
                "render_rejected",
                "missing_revision_source",
                "invalid_pilot_output",
                "planning_failed",
                "voice_failed",
                "overlays_failed",
                "rendering_failed",
                "planning_timed_out",
                "voice_timed_out",
                "overlays_timed_out",
                "rendering_timed_out",
                "model_request_rejected",
                "model_authentication_failed",
                "model_access_denied",
                "model_unavailable",
                "model_rate_limited",
                "model_provider_failed",
                "model_connection_failed",
                "model_dns_failed",
                "model_tls_failed",
                "model_proxy_failed",
                "model_connection_timed_out",
                "model_connection_closed",
            }
            or re.fullmatch(r"voice_step_[1-9][0-9]?_rejected", error)
            else "generation_failed"
        )
        await self._change(claim, status="failed", stage="failed", error=code)

    async def recover_stale(self, timeout_seconds: float = 300) -> int:
        async with self._sessions() as session, session.begin():
            rows = list(
                await session.scalars(
                    select(JobRow)
                    .where(
                        JobRow.status == "running",
                        JobRow.heartbeat_at
                        < datetime.now(UTC) - timedelta(seconds=timeout_seconds),
                    )
                    .with_for_update(skip_locked=True)
                )
            )
            for row in rows:
                row.status, row.stage, row.error = (
                    "failed",
                    "failed",
                    "worker_interrupted",
                )
                row.lease_token = None
            return len(rows)

    async def run_video(self, project_id: UUID, run_id: UUID) -> StoredObject:
        async with self._sessions() as session:
            row = await session.get(JobRow, run_id)
            if (
                row is None
                or row.project_id != project_id
                or row.status != "succeeded"
                or row.kind == "plan"
                or not row.artifact_path
            ):
                raise JobRejected("video_not_found", 404)
            key = f"artifacts/{row.artifact_path}/final.mp4"
        try:
            return await asyncio.to_thread(self.store.head, key)
        except ObjectNotFound:
            raise JobRejected("video_not_found", 404) from None
        except StorageError:
            raise JobRejected("storage_error", 500) from None

    async def video_path(self, project_id: UUID, run_id: UUID) -> Path:
        async with self._sessions() as session:
            row = await session.get(JobRow, run_id)
            if (
                row is None
                or row.project_id != project_id
                or row.status != "succeeded"
                or row.kind == "plan"
                or not row.artifact_path
            ):
                raise JobRejected("video_not_found", 404)
            path = (self.artifact_dir / row.artifact_path / "final.mp4").resolve()
            if not path.is_relative_to(self.artifact_dir) or not path.is_file():
                raise JobRejected("video_not_found", 404)
            return path
