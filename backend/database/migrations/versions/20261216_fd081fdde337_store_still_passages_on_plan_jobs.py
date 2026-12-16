"""Store the still passages measured by plan jobs (decision 0015).

Revision ID: fd081fdde337
Revises: a102_jobs
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "fd081fdde337"
down_revision: str | Sequence[str] | None = "a102_jobs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Nullable: plan jobs made before have none, and edit and revise jobs never do.
    op.add_column("jobs", sa.Column("still_passages", JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("jobs", "still_passages")
