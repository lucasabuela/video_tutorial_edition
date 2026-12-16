"""Durable project jobs and immutable successful artifact references."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.database.models.base import Base


class JobRow(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint("kind IN ('plan','edit','revise')", name="kind"),
        CheckConstraint(
            "status IN ('queued','running','succeeded','failed')", name="status"
        ),
        Index(
            "uq_jobs_active_project",
            "project_id",
            unique=True,
            postgresql_where=text("status IN ('queued','running')"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    project_id: Mapped[UUID] = mapped_column(ForeignKey("projects.id"))
    parent_id: Mapped[UUID | None] = mapped_column(ForeignKey("jobs.id"))
    kind: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, default="queued")
    stage: Mapped[str] = mapped_column(Text, default="queued")
    events: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    scenario: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Plan jobs only: [[start, end], …] in seconds, measured on the recording, so
    # that the API checks corrections of the plan without ffmpeg (decision 0015).
    still_passages: Mapped[list[list[float]] | None] = mapped_column(JSONB)
    instruction: Mapped[str | None] = mapped_column(Text)
    artifact_path: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    estimated_dollars: Mapped[float | None] = mapped_column(Float)
    lease_token: Mapped[UUID | None]
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
