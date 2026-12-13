"""Database tables, one module per table. Any change also requires a migration.

Every table module must be imported here: Alembic and the tests only see the
tables registered on `Base.metadata`.
"""

from backend.database.models.base import Base
from backend.database.models.job import JobRow
from backend.database.models.project import ProjectRow
from backend.database.models.recording import RecordingRow

__all__ = ["Base", "JobRow", "ProjectRow", "RecordingRow"]
