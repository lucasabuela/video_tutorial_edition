"""The pilot worker survives short database outages."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.exc import OperationalError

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
        artifact_dir=tmp_path, recording=SimpleNamespace(upload_dir=tmp_path)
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
