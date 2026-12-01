"""FastAPI application."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from backend.api.routes import health_routes, recording_routes
from backend.services.recording_service import RecordingConfig, RecordingService


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    service = RecordingService(RecordingConfig.from_env())
    service.prepare()
    app.state.recording_service = service
    yield


app = FastAPI(title="tutogen", lifespan=lifespan)
app.include_router(health_routes.router)
app.include_router(recording_routes.router)
