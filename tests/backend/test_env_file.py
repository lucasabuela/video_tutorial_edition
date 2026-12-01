import os
from pathlib import Path

import pytest

from backend import env_file


@pytest.fixture
def example_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / ".env"
    path.write_text("TUTOGEN_EXAMPLE=file\n")
    monkeypatch.setattr(env_file, "ENV_FILE", path)
    # Registers the variable, so that it is removed after the test.
    monkeypatch.setenv("TUTOGEN_EXAMPLE", "environment")


@pytest.mark.usefixtures("example_file")
def test_file_only_sets_missing_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PYTHON_DOTENV_DISABLED")
    env_file.load_env_file()
    assert os.environ["TUTOGEN_EXAMPLE"] == "environment"

    monkeypatch.delenv("TUTOGEN_EXAMPLE")
    env_file.load_env_file()
    assert os.environ["TUTOGEN_EXAMPLE"] == "file"


@pytest.mark.usefixtures("example_file")
def test_file_is_not_loaded_during_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TUTOGEN_EXAMPLE")
    env_file.load_env_file()
    assert "TUTOGEN_EXAMPLE" not in os.environ


def test_path_does_not_depend_on_the_current_directory() -> None:
    root = Path(__file__).resolve().parents[2]
    assert env_file.ENV_FILE == root / "backend" / ".env"
