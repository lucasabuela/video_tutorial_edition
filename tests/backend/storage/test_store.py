"""Unit tests for LocalObjectStore, S3ObjectStore, and StorageConfig."""

from pathlib import Path
from typing import Any

import pytest
from botocore.exceptions import ClientError

from backend.settings import StorageConfig
from backend.storage import (
    LocalObjectStore,
    ObjectNotFound,
    S3ObjectStore,
    StorageError,
)


class FakeBody:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload
        self.closed = False

    def iter_chunks(self, chunk_size: int = 1024) -> list[bytes]:
        return [
            self._payload[i : i + chunk_size]
            for i in range(0, len(self._payload), chunk_size)
        ]

    def close(self) -> None:
        self.closed = True


class FakeS3Client:
    """In-memory fake for the subset of boto3 S3 calls used by S3ObjectStore."""

    def __init__(self) -> None:
        self.buckets: set[str] = set()
        self.lifecycle: dict[str, dict[str, Any]] = {}
        self.objects: dict[tuple[str, str], tuple[bytes, str]] = {}
        self.ranges_seen: list[str] = []

    def head_bucket(self, *, Bucket: str) -> None:
        if Bucket not in self.buckets:
            raise ClientError(
                {"Error": {"Code": "404", "Message": "Not Found"}}, "HeadBucket"
            )

    def create_bucket(self, *, Bucket: str, **_: Any) -> None:
        self.buckets.add(Bucket)

    def put_bucket_lifecycle_configuration(
        self, *, Bucket: str, LifecycleConfiguration: dict[str, Any]
    ) -> None:
        self.lifecycle[Bucket] = LifecycleConfiguration

    def upload_file(
        self, filename: str, bucket: str, key: str, ExtraArgs: dict[str, str]
    ) -> None:
        self.objects[(bucket, key)] = (
            Path(filename).read_bytes(),
            ExtraArgs["ContentType"],
        )

    def download_file(self, bucket: str, key: str, filename: str) -> None:
        if (bucket, key) not in self.objects:
            raise ClientError(
                {"Error": {"Code": "NoSuchKey", "Message": "Missing"}}, "GetObject"
            )
        Path(filename).write_bytes(self.objects[(bucket, key)][0])

    def head_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        if (Bucket, Key) not in self.objects:
            raise ClientError(
                {"Error": {"Code": "404", "Message": "Not Found"}}, "HeadObject"
            )
        data, content_type = self.objects[(Bucket, Key)]
        return {"ContentLength": len(data), "ContentType": content_type}

    def get_object(self, *, Bucket: str, Key: str, Range: str) -> dict[str, Any]:
        if (Bucket, Key) not in self.objects:
            raise ClientError(
                {"Error": {"Code": "NoSuchKey", "Message": "Missing"}}, "GetObject"
            )
        self.ranges_seen.append(Range)
        data, _ = self.objects[(Bucket, Key)]
        _, _, spec = Range.partition("=")
        start_s, _, end_s = spec.partition("-")
        return {"Body": FakeBody(data[int(start_s) : int(end_s) + 1])}

    def delete_object(self, *, Bucket: str, Key: str) -> None:
        self.objects.pop((Bucket, Key), None)

    def list_objects_v2(
        self, *, Bucket: str, Prefix: str, ContinuationToken: str | None = None
    ) -> dict[str, Any]:
        matching = sorted(
            (key, len(data))
            for (b, key), (data, _) in self.objects.items()
            if b == Bucket and key.startswith(Prefix)
        )
        start = int(ContinuationToken) if ContinuationToken is not None else 0
        page = matching[start : start + 2]
        next_index = start + 2
        truncated = next_index < len(matching)
        result: dict[str, Any] = {
            "Contents": [{"Key": k, "Size": s} for k, s in page],
            "IsTruncated": truncated,
        }
        if truncated:
            result["NextContinuationToken"] = str(next_index)
        return result


def test_storage_config_defaults_and_validation() -> None:
    default = StorageConfig.from_env({})
    assert default.backend == "local"
    assert default.s3_retention_days == 14

    with pytest.raises(ValueError, match="TUTOGEN_STORAGE_BACKEND"):
        StorageConfig.from_env({"TUTOGEN_STORAGE_BACKEND": "gcs"})

    with pytest.raises(ValueError, match="TUTOGEN_S3_RETENTION_DAYS"):
        StorageConfig.from_env({"TUTOGEN_S3_RETENTION_DAYS": "-1"})

    with pytest.raises(ValueError, match="TUTOGEN_S3_ENDPOINT"):
        StorageConfig.from_env({"TUTOGEN_STORAGE_BACKEND": "s3"})

    valid_s3 = StorageConfig.from_env(
        {
            "TUTOGEN_STORAGE_BACKEND": "s3",
            "TUTOGEN_S3_ENDPOINT": "http://minio:9000/",
            "TUTOGEN_S3_BUCKET": "tutogen",
            "TUTOGEN_S3_ACCESS_KEY": "tutogen",
            "TUTOGEN_S3_SECRET_KEY": "secret",
        }
    )
    assert valid_s3.backend == "s3"
    assert valid_s3.s3_endpoint == "http://minio:9000"


def test_local_object_store_roundtrip_and_guards(tmp_path: Path) -> None:
    uploads = tmp_path / "uploads"
    artifacts = tmp_path / "artifacts"
    store = LocalObjectStore(uploads, artifacts)
    store.prepare()

    source = tmp_path / "sample.mp4"
    source.write_bytes(b"0123456789abcdef")
    store.put_file("uploads/demo.mp4", source, "video/mp4")
    assert store.exists("uploads/demo.mp4")
    assert store.total_size("uploads/") == 16
    assert store.list_keys("uploads/") == ["uploads/demo.mp4"]

    meta = store.head("uploads/demo.mp4")
    assert meta.local_path == uploads.resolve() / "demo.mp4"
    assert meta.size_bytes == 16
    assert meta.content_type == "video/mp4"
    assert (
        b"".join(store.iter_range("uploads/demo.mp4", 4, 9, chunk_size=2)) == b"456789"
    )

    project_dir = tmp_path / "src_project"
    (project_dir / "project").mkdir(parents=True)
    (project_dir / "final.mp4").write_bytes(b"final")
    (project_dir / "project" / "index.html").write_text("<html/>", encoding="utf-8")
    store.put_directory("artifacts/job-1/a1", project_dir)

    downloaded = tmp_path / "restored"
    store.download_directory("artifacts/job-1/a1", downloaded)
    assert (downloaded / "final.mp4").read_bytes() == b"final"
    assert (downloaded / "project" / "index.html").read_text() == "<html/>"

    store.delete("uploads/demo.mp4")
    assert not store.exists("uploads/demo.mp4")
    with pytest.raises(ObjectNotFound):
        store.head("uploads/demo.mp4")
    with pytest.raises(ValueError, match="invalid object key"):
        store.head("uploads/../secret.mp4")


def test_s3_object_store_lifecycle_directories_and_range(tmp_path: Path) -> None:
    fake = FakeS3Client()
    config = StorageConfig(
        backend="s3",
        s3_endpoint="http://minio:9000",
        s3_bucket="tutogen",
        s3_access_key="tutogen",
        s3_secret_key="secret",
        s3_retention_days=14,
    )
    store = S3ObjectStore(config, client=fake)
    store.prepare()

    assert "tutogen" in fake.buckets
    rules = fake.lifecycle["tutogen"]["Rules"]
    assert rules[0]["Expiration"]["Days"] == 14

    src = tmp_path / "clip.mp4"
    src.write_bytes(b"abcdefghij")
    store.put_file("uploads/clip.mp4", src, "video/mp4")

    meta = store.head("uploads/clip.mp4")
    assert meta.local_path is None
    assert meta.size_bytes == 10
    assert meta.content_type == "video/mp4"
    assert (
        b"".join(store.iter_range("uploads/clip.mp4", 2, 6, chunk_size=2)) == b"cdefg"
    )
    assert fake.ranges_seen == ["bytes=2-6"]

    work = tmp_path / "render"
    (work / "project").mkdir(parents=True)
    (work / "final.mp4").write_bytes(b"video")
    (work / "project" / "index.html").write_text("<h1>Hi</h1>", encoding="utf-8")
    (work / "project" / "notes.json").write_text("{}", encoding="utf-8")
    store.put_directory("artifacts/j1/a1", work)

    assert store.list_keys("artifacts/j1/a1/") == [
        "artifacts/j1/a1/final.mp4",
        "artifacts/j1/a1/project/index.html",
        "artifacts/j1/a1/project/notes.json",
    ]
    assert store.total_size("artifacts/j1/a1/") == len(b"video<h1>Hi</h1>{}")

    restored = tmp_path / "dl"
    store.download_directory("artifacts/j1/a1", restored)
    assert (restored / "final.mp4").read_bytes() == b"video"
    assert (restored / "project" / "index.html").read_text() == "<h1>Hi</h1>"

    store.delete("uploads/clip.mp4")
    with pytest.raises(ObjectNotFound):
        store.head("uploads/clip.mp4")

    with pytest.raises(StorageError, match="does not exist"):
        store.put_directory("artifacts/missing", tmp_path / "nope")
