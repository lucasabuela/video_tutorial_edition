"""FastAPI application."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from backend.api import recordings
from backend.recording_service import RecordingConfig, RecordingService


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    service = RecordingService(RecordingConfig.from_env())
    service.prepare()
    app.state.recording_service = service
    yield


app = FastAPI(title="tutogen", lifespan=lifespan)
app.include_router(recordings.router)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
