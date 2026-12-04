"""Receives recordings. Videos go on disk, and everything else in the database.

Limits are tracked in memory, and leftover files are removed at startup: only
one API process may use an upload directory.
"""

import asyncio
import errno
import hashlib
import logging
import os
import shutil
from collections.abc import AsyncIterator, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, BinaryIO, get_type_hints
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import (
    DBAPIError,
    InterfaceError,
    OperationalError,
    SQLAlchemyError,
)
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from backend.database.engine import Sessions
from backend.database.models import ProjectRow, RecordingRow
from backend.services.media_service import check_video

logger = logging.getLogger(__name__)

ENV_PREFIX = "TUTOGEN_"
WRITE_BUFFER_BYTES = 1024 * 1024


@dataclass(frozen=True)
class RecordingConfig:
    """Each field can be set with `TUTOGEN_<FIELD>`, e.g. `TUTOGEN_UPLOAD_DIR`."""

    upload_dir: Path = Path(__file__).resolve().parents[2] / "data" / "uploads"
    max_upload_bytes: int = 1_000_000_000
    max_duration_seconds: float = 300
    max_concurrent_uploads: int = 2
    max_stored_bytes: int = 10_000_000_000
    min_free_bytes: int = 2_000_000_000
    # Longest wait for the next bytes, then longest wait for the whole body.
    idle_timeout_seconds: float = 30
    upload_timeout_seconds: float = 30 * 60
    probe_timeout_seconds: float = 10
    # For each database operation. Closing a connection that no longer responds
    # can take longer.
    database_timeout_seconds: float = 10

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "RecordingConfig":
        # `field.type` can be a string; the resolved hints are always classes.
        types = get_type_hints(cls)
        values: dict[str, Any] = {}
        for field in fields(cls):
            name = ENV_PREFIX + field.name.upper()
            if name in env:
                try:
                    values[field.name] = types[field.name](env[name])
                except ValueError as error:
                    raise ValueError(f"invalid value for {name}") from error
        return cls(**values)


@dataclass(frozen=True)
class Recording:
    id: str
    project_id: str
    size_bytes: int
    sha256: str
    duration_seconds: float


class UploadRejected(Exception):
    """The upload breaks a limit or could not be saved.

    `code` is sent to the frontend.
    """

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class RecordingService:
    def __init__(self, config: RecordingConfig, sessions: Sessions) -> None:
        self.config = config
        self._sessions = sessions
        self._active_uploads = 0

    def prepare(self) -> None:
        """Creates the directory and removes files left by a crash."""
        self.config.upload_dir.mkdir(parents=True, exist_ok=True)
        for part in self.config.upload_dir.glob("*.part"):
            part.unlink()

    async def report_unknown_files(self) -> None:
        """Logs the videos that are not in the database, and never deletes them.

        With the wrong database, every video would look unknown.
        """
        async with (
            asyncio.timeout(self.config.database_timeout_seconds),
            self._sessions() as session,
        ):
            known = {str(id) for id in await session.scalars(select(RecordingRow.id))}
        files = {path.stem for path in self.config.upload_dir.glob("*.mp4")}
        if unknown := sorted(files - known):
            logger.warning(
                "%d videos are not in the database and were kept: %s",
                len(unknown),
                ", ".join(unknown),
            )

    async def save(
        self, chunks: AsyncIterator[bytes], declared_size: int | None
    ) -> Recording:
        """Stores a recording and creates its project.

        The video only gets its `.mp4` name once checked.
        """
        if declared_size is not None and declared_size > self.config.max_upload_bytes:
            raise UploadRejected("file_too_large")
        # Avoids receiving a whole video that could not be saved. This `await`
        # must stay before `_reserve_space`.
        await self._check_database()

        try:
            with self._reserve_space():
                return await self._receive_and_publish(chunks, declared_size)
        except OSError as error:
            if error.errno in (errno.ENOSPC, errno.EDQUOT):
                raise UploadRejected("storage_full") from error
            raise

    async def _check_database(self) -> None:
        try:
            async with (
                asyncio.timeout(self.config.database_timeout_seconds),
                self._sessions() as session,
            ):
                await session.execute(select(1))
        except (SQLAlchemyError, OSError) as error:
            logger.exception("Cannot use the database")
            raise UploadRejected(_database_error_code(error)) from error

    @contextmanager
    def _reserve_space(self) -> Iterator[None]:
        """Reserves an upload slot and the space for the largest allowed file.

        There must be no `await` between the checks and the reservation.
        Otherwise, two uploads could both pass the checks before either one
        reserves its space.
        """
        config = self.config
        if self._active_uploads >= config.max_concurrent_uploads:
            raise UploadRejected("too_many_uploads")

        # Every active upload counts as a full-size file, including this one.
        # The bytes it has already written are counted twice in the free space
        # check, so the check can only be too strict.
        reserved = (self._active_uploads + 1) * config.max_upload_bytes
        stored = sum(f.stat().st_size for f in config.upload_dir.glob("*.mp4"))
        free = shutil.disk_usage(config.upload_dir).free
        if (
            stored + reserved > config.max_stored_bytes
            or free - reserved < config.min_free_bytes
        ):
            raise UploadRejected("storage_full")

        self._active_uploads += 1
        try:
            yield
        finally:
            self._active_uploads -= 1

    async def _receive_and_publish(
        self, chunks: AsyncIterator[bytes], declared_size: int | None
    ) -> Recording:
        config = self.config
        # The name never comes from the client. Both files are in the same
        # directory because a rename is only atomic within a file system.
        recording_id = str(uuid4())
        part = config.upload_dir / f"{recording_id}.part"
        try:
            with part.open("xb") as file:
                size, sha256 = await self._write(chunks, file)
                if size == 0:
                    raise UploadRejected("empty_file")
                if declared_size is not None and size != declared_size:
                    raise UploadRejected("incomplete_upload")
                await asyncio.to_thread(_flush_to_disk, file)

            duration = await check_video(
                part,
                max_duration_seconds=config.max_duration_seconds,
                timeout_seconds=config.probe_timeout_seconds,
            )
            final = part.with_suffix(".mp4")
            await asyncio.to_thread(_publish, part, final)
        finally:
            part.unlink(missing_ok=True)

        recording = Recording(recording_id, str(uuid4()), size, sha256, duration)
        await self._save_rows(recording, final)
        return recording

    async def _save_rows(self, recording: Recording, video: Path) -> None:
        """Adds the recording and its project in one transaction.

        The video is already in place: a crash can leave a video without rows,
        but never rows without their video. If the connection is lost during
        COMMIT, PostgreSQL may have saved the rows, so the video must be kept.
        """
        commit_started = False
        try:
            async with (
                asyncio.timeout(self.config.database_timeout_seconds),
                self._sessions() as session,
            ):
                recording_id = UUID(recording.id)
                session.add(
                    RecordingRow(
                        id=recording_id,
                        size_bytes=recording.size_bytes,
                        sha256=recording.sha256,
                        duration_seconds=recording.duration_seconds,
                    )
                )
                # The project refers to this row, so it must be inserted first.
                await session.flush()
                session.add(
                    ProjectRow(id=UUID(recording.project_id), recording_id=recording_id)
                )
                # Sends every INSERT now: after this, only COMMIT can fail.
                await session.flush()
                commit_started = True
                await session.commit()
        # Also handles a cancelled request, which is not an `Exception`.
        except BaseException as error:
            if commit_started:
                logger.exception(
                    "Recording %s may not be in the database: its video was kept",
                    recording.id,
                )
                code = "upload_result_unknown"
            else:
                logger.exception("Recording %s was not saved", recording.id)
                # Kept synchronous: this handler also runs on cancellation, and
                # an `await` here could be cancelled again before the video is
                # deleted. Deleting one file is a single short system call.
                video.unlink(missing_ok=True)  # noqa: ASYNC240
                code = _database_error_code(error)
            if isinstance(error, (SQLAlchemyError, OSError)):
                raise UploadRejected(code) from error
            raise

    async def _write(
        self, chunks: AsyncIterator[bytes], file: BinaryIO
    ) -> tuple[int, str]:
        digest = hashlib.sha256()
        size = 0
        buffer = bytearray()

        def write_buffer() -> None:
            file.write(buffer)
            digest.update(buffer)

        async for chunk in self._with_timeouts(chunks):
            size += len(chunk)
            if size > self.config.max_upload_bytes:
                raise UploadRejected("file_too_large")
            buffer += chunk
            if len(buffer) >= WRITE_BUFFER_BYTES:
                # Waiting for the write before reading more limits memory use
                # and slows the client down if the disk is slow. The thread
                # keeps the event loop free for other requests.
                await asyncio.to_thread(write_buffer)
                buffer.clear()

        await asyncio.to_thread(write_buffer)
        return size, digest.hexdigest()

    async def _with_timeouts(
        self, chunks: AsyncIterator[bytes]
    ) -> AsyncIterator[bytes]:
        """Limits the time spent waiting for data, without interrupting writes."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.config.upload_timeout_seconds
        while True:
            now = loop.time()
            if now >= deadline:
                raise UploadRejected("upload_timeout")
            try:
                async with asyncio.timeout_at(
                    min(now + self.config.idle_timeout_seconds, deadline)
                ):
                    chunk = await anext(chunks, None)
            except TimeoutError as error:
                raise UploadRejected("upload_timeout") from error
            if chunk is None:
                return
            yield chunk


def _database_error_code(error: BaseException) -> str:
    """Separates a database that cannot be reached from a bug, such as a bad value."""
    # `OSError` includes the `TimeoutError` raised by `asyncio.timeout`.
    unavailable = isinstance(
        error, (OperationalError, InterfaceError, PoolTimeoutError, OSError)
    ) or (isinstance(error, DBAPIError) and error.connection_invalidated)
    return "database_unavailable" if unavailable else "storage_error"


def _flush_to_disk(file: BinaryIO) -> None:
    file.flush()
    os.fsync(file.fileno())


def _publish(part: Path, final: Path) -> None:
    """Makes the complete file visible, then saves its new name to disk."""
    os.replace(part, final)
    try:
        directory = os.open(final.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    except OSError:
        # The client will get an error, so the file must not remain.
        final.unlink(missing_ok=True)
        raise
