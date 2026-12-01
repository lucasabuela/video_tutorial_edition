import pytest

from backend.database.engine import database_url
from tests.reset_database import check_is_test_database, recreate_database


@pytest.mark.parametrize("name", [None, "", "tutogen", "postgres", "test_tutogen"])
def test_other_databases_are_never_emptied(name: str | None) -> None:
    with pytest.raises(ValueError, match="refusing"):
        check_is_test_database(name)


def test_name_is_checked_before_connecting(monkeypatch: pytest.MonkeyPatch) -> None:
    def unexpected(*_: object, **__: object) -> None:
        pytest.fail("connected to the server")

    monkeypatch.setattr("tests.reset_database.psycopg.connect", unexpected)
    with pytest.raises(ValueError, match="refusing"):
        recreate_database(database_url().set(database="tutogen"))


def test_pytest_uses_a_test_database() -> None:
    check_is_test_database(database_url().database)
