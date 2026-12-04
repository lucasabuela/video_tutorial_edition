"""Creates an empty test database with the real migrations.

The database is recreated before the tests, not deleted after them: this still
works after a crash, and the data can be inspected when a test fails. Playwright
runs this file with `python -m tests.reset_database`.
"""

import os
import subprocess
import sys
from pathlib import Path

import psycopg
from psycopg import sql
from sqlalchemy import URL

from backend.database.engine import URL_VARIABLE, database_url

ROOT = Path(__file__).resolve().parents[1]


def check_is_test_database(name: str | None) -> str:
    """Must be called before deleting any data. Returns the checked name."""
    if not name or not name.endswith("_test"):
        raise ValueError(f"refusing to empty {name!r}: its name must end with _test")
    return name


def recreate_database(url: URL) -> None:
    name = sql.Identifier(check_is_test_database(url.database))
    # A database cannot be deleted while connected to it.
    server = url.set(drivername="postgresql", database="postgres")
    with psycopg.connect(
        server.render_as_string(hide_password=False),
        autocommit=True,
        connect_timeout=5,
    ) as connection:
        connection.execute(
            sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(name)
        )
        connection.execute(sql.SQL("CREATE DATABASE {}").format(name))


def run_alembic(url: URL, *args: str) -> subprocess.CompletedProcess[str]:
    """Runs the same command as developers do, on this database only."""
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=ROOT,
        env={
            **os.environ,
            "PYTHON_DOTENV_DISABLED": "1",
            URL_VARIABLE: url.render_as_string(hide_password=False),
        },
        check=True,
        capture_output=True,
        text=True,
    )


def reset_database(url: URL) -> None:
    recreate_database(url)
    run_alembic(url, "upgrade", "head")


if __name__ == "__main__":
    reset_database(database_url())
