from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.routes.job_routes import router
from backend.services.job_service import MAX_REPORTED_ERRORS, JobRejected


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


def refuse_plan(errors: list[dict[str, Any]]) -> Any:
    class Jobs:
        async def enqueue(self, *_: Any) -> dict[str, Any]:
            raise JobRejected("invalid_scenario", 422, errors)

    app = FastAPI()
    app.state.job_service = Jobs()
    app.include_router(router)
    response = TestClient(app).post(
        f"/api/projects/{uuid4()}/runs",
        json={"kind": "edit", "parent_id": str(uuid4()), "scenario": {"title": "T"}},
    )
    assert response.status_code == 422
    return response.json()


def test_an_invalid_plan_is_refused_with_its_errors() -> None:
    """The service's errors are returned as they are: they are built by code."""
    errors = [
        {
            "location": ["steps", 0, "spoken"],
            "type": "too_few_words",
            "message": "needs at least 5 words, the voice garbles shorter sentences",
        }
    ]
    assert refuse_plan(errors) == {
        "detail": {"code": "invalid_scenario", "errors": errors, "error_count": 1}
    }


def test_only_the_first_errors_are_returned_with_their_count() -> None:
    errors = [
        {"location": ["steps", index, "spoken"], "type": "too_few_words", "message": ""}
        for index in range(MAX_REPORTED_ERRORS + 30)
    ]
    detail = refuse_plan(errors)["detail"]
    assert detail["errors"] == errors[:MAX_REPORTED_ERRORS]
    assert detail["error_count"] == MAX_REPORTED_ERRORS + 30


def test_other_refusals_keep_their_code_only() -> None:
    class Jobs:
        async def list_runs(self, _: UUID) -> list[dict[str, Any]]:
            raise JobRejected("project_not_found", 404)

    app = FastAPI()
    app.state.job_service = Jobs()
    app.include_router(router)
    response = TestClient(app).get(f"/api/projects/{uuid4()}/runs")
    assert response.json() == {"detail": {"code": "project_not_found"}}
