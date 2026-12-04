"""FastAPI application."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from backend.api.origin_check import OriginCheckMiddleware
from backend.api.routes import health_routes, recording_routes
from backend.database.engine import create_engine, create_sessions, database_url
from backend.database.schema_version import check_schema_version
from backend.env_file import load_env_file
from backend.services.recording_service import RecordingConfig, RecordingService

# Must come before any variable is read.
load_env_file()

# Comma-separated list. It must contain the public address once deployed.
ALLOWED_ORIGINS = os.environ.get(
    "TUTOGEN_ALLOWED_ORIGINS", "http://localhost:5173"
).split(",")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    engine = create_engine(database_url())
    try:
        await check_schema_version(engine)
        service = RecordingService(
            RecordingConfig.from_env(), create_sessions(engine)
        )
        service.prepare()
        await service.report_unknown_files()
        app.state.recording_service = service
        yield
    finally:
        await engine.dispose()


app = FastAPI(title="tutogen", lifespan=lifespan)
app.add_middleware(OriginCheckMiddleware, allowed_origins=ALLOWED_ORIGINS)
app.include_router(health_routes.router)
app.include_router(recording_routes.router)
