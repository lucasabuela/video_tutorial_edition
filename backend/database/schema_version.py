"""Checks that the database and the code use the same migrations."""

from pathlib import Path

from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Connection
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


class DatabaseNotReady(Exception):
    """The API cannot start with this database."""


async def check_schema_version(engine: AsyncEngine) -> None:
    """Only reads the version: migrations are always run by an explicit command."""
    try:
        async with engine.connect() as connection:
            current = await connection.run_sync(_current_revisions)
    except (SQLAlchemyError, OSError) as error:
        address = engine.url.render_as_string(hide_password=True)
        raise DatabaseNotReady(
            f"cannot use the database {address}: check that PostgreSQL is running "
            "(in development, `docker compose up -d --wait`) and check the address"
        ) from error

    scripts = ScriptDirectory(str(MIGRATIONS_DIR))
    if current == set(scripts.get_heads()):
        return
    if current - {script.revision for script in scripts.walk_revisions()}:
        raise DatabaseNotReady(
            "the database uses a migration that this code does not have: switch to "
            "the branch that has it, or recreate the development database"
        )
    raise DatabaseNotReady(
        "the database is missing migrations: run `uv run alembic upgrade head`"
    )


def _current_revisions(connection: Connection) -> set[str]:
    return set(MigrationContext.configure(connection).get_current_heads())
