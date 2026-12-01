"""Receives recordings and stores them on disk.

Limits are tracked in memory, and leftover files are removed at startup: only
one API process may use an upload directory.
"""

import asyncio
import errno
import hashlib
import os
import shutil
from collections.abc import AsyncIterator, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, fields
from pathlib import Path
from typing import BinaryIO
from uuid import uuid4

from backend.services.media_service import check_video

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

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "RecordingConfig":
        values = {}
        for field in fields(cls):
            name = ENV_PREFIX + field.name.upper()
            if name in env:
                try:
                    values[field.name] = field.type(env[name])
                except ValueError as error:
                    raise ValueError(f"invalid value for {name}") from error
        return cls(**values)


@dataclass(frozen=True)
class Recording:
    id: str
    size_bytes: int
    sha256: str
    duration_seconds: float


class UploadRejected(Exception):
    """The upload breaks a limit. `code` is sent to the frontend."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class RecordingService:
    def __init__(self, config: RecordingConfig) -> None:
        self.config = config
        self._active_uploads = 0

    def prepare(self) -> None:
        """Creates the directory and removes files left by a crash."""
        self.config.upload_dir.mkdir(parents=True, exist_ok=True)
        for part in self.config.upload_dir.glob("*.part"):
            part.unlink()

    async def save(
        self, chunks: AsyncIterator[bytes], declared_size: int | None
    ) -> Recording:
        """Stores a recording. It only gets its `.mp4` name once checked."""
        if declared_size is not None and declared_size > self.config.max_upload_bytes:
            raise UploadRejected("file_too_large")

        try:
            with self._reserve_space():
                return await self._receive_and_publish(chunks, declared_size)
        except OSError as error:
            if error.errno in (errno.ENOSPC, errno.EDQUOT):
                raise UploadRejected("storage_full") from error
            raise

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
            await asyncio.to_thread(_publish, part, part.with_suffix(".mp4"))
        finally:
            part.unlink(missing_ok=True)
        return Recording(recording_id, size, sha256, duration)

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
