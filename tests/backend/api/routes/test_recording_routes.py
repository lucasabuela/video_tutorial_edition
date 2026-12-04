import hashlib
import logging
import socket
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from datetime import timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
import uvicorn
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.main import app
from backend.database.models import ProjectRow, RecordingRow
from backend.services.media_service import ProbeUnavailable
from backend.services.recording_service import UploadRejected

URL = "/api/recordings"
MP4 = {"Content-Type": "video/mp4"}


@pytest.fixture
def upload_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, database: Engine
) -> Path:
    directory = tmp_path / "uploads"
    monkeypatch.setenv("TUTOGEN_UPLOAD_DIR", str(directory))
    monkeypatch.setenv("TUTOGEN_MAX_UPLOAD_BYTES", "1000000")
    monkeypatch.setenv("TUTOGEN_MIN_FREE_BYTES", "0")
    return directory


@pytest.fixture
def client(upload_dir: Path) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def count_rows(database: Engine) -> tuple[int, int]:
    with database.connect() as connection:
        recordings = connection.execute(
            select(func.count()).select_from(RecordingRow)
        ).scalar_one()
        projects = connection.execute(
            select(func.count()).select_from(ProjectRow)
        ).scalar_one()
    return recordings, projects


def test_upload(
    client: TestClient, upload_dir: Path, valid_video: Path, database: Engine
) -> None:
    content = valid_video.read_bytes()

    response = client.post(URL, content=content, headers=MP4)

    assert response.status_code == 201
    body = response.json()
    assert body == {
        "id": body["id"],
        "project_id": body["project_id"],
        "size_bytes": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
        "duration_seconds": pytest.approx(1, abs=0.1),
    }
    assert [f.name for f in upload_dir.iterdir()] == [f"{body['id']}.mp4"]

    with database.connect() as connection:
        recording = connection.execute(select(RecordingRow.__table__)).one()
        project = connection.execute(select(ProjectRow.__table__)).one()
    assert recording.id == project.recording_id == UUID(body["id"])
    assert project.id == UUID(body["project_id"])
    assert recording.size_bytes == body["size_bytes"]
    assert recording.sha256 == body["sha256"]
    assert recording.duration_seconds == body["duration_seconds"]
    # Both dates have a time zone, and are the start of the same transaction.
    assert recording.created_at.utcoffset() is not None
    assert project.created_at - recording.created_at == timedelta(0)


def test_same_video_can_be_used_by_two_projects(
    client: TestClient, valid_video: Path, database: Engine
) -> None:
    for _ in range(2):
        response = client.post(URL, content=valid_video.read_bytes(), headers=MP4)
        assert response.status_code == 201
    assert count_rows(database) == (2, 2)


def test_nothing_is_saved_if_the_project_cannot_be_inserted(
    client: TestClient,
    upload_dir: Path,
    valid_video: Path,
    database: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_flush = AsyncSession.flush
    flushes = 0

    async def fail_on_project(session: AsyncSession) -> None:
        nonlocal flushes
        flushes += 1
        if flushes == 2:  # the recording was really inserted by the first one
            raise OperationalError("SQL", {}, Exception("connection lost"))
        await real_flush(session)

    monkeypatch.setattr(AsyncSession, "flush", fail_on_project)
    response = client.post(URL, content=valid_video.read_bytes(), headers=MP4)

    assert (response.status_code, response.json()) == (
        503,
        {"code": "database_unavailable"},
    )
    assert flushes == 2
    assert count_rows(database) == (0, 0)
    assert list(upload_dir.iterdir()) == []


def test_video_is_kept_if_only_the_commit_response_is_lost(
    client: TestClient,
    upload_dir: Path,
    valid_video: Path,
    database: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_commit = AsyncSession.commit

    async def commit_then_fail(session: AsyncSession) -> None:
        await real_commit(session)
        raise OperationalError("COMMIT", {}, Exception("connection lost"))

    monkeypatch.setattr(AsyncSession, "commit", commit_then_fail)
    response = client.post(URL, content=valid_video.read_bytes(), headers=MP4)

    assert (response.status_code, response.json()) == (
        503,
        {"code": "upload_result_unknown"},
    )
    # The rows exist: deleting the video would have left a project without it.
    assert count_rows(database) == (1, 1)
    with database.connect() as connection:
        recording_id = connection.scalar(select(RecordingRow.id))
    assert [f.name for f in upload_dir.iterdir()] == [f"{recording_id}.mp4"]


def test_startup_reports_unknown_videos_without_deleting_them(
    upload_dir: Path, valid_video: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with TestClient(app) as client:
        response = client.post(URL, content=valid_video.read_bytes(), headers=MP4)
    known = response.json()["id"]
    unknown = str(uuid4())
    (upload_dir / f"{unknown}.mp4").write_bytes(b"x")

    with caplog.at_level(logging.WARNING), TestClient(app):
        pass

    assert unknown in caplog.text
    assert known not in caplog.text
    assert {f.stem for f in upload_dir.iterdir()} == {known, unknown}


def test_client_file_name_is_never_used(
    client: TestClient, upload_dir: Path, valid_video: Path
) -> None:
    headers = {**MP4, "Content-Disposition": 'attachment; filename="../../evil.mp4"'}
    response = client.post(
        f"{URL}?filename=../../evil.mp4",
        content=valid_video.read_bytes(),
        headers=headers,
    )
    assert response.status_code == 201
    files = [f for f in upload_dir.parent.rglob("*") if f.is_file()]
    assert files == [upload_dir / f"{response.json()['id']}.mp4"]


@pytest.mark.parametrize(
    "content_type", ["", "text/plain", "multipart/form-data; boundary=x", "video/mp4x"]
)
def test_other_content_types_are_rejected(
    client: TestClient, content_type: str
) -> None:
    response = client.post(URL, content=b"x", headers={"Content-Type": content_type})
    assert (response.status_code, response.json()) == (
        415,
        {"code": "unsupported_media_type"},
    )


def test_other_websites_are_not_allowed_to_upload(client: TestClient) -> None:
    response = client.options(
        URL,
        headers={
            "Origin": "https://example.com",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert "access-control-allow-origin" not in response.headers


@pytest.mark.parametrize(
    ("content", "status", "code"),
    [
        (b"", 422, "empty_file"),
        (b"not a video", 422, "invalid_video"),
        (b"x" * 1_000_001, 413, "file_too_large"),
        # An iterator is sent without Content-Length.
        (iter([b"x" * 600_000, b"x" * 600_000]), 413, "file_too_large"),
    ],
    ids=["empty", "invalid", "declared too large", "undeclared too large"],
)
def test_invalid_uploads_leave_no_file(
    client: TestClient,
    upload_dir: Path,
    content: bytes | Iterable[bytes],
    status: int,
    code: str,
) -> None:
    response = client.post(URL, content=content, headers=MP4)
    assert (response.status_code, response.json()) == (status, {"code": code})
    assert list(upload_dir.iterdir()) == []


def test_invalid_content_length_is_rejected(client: TestClient) -> None:
    response = client.post(URL, content=b"x", headers={**MP4, "Content-Length": "-1"})
    assert (response.status_code, response.json()) == (
        400,
        {"code": "invalid_content_length"},
    )


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (UploadRejected("upload_timeout"), 408, "upload_timeout"),
        (UploadRejected("too_many_uploads"), 503, "too_many_uploads"),
        (UploadRejected("storage_full"), 507, "storage_full"),
        (ProbeUnavailable(), 500, "video_check_unavailable"),
        (OSError("disk error"), 500, "storage_error"),
    ],
)
def test_service_errors_have_a_stable_code(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    status: int,
    code: str,
) -> None:
    async def fail(*_: object) -> None:
        raise error

    monkeypatch.setattr(app.state.recording_service, "save", fail)
    response = client.post(URL, content=b"x", headers=MP4)
    assert (response.status_code, response.json()) == (status, {"code": code})
    assert ("retry-after" in response.headers) == (code == "too_many_uploads")


def wait_until(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < deadline, "condition not met in time"
        time.sleep(0.01)


@pytest.fixture
def server_port(upload_dir: Path) -> Iterator[int]:
    """Runs a real server: TestClient cannot lose its connection."""
    server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="warning"))
    thread = threading.Thread(target=server.run)
    thread.start()
    try:
        wait_until(lambda: server.started)
        yield server.servers[0].sockets[0].getsockname()[1]
    finally:
        server.should_exit = True
        thread.join()


def test_lost_connection_removes_the_partial_file(
    server_port: int, upload_dir: Path
) -> None:
    with socket.create_connection(("127.0.0.1", server_port)) as connection:
        connection.sendall(
            b"POST /api/recordings HTTP/1.1\r\nHost: localhost\r\n"
            b"Content-Type: video/mp4\r\nContent-Length: 500000\r\n\r\n" + b"x" * 1000
        )
        wait_until(lambda: len(list(upload_dir.glob("*.part"))) == 1)

    wait_until(lambda: list(upload_dir.iterdir()) == [])
    assert app.state.recording_service._active_uploads == 0
