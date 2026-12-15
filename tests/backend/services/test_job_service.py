"""Queue transitions preserve completed artifacts and fence expired workers."""

import asyncio
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import Engine, insert

from backend.database.engine import create_engine, create_sessions
from backend.database.models import ProjectRow, RecordingRow
from backend.services.job_service import JobRejected, JobService, ToolCall


def test_queue_leases_and_artifact_versions(database: Engine, tmp_path: Path) -> None:
    project_id, recording_id = uuid4(), uuid4()
    with database.begin() as connection:
        connection.execute(
            insert(RecordingRow).values(
                id=recording_id, size_bytes=1, sha256="a" * 64, duration_seconds=10
            )
        )
        connection.execute(
            insert(ProjectRow).values(id=project_id, recording_id=recording_id)
        )

    async def exercise() -> None:
        engine = create_engine(database.url)
        try:
            service = JobService(create_sessions(engine), tmp_path, tmp_path)
            run = await service.enqueue(project_id, "plan", None, None, None)
            with pytest.raises(JobRejected):
                await service.enqueue(project_id, "plan", None, None, None)
            claim = await service.claim_next()
            assert claim is not None and str(claim.id) == run["id"]
            assert await service.claim_next() is None
            assert claim.source_path == tmp_path / f"{recording_id}.mp4"
            artifact = tmp_path / "plan"
            artifact.mkdir()
            (artifact / "plan.json").write_text("{}")
            await service.succeed(claim, {"steps": []}, artifact)
            await service.enqueue(project_id, "edit", claim.id, {"steps": []}, None)
            edit = await service.claim_next()
            assert edit is not None and edit.parent_artifact_path == artifact
            await service.milestone(edit, "rendering", "stage:rendering")
            for status, duration in (("running", None), ("succeeded", 25)):
                await service.milestone(
                    edit,
                    "overlays",
                    "tool:submit",
                    ToolCall("overlays:1-1", "submit", status, duration),
                )
            current, _ = await service.list_runs(project_id)
            assert current["stage"] == "rendering"
            assert len(current["events"]) == 2
            assert current["events"][-1]["tool"]["elapsed_ms"] == 25
            assert await service.recover_stale(-1) == 1
            with pytest.raises(JobRejected):
                await service.heartbeat(edit)
            runs = await service.list_runs(project_id)
            assert [row["status"] for row in runs] == ["failed", "succeeded"]
            assert (artifact / "plan.json").is_file()
            for error, saved in (
                ("voice_step_6_rejected", "voice_step_6_rejected"),
                ("voice_intro_rejected", "voice_intro_rejected"),
                ("model_budget_exceeded", "model_budget_exceeded"),
                ("voice_step_6_rejected: secret", "generation_failed"),
            ):
                await service.enqueue(project_id, "edit", claim.id, {"steps": []}, None)
                edit = await service.claim_next()
                assert edit is not None
                await service.fail(edit, error)
                assert (await service.list_runs(project_id))[0]["error"] == saved
        finally:
            await engine.dispose()

    asyncio.run(exercise())
