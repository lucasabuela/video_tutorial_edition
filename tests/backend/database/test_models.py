"""Checks the constraints in the database created by the real migrations."""

from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import Engine, delete, func, insert, select
from sqlalchemy.exc import IntegrityError

from backend.database.models import ProjectRow, RecordingRow
from tests.reset_database import run_alembic


def recording(**changes: Any) -> dict[str, Any]:
    return {
        "id": uuid4(),
        "size_bytes": 1,
        "sha256": "a" * 64,
        "duration_seconds": 1.0,
        **changes,
    }


def test_migrations_match_the_models(database: Engine) -> None:
    run_alembic(database.url, "check")


def test_files_larger_than_an_integer_are_allowed(database: Engine) -> None:
    with database.begin() as connection:
        connection.execute(insert(RecordingRow).values(recording(size_bytes=2**31)))


@pytest.mark.parametrize(
    ("changes", "constraint"),
    [
        ({"size_bytes": 0}, "ck_recordings_size_bytes"),
        ({"sha256": "a" * 63}, "ck_recordings_sha256"),
        ({"sha256": "A" * 64}, "ck_recordings_sha256"),
        ({"duration_seconds": 0.0}, "ck_recordings_duration_seconds"),
        ({"duration_seconds": float("inf")}, "ck_recordings_duration_seconds"),
        ({"duration_seconds": float("nan")}, "ck_recordings_duration_seconds"),
    ],
)
def test_impossible_values_are_rejected(
    database: Engine, changes: dict[str, Any], constraint: str
) -> None:
    with pytest.raises(IntegrityError, match=constraint), database.begin() as c:
        c.execute(insert(RecordingRow).values(recording(**changes)))


def test_project_needs_an_existing_recording(database: Engine) -> None:
    with (
        pytest.raises(IntegrityError, match="fk_projects_recording_id"),
        database.begin() as connection,
    ):
        connection.execute(
            insert(ProjectRow).values(id=uuid4(), recording_id=uuid4())
        )
    with (
        pytest.raises(IntegrityError, match="null value"),
        database.begin() as connection,
    ):
        connection.execute(insert(ProjectRow).values(id=uuid4(), recording_id=None))


def test_recording_has_at_most_one_project(database: Engine) -> None:
    values = recording()
    with database.begin() as connection:
        connection.execute(insert(RecordingRow).values(values))
        connection.execute(
            insert(ProjectRow).values(id=uuid4(), recording_id=values["id"])
        )
    with (
        pytest.raises(IntegrityError, match="uq_projects_recording_id"),
        database.begin() as connection,
    ):
        connection.execute(
            insert(ProjectRow).values(id=uuid4(), recording_id=values["id"])
        )


def test_recording_used_by_a_project_cannot_be_deleted(database: Engine) -> None:
    values = recording()
    with database.begin() as connection:
        connection.execute(insert(RecordingRow).values(values))
        connection.execute(
            insert(ProjectRow).values(id=uuid4(), recording_id=values["id"])
        )
    with (
        pytest.raises(IntegrityError, match="fk_projects_recording_id"),
        database.begin() as connection,
    ):
        connection.execute(delete(RecordingRow))

    # Deleting a project does not delete its recording.
    with database.begin() as connection:
        connection.execute(delete(ProjectRow))
        assert connection.scalar(select(func.count()).select_from(RecordingRow)) == 1
