import re

import pytest

from backend.database.engine import URL_VARIABLE, database_url


def test_address_is_read_from_the_environment() -> None:
    url = database_url(
        {URL_VARIABLE: "postgresql+psycopg://user:secret@localhost:5432/tutogen"}
    )
    assert (url.host, url.port, url.database) == ("localhost", 5432, "tutogen")


@pytest.mark.parametrize("env", [{}, {URL_VARIABLE: ""}])
def test_address_is_required(env: dict[str, str]) -> None:
    with pytest.raises(ValueError, match=re.escape("backend/.env.example")):
        database_url(env)


@pytest.mark.parametrize(
    "value",
    [
        "user:secret@localhost",
        "postgresql+psycopg://user:secret@localhost:port/tutogen",
        "postgresql://user:secret@localhost/tutogen",
        "sqlite:///secret.db",
        "postgresql+psycopg://user:secret@localhost",
    ],
)
def test_invalid_address_is_rejected_without_showing_it(value: str) -> None:
    with pytest.raises(ValueError, match=URL_VARIABLE) as error:
        database_url({URL_VARIABLE: value})
    assert "secret" not in str(error.value)
