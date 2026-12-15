import os
from pathlib import Path

import pytest

from backend import settings


@pytest.fixture
def example_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / ".env"
    path.write_text("TUTOGEN_EXAMPLE=file\n")
    monkeypatch.setattr(settings, "ENV_FILE", path)
    # Registers the variable, so that it is removed after the test.
    monkeypatch.setenv("TUTOGEN_EXAMPLE", "environment")


@pytest.mark.usefixtures("example_file")
def test_file_only_sets_missing_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PYTHON_DOTENV_DISABLED")
    settings.load_development_env()
    assert os.environ["TUTOGEN_EXAMPLE"] == "environment"

    monkeypatch.delenv("TUTOGEN_EXAMPLE")
    settings.load_development_env()
    assert os.environ["TUTOGEN_EXAMPLE"] == "file"


@pytest.mark.usefixtures("example_file")
def test_file_is_not_loaded_during_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TUTOGEN_EXAMPLE")
    settings.load_development_env()
    assert "TUTOGEN_EXAMPLE" not in os.environ


def test_path_does_not_depend_on_the_current_directory() -> None:
    root = Path(__file__).resolve().parents[2]
    assert root / "backend" / ".env" == settings.ENV_FILE


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, False), ("", False), ("false", False), ("0", False), ("True", True)],
)
def test_pilot_flag_reads_true_and_false(value: str | None, expected: bool) -> None:
    env = {} if value is None else {"TUTOGEN_PILOT_ACCEPT_ANY_RECORDING": value}
    assert settings.Settings.from_env(env).pilot_accept_any_recording is expected


def test_pilot_flag_rejects_other_values() -> None:
    # `bool("flase")` would be true and open the pilot to every recording.
    with pytest.raises(ValueError, match="TUTOGEN_PILOT_ACCEPT_ANY_RECORDING"):
        settings.Settings.from_env({"TUTOGEN_PILOT_ACCEPT_ANY_RECORDING": "flase"})
