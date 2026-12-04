"""Shared fixtures: a real database, and short videos generated with ffmpeg."""

import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine, create_engine, text

from backend.database.engine import database_url
from backend.database.models import Base
from tests.reset_database import check_is_test_database, reset_database

MakeVideo = Callable[..., Path]

VIDEO = ("-f", "lavfi", "-i", "testsrc=duration=1:size=160x120:rate=10")
AUDIO = ("-f", "lavfi", "-i", "sine=duration=1")


@pytest.fixture(scope="session")
def make_video(tmp_path_factory: pytest.TempPathFactory) -> MakeVideo:
    directory = tmp_path_factory.mktemp("videos")

    def make(name: str, *args: str) -> Path:
        path = directory / name
        subprocess.run(["ffmpeg", "-v", "error", "-y", *args, str(path)], check=True)
        return path

    return make


@pytest.fixture(scope="session")
def valid_video(make_video: MakeVideo) -> Path:
    return make_video("valid.mp4", *VIDEO, *AUDIO, "-movflags", "+faststart")


@pytest.fixture(scope="session")
def migrated_database() -> Iterator[Engine]:
    url = database_url()
    reset_database(url)
    engine = create_engine(url)
    yield engine
    engine.dispose()


@pytest.fixture
def database(migrated_database: Engine) -> Engine:
    """The test database, with empty tables."""
    check_is_test_database(migrated_database.url.database)
    tables = ", ".join(Base.metadata.tables)
    with migrated_database.begin() as connection:
        connection.execute(text(f"TRUNCATE {tables}"))
    return migrated_database
