"""FastAPI application."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from backend.api.origin_check import OriginCheckMiddleware
from backend.api.routes import health_routes, recording_routes
from backend.services.recording_service import RecordingConfig, RecordingService

# Comma-separated list. It must contain the public address once deployed.
ALLOWED_ORIGINS = os.environ.get(
    "TUTOGEN_ALLOWED_ORIGINS", "http://localhost:5173"
).split(",")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    service = RecordingService(RecordingConfig.from_env())
    service.prepare()
    app.state.recording_service = service
    yield


app = FastAPI(title="tutogen", lifespan=lifespan)
app.add_middleware(OriginCheckMiddleware, allowed_origins=ALLOWED_ORIGINS)
app.include_router(health_routes.router)
app.include_router(recording_routes.router)
