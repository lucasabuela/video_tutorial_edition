"""FastAPI application."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from backend.api.origin_check import OriginCheckMiddleware
from backend.api.routes import health_routes, job_routes, recording_routes
from backend.database.engine import create_engine, create_sessions, database_url
from backend.database.schema_version import check_schema_version
from backend.services.job_service import JobService
from backend.services.recording_service import RecordingService
from backend.settings import Settings, allowed_origins_from_env, load_development_env

# Must come before any variable is read.
load_development_env()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = Settings.from_env()
    engine = create_engine(database_url())
    try:
        await check_schema_version(engine)
        sessions = create_sessions(engine)
        service = RecordingService(
            settings.recording, sessions, settings.pilot_accept_any_recording
        )
        service.prepare()
        await service.report_unknown_files()
        app.state.recording_service = service
        app.state.job_service = JobService(
            sessions,
            service.config.upload_dir,
            settings.artifact_dir,
            settings.pilot_accept_any_recording,
        )
        yield
    finally:
        await engine.dispose()


app = FastAPI(title="tutogen", lifespan=lifespan)
app.add_middleware(OriginCheckMiddleware, allowed_origins=allowed_origins_from_env())
app.include_router(health_routes.router)
app.include_router(recording_routes.router)
app.include_router(job_routes.router)
