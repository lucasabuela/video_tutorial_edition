"""Local disk and S3-compatible object store implementations."""

import mimetypes
import os
import shutil
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Protocol
from uuid import uuid4

from botocore.exceptions import BotoCoreError, ClientError

from backend.settings import Settings, StorageConfig

CHUNK_BYTES = 1024 * 1024
NOT_FOUND_CODES = {"404", "NoSuchKey", "NoSuchBucket", "NotFound"}


class ObjectNotFound(Exception):
    """Raised when a requested object or prefix does not exist."""


class StorageError(Exception):
    """Raised when the backing object store fails an operation."""


@dataclass(frozen=True)
class StoredObject:
    key: str
    size_bytes: int
    content_type: str = "application/octet-stream"
    local_path: Path | None = None


class ObjectStore(Protocol):
    def prepare(self) -> None: ...

    def put_file(
        self,
        key: str,
        source: Path,
        content_type: str = "application/octet-stream",
    ) -> None: ...

    def download_file(self, key: str, destination: Path) -> None: ...

    def put_directory(self, prefix: str, source_dir: Path) -> None: ...

    def download_directory(self, prefix: str, destination_dir: Path) -> None: ...

    def head(self, key: str) -> StoredObject: ...

    def iter_range(
        self,
        key: str,
        start: int,
        end: int,
        chunk_size: int = CHUNK_BYTES,
    ) -> Iterator[bytes]: ...

    def delete(self, key: str) -> None: ...

    def list_keys(self, prefix: str) -> list[str]: ...

    def total_size(self, prefix: str) -> int: ...

    def exists(self, key: str) -> bool: ...


def _normalize_key(key: str) -> str:
    cleaned = key.strip().lstrip("/")
    if not cleaned or "\\" in cleaned:
        raise ValueError(f"invalid object key: {key!r}")
    parts = PurePosixPath(cleaned).parts
    if any(part in {"", ".", ".."} for part in parts):
        raise ValueError(f"invalid object key: {key!r}")
    return "/".join(parts)


def _normalize_prefix(prefix: str) -> str:
    cleaned = prefix.strip().strip("/")
    if not cleaned:
        return ""
    return _normalize_key(cleaned) + "/"


def _content_type(path: Path) -> str:
    if path.suffix.lower() == ".mp4":
        return "video/mp4"
    guessed, _ = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"


def _fsync_directory(directory: Path) -> None:
    if os.name == "nt":
        return
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    fd = os.open(directory, flags)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _atomic_copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
    try:
        shutil.copyfile(source, tmp)
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def _safe_child(root: Path, relative: str) -> Path:
    resolved_root = root.resolve()
    candidate = (resolved_root / relative).resolve()
    if not candidate.is_relative_to(resolved_root):
        raise StorageError(f"unsafe relative path: {relative!r}")
    return candidate


def _error_code(error: ClientError) -> str:
    err = error.response.get("Error", {})
    code = err.get("Code")
    if isinstance(code, str) and code:
        return code
    status = error.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
    return str(status) if status is not None else ""


class LocalObjectStore:
    """Object store backed by the local upload and artifact directories."""

    def __init__(self, upload_dir: Path, artifact_dir: Path) -> None:
        self.upload_dir = upload_dir.resolve()
        self.artifact_dir = artifact_dir.resolve()

    def _resolve(self, key: str) -> Path:
        normalized = _normalize_key(key)
        head, _, tail = normalized.partition("/")
        if not tail:
            raise ValueError(f"object key must include a namespace prefix: {key!r}")
        if head == "uploads":
            return _safe_child(self.upload_dir, tail)
        if head == "artifacts":
            return _safe_child(self.artifact_dir, tail)
        raise ValueError(f"unsupported key namespace {head!r} in {key!r}")

    def _prefix_root(self, prefix: str) -> tuple[str, Path, Path]:
        normalized = _normalize_prefix(prefix)
        head, _, tail = normalized.rstrip("/").partition("/")
        if head == "uploads":
            base = self.upload_dir
        elif head == "artifacts":
            base = self.artifact_dir
        else:
            raise ValueError(f"unsupported prefix namespace {head!r} in {prefix!r}")
        target = _safe_child(base, tail) if tail else base
        return head, base, target

    def prepare(self) -> None:
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        self.artifact_dir.mkdir(parents=True, exist_ok=True)

    def put_file(
        self,
        key: str,
        source: Path,
        content_type: str = "application/octet-stream",
    ) -> None:
        del content_type
        target = self._resolve(key)
        resolved_source = source.resolve()
        if resolved_source == target:
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        if resolved_source.parent == target.parent:
            os.replace(resolved_source, target)
            try:
                _fsync_directory(target.parent)
            except OSError:
                target.unlink(missing_ok=True)
                raise
            return
        _atomic_copy(resolved_source, target)
        try:
            _fsync_directory(target.parent)
        except OSError:
            target.unlink(missing_ok=True)
            raise

    def download_file(self, key: str, destination: Path) -> None:
        target = self._resolve(key)
        if not target.is_file():
            raise ObjectNotFound(key)
        _atomic_copy(target, destination)

    def put_directory(self, prefix: str, source_dir: Path) -> None:
        base_prefix = _normalize_prefix(prefix)
        resolved_source = source_dir.resolve()
        if not resolved_source.is_dir():
            raise StorageError(f"source directory does not exist: {source_dir}")
        for path in sorted(resolved_source.rglob("*")):
            if path.is_symlink():
                raise StorageError(f"symbolic links cannot be stored: {path}")
            if path.is_file():
                rel = path.relative_to(resolved_source).as_posix()
                self.put_file(f"{base_prefix}{rel}", path, _content_type(path))

    def download_directory(self, prefix: str, destination_dir: Path) -> None:
        base_prefix = _normalize_prefix(prefix)
        keys = self.list_keys(base_prefix)
        if not keys:
            raise ObjectNotFound(prefix)
        destination_dir.mkdir(parents=True, exist_ok=True)
        for key in keys:
            rel = key.removeprefix(base_prefix)
            self.download_file(key, _safe_child(destination_dir, rel))

    def head(self, key: str) -> StoredObject:
        target = self._resolve(key)
        if not target.is_file():
            raise ObjectNotFound(key)
        return StoredObject(
            key=_normalize_key(key),
            size_bytes=target.stat().st_size,
            content_type=_content_type(target),
            local_path=target,
        )

    def iter_range(
        self,
        key: str,
        start: int,
        end: int,
        chunk_size: int = CHUNK_BYTES,
    ) -> Iterator[bytes]:
        if start < 0 or end < start:
            raise ValueError(f"invalid byte range {start}-{end}")
        target = self._resolve(key)
        if not target.is_file():
            raise ObjectNotFound(key)

        def generate() -> Iterator[bytes]:
            remaining = end - start + 1
            with target.open("rb") as handle:
                handle.seek(start)
                while remaining > 0:
                    data = handle.read(min(chunk_size, remaining))
                    if not data:
                        break
                    remaining -= len(data)
                    yield data

        return generate()

    def delete(self, key: str) -> None:
        self._resolve(key).unlink(missing_ok=True)

    def list_keys(self, prefix: str) -> list[str]:
        head, base, target = self._prefix_root(prefix)
        if not target.exists():
            return []
        if target.is_file():
            return [f"{head}/{target.relative_to(base).as_posix()}"]
        return sorted(
            f"{head}/{path.relative_to(base).as_posix()}"
            for path in target.rglob("*")
            if path.is_file()
        )

    def total_size(self, prefix: str) -> int:
        _, _, target = self._prefix_root(prefix)
        if not target.exists():
            return 0
        if target.is_file():
            return target.stat().st_size
        return sum(path.stat().st_size for path in target.rglob("*") if path.is_file())

    def exists(self, key: str) -> bool:
        return self._resolve(key).is_file()


class S3ObjectStore:
    """Object store backed by an S3-compatible bucket (MinIO in dev)."""

    def __init__(self, config: StorageConfig, client: Any = None) -> None:
        self.config = config
        self.bucket = config.s3_bucket
        if client is not None:
            self._client = client
            return
        import boto3
        from botocore.config import Config

        self._client = boto3.client(
            "s3",
            endpoint_url=config.s3_endpoint,
            aws_access_key_id=config.s3_access_key,
            aws_secret_access_key=config.s3_secret_key,
            region_name=config.s3_region,
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
            ),
        )

    def prepare(self) -> None:
        try:
            self._client.head_bucket(Bucket=self.bucket)
        except ClientError as error:
            if _error_code(error) not in NOT_FOUND_CODES:
                raise StorageError(f"cannot access bucket {self.bucket}") from error
            params: dict[str, Any] = {"Bucket": self.bucket}
            if self.config.s3_region != "us-east-1":
                params["CreateBucketConfiguration"] = {
                    "LocationConstraint": self.config.s3_region
                }
            try:
                self._client.create_bucket(**params)
            except (ClientError, BotoCoreError) as create_error:
                raise StorageError(
                    f"cannot create bucket {self.bucket}"
                ) from create_error
        except BotoCoreError as error:
            raise StorageError(f"cannot access bucket {self.bucket}") from error

        if self.config.s3_retention_days > 0:
            try:
                self._client.put_bucket_lifecycle_configuration(
                    Bucket=self.bucket,
                    LifecycleConfiguration={
                        "Rules": [
                            {
                                "ID": "tutogen-retention",
                                "Filter": {"Prefix": ""},
                                "Status": "Enabled",
                                "Expiration": {"Days": self.config.s3_retention_days},
                            }
                        ]
                    },
                )
            except (ClientError, BotoCoreError) as error:
                raise StorageError(
                    f"cannot set lifecycle policy on bucket {self.bucket}"
                ) from error

    def put_file(
        self,
        key: str,
        source: Path,
        content_type: str = "application/octet-stream",
    ) -> None:
        normalized = _normalize_key(key)
        try:
            self._client.upload_file(
                str(source),
                self.bucket,
                normalized,
                ExtraArgs={"ContentType": content_type},
            )
        except (ClientError, BotoCoreError, OSError) as error:
            raise StorageError(f"cannot upload {normalized}") from error

    def download_file(self, key: str, destination: Path) -> None:
        normalized = _normalize_key(key)
        destination.parent.mkdir(parents=True, exist_ok=True)
        tmp = destination.with_name(f".{destination.name}.{uuid4().hex}.tmp")
        try:
            self._client.download_file(self.bucket, normalized, str(tmp))
            os.replace(tmp, destination)
        except ClientError as error:
            if _error_code(error) in NOT_FOUND_CODES:
                raise ObjectNotFound(normalized) from error
            raise StorageError(f"cannot download {normalized}") from error
        except (BotoCoreError, OSError) as error:
            raise StorageError(f"cannot download {normalized}") from error
        finally:
            tmp.unlink(missing_ok=True)

    def put_directory(self, prefix: str, source_dir: Path) -> None:
        base_prefix = _normalize_prefix(prefix)
        resolved_source = source_dir.resolve()
        if not resolved_source.is_dir():
            raise StorageError(f"source directory does not exist: {source_dir}")
        for path in sorted(resolved_source.rglob("*")):
            if path.is_symlink():
                raise StorageError(f"symbolic links cannot be stored: {path}")
            if path.is_file():
                rel = path.relative_to(resolved_source).as_posix()
                self.put_file(f"{base_prefix}{rel}", path, _content_type(path))

    def download_directory(self, prefix: str, destination_dir: Path) -> None:
        base_prefix = _normalize_prefix(prefix)
        keys = self.list_keys(base_prefix)
        if not keys:
            raise ObjectNotFound(prefix)
        destination_dir.mkdir(parents=True, exist_ok=True)
        for key in keys:
            rel = key.removeprefix(base_prefix)
            self.download_file(key, _safe_child(destination_dir, rel))

    def head(self, key: str) -> StoredObject:
        normalized = _normalize_key(key)
        try:
            meta = self._client.head_object(Bucket=self.bucket, Key=normalized)
        except ClientError as error:
            if _error_code(error) in NOT_FOUND_CODES:
                raise ObjectNotFound(normalized) from error
            raise StorageError(f"cannot inspect {normalized}") from error
        except BotoCoreError as error:
            raise StorageError(f"cannot inspect {normalized}") from error
        return StoredObject(
            key=normalized,
            size_bytes=int(meta["ContentLength"]),
            content_type=str(meta.get("ContentType") or "application/octet-stream"),
            local_path=None,
        )

    def iter_range(
        self,
        key: str,
        start: int,
        end: int,
        chunk_size: int = CHUNK_BYTES,
    ) -> Iterator[bytes]:
        if start < 0 or end < start:
            raise ValueError(f"invalid byte range {start}-{end}")
        normalized = _normalize_key(key)
        try:
            response = self._client.get_object(
                Bucket=self.bucket,
                Key=normalized,
                Range=f"bytes={start}-{end}",
            )
        except ClientError as error:
            if _error_code(error) in NOT_FOUND_CODES:
                raise ObjectNotFound(normalized) from error
            raise StorageError(f"cannot read {normalized}") from error
        except BotoCoreError as error:
            raise StorageError(f"cannot read {normalized}") from error

        body = response["Body"]

        def generate() -> Iterator[bytes]:
            try:
                yield from body.iter_chunks(chunk_size=chunk_size)
            finally:
                body.close()

        return generate()

    def delete(self, key: str) -> None:
        normalized = _normalize_key(key)
        try:
            self._client.delete_object(Bucket=self.bucket, Key=normalized)
        except (ClientError, BotoCoreError) as error:
            raise StorageError(f"cannot delete {normalized}") from error

    def _iter_objects(self, prefix: str) -> Iterator[dict[str, Any]]:
        normalized = _normalize_prefix(prefix)
        token: str | None = None
        while True:
            kwargs: dict[str, Any] = {"Bucket": self.bucket, "Prefix": normalized}
            if token is not None:
                kwargs["ContinuationToken"] = token
            try:
                page = self._client.list_objects_v2(**kwargs)
            except (ClientError, BotoCoreError) as error:
                raise StorageError(f"cannot list {normalized}") from error
            yield from page.get("Contents", [])
            if not page.get("IsTruncated"):
                break
            token = page.get("NextContinuationToken")

    def list_keys(self, prefix: str) -> list[str]:
        return sorted(str(item["Key"]) for item in self._iter_objects(prefix))

    def total_size(self, prefix: str) -> int:
        return sum(int(item["Size"]) for item in self._iter_objects(prefix))

    def exists(self, key: str) -> bool:
        try:
            self.head(key)
        except ObjectNotFound:
            return False
        return True


def create_object_store(settings: Settings) -> ObjectStore:
    storage = getattr(settings, "storage", StorageConfig())
    if storage.backend == "s3":
        return S3ObjectStore(storage)
    return LocalObjectStore(settings.recording.upload_dir, settings.artifact_dir)
