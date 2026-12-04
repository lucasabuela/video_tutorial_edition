"""The `recordings` table."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, DateTime, Double, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from backend.database.models.base import Base


class RecordingRow(Base):
    """Information about a recording. Its video is `<upload_dir>/<id>.mp4`."""

    __tablename__ = "recordings"
    __table_args__ = (
        CheckConstraint("size_bytes > 0", name="size_bytes"),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256"),
        # For PostgreSQL, NaN is greater than any other number, even infinity.
        CheckConstraint(
            "duration_seconds > 0 AND duration_seconds < 'Infinity'",
            name="duration_seconds",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    # Not unique: the same video can be used by several projects.
    sha256: Mapped[str] = mapped_column(Text)
    duration_seconds: Mapped[float] = mapped_column(Double)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
