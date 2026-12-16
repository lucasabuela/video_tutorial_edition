"""Queue transitions preserve completed artifacts and fence expired workers."""

import asyncio
import logging
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, insert, select, update

from backend.database.engine import create_engine, create_sessions
from backend.database.models import JobRow, ProjectRow, RecordingRow
from backend.services.job_service import JobRejected, JobService, ToolCall

SENTENCE = "Cliquez sur le bouton Close."


def plan(end: float = 10) -> dict[str, Any]:
    """A valid plan for the 10 s recording of `add_project`."""
    step = {"title": "Action", "narration": SENTENCE, "spoken": SENTENCE, "zoom": ""}
    return {
        "title": "Test",
        "steps": [{"start": 0, "end": end, **step}],
        "cuts": [] if end == 10 else [{"start": end, "end": 10, "reason": "attente"}],
    }


def add_project(database: Engine) -> tuple[UUID, UUID]:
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
    return project_id, recording_id


def test_queue_leases_and_artifact_versions(database: Engine, tmp_path: Path) -> None:
    project_id, recording_id = add_project(database)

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
            await service.succeed(claim, plan(), artifact)
            await service.enqueue(project_id, "edit", claim.id, plan(), None)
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
                await service.enqueue(project_id, "edit", claim.id, plan(), None)
                edit = await service.claim_next()
                assert edit is not None
                await service.fail(edit, error)
                assert (await service.list_runs(project_id))[0]["error"] == saved
        finally:
            await engine.dispose()

    asyncio.run(exercise())


def test_an_invalid_plan_is_refused_when_queued(
    database: Engine, tmp_path: Path
) -> None:
    """Checked against the recording and the plan job's still passages, before
    anything is saved: the worker never sees it (decision 0015)."""
    project_id, _ = add_project(database)

    async def exercise() -> None:
        engine = create_engine(database.url)
        try:
            service = JobService(create_sessions(engine), tmp_path, tmp_path)
            await service.enqueue(project_id, "plan", None, None, None)
            claim = await service.claim_next()
            assert claim is not None
            (tmp_path / "plan.json").write_text("{}")
            await service.succeed(claim, plan(), tmp_path, still_passages=[(2, 9)])

            wrong = plan()
            wrong["steps"][0]["spoken"] = "Cliquez sur Close."
            wrong["cuts"] = [{"start": 10, "end": 12, "reason": "fin"}]
            with pytest.raises(JobRejected) as raised:
                await service.enqueue(project_id, "edit", claim.id, wrong, None)
            assert (raised.value.code, raised.value.status) == ("invalid_scenario", 422)
            assert raised.value.errors is not None
            assert {
                (tuple(error["location"]), error["type"])
                for error in raised.value.errors
            } == {(("steps", 0, "spoken"), "too_few_words")}

            # Valid shape, but 7 s of the 10 s step are still, for 2 s of speech.
            with pytest.raises(JobRejected) as raised:
                await service.enqueue(project_id, "edit", claim.id, plan(), None)
            assert raised.value.errors is not None
            assert [error["type"] for error in raised.value.errors] == [
                "too_much_waiting"
            ]

            corrected = plan(end=4)
            corrected["steps"][0]["note"] = "dropped"
            run = await service.enqueue(project_id, "edit", claim.id, corrected, None)
            assert run["scenario"]["steps"][0] == {
                **plan(end=4)["steps"][0],
                "start": 0.0,
                "end": 4.0,
            }
            assert [row["kind"] for row in await service.list_runs(project_id)] == [
                "edit",
                "plan",
            ]
            # The worker gives them to voice.py.
            edit = await service.claim_next()
            assert edit is not None and edit.still_passages == [(2.0, 9.0)]
        finally:
            await engine.dispose()

    asyncio.run(exercise())
    with database.begin() as connection:
        rows = connection.execute(select(JobRow.kind, JobRow.still_passages)).all()
    assert sorted(rows) == [("edit", None), ("plan", [[2.0, 9.0]])]


def test_a_plan_job_without_still_passages_skips_the_waiting_rule(
    database: Engine, tmp_path: Path
) -> None:
    """Plan jobs made before decision 0015 have none: their plans stay valid."""
    project_id, _ = add_project(database)

    async def exercise() -> None:
        engine = create_engine(database.url)
        try:
            service = JobService(create_sessions(engine), tmp_path, tmp_path)
            await service.enqueue(project_id, "plan", None, None, None)
            claim = await service.claim_next()
            assert claim is not None
            (tmp_path / "plan.json").write_text("{}")
            await service.succeed(claim, plan(), tmp_path)
            run = await service.enqueue(project_id, "edit", claim.id, plan(), None)
            assert run["status"] == "queued"
        finally:
            await engine.dispose()

    asyncio.run(exercise())


@pytest.mark.parametrize("stored", [[[2]], {"start": 2}, [[2, "9"]], [[2, -1]]])
def test_unreadable_still_passages_skip_the_waiting_rule(
    database: Engine,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    stored: Any,
) -> None:
    """A server fault the user cannot fix: logged without the value, never a 500,
    and voice.py measures the passages again (decision 0015)."""
    project_id, _ = add_project(database)

    async def exercise() -> None:
        engine = create_engine(database.url)
        try:
            service = JobService(create_sessions(engine), tmp_path, tmp_path)
            await service.enqueue(project_id, "plan", None, None, None)
            claim = await service.claim_next()
            assert claim is not None
            (tmp_path / "plan.json").write_text("{}")
            await service.succeed(claim, plan(), tmp_path, still_passages=[(2, 9)])
            with database.begin() as connection:
                connection.execute(
                    update(JobRow)
                    .where(JobRow.id == claim.id)
                    .values(still_passages=stored)
                )
            run = await service.enqueue(project_id, "edit", claim.id, plan(), None)
            assert run["status"] == "queued"
            edit = await service.claim_next()
            assert edit is not None and edit.still_passages is None
        finally:
            await engine.dispose()

    with caplog.at_level(logging.ERROR, "backend.services.job_service"):
        asyncio.run(exercise())
    assert "unreadable still passages" in caplog.text
    assert "'9'" not in caplog.text and "start" not in caplog.text
