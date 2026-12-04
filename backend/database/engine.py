"""Database address and connections."""

import os
from collections.abc import Mapping

from sqlalchemy import URL, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.ext.asyncio import create_async_engine

URL_VARIABLE = "TUTOGEN_DATABASE_URL"
DRIVER = "postgresql+psycopg"

Sessions = async_sessionmaker[AsyncSession]


def database_url(env: Mapping[str, str] = os.environ) -> URL:
    """Reads the address. There is no default, to never use the wrong database.

    Errors do not include the address, which contains the password.
    """
    value = env.get(URL_VARIABLE)
    if not value:
        raise ValueError(
            f"{URL_VARIABLE} is not set: copy backend/.env.example to backend/.env"
        )
    try:
        url = make_url(value)
    except (ArgumentError, ValueError):
        raise ValueError(f"{URL_VARIABLE} is not a valid address") from None
    if url.drivername != DRIVER or not url.database:
        raise ValueError(f"{URL_VARIABLE} must look like {DRIVER}://…/database")
    return url


def create_engine(url: URL) -> AsyncEngine:
    """Creates the connection pool. Connections are only opened when needed."""
    return create_async_engine(
        url,
        # Replaces connections that were closed, for example by a restart.
        pool_pre_ping=True,
        pool_timeout=5,
        connect_args={
            "connect_timeout": 5,
            "options": "-c statement_timeout=5000",
            # Detect a lost network connection. macOS ignores the last setting.
            "keepalives_idle": 5,
            "keepalives_interval": 2,
            "keepalives_count": 3,
            "tcp_user_timeout": 10_000,
        },
    )


def create_sessions(engine: AsyncEngine) -> Sessions:
    """Each operation opens its own session: tasks must never share one."""
    return async_sessionmaker(engine, expire_on_commit=False)
