import asyncio
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import URL, create_engine, inspect, text

from backend.api.main import app
from backend.database.engine import URL_VARIABLE, database_url
from backend.database.engine import create_engine as create_async_engine
from backend.database.schema_version import DatabaseNotReady, check_schema_version
from tests.reset_database import recreate_database, run_alembic


def check(url: URL) -> None:
    async def run() -> None:
        engine = create_async_engine(url)
        try:
            await check_schema_version(engine)
        finally:
            await engine.dispose()

    asyncio.run(run())


@pytest.fixture
def empty_database() -> Iterator[URL]:
    """A separate database, so that the other tests keep their tables."""
    url = database_url().set(database="tutogen_pytest_version_test")
    recreate_database(url)
    yield url


def test_missing_migrations_are_reported_but_not_run(empty_database: URL) -> None:
    with pytest.raises(DatabaseNotReady, match="alembic upgrade head"):
        check(empty_database)

    engine = create_engine(empty_database)
    assert inspect(engine).get_table_names() == []
    engine.dispose()


def test_up_to_date_then_unknown_then_downgraded(empty_database: URL) -> None:
    run_alembic(empty_database, "upgrade", "head")
    check(empty_database)

    engine = create_engine(empty_database)
    with engine.begin() as connection:
        real = connection.scalar(text("SELECT version_num FROM alembic_version"))
        connection.execute(text("UPDATE alembic_version SET version_num = 'newer'"))
    with pytest.raises(DatabaseNotReady, match="switch to the branch"):
        check(empty_database)

    with engine.begin() as connection:
        connection.execute(
            text("UPDATE alembic_version SET version_num = :real"), {"real": real}
        )
    run_alembic(empty_database, "downgrade", "base")
    assert inspect(engine).get_table_names() == ["alembic_version"]
    engine.dispose()


def test_api_does_not_start_without_postgresql(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Nothing listens on port 1.
    address = "postgresql+psycopg://user:secret@127.0.0.1:1/tutogen"
    monkeypatch.setenv(URL_VARIABLE, address)
    with (
        pytest.raises(DatabaseNotReady, match="docker compose up") as error,
        TestClient(app),
    ):
        pass
    assert "secret" not in str(error.value)


def test_api_does_not_start_without_an_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(URL_VARIABLE)
    with pytest.raises(ValueError, match=URL_VARIABLE), TestClient(app):
        pass
