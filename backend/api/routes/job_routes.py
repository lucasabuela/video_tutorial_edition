"""Project-scoped generation runs. Work is only performed by the worker."""

import json
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.services.job_service import JobRejected, JobService

router = APIRouter(prefix="/api/projects/{project_id}")


def _http_error(error: JobRejected) -> HTTPException:
    """A stable code and, for an invalid plan, the location and type of its first
    errors and how many there are: `{"code": "invalid_scenario", "errors":
    [{"location": ["steps", 0, "spoken"], "type": "too_few_words", "message": "…"}],
    "error_count": 1}`. Never an exception's text."""
    detail: dict[str, Any] = {"code": error.code}
    if error.errors is not None:
        detail["errors"] = error.errors
        detail["error_count"] = error.error_count
    return HTTPException(error.status, detail=detail)


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["plan", "edit", "revise"]
    parent_id: UUID | None = None
    scenario: dict[str, Any] | None = None
    instruction: str | None = Field(default=None, min_length=1, max_length=4000)

    @model_validator(mode="after")
    def bounded_scenario(self) -> "RunRequest":
        if self.scenario is not None and len(json.dumps(self.scenario)) > 200_000:
            raise ValueError("scenario is too large")
        return self


@router.get("/runs")
async def list_runs(project_id: UUID, request: Request) -> dict[str, Any]:
    service: JobService = request.app.state.job_service
    try:
        return {"runs": await service.list_runs(project_id)}
    except JobRejected as error:
        raise _http_error(error) from None


@router.post("/runs", status_code=201)
async def create_run(
    project_id: UUID, body: RunRequest, request: Request
) -> dict[str, Any]:
    service: JobService = request.app.state.job_service
    try:
        return await service.enqueue(
            project_id, body.kind, body.parent_id, body.scenario, body.instruction
        )
    except JobRejected as error:
        raise _http_error(error) from None


@router.get("/runs/{run_id}/video")
async def run_video(project_id: UUID, run_id: UUID, request: Request) -> FileResponse:
    service: JobService = request.app.state.job_service
    try:
        path = await service.video_path(project_id, run_id)
    except JobRejected as error:
        raise _http_error(error) from None
    return FileResponse(path, media_type="video/mp4")


@router.get("/source")
async def project_source(project_id: UUID, request: Request) -> FileResponse:
    service: JobService = request.app.state.job_service
    try:
        path = await service.source_video_path(project_id)
    except JobRejected as error:
        raise _http_error(error) from None
    return FileResponse(
        path, media_type="video/mp4", headers={"Cache-Control": "private, no-store"}
    )
