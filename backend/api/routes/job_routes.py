"""Project-scoped generation runs. Work is only performed by the worker."""

import json
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.concurrency import iterate_in_threadpool

from backend.services.job_service import JobRejected, JobService
from backend.storage import ObjectStore, StoredObject

router = APIRouter(prefix="/api/projects/{project_id}")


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
        raise HTTPException(error.status, detail={"code": error.code}) from None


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
        raise HTTPException(error.status, detail={"code": error.code}) from None


def _parse_range(header: str, size: int) -> tuple[int, int] | None:
    if not header.lower().startswith("bytes="):
        return None
    spec = header[6:].strip()
    if "," in spec or "-" not in spec:
        return None
    start_str, _, end_str = spec.partition("-")
    if not start_str and not end_str:
        return None
    try:
        if not start_str:
            suffix = int(end_str)
            if suffix <= 0:
                return None
            return max(0, size - suffix), size - 1
        start = int(start_str)
        end = int(end_str) if end_str else size - 1
    except ValueError:
        return None
    if start < 0 or start >= size or end < start:
        return None
    return start, min(end, size - 1)


def _stream_video(
    store: ObjectStore,
    obj: StoredObject,
    request: Request,
    extra_headers: dict[str, str] | None = None,
) -> Response:
    if obj.local_path is not None:
        return FileResponse(
            obj.local_path, media_type="video/mp4", headers=extra_headers
        )
    headers = {"Accept-Ranges": "bytes", **(extra_headers or {})}
    range_header = request.headers.get("range")
    if obj.size_bytes == 0:
        if range_header:
            return Response(
                status_code=416, headers={**headers, "Content-Range": "bytes */0"}
            )
        return Response(
            content=b"",
            media_type="video/mp4",
            headers={**headers, "Content-Length": "0"},
        )
    if range_header:
        parsed = _parse_range(range_header, obj.size_bytes)
        if parsed is None:
            return Response(
                status_code=416,
                headers={**headers, "Content-Range": f"bytes */{obj.size_bytes}"},
            )
        start, end = parsed
        return StreamingResponse(
            iterate_in_threadpool(store.iter_range(obj.key, start, end)),
            status_code=206,
            media_type="video/mp4",
            headers={
                **headers,
                "Content-Range": f"bytes {start}-{end}/{obj.size_bytes}",
                "Content-Length": str(end - start + 1),
            },
        )
    return StreamingResponse(
        iterate_in_threadpool(store.iter_range(obj.key, 0, obj.size_bytes - 1)),
        status_code=200,
        media_type="video/mp4",
        headers={**headers, "Content-Length": str(obj.size_bytes)},
    )


@router.get("/runs/{run_id}/video")
async def run_video(project_id: UUID, run_id: UUID, request: Request) -> Response:
    service: JobService = request.app.state.job_service
    try:
        if hasattr(service, "run_video"):
            obj = await service.run_video(project_id, run_id)
            return _stream_video(service.store, obj, request)
        path = await service.video_path(project_id, run_id)
    except JobRejected as error:
        raise HTTPException(error.status, detail={"code": error.code}) from None
    return FileResponse(path, media_type="video/mp4")


@router.get("/source")
async def project_source(project_id: UUID, request: Request) -> Response:
    service: JobService = request.app.state.job_service
    headers = {"Cache-Control": "private, no-store"}
    try:
        if hasattr(service, "source_video"):
            obj = await service.source_video(project_id)
            return _stream_video(service.store, obj, request, headers)
        path = await service.source_video_path(project_id)
    except JobRejected as error:
        raise HTTPException(error.status, detail={"code": error.code}) from None
    return FileResponse(path, media_type="video/mp4", headers=headers)
