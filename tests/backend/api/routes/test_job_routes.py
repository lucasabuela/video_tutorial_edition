from pathlib import Path
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.routes.job_routes import router
from backend.services.job_service import JobRejected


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
