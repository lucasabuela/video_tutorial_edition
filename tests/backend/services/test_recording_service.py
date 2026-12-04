import asyncio
import errno
import hashlib
import os
import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from sqlalchemy.exc import IntegrityError, OperationalError

from backend.database.engine import Sessions
from backend.database.models import ProjectRow, RecordingRow
from backend.services import recording_service
from backend.services.recording_service import (
    Recording,
    RecordingConfig,
    RecordingService,
    UploadRejected,
)


class FakeSessions:
    """Replaces the database and can fail at a given step.

    Steps are "execute", "flush" and "commit". Tests with a real database are in
    `test_recording_routes.py`.
    """

    def __init__(
        self, failing_step: str | None = None, error: BaseException | None = None
    ) -> None:
        self.failing_step = failing_step
        self.error = error
        self.steps: list[str] = []
        self.rows: list[object] = []

    def __call__(self) -> "FakeSessions":
        return self

    async def __aenter__(self) -> "FakeSessions":
        return self

    async def __aexit__(self, *_: object) -> None:
        pass

    def add(self, row: object) -> None:
        self.rows.append(row)

    async def execute(self, _: object) -> None:
        await self._run("execute")

    async def flush(self) -> None:
        await self._run("flush")

    async def commit(self) -> None:
        await self._run("commit")

    async def _run(self, step: str) -> None:
        self.steps.append(step)
        if step == self.failing_step:
            if self.error is None:
                await asyncio.sleep(60)  # the database does not answer
            else:
                raise self.error


def make_service(
    directory: Path, sessions: FakeSessions | None = None, **limits: Any
) -> RecordingService:
    config = RecordingConfig(upload_dir=directory, **{"min_free_bytes": 0, **limits})
    # FakeSessions only implements the part of a session factory that is used.
    service = RecordingService(config, cast(Sessions, sessions or FakeSessions()))
    service.prepare()
    return service


async def stream(*chunks: bytes) -> AsyncIterator[bytes]:
    for chunk in chunks:
        yield chunk


def save(
    service: RecordingService, *chunks: bytes, declared_size: int | None = None
) -> Recording:
    return asyncio.run(service.save(stream(*chunks), declared_size))


def rejection_code(
    service: RecordingService, *chunks: bytes, declared_size: int | None = None
) -> str:
    with pytest.raises(UploadRejected) as error:
        save(service, *chunks, declared_size=declared_size)
    return error.value.code


def test_stored_file_is_identical(tmp_path: Path, valid_video: Path) -> None:
    content = valid_video.read_bytes()
    chunks = [content[i : i + 1000] for i in range(0, len(content), 1000)]

    recording = save(make_service(tmp_path), *chunks, declared_size=len(content))

    assert [f.name for f in tmp_path.iterdir()] == [f"{recording.id}.mp4"]
    assert (tmp_path / f"{recording.id}.mp4").read_bytes() == content
    assert recording.size_bytes == len(content)
    assert recording.sha256 == hashlib.sha256(content).hexdigest()


def test_content_larger_than_the_write_buffer_is_kept(tmp_path: Path) -> None:
    content = os.urandom(recording_service.WRITE_BUFFER_BYTES * 2 + 123)
    chunks = [content[i : i + 70_000] for i in range(0, len(content), 70_000)]
    path = tmp_path / "file"

    async def write() -> tuple[int, str]:
        with path.open("xb") as file:
            return await make_service(tmp_path)._write(stream(*chunks), file)

    assert asyncio.run(write()) == (len(content), hashlib.sha256(content).hexdigest())
    assert path.read_bytes() == content


@pytest.mark.parametrize(
    ("chunks", "declared_size", "code"),
    [
        ([], None, "empty_file"),
        ([b"x" * 10], 20, "incomplete_upload"),
        ([b"x" * 60, b"x" * 60], None, "file_too_large"),
        # The declared size can be false.
        ([b"x" * 60, b"x" * 60], 50, "file_too_large"),
    ],
)
def test_rejected_upload_leaves_no_file(
    tmp_path: Path, chunks: list[bytes], declared_size: int | None, code: str
) -> None:
    service = make_service(tmp_path, max_upload_bytes=100)
    assert rejection_code(service, *chunks, declared_size=declared_size) == code
    assert list(tmp_path.iterdir()) == []
    assert service._active_uploads == 0


def test_declared_size_is_checked_before_reading(tmp_path: Path) -> None:
    async def unread() -> AsyncIterator[bytes]:
        pytest.fail("the body was read")
        yield b""

    service = make_service(tmp_path, max_upload_bytes=100)
    with pytest.raises(UploadRejected, match="file_too_large"):
        asyncio.run(service.save(unread(), 101))


def test_rest_of_the_body_is_not_read_after_the_limit(tmp_path: Path) -> None:
    read = 0

    async def endless() -> AsyncIterator[bytes]:
        nonlocal read
        while True:
            read += 10
            yield b"x" * 10

    service = make_service(tmp_path, max_upload_bytes=100)
    with pytest.raises(UploadRejected, match="file_too_large"):
        asyncio.run(service.save(endless(), None))
    assert read == 110


def test_silent_upload_is_stopped(tmp_path: Path) -> None:
    async def silent() -> AsyncIterator[bytes]:
        yield b"x"
        await asyncio.sleep(60)

    service = make_service(tmp_path, idle_timeout_seconds=0.05)
    with pytest.raises(UploadRejected, match="upload_timeout"):
        asyncio.run(service.save(silent(), None))
    assert list(tmp_path.iterdir()) == []


def test_slow_upload_is_stopped_even_if_it_is_never_silent(tmp_path: Path) -> None:
    async def slow() -> AsyncIterator[bytes]:
        while True:
            yield b"x"
            await asyncio.sleep(0.01)

    service = make_service(
        tmp_path, idle_timeout_seconds=10, upload_timeout_seconds=0.1
    )
    with pytest.raises(UploadRejected, match="upload_timeout"):
        asyncio.run(asyncio.wait_for(service.save(slow(), None), timeout=5))
    assert list(tmp_path.iterdir()) == []


def test_stored_recordings_count_towards_the_quota(tmp_path: Path) -> None:
    service = make_service(tmp_path, max_upload_bytes=100, max_stored_bytes=150)
    (tmp_path / "old.mp4").write_bytes(b"x" * 51)
    assert rejection_code(service, b"x") == "storage_full"
    (tmp_path / "old.mp4").write_bytes(b"x" * 50)
    assert rejection_code(service) == "empty_file"  # accepted, then found empty


def test_minimum_free_space_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = make_service(tmp_path, max_upload_bytes=100, min_free_bytes=1000)
    monkeypatch.setattr(shutil, "disk_usage", lambda _: SimpleNamespace(free=1099))
    assert rejection_code(service, b"x") == "storage_full"
    monkeypatch.setattr(shutil, "disk_usage", lambda _: SimpleNamespace(free=1100))
    assert rejection_code(service) == "empty_file"  # accepted, then found empty


def test_disk_full_while_writing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def disk_full(_: object) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(recording_service, "_flush_to_disk", disk_full)
    service = make_service(tmp_path)
    assert rejection_code(service, b"x") == "storage_full"
    assert list(tmp_path.iterdir()) == []
    assert service._active_uploads == 0


def test_file_is_removed_if_its_name_cannot_be_saved(
    tmp_path: Path, valid_video: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = make_service(tmp_path)
    real_fsync = os.fsync
    calls = 0

    def fail_on_directory(descriptor: int) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:  # the first call is for the file
            raise OSError(errno.EIO, "I/O error")
        real_fsync(descriptor)

    monkeypatch.setattr(os, "fsync", fail_on_directory)
    with pytest.raises(OSError, match="I/O error"):
        save(service, valid_video.read_bytes())
    assert list(tmp_path.iterdir()) == []


def test_startup_only_removes_partial_files(tmp_path: Path) -> None:
    (tmp_path / "crashed.part").write_bytes(b"x")
    (tmp_path / "complete.mp4").write_bytes(b"x")
    make_service(tmp_path)
    assert [f.name for f in tmp_path.iterdir()] == ["complete.mp4"]


def connection_lost() -> OperationalError:
    return OperationalError("SQL", {}, Exception("connection lost"))


def test_recording_is_inserted_before_its_project(
    tmp_path: Path, valid_video: Path
) -> None:
    sessions = FakeSessions()
    recording = save(make_service(tmp_path, sessions), valid_video.read_bytes())

    assert sessions.steps == ["execute", "flush", "flush", "commit"]
    recording_row, project_row = sessions.rows
    assert isinstance(recording_row, RecordingRow)
    assert isinstance(project_row, ProjectRow)
    assert str(recording_row.id) == str(project_row.recording_id) == recording.id
    assert str(project_row.id) == recording.project_id


@pytest.mark.parametrize("error", [connection_lost(), None], ids=["lost", "silent"])
def test_body_is_not_read_without_the_database(
    tmp_path: Path, error: Exception | None
) -> None:
    async def unread() -> AsyncIterator[bytes]:
        pytest.fail("the body was read")
        yield b""

    sessions = FakeSessions("execute", error)
    service = make_service(tmp_path, sessions, database_timeout_seconds=0.05)
    with pytest.raises(UploadRejected, match="database_unavailable"):
        asyncio.run(service.save(unread(), None))
    assert list(tmp_path.iterdir()) == []
    assert service._active_uploads == 0


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (connection_lost(), "database_unavailable"),
        (None, "database_unavailable"),
        # A bug, not an outage: trying again would not help.
        (IntegrityError("SQL", {}, Exception("bad value")), "storage_error"),
    ],
    ids=["lost", "silent", "bug"],
)
def test_video_is_removed_if_the_database_fails_before_commit(
    tmp_path: Path, valid_video: Path, error: Exception | None, code: str
) -> None:
    sessions = FakeSessions("flush", error)
    service = make_service(tmp_path, sessions, database_timeout_seconds=0.05)

    assert rejection_code(service, valid_video.read_bytes()) == code
    assert "commit" not in sessions.steps
    assert list(tmp_path.iterdir()) == []
    assert service._active_uploads == 0


@pytest.mark.parametrize("error", [connection_lost(), None], ids=["lost", "silent"])
def test_video_is_kept_if_the_commit_result_is_unknown(
    tmp_path: Path,
    valid_video: Path,
    caplog: pytest.LogCaptureFixture,
    error: Exception | None,
) -> None:
    sessions = FakeSessions("commit", error)
    service = make_service(tmp_path, sessions, database_timeout_seconds=0.05)

    code = rejection_code(service, valid_video.read_bytes())

    assert code == "upload_result_unknown"
    [video] = tmp_path.iterdir()
    assert video.suffix == ".mp4"
    assert video.stem in caplog.text
    assert service._active_uploads == 0


@pytest.mark.parametrize(("step", "kept"), [("flush", 0), ("commit", 1)])
def test_cancelled_request_follows_the_same_rules(
    tmp_path: Path, valid_video: Path, step: str, kept: int
) -> None:
    service = make_service(tmp_path, FakeSessions(step, asyncio.CancelledError()))
    with pytest.raises(asyncio.CancelledError):
        save(service, valid_video.read_bytes())
    assert len(list(tmp_path.glob("*.mp4"))) == kept
    assert service._active_uploads == 0


def start_together(service: RecordingService, count: int) -> list[str]:
    """Starts uploads that all stay open until each one was accepted or rejected."""

    async def run() -> list[str]:
        finish = asyncio.Event()

        async def blocked() -> AsyncIterator[bytes]:
            await finish.wait()
            return
            yield b""

        async def upload() -> str:
            try:
                await service.save(blocked(), None)
            except UploadRejected as error:
                return error.code
            return "saved"

        tasks = [asyncio.create_task(upload()) for _ in range(count)]
        await asyncio.sleep(0.05)
        finish.set()
        return sorted(await asyncio.gather(*tasks))

    return asyncio.run(run())


def test_concurrent_uploads_are_limited(tmp_path: Path) -> None:
    service = make_service(tmp_path, max_concurrent_uploads=2)
    assert start_together(service, 3) == [
        "empty_file",
        "empty_file",
        "too_many_uploads",
    ]
    assert service._active_uploads == 0


def test_concurrent_uploads_cannot_exceed_the_quota(tmp_path: Path) -> None:
    """There is room for 1.5 files: only one of the two uploads is accepted."""
    service = make_service(tmp_path, max_upload_bytes=100, max_stored_bytes=150)
    assert start_together(service, 2) == ["empty_file", "storage_full"]


def test_await_before_the_reservation_would_exceed_the_quota() -> None:
    """Shows why `_reserve_space` must not contain an `await`."""

    async def reserve_all(pause: bool) -> int:
        reserved = 0

        async def reserve() -> None:
            nonlocal reserved
            if reserved + 100 <= 150:
                if pause:
                    await asyncio.sleep(0)  # the other upload runs its check here
                reserved += 100

        await asyncio.gather(reserve(), reserve())
        return reserved

    assert asyncio.run(reserve_all(pause=False)) == 100
    assert asyncio.run(reserve_all(pause=True)) == 200


def test_default_directory_is_ignored_by_git() -> None:
    root = Path(__file__).resolve().parents[3]
    assert RecordingConfig().upload_dir == root / "data" / "uploads"


def test_config_is_read_from_the_environment() -> None:
    config = RecordingConfig.from_env(
        {"TUTOGEN_UPLOAD_DIR": "/videos", "TUTOGEN_MAX_UPLOAD_BYTES": "5"}
    )
    assert (config.upload_dir, config.max_upload_bytes) == (Path("/videos"), 5)
    with pytest.raises(ValueError, match="TUTOGEN_MAX_UPLOAD_BYTES"):
        RecordingConfig.from_env({"TUTOGEN_MAX_UPLOAD_BYTES": "1 GB"})
