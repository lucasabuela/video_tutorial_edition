"""The pilot worker survives short database outages."""

import asyncio
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from sqlalchemy.exc import OperationalError

from backend.pilot_fixture import APPROVED_SHA256
from backend.services.job_service import JobRejected
from backend.worker import pilot


def database_down() -> OperationalError:
    return OperationalError("SELECT 1", {}, ConnectionRefusedError())


def test_serve_retries_after_a_database_error(tmp_path: Path) -> None:
    jobs = MagicMock()
    jobs.recover_stale = AsyncMock(side_effect=[database_down(), 0])
    jobs.claim_next = AsyncMock(side_effect=asyncio.CancelledError)
    engine = MagicMock(dispose=AsyncMock())
    settings = SimpleNamespace(
        artifact_dir=tmp_path,
        recording=SimpleNamespace(upload_dir=tmp_path),
        pilot_accept_any_recording=False,
    )
    with (
        patch.object(pilot, "RETRY_DELAY", 0),
        patch.object(pilot, "load_development_env"),
        patch("backend.worker.pilot.Settings.from_env", return_value=settings),
        patch.object(pilot, "database_url"),
        patch.object(pilot, "create_engine", return_value=engine),
        patch.object(pilot, "check_schema_version", AsyncMock()),
        patch.object(pilot, "create_sessions"),
        patch.object(pilot, "JobService", return_value=jobs),
        pytest.raises(asyncio.CancelledError),
    ):
        asyncio.run(pilot.serve())
    assert jobs.recover_stale.await_count == 2


def test_lease_survives_a_few_failed_heartbeats() -> None:
    jobs = MagicMock()
    failures = [database_down()] * pilot.HEARTBEAT_FAILURES
    jobs.heartbeat = AsyncMock(side_effect=[*failures, None, JobRejected("lease_lost")])
    with (
        patch.object(pilot, "HEARTBEAT_INTERVAL", 0),
        pytest.raises(JobRejected, match="lease_lost"),
    ):
        asyncio.run(pilot.keep_lease(jobs, MagicMock()))
    assert jobs.heartbeat.await_count == pilot.HEARTBEAT_FAILURES + 2


def test_lease_is_given_up_when_the_database_stays_down() -> None:
    jobs = MagicMock()
    jobs.heartbeat = AsyncMock(side_effect=database_down())
    with (
        patch.object(pilot, "HEARTBEAT_INTERVAL", 0),
        pytest.raises(OperationalError),
    ):
        asyncio.run(pilot.keep_lease(jobs, MagicMock()))
    assert jobs.heartbeat.await_count == pilot.HEARTBEAT_FAILURES + 1


def claimed(source: Path, sha256: str) -> SimpleNamespace:
    return SimpleNamespace(source_path=source, source_sha256=sha256)


def test_source_is_the_uploaded_recording(tmp_path: Path) -> None:
    upload = tmp_path / "upload.mp4"
    upload.write_bytes(b"any recording")
    sha256 = hashlib.sha256(b"any recording").hexdigest()
    copy = tmp_path / "source.mp4"
    pilot.approved_source(copy, claimed(upload, sha256), accept_any=True)  # type: ignore[arg-type]
    assert copy.read_bytes() == b"any recording"


def test_source_is_refused_without_the_setting(tmp_path: Path) -> None:
    upload = tmp_path / "upload.mp4"
    upload.write_bytes(b"any recording")
    sha256 = hashlib.sha256(b"any recording").hexdigest()
    with pytest.raises(pilot.PilotError, match="unsupported_pilot_recording"):
        pilot.approved_source(tmp_path / "copy.mp4", claimed(upload, sha256), False)  # type: ignore[arg-type]


def test_source_changed_since_upload_is_refused(tmp_path: Path) -> None:
    upload = tmp_path / "upload.mp4"
    upload.write_bytes(b"replaced after the upload")
    with pytest.raises(pilot.PilotError, match="pilot_source_unavailable"):
        pilot.approved_source(
            tmp_path / "copy.mp4",
            claimed(upload, APPROVED_SHA256),  # type: ignore[arg-type]
            accept_any=False,
        )


def test_plan_job_keeps_the_plan_format_and_its_still_passages(tmp_path: Path) -> None:
    sentence = "Cliquez sur le bouton Close."
    step = {"title": "A", "narration": sentence, "spoken": sentence, "zoom": ""}
    plan = {"title": "T", "steps": [{"start": 0, "end": 2, **step}], "cuts": []}
    (tmp_path / "plan.json").write_text(json.dumps({**plan, "extra": 1}))
    (tmp_path / "still.json").write_text("[[0.5, 1.5]]")
    scenario, still = pilot.read_plan(tmp_path)
    assert "extra" not in scenario and scenario["steps"][0]["end"] == 2.0
    assert still == [(0.5, 1.5)]
    for name, content in (("still.json", "[[0.5]]"), ("plan.json", "{}")):
        (tmp_path / name).write_text(content)
        with pytest.raises(pilot.PilotError, match="invalid_pilot_output"):
            pilot.read_plan(tmp_path)
    (tmp_path / "still.json").unlink()
    with pytest.raises(pilot.PilotError, match="invalid_pilot_output"):
        pilot.read_plan(tmp_path)


@pytest.mark.parametrize("still", [[(1.0, 2.5)], None])
def test_an_edit_gives_voice_the_still_passages_of_its_plan(
    tmp_path: Path, still: list[tuple[float, float]] | None
) -> None:
    """Measured once by the plan job: voice.py runs ffmpeg for them only when they
    are unknown (decision 0015)."""
    sentence = "Cliquez sur le bouton Close."
    step = {"title": "A", "narration": sentence, "spoken": sentence, "zoom": ""}
    job = SimpleNamespace(
        id=uuid4(),
        kind="edit",
        scenario={"title": "T", "steps": [{"start": 0, "end": 2, **step}]},
        source_sha256=APPROVED_SHA256,
        still_passages=still,
    )
    calls: list[tuple[str, ...]] = []

    async def script(*args: Any, **_: Any) -> None:
        calls.append(args[4:])
        if args[4] == "trial.py":
            raise pilot.PilotError("stop here")

    with (
        patch.object(pilot, "script", script),
        patch.object(pilot, "approved_source"),
        pytest.raises(pilot.PilotError, match="stop here"),
    ):
        asyncio.run(pilot.execute(MagicMock(), job, tmp_path))  # type: ignore[arg-type]
    voice = calls[0]
    assert voice[0] == "voice.py"
    if still is None:
        assert "--still" not in voice
    else:
        path = Path(voice[voice.index("--still") + 1])
        assert json.loads(path.read_text()) == [list(item) for item in still]
