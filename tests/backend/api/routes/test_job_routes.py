from collections.abc import Iterator
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.routes.job_routes import router
from backend.services.job_service import JobRejected
from backend.storage import StoredObject


def test_pilot_source_supports_seeking(tmp_path: Path) -> None:
    project_id = uuid4()
    source = tmp_path / "source.mp4"
    source.write_bytes(b"fixture video bytes")

    class Projects:
        async def source_video_path(self, requested_project: UUID) -> Path:
            if requested_project != project_id:
                raise JobRejected("video_not_found", 404)
            return source

    app = FastAPI()
    app.state.job_service = Projects()
    app.include_router(router)
    client = TestClient(app)

    partial = client.get(
        f"/api/projects/{project_id}/source", headers={"Range": "bytes=8-12"}
    )
    assert partial.status_code == 206
    assert partial.content == b"video"
    assert partial.headers["content-type"] == "video/mp4"
    assert client.get(f"/api/projects/{uuid4()}/source").status_code == 404


def test_s3_video_streaming_supports_ranges() -> None:
    project_id, run_id = uuid4(), uuid4()
    payload = b"0123456789abcdefghij"

    class Store:
        def iter_range(
            self, key: str, start: int, end: int, chunk_size: int = 1024
        ) -> Iterator[bytes]:
            del key, chunk_size
            yield payload[start : end + 1]

    class Projects:
        store = Store()

        async def run_video(
            self, requested_project: UUID, requested_run: UUID
        ) -> StoredObject:
            if requested_project != project_id or requested_run != run_id:
                raise JobRejected("video_not_found", 404)
            return StoredObject(
                key="artifacts/j/a/final.mp4",
                size_bytes=len(payload),
                content_type="video/mp4",
                local_path=None,
            )

    app = FastAPI()
    app.state.job_service = Projects()
    app.include_router(router)
    client = TestClient(app)
    url = f"/api/projects/{project_id}/runs/{run_id}/video"

    full = client.get(url)
    assert full.status_code == 200
    assert full.content == payload
    assert full.headers["accept-ranges"] == "bytes"

    mid = client.get(url, headers={"Range": "bytes=4-9"})
    assert mid.status_code == 206
    assert mid.content == b"456789"
    assert mid.headers["content-range"] == "bytes 4-9/20"

    tail = client.get(url, headers={"Range": "bytes=16-"})
    assert tail.status_code == 206
    assert tail.content == b"ghij"

    suffix = client.get(url, headers={"Range": "bytes=-5"})
    assert suffix.status_code == 206
    assert suffix.content == b"fghij"

    bad = client.get(url, headers={"Range": "bytes=99-120"})
    assert bad.status_code == 416
    assert bad.headers["content-range"] == "bytes */20"
